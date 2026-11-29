// Collects the bytes a UART transmits so the Python host can drain them once per step, instead
// of one Python callback per byte (TEL streams ~14 kB/s of telemetry).
using System.Collections.Generic;
using Antmicro.Renode.Peripherals.UART;

namespace Antmicro.Renode.Peripherals.ElecEmu
{
    public class UartTap
    {
        public UartTap(IUART uart) { uart.CharReceived += b => { lock(buf) { if(buf.Count < 1 << 20) buf.Add(b); } }; }
        public byte[] Drain() { lock(buf) { var r = buf.ToArray(); buf.Clear(); return r; } }
        readonly List<byte> buf = new List<byte>();
    }
}
