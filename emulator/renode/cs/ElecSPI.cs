// STM32F1 SPI master (polled HAL transfers) and the SPI chips on Cascadia's boards.
// Renode's F103 model has no SPI at all; firmware_v4's sim used a Python stub with nothing on the bus.
// Here each SPI bus hosts one device model (`dev: ElecEmu.X @ spi1 0`); chip-select / A0 / reset
// lines come from GPIO connections (`gpioPortA: { 4 -> dev@0 }`), exactly like the PCB traces.
using System;
using System.Collections.Generic;
using Antmicro.Renode.Core;
using Antmicro.Renode.Core.Structure;
using Antmicro.Renode.Peripherals.Bus;
using Antmicro.Renode.Peripherals.SPI;

namespace Antmicro.Renode.Peripherals.ElecEmu
{
    public class STM32F1_SPI_Master : SimpleContainer<ISPIPeripheral>, IDoubleWordPeripheral, IWordPeripheral, IBytePeripheral, IKnownSize
    {
        public STM32F1_SPI_Master(IMachine machine) : base(machine) { IRQ = new GPIO(); Reset(); }
        public long Size => 0x400;
        public GPIO IRQ { get; }
        public long BytesTransferred { get; private set; }

        public override void Reset() { cr1 = cr2 = 0; rx = 0xFF; rxne = false; ovr = false; crcpr = 7; }

        public uint ReadDoubleWord(long offset)
        {
            switch(offset)
            {
                case 0x00: return cr1;
                case 0x04: return cr2;
                case 0x08: return (rxne ? 1u : 0u) | 2u /*TXE*/ | (ovr ? 0x40u : 0u);
                case 0x0C: rxne = false; ovr = false; return rx;
                case 0x10: return crcpr;
            }
            return 0;
        }

        public void WriteDoubleWord(long offset, uint value)
        {
            switch(offset)
            {
                case 0x00: cr1 = value; break;
                case 0x04: cr2 = value; break;
                case 0x08: break;
                case 0x0C:
                {
                    if(rxne) ovr = true;
                    var dev = Device();
                    rx = dev != null ? dev.Transmit((byte)value) : (byte)0xFF;
                    rxne = true; BytesTransferred++;
                    break;
                }
                case 0x10: crcpr = value; break;
            }
        }

        ISPIPeripheral Device()
        {
            foreach(var c in Children) return c.Peripheral;
            return null;
        }

        // HAL's 8-bit mode reads/writes DR as a byte (*(__IO uint8_t *)&SPIx->DR)
        public byte ReadByte(long offset) => (byte)ReadDoubleWord(offset & ~3);
        public void WriteByte(long offset, byte value) { if((offset & 3) == 0) WriteDoubleWord(offset, value); }
        public ushort ReadWord(long offset) => (ushort)ReadDoubleWord(offset & ~3);
        public void WriteWord(long offset, ushort value) { if((offset & 3) == 0) WriteDoubleWord(offset, value); }

        uint cr1, cr2, crcpr; byte rx; bool rxne, ovr;
    }

    // ---------------------------------------------------------------- MAX31865 RTD-to-digital (MDI)
    // GPIO input 0 = /CS. Register access: first byte = address (bit7 = write), then data, auto-increment.
    // The plant sets RtdOhms (or Open/Short faults); conversions are instantaneous.
    public class MAX31865 : ISPIPeripheral, IGPIOReceiver
    {
        public MAX31865() { Reset(); }
        public double RtdOhms { get; set; } = 1096.0;     // PT1000 at ~25 degC
        public double RefOhms { get; set; } = 3987.0;     // MDI's reference resistor (firmware constant)
        public bool Open { get; set; }                    // probe unplugged -> RTDIN+ high fault
        public byte Config => regs[0];

        public void OnGPIO(int number, bool value)
        {
            if(number == 0) { if(!value) { first = true; } }
        }

        public byte Transmit(byte data)
        {
            if(first) { first = false; addr = data; return 0; }
            byte a = (byte)(addr & 0x7F);
            byte reply = 0;
            if((addr & 0x80) != 0) WriteReg(a, data);
            else reply = ReadReg(a);
            addr = (byte)((addr & 0x80) | ((a + 1) & 0x7F));
            return reply;
        }

