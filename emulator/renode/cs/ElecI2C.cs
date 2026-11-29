// I2C for the STM32F1 that completes HAL polled transfers, plus the I2C chips on Cascadia's boards.
//
// Renode's own STM32F1_I2C never finishes a polled HAL transfer (no ACK / BTF never set), so the
// firmware_v4 sim replaced it with a stub where every write "succeeds" and reads return garbage.
// This master instead talks to real device models registered on it (`dev: ElecEmu.X @ i2c1 0xAA`):
//  - address byte: ACK (SR1.ADDR) if a device is registered at that 7-bit address, else NACK (AF),
//    so HAL fails fast with HAL_ERROR just like a missing chip on the real bus;
//  - writes are buffered and handed to the device on repeated START / STOP;
//  - reads pull bytes from the device as DR is read (with a small prefetch at STOP, because HAL
//    sets STOP before reading the last one or two bytes).
// Interrupt/DMA modes are not modelled (no Cascadia board uses them for I2C as of firmware_v4 main).
using System;
using System.Collections.Generic;
using Antmicro.Renode.Core;
using Antmicro.Renode.Core.Structure;
using Antmicro.Renode.Logging;
using Antmicro.Renode.Peripherals.Bus;
using Antmicro.Renode.Peripherals.I2C;

namespace Antmicro.Renode.Peripherals.ElecEmu
{
    public class STM32F1_I2C_Master : SimpleContainer<II2CPeripheral>, IDoubleWordPeripheral, IWordPeripheral, IBytePeripheral, IKnownSize
    {
        public STM32F1_I2C_Master(IMachine machine) : base(machine)
        {
            EventInterrupt = new GPIO();
            ErrorInterrupt = new GPIO();
            Reset();
        }

        public long Size => 0x400;
        public GPIO EventInterrupt { get; }
        public GPIO ErrorInterrupt { get; }

        // Counters, readable from the Python host for the UI ("bus activity").
        public int Transactions { get; private set; }
        public int Nacks { get; private set; }
        public int LastAddress { get; private set; }

        public override void Reset()
        {
            cr1 = cr2 = oar1 = oar2 = ccr = 0; trise = 2;
            sb = addr = af = false; busy = false; transmitter = false;
            current = null; writeBuffer.Clear(); prefetch.Clear();
            readMode = false; addrPending = false; lastDr = 0;
        }

        // DMA (PSIZE = 16 bit) and HAL byte accesses land here
        public ushort ReadWord(long offset) => (ushort)ReadDoubleWord(offset & ~3);
        public void WriteWord(long offset, ushort value) { if((offset & 3) == 0) WriteDoubleWord(offset, value); }
        public byte ReadByte(long offset) => (byte)(ReadDoubleWord(offset & ~3) >> (int)(8 * (offset & 3)));
        public void WriteByte(long offset, byte value) { if((offset & 3) == 0) WriteDoubleWord(offset, value); }

        public uint ReadDoubleWord(long offset)
        {
            var v = ReadRegister(offset);
            UpdateIrq();
            return v;
        }

        public void WriteDoubleWord(long offset, uint value)
        {
            WriteRegister(offset, value);
            UpdateIrq();
        }

        // HAL's interrupt mode (HAL_I2C_Master_Transmit_IT etc.): event IRQ while ITEVTEN and SB/ADDR/BTF
        // are set, or ITBUFEN and TxE/RxNE; error IRQ on AF with ITERREN.
        void UpdateIrq()
        {
            uint sr1 = Sr1();
            bool evt = (cr2 & (1u << 9)) != 0 && ((sr1 & 0x7) != 0 || ((cr2 & (1u << 10)) != 0 && (sr1 & 0xC0) != 0));
            bool err = (cr2 & (1u << 8)) != 0 && (sr1 & (1u << 10)) != 0;
            EventInterrupt.Set(evt);
            ErrorInterrupt.Set(err);
        }

