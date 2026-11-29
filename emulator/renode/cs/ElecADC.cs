// STM32F1 ADC with per-channel input values set by the Python plant.
//  - single software-triggered conversions (HAL_ADC_Start + PollForConversion): DR = rank-1 channel
//  - scan mode with DMA (HVC: 6 channels, TIM3_TRGO-triggered, circular DMA1 ch1): the host calls
//    RunSequences(n) every emulation step with n = trigger rate x step length, and each conversion
//    raises a DMA request so Renode's STM32DMA copies DR into the firmware's buffer.
// Calibration (CAL / RSTCAL) completes instantly.
using System;
using Antmicro.Renode.Core;
using Antmicro.Renode.Peripherals.Bus;

namespace Antmicro.Renode.Peripherals.ElecEmu
{
    public class STM32F1_ADC : IDoubleWordPeripheral, IWordPeripheral, IBytePeripheral, IKnownSize
    {
        public STM32F1_ADC()
        {
            IRQ = new GPIO(); DMARequest = new GPIO();
            values = new ushort[18];
            Reset();
        }
        public long Size => 0x400;
        public GPIO IRQ { get; }
        public GPIO DMARequest { get; }
        public long Conversions { get; private set; }

        public void SetChannel(int channel, int raw) { if(channel >= 0 && channel < 18) values[channel] = (ushort)Math.Max(0, Math.Min(4095, raw)); }
        public int GetChannel(int channel) => values[channel];

        public bool Enabled => (cr2 & 1) != 0;
        public bool ScanMode => (cr1 & (1u << 8)) != 0;
        public bool DmaMode => (cr2 & (1u << 8)) != 0;
        public bool ExternalTrigger => (cr2 & (1u << 20)) != 0;
        public int ExtSel => (int)((cr2 >> 17) & 7);
        public int SequenceLength => (int)((sqr1 >> 20) & 0xF) + 1;

        public void Reset()
        {
            sr = cr1 = cr2 = smpr1 = smpr2 = sqr1 = sqr2 = sqr3 = jsqr = 0; dr = 0;
            values[16] = 1775;   // temperature sensor ~1.43 V (25 degC) at 3.3 V
            values[17] = 1489;   // VREFINT 1.20 V at 3.3 V
        }

        int RankChannel(int rank)
        {
            if(rank < 6) return (int)((sqr3 >> (5 * rank)) & 0x1F);
            if(rank < 12) return (int)((sqr2 >> (5 * (rank - 6))) & 0x1F);
            return (int)((sqr1 >> (5 * (rank - 12))) & 0x1F);
        }

        // One full regular sequence (rank 1..L). With DMA each conversion is moved by the DMA controller.
        void Sequence()
        {
            int len = ScanMode ? SequenceLength : 1;
            for(int r = 0; r < len; r++)
            {
                int ch = RankChannel(r);
                dr = ch < 18 ? values[ch] : 0u;
                Conversions++;
                if(DmaMode) { DMARequest.Set(true); DMARequest.Set(false); }
            }
            sr |= 0x2 | 0x10;  // EOC | STRT
            UpdateIrq();
        }

        // Called by the host: n external-trigger events happened during the last step.
        public void RunSequences(int n)
        {
            if(!Enabled || !ExternalTrigger || ExtSel == 7) return;
            for(int i = 0; i < n; i++) Sequence();
        }

        void UpdateIrq() { IRQ.Set((cr1 & (1u << 5)) != 0 && (sr & 2) != 0); }

        // DMA (PSIZE = 16 bit) and HAL byte accesses land here
        public ushort ReadWord(long offset) => (ushort)ReadDoubleWord(offset & ~3);
        public void WriteWord(long offset, ushort value) { if((offset & 3) == 0) WriteDoubleWord(offset, value); }
        public byte ReadByte(long offset) => (byte)(ReadDoubleWord(offset & ~3) >> (int)(8 * (offset & 3)));
        public void WriteByte(long offset, byte value) { if((offset & 3) == 0) WriteDoubleWord(offset, value); }