        void WriteReg(byte a, byte v)
        {
            if(a == 0)
            {
                if((v & 0x02) != 0) regs[7] = 0;           // fault status clear (self-clearing bit)
                regs[0] = (byte)(v & ~0x22);                // 1-shot (bit5) and fault clear (bit1) self-clear
            }
            else if(a >= 3 && a <= 6) regs[a] = v;
        }

        byte ReadReg(byte a)
        {
            if(a == 1 || a == 2)
            {
                bool vbias = (regs[0] & 0x80) != 0;
                int code; bool fault = false;
                if(!vbias) code = 0;
                else if(Open) { code = 0x7FFF; fault = true; regs[7] |= 0x84; }   // RTD high threshold + RTDIN- > 0.85 VBIAS
                else code = (int)Math.Round(RtdOhms / RefOhms * 32768.0);
                if(code > 0x7FFF) code = 0x7FFF;
                int hi = (code >> 7) & 0xFF, lo = ((code << 1) & 0xFE) | (fault ? 1 : 0);
                if(!fault)
                {
                    int htc = (regs[3] << 7) | (regs[4] >> 1), ltc = (regs[5] << 7) | (regs[6] >> 1);
                    if(code > htc) { regs[7] |= 0x80; lo |= 1; }
                    if(code < ltc) { regs[7] |= 0x40; lo |= 1; }
                }
                return (byte)(a == 1 ? hi : lo);
            }
            return regs[a & 7];
        }

        public void FinishTransmission() { first = true; }
        public void Reset() { regs = new byte[8]; regs[3] = 0xFF; regs[4] = 0xFF; first = true; }

        byte[] regs; byte addr; bool first;
    }

    // ---------------------------------------------------------------- ST7565 128x64 LCD (DRD)
    // GPIO inputs: 0 = A0 (low = command, high = data), 1 = /RESET. MOSI only.
    public class ST7565 : ISPIPeripheral, IGPIOReceiver
    {
        public ST7565() { Reset(); }
        public bool DisplayOn { get; private set; }
        public bool Inverse { get; private set; }
        public bool AllPointsOn { get; private set; }
        public bool AdcReverse { get; private set; }
        public bool ComReverse { get; private set; }
        public int StartLine { get; private set; }
        public int Contrast { get; private set; }
        public long DataBytes { get; private set; }
        public long Generation { get; private set; }      // bumps on every RAM write (UI redraw hint)

        public void OnGPIO(int number, bool value)
        {
            if(number == 0) a0 = value;
            if(number == 1 && !value) Reset();
        }

        public byte Transmit(byte b)
        {
            if(a0) WriteData(b); else Command(b);
            return 0;
        }

        void Command(byte b)
        {
            if(expectContrast) { Contrast = b & 0x3F; expectContrast = false; return; }
            if((b & 0xF0) == 0xB0) page = b & 0x0F;
            else if((b & 0xF0) == 0x10) col = (col & 0x0F) | ((b & 0x0F) << 4);
            else if((b & 0xF0) == 0x00) col = (col & 0xF0) | (b & 0x0F);
            else if((b & 0xC0) == 0x40) StartLine = b & 0x3F;
            else if(b == 0xAE || b == 0xAF) DisplayOn = b == 0xAF;
            else if(b == 0xA6 || b == 0xA7) Inverse = b == 0xA7;
            else if(b == 0xA4 || b == 0xA5) AllPointsOn = b == 0xA5;
            else if(b == 0xA0 || b == 0xA1) AdcReverse = b == 0xA1;
            else if((b & 0xF0) == 0xC0) ComReverse = (b & 0x08) != 0;
            else if(b == 0x81) expectContrast = true;
            else if(b == 0xE2) SoftReset();
        }

        void WriteData(byte b)
        {
            if(page < 9 && col < 132) ram[page * 132 + col] = b;
            col++; DataBytes++; Generation++;
        }

        // 1024 bytes: page p (0..7) x column c (0..127), LSB = top pixel of the page, as the RAM holds
        // it for the visible 128 columns (ADC normal: columns 0..127; reversed: 131..4).
        public byte[] GetFramebuffer()
        {
            var fb = new byte[1024];
            for(int p = 0; p < 8; p++)
                for(int c = 0; c < 128; c++)
                {
                    int ramCol = AdcReverse ? (131 - c) : c;
                    fb[p * 128 + c] = ram[p * 132 + ramCol];
                }
            return fb;
        }

