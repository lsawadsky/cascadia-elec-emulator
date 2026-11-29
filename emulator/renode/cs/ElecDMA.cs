// STM32F1 DMA controller (RM0008 ch.13), replacing the STM32G0DMA the F103 repl borrows, whose
// DMAMUX-style request routing doesn't fit the F1 (HVC's ADC scan + circular DMA never ran).
//  - Peripheral -> memory channels move one item per request (OnGPIO(channel 1..7, true)); the
//    request numbers are 1-based channel numbers, matching the repl's `-> dma1@N` wiring.
//  - Memory -> peripheral (UART TX) and MEM2MEM channels move the whole block as soon as they are
//    enabled: Renode's UARTs accept every write instantly, so per-byte pacing adds nothing.
//  - Half-transfer / transfer-complete / error flags and per-channel interrupts as on silicon;
//    circular mode reloads the counter and addresses.
using System;
using Antmicro.Renode.Core;
using Antmicro.Renode.Logging;
using Antmicro.Renode.Peripherals.Bus;

namespace Antmicro.Renode.Peripherals.ElecEmu
{
    public class STM32F1_DMA : IDoubleWordPeripheral, IKnownSize, IGPIOReceiver, INumberedGPIOOutput
    {
        public STM32F1_DMA(IMachine machine, int numberOfChannels = 7)
        {
            this.machine = machine;
            n = numberOfChannels;
            ch = new Channel[n];
            var conns = new System.Collections.Generic.Dictionary<int, IGPIO>();
            for(int i = 0; i < n; i++) { ch[i] = new Channel(); conns[i] = new GPIO(); }
            Connections = conns;
            Reset();
        }

        public long Size => 0x400;
        public System.Collections.Generic.IReadOnlyDictionary<int, IGPIO> Connections { get; }
        public long Transfers { get; private set; }

        public void Reset()
        {
            isr = 0;
            foreach(var c in ch) { c.Ccr = 0; c.Cndtr = 0; c.Cpar = 0; c.Cmar = 0; c.Remaining = 0; }
            Update();
        }

        public void OnGPIO(int number, bool value)
        {
            if(!value || number < 1 || number > n) return;
            var c = ch[number - 1];
            if((c.Ccr & EN) == 0 || (c.Ccr & DIR) != 0 || (c.Ccr & MEM2MEM) != 0) return;
            TransferOne(number - 1);
            Update();
        }

        public uint ReadDoubleWord(long offset)
        {
            if(offset == 0x00) return isr;
            if(offset == 0x04) return 0;
            int k = (int)((offset - 0x08) / 20), r = (int)((offset - 0x08) % 20);
            if(offset < 0x08 || k >= n) return 0;
            var c = ch[k];
            switch(r)
            {
                case 0: return c.Ccr;
                case 4: return (c.Ccr & EN) != 0 ? c.Remaining : c.Cndtr;
                case 8: return c.Cpar;
                case 12: return c.Cmar;
            }
            return 0;
        }

        public void WriteDoubleWord(long offset, uint value)
        {
            if(offset == 0x04)  // IFCR: write 1 to clear; CGIFx clears all four flags of channel x
            {
                for(int k = 0; k < n; k++)
                {
                    uint f = (value >> (4 * k)) & 0xF;
                    if((f & 1) != 0) f = 0xF;
                    isr &= ~(f << (4 * k));
                }
                Update();
                return;
            }
            if(offset < 0x08) return;
            int idx = (int)((offset - 0x08) / 20), reg = (int)((offset - 0x08) % 20);
            if(idx >= n) return;
            var c = ch[idx];
            switch(reg)
            {
                case 0:
                {
                    bool wasOn = (c.Ccr & EN) != 0;
                    c.Ccr = value & 0x7FFF;
                    bool on = (c.Ccr & EN) != 0;
                    if(on && !wasOn) Start(idx);
                    if(!on) c.Remaining = c.Remaining; // disabling freezes the counter
                    break;
                }
                case 4: if((c.Ccr & EN) == 0) { c.Cndtr = value & 0xFFFF; c.Remaining = c.Cndtr; } break;
                case 8: if((c.Ccr & EN) == 0) c.Cpar = value; break;
                case 12: if((c.Ccr & EN) == 0) c.Cmar = value; break;
            }
            Update();
        }