        uint ReadRegister(long offset)
        {
            switch(offset)
            {
                case 0x00: return cr1;
                case 0x04: return cr2;
                case 0x08: return oar1;
                case 0x0C: return oar2;
                case 0x10: return ReadData();
                case 0x14: return Sr1();
                case 0x18:
                    // Reading SR2 after SR1 clears ADDR (HAL's __HAL_I2C_CLEAR_ADDRFLAG)
                    var v = (busy ? 2u : 0u) | (busy ? 1u : 0u) | (transmitter ? 4u : 0u);
                    addr = false;
                    return v;
                case 0x1C: return ccr;
                case 0x20: return trise;
            }
            return 0;
        }

        void WriteRegister(long offset, uint value)
        {
            switch(offset)
            {
                case 0x00: WriteCr1(value); break;
                case 0x04: cr2 = value; break;
                case 0x08: oar1 = value; break;
                case 0x0C: oar2 = value; break;
                case 0x10: WriteData((byte)value); break;
                case 0x14:
                    // rc_w0 bits: writing 0 clears AF etc.
                    if((value & (1u << 10)) == 0) af = false;
                    break;
                case 0x1C: ccr = value; break;
                case 0x20: trise = value; break;
            }
        }

        uint Sr1()
        {
            uint v = 0;
            if(sb) v |= 1u << 0;
            if(addr) v |= 1u << 1;
            if(busy && !sb && !addrPending && !af)
            {
                v |= 1u << 2;                          // BTF: byte transfer finished
                if(readMode) v |= 1u << 6;             // RxNE
                else v |= 1u << 7;                     // TxE
            }
            if(af) v |= 1u << 10;
            return v;
        }

        void WriteCr1(uint value)
        {
            if((value & (1u << 15)) != 0) { Reset(); cr1 = value & ~(1u << 15); return; }
            bool start = (value & (1u << 8)) != 0;
            bool stop = (value & (1u << 9)) != 0;
            cr1 = value & ~((1u << 8) | (1u << 9));    // START/STOP read back as 0 once "done"
            if(start)
            {
                FlushWrite();                          // repeated START: device sees the register pointer
                sb = true; busy = true; addrPending = true; af = false;
            }
            if(stop)
            {
                if(readMode && current != null)
                {
                    // HAL sets STOP and then reads the last 1-2 bytes from DR
                    while(prefetch.Count < 2) prefetch.Enqueue(ReadFromDevice());
                }
                FlushWrite();
                current?.FinishTransmission();
                current = null; busy = false; readMode = false; transmitter = false; sb = false; addr = false;
            }
        }

        void WriteData(byte b)
        {
            if(addrPending)
            {
                addrPending = false; sb = false;
                int a = b >> 1; bool read = (b & 1) != 0;
                LastAddress = a;
                Transactions++;
                if(TryGetByAddress(a, out var dev) && !(dev is ElecI2CDevice ed && !ed.Present))
                {
                    current = dev; addr = true; readMode = read; transmitter = !read; prefetch.Clear();
                }
                else
                {
                    current = null; af = true; Nacks++;
                }
                return;
            }
            if(current != null && !readMode) writeBuffer.Add(b);
        }

        uint ReadData()
        {
            if(prefetch.Count > 0) { lastDr = prefetch.Dequeue(); return lastDr; }
            if(current != null && readMode) { lastDr = ReadFromDevice(); }
            return lastDr;
        }

        byte ReadFromDevice()
        {
            var r = current.Read(1);
            return (r != null && r.Length > 0) ? r[0] : (byte)0xFF;
        }

        void FlushWrite()
        {
            if(current != null && writeBuffer.Count > 0) current.Write(writeBuffer.ToArray());
            writeBuffer.Clear();
        }

        bool TryGetByAddress(int address, out II2CPeripheral dev)
        {
            foreach(var c in Children)
            {
                if(c.RegistrationPoint.Address == address) { dev = c.Peripheral; return true; }
            }
            dev = null; return false;
        }

        uint cr1, cr2, oar1, oar2, ccr, trise;
        bool sb, addr, af, busy, transmitter, readMode, addrPending;
        uint lastDr;
        II2CPeripheral current;
        readonly List<byte> writeBuffer = new List<byte>();
        readonly Queue<byte> prefetch = new Queue<byte>();
    }