        void SoftReset() { col = 0; page = 0; StartLine = 0; Inverse = false; AllPointsOn = false; }
        public void FinishTransmission() { }
        public void Reset()
        {
            ram = new byte[9 * 132]; page = 0; col = 0; a0 = false; expectContrast = false;
            DisplayOn = false; Inverse = false; AllPointsOn = false; AdcReverse = false; ComReverse = false;
            StartLine = 0; Contrast = 0; Generation++;
        }

        byte[] ram; int page, col; bool a0, expectContrast;
    }

    // ---------------------------------------------------------------- 2x ADBMS1818 daisy chain (MST)
    // GPIO input 0 = /CS (MST PB12). Command framing per datasheet: CMD0 CMD1 PEC0 PEC1, then for WR*
    // 8 bytes per device (last device first), for RD* the chain returns 8 bytes per device (first
    // device first) with valid PEC15. Conversions complete instantly; PLADC polling reads 0xFF (done).
    //
    // Data is set by the Python plant per module (32 modules = 16 per device):
    //   SetCellCode(module, code100uV), SetAuxCode(device, gpio(1..9), mux(0..3), code100uV)
    // Mapping of modules to cell inputs follows mst/app/module_data.c (device 0 -> modules 0..15).
    public class ADBMS1818Chain : ISPIPeripheral, IGPIOReceiver
    {
        public ADBMS1818Chain() { BuildTable(); Reset(); }
        public const int Devices = 2;
        // How many devices answer along the isoSPI daisy chain (0 = link from MST broken, 1 = only the
        // first slaveboard, 2 = all). Bytes from devices past a break read 0xFF (bad PEC on the host).
        public int Reachable { get; set; } = Devices;
        public bool LinkOk { get => Reachable > 0; set => Reachable = value ? Devices : 0; }
        public long Commands { get; private set; }
        public int LastCommand { get; private set; }

        public void SetCellCode(int device, int cell /*0..17*/, int code) { cells[device, cell] = (ushort)code; }
        public void SetAuxCode(int device, int gpio /*1..9*/, int mux, int code) { aux[device, gpio, mux & 3] = (ushort)code; }
        public byte[] GetConfigA(int device) { var r = new byte[6]; Array.Copy(cfga, device * 6, r, 0, 6); return r; }
        public byte[] GetConfigB(int device) { var r = new byte[6]; Array.Copy(cfgb, device * 6, r, 0, 6); return r; }
        public int Mux(int device) => (cfga[device * 6] >> 3) & 3;

        public void OnGPIO(int number, bool value)
        {
            if(number == 0 && !value) { mode = Mode.Command; window.Clear(); }
        }

        public byte Transmit(byte b)
        {
            if(!LinkOk) return 0xFF;
            switch(mode)
            {
                case Mode.Write:
                    written.Add(b);
                    if(written.Count == 8 * Devices)
                    {
                        for(int i = 0; i < Devices; i++)
                        {
                            int dev = Devices - 1 - i;              // last device first
                            if(dev >= Reachable) continue;          // beyond an isoSPI break: never hears it
                            var dst = writeCmd == 0x0001 ? cfga : cfgb;
                            for(int k = 0; k < 6; k++) dst[dev * 6 + k] = written[8 * i + k];
                        }
                        mode = Mode.Command;
                    }
                    return 0xFF;
                case Mode.Read:
                    int from = readPos / 8;                         // dev 0 (nearest MST) shifts out first
                    var r = from < Reachable ? pending[readPos] : (byte)0xFF;
                    readPos++;
                    if(readPos >= pending.Count) mode = Mode.Command;
                    return r;
                case Mode.Poll:
                    return 0xFF;
            }
            window.Add(b);
            if(window.Count == 4)
            {
                int cmd = (window[0] << 8) | window[1];
                int pec = (window[2] << 8) | window[3];
                window.Clear();
                if(Pec15(new[] { (byte)(cmd >> 8), (byte)cmd }, 2) == pec) Start(cmd);
            }
            return 0xFF;
        }