        void Start(int k)
        {
            var c = ch[k];
            c.Remaining = c.Cndtr; c.Reload = c.Cndtr; c.P = c.Cpar; c.M = c.Cmar;
            if(c.Remaining == 0) return;
            if((c.Ccr & (DIR | MEM2MEM)) != 0)
            {
                // HAL enables the channel before it sets the UART's DMAT and clears TC, so move the
                // block at the next sync point (~1 ms; 24 bytes at 230400 baud take about that long).
                machine.LocalTimeSource.ExecuteInNearestSyncedState(_ => { Burst(k); Update(); });
            }
        }

        void Burst(int k)
        {
            var c = ch[k];
            {
                int guard = 0x10000;
                while(c.Remaining > 0 && (c.Ccr & EN) != 0 && guard-- > 0)
                {
                    TransferOne(k);
                    if((c.Ccr & CIRC) != 0 && c.Remaining == c.Reload) break;  // one lap in circular mode
                }
            }
        }

        void TransferOne(int k)
        {
            var c = ch[k];
            if(c.Remaining == 0) return;
            int psize = 1 << (int)((c.Ccr >> 8) & 3), msize = 1 << (int)((c.Ccr >> 10) & 3);
            bool toPeriph = (c.Ccr & DIR) != 0;
            ulong src = toPeriph ? c.M : c.P, dst = toPeriph ? c.P : c.M;
            int ssize = toPeriph ? msize : psize, dsize = toPeriph ? psize : msize;
            try
            {
                uint v = Read(src, ssize);
                Write(dst, v, dsize);
            }
            catch(Exception e)
            {
                isr |= 0x8u << (4 * k) | 1u << (4 * k);   // TEIF + GIF
                c.Ccr &= ~EN;
                this.Log(LogLevel.Warning, "DMA ch{0} transfer error: {1}", k + 1, e.Message);
                return;
            }
            Transfers++;
            if((c.Ccr & PINC) != 0) c.P += (uint)psize;
            if((c.Ccr & MINC) != 0) c.M += (uint)msize;
            c.Remaining--;
            if(c.Remaining == c.Reload / 2) isr |= (0x4u | 0x1u) << (4 * k);   // HTIF + GIF
            if(c.Remaining == 0)
            {
                isr |= (0x2u | 0x1u) << (4 * k);                                  // TCIF + GIF
                if((c.Ccr & CIRC) != 0) { c.Remaining = c.Reload; c.P = c.Cpar; c.M = c.Cmar; }
            }
        }

        uint Read(ulong a, int size)
        {
            var bus = machine.SystemBus;
            switch(size)
            {
                case 1: return bus.ReadByte(a);
                case 2: return bus.ReadWord(a);
                default: return bus.ReadDoubleWord(a);
            }
        }

        void Write(ulong a, uint v, int size)
        {
            var bus = machine.SystemBus;
            switch(size)
            {
                case 1: bus.WriteByte(a, (byte)v); break;
                case 2: bus.WriteWord(a, (ushort)v); break;
                default: bus.WriteDoubleWord(a, v); break;
            }
        }

        void Update()
        {
            for(int k = 0; k < n; k++)
            {
                uint f = (isr >> (4 * k)) & 0xF, cr = ch[k].Ccr;
                bool irq = ((f & 2) != 0 && (cr & 2) != 0) || ((f & 4) != 0 && (cr & 4) != 0) || ((f & 8) != 0 && (cr & 8) != 0);
                ((GPIO)Connections[k]).Set(irq);
            }
        }

        const uint EN = 1, DIR = 1 << 4, CIRC = 1 << 5, PINC = 1 << 6, MINC = 1 << 7, MEM2MEM = 1 << 14;
        class Channel { public uint Ccr, Cndtr, Cpar, Cmar, Remaining, Reload, P, M; }
        readonly Channel[] ch;
        readonly int n;
        uint isr;
        readonly IMachine machine;
    }
}