    // ---------------------------------------------------------------- simple device base
    public abstract class ElecI2CDevice : II2CPeripheral
    {
        public virtual void Write(byte[] data) { foreach(var b in data) WriteByte(b); }
        public virtual byte[] Read(int count = 1)
        {
            var r = new byte[count];
            for(int i = 0; i < count; i++) r[i] = ReadByte();
            return r;
        }
        public virtual void FinishTransmission() { }
        public virtual void Reset() { }
        protected virtual void WriteByte(byte b) { }
        protected virtual byte ReadByte() { return 0xFF; }
        public int WriteCount { get; protected set; }
        public bool Present { get; set; } = true;   // false = chip not fitted: address is NACKed
    }

    // ---------------------------------------------------------------- DAC7571 (MDI accel / regen)
    // 12-bit DAC, VDD reference. Write: [PD1 PD0 D11..D8] [D7..D0]. Read returns the same 2 bytes.
    public class DAC7571 : ElecI2CDevice
    {
        public DAC7571() { }
        public int Code { get; private set; }            // 0..4095
        public int PowerDown { get; private set; }
        public double Vref { get; set; } = 5.0;
        public double OutputVolts => PowerDown != 0 ? 0 : Vref * Code / 4096.0;

        public override void Write(byte[] data)
        {
            for(int i = 0; i + 1 < data.Length; i += 2)
            {
                PowerDown = (data[i] >> 4) & 3;
                Code = ((data[i] & 0x0F) << 8) | data[i + 1];
                WriteCount++;
            }
        }
        public override byte[] Read(int count = 1)
        {
            var r = new byte[count];
            var hi = (byte)((PowerDown << 4) | (Code >> 8)); var lo = (byte)(Code & 0xFF);
            for(int i = 0; i < count; i++) r[i] = (i % 2 == 0) ? hi : lo;
            return r;
        }
        public override void Reset() { Code = 0; PowerDown = 0; }
    }

    // ---------------------------------------------------------------- generic register-file device
    // First written byte = register pointer, following bytes are data (auto-increment). Reads return
    // from the pointer, auto-incrementing. Covers AS1115, IS31FL3236 and similar.
    public class RegisterFileI2C : ElecI2CDevice
    {
        public RegisterFileI2C() { regs = new byte[256]; }
        public byte[] Registers => regs;
        public byte Pointer { get; private set; }
        public long Writes { get; private set; }
        public override void Write(byte[] data)
        {
            if(data.Length == 0) return;
            Pointer = data[0];
            for(int i = 1; i < data.Length; i++) { OnRegisterWrite(Pointer, data[i]); regs[Pointer] = data[i]; Pointer++; Writes++; }
        }
        protected virtual void OnRegisterWrite(byte reg, byte value) { }
        protected override byte ReadByte() { return regs[Pointer++]; }
        public override void Reset() { Array.Clear(regs, 0, regs.Length); Pointer = 0; }
        protected readonly byte[] regs;
    }

    // AS1115 LED/7-segment driver (STR hex display). Digit registers 0x01..0x08, decode mode 0x09,
    // intensity 0x0A, scan limit 0x0B, shutdown 0x0C, feature 0x0E, display test 0x0F.
    public class AS1115 : RegisterFileI2C
    {
        public AS1115() { }
        public byte Digit(int i) => regs[1 + i];
        public bool Shutdown => (regs[0x0C] & 1) == 0;
        public byte DecodeMode => regs[0x09];
        public byte Intensity => regs[0x0A];
        public byte ScanLimit => regs[0x0B];
        public bool DisplayTest => (regs[0x0F] & 1) != 0;
    }

    // IS31FL3236 36-channel LED driver (DIST status LEDs). PWM 0x01..0x24, update 0x25,
    // LED control 0x26..0x49 (bit0 = on), shutdown 0x00 (bit0 = normal operation), global 0x4A.
    public class IS31FL3236 : RegisterFileI2C
    {
        public IS31FL3236() { latchedPwm = new byte[36]; }
        protected override void OnRegisterWrite(byte reg, byte value)
        {
            if(reg == 0x25) Array.Copy(regs, 1, latchedPwm, 0, 36);  // update register latches PWM
            if(reg == 0x4F && value == 0) { Array.Clear(regs, 0, regs.Length); Array.Clear(latchedPwm, 0, 36); }
        }
        public bool Enabled => (regs[0x00] & 1) != 0 && (regs[0x4A] & 1) == 0;
        // Brightness 0..255 of output n (1-based OUT1..OUT36), 0 when off.
        public int Brightness(int n)
        {
            if(!Enabled || n < 1 || n > 36) return 0;
            return (regs[0x25 + n] & 1) != 0 ? latchedPwm[n - 1] : 0;
        }
        readonly byte[] latchedPwm;
    }