        public uint ReadDoubleWord(long offset)
        {
            switch(offset)
            {
                case 0x00: return sr;
                case 0x04: return cr1;
                case 0x08: return cr2;
                case 0x0C: return smpr1;
                case 0x10: return smpr2;
                case 0x2C: return sqr1;
                case 0x30: return sqr2;
                case 0x34: return sqr3;
                case 0x38: return jsqr;
                case 0x4C: sr &= ~2u; UpdateIrq(); return dr;   // reading DR clears EOC
            }
            return 0;
        }

        public void WriteDoubleWord(long offset, uint value)
        {
            switch(offset)
            {
                case 0x00: sr &= value; UpdateIrq(); break;     // rc_w0
                case 0x04: cr1 = value; UpdateIrq(); break;
                case 0x08:
                {
                    bool wasOn = (cr2 & 1) != 0;
                    cr2 = value & ~0x0040000Cu;                 // CAL, RSTCAL, SWSTART self-clear
                    bool swTrigger = ExtSel == 7;
                    bool swStart = (value & (1u << 22)) != 0;
                    // Conversion starts on SWSTART (with EXTTRIG + SWSTART selected), or by writing ADON
                    // again while already on (RM0008 11.12.3, used when EXTTRIG is off).
                    if(Enabled && ((swStart && swTrigger) || (wasOn && (value & 1) != 0 && !ExternalTrigger && !swStart && (value & 0xC) == 0)))
                        Sequence();
                    break;
                }
                case 0x0C: smpr1 = value; break;
                case 0x10: smpr2 = value; break;
                case 0x2C: sqr1 = value; break;
                case 0x30: sqr2 = value; break;
                case 0x34: sqr3 = value; break;
                case 0x38: jsqr = value; break;
            }
        }

        uint sr, cr1, cr2, smpr1, smpr2, sqr1, sqr2, sqr3, jsqr, dr;
        readonly ushort[] values;
    }

    // INA237 85-V 16-bit power monitor (HVC shunt, firmware default). Registers are 16-bit big-endian.
    public class INA237 : ElecI2CDevice
    {
        public INA237() { Reset(); }
        public double ShuntVolts { get; set; }
        public double BusVolts { get; set; }
        public double DieTempC { get; set; } = 30;
        public bool AlertOvercurrent { get; set; }
        public ushort Config => regs[0];
        public ushort Sovl => regs[0x0C];
        public ushort Suvl => regs[0x0D];

        public override void Write(byte[] data)
        {
            if(data.Length == 0) return;
            ptr = data[0];
            if(data.Length >= 3) { regs[ptr] = (ushort)((data[1] << 8) | data[2]); WriteCount++; if(ptr == 0 && (regs[0] & 0x8000) != 0) Reset(); }
            pos = 0;
        }
        public override byte[] Read(int count = 1)
        {
            var r = new byte[count];
            ushort v = Reg(ptr);
            for(int i = 0; i < count; i++, pos++) r[i] = (byte)(pos % 2 == 0 ? v >> 8 : v);
            return r;
        }
        public override void FinishTransmission() { pos = 0; }

        ushort Reg(byte reg)
        {
            bool adcrange = (regs[0] & 0x10) != 0;
            switch(reg)
            {
                case 0x04: return (ushort)(short)Math.Max(-32768, Math.Min(32767, Math.Round(ShuntVolts / (adcrange ? 1.25e-6 : 5e-6))));
                case 0x05: return (ushort)Math.Max(0, Math.Min(65535, Math.Round(BusVolts / 3.125e-3)));
                case 0x06: return (ushort)((short)Math.Round(DieTempC / 0.125) << 4);
                case 0x0B: return (ushort)((regs[0x0B] & 0xFF00) | 0x0002 | (AlertOvercurrent ? 0x0040 : 0));
                case 0x3E: return 0x5449;
                case 0x3F: return 0x2381;
                default: return regs[reg];
            }
        }

        public override void Reset() { regs = new ushort[256]; regs[1] = 0xFB68; regs[2] = 0x1000; ptr = 0; pos = 0; }
        ushort[] regs; byte ptr; int pos;
    }
}