        void Start(int cmd)
        {
            Commands++; LastCommand = cmd;
            if(cmd == 0x0001 || cmd == 0x0024) { writeCmd = cmd; written.Clear(); mode = Mode.Write; return; }
            var groups = new List<byte>();
            bool isRead = true;
            for(int dev = 0; dev < Devices; dev++)
            {
                byte[] g = Group(cmd, dev);
                if(g == null) { isRead = false; break; }
                var pec = Pec15(g, 6);
                groups.AddRange(g); groups.Add((byte)(pec >> 8)); groups.Add((byte)pec);
            }
            if(isRead) { pending = groups; readPos = 0; mode = Mode.Read; }
            else if((cmd & 0x07FF) == 0x0714) mode = Mode.Poll;   // PLADC: return "done" until CS
        }

        byte[] Group(int cmd, int dev)
        {
            int baseCell;
            switch(cmd)
            {
                case 0x0004: baseCell = 0; break;  // RDCVA
                case 0x0006: baseCell = 3; break;  // RDCVB
                case 0x0008: baseCell = 6; break;  // RDCVC
                case 0x000A: baseCell = 9; break;  // RDCVD
                case 0x0009: baseCell = 12; break; // RDCVE
                case 0x000B: baseCell = 15; break; // RDCVF
                case 0x000C: return Aux3(dev, 1, 2, 3);            // RDAUXA: GPIO1..3
                case 0x000E: return Aux3(dev, 4, 5, 0);            // RDAUXB: GPIO4, GPIO5, REF2
                case 0x000D: return Aux3(dev, 6, 7, 8);            // RDAUXC
                case 0x000F: return Aux3(dev, 9, -1, -1);          // RDAUXD
                case 0x0002: return Slice(cfga, dev);              // RDCFGA
                case 0x0026: return Slice(cfgb, dev);              // RDCFGB
                default: return null;
            }
            var r = new byte[6];
            for(int i = 0; i < 3; i++) { var v = cells[dev, baseCell + i]; r[2 * i] = (byte)v; r[2 * i + 1] = (byte)(v >> 8); }
            return r;
        }

        byte[] Aux3(int dev, int a, int b, int c)
        {
            int mux = Mux(dev);
            ushort Val(int gpio) => gpio == 0 ? (ushort)30000 /*REF2 3.0 V*/ : gpio < 0 ? (ushort)0 : aux[dev, gpio, mux];
            var vals = new[] { Val(a), Val(b), Val(c) };
            var r = new byte[6];
            for(int i = 0; i < 3; i++) { r[2 * i] = (byte)vals[i]; r[2 * i + 1] = (byte)(vals[i] >> 8); }
            return r;
        }

        static byte[] Slice(byte[] src, int dev) { var r = new byte[6]; Array.Copy(src, dev * 6, r, 0, 6); return r; }

        void BuildTable()
        {
            table = new ushort[256];
            for(int i = 0; i < 256; i++)
            {
                int rem = i << 7;
                for(int bit = 8; bit > 0; bit--) rem = (rem & 0x4000) != 0 ? ((rem << 1) ^ 0x4599) : (rem << 1);
                table[i] = (ushort)(rem & 0xFFFF);
            }
        }

        public int Pec15(byte[] data, int len)
        {
            int rem = 16;
            for(int i = 0; i < len; i++)
            {
                int addr = ((rem >> 7) ^ data[i]) & 0xFF;
                rem = ((rem << 8) & 0xFFFF) ^ table[addr];
            }
            return (rem << 1) & 0xFFFF;
        }

        public void FinishTransmission() { }
        public void Reset()
        {
            mode = Mode.Command; window.Clear(); written.Clear();
            cfga = new byte[6 * Devices]; cfgb = new byte[6 * Devices];
        }

        enum Mode { Command, Write, Read, Poll }
        Mode mode;
        ushort[] table;
        readonly ushort[,] cells = new ushort[Devices, 18];
        readonly ushort[,,] aux = new ushort[Devices, 10, 4];
        byte[] cfga, cfgb;
        readonly List<byte> window = new List<byte>();
        readonly List<byte> written = new List<byte>();
        List<byte> pending = new List<byte>();
        int readPos, writeCmd;
    }
}