    // INA228 85-V, 20-bit power monitor (HVC shunt). 16/24/40-bit big-endian registers.
    // The plant sets ShuntVolts / BusVolts / DieTempC; firmware reads them through the registers.
    public class INA228 : ElecI2CDevice
    {
        public INA228() { Reset(); }
        public double ShuntVolts { get; set; }     // across the shunt, V (sign = direction)
        public double BusVolts { get; set; }
        public double DieTempC { get; set; } = 30;
        public ushort Config => cfg;
        public ushort AdcConfig => adccfg;
        public ushort ShuntCal => shuntCal;

        public override void Write(byte[] data)
        {
            if(data.Length == 0) return;
            ptr = data[0];
            if(data.Length >= 3)
            {
                ushort v = (ushort)((data[1] << 8) | data[2]);
                switch(ptr)
                {
                    case 0x00: cfg = v; if((v & 0x8000) != 0) Reset(); break;
                    case 0x01: adccfg = v; break;
                    case 0x02: shuntCal = v; break;
                    case 0x03: tempco = v; break;
                    default: other[ptr] = v; break;
                }
                WriteCount++;
            }
            readQueue.Clear();
        }

        public override byte[] Read(int count = 1)
        {
            if(readQueue.Count == 0) foreach(var b in RegisterBytes(ptr)) readQueue.Enqueue(b);
            var r = new byte[count];
            for(int i = 0; i < count; i++) r[i] = readQueue.Count > 0 ? readQueue.Dequeue() : (byte)0;
            return r;
        }
        public override void FinishTransmission() { readQueue.Clear(); }

        byte[] RegisterBytes(byte reg)
        {
            bool adcrange = (cfg & 0x10) != 0;
            switch(reg)
            {
                case 0x00: return Be16(cfg);
                case 0x01: return Be16(adccfg);
                case 0x02: return Be16(shuntCal);
                case 0x03: return Be16(tempco);
                case 0x04: // VSHUNT, 20-bit two's complement in [23:4]; LSB 312.5 nV (78.125 nV if ADCRANGE)
                {
                    double lsb = adcrange ? 78.125e-9 : 312.5e-9;
                    return Be24((int)Math.Round(ShuntVolts / lsb) << 4);
                }
                case 0x05: return Be24((int)Math.Round(BusVolts / 195.3125e-6) << 4);   // VBUS
                case 0x06: return Be16((ushort)(short)Math.Round(DieTempC / 7.8125e-3)); // DIETEMP
                case 0x07: // CURRENT (20-bit in [23:4]); depends on the firmware's SHUNT_CAL, so the
                           // Python plant computes the code and sets CurrentCode.
                    return Be24(CurrentCode << 4);
                case 0x08: return Be24(0);
                case 0x09: return new byte[5];
                case 0x0A: return new byte[5];
                case 0x0B: return Be16(0x0001 | 0x0002); // DIAG_ALRT: conversion ready
                case 0x3E: return Be16(0x5449);           // manufacturer "TI"
                case 0x3F: return Be16(0x2281);           // device id INA228 rev 1
                default: return Be16(other.ContainsKey(reg) ? other[reg] : (ushort)0);
            }
        }

        // CURRENT register code, set by the Python plant (it knows R_SHUNT and reads ShuntCal).
        public int CurrentCode { get; set; }

        static byte[] Be16(ushort v) => new[] { (byte)(v >> 8), (byte)v };
        static byte[] Be24(int v) => new[] { (byte)(v >> 16), (byte)(v >> 8), (byte)v };

        public override void Reset() { cfg = 0; adccfg = 0xFB68; shuntCal = 0x1000; tempco = 0; ptr = 0; readQueue.Clear(); other.Clear(); }

        ushort cfg, adccfg, shuntCal, tempco; byte ptr;
        readonly Queue<byte> readQueue = new Queue<byte>();
        readonly Dictionary<byte, ushort> other = new Dictionary<byte, ushort>();
    }
}
