// ITM (Instrumentation Trace Macrocell) stimulus ports: what the firmware prints over SWO
// (DEBUG_IO_PRINT / printf -> ITM_SendChar). Reports the ITM as enabled so CMSIS's ITM_SendChar
// writes, and collects the characters for the Python host to drain (the UI's debug console).
using System.Text;
using Antmicro.Renode.Core;
using Antmicro.Renode.Peripherals.Bus;

namespace Antmicro.Renode.Peripherals.ElecEmu
{
    public class ITM : IDoubleWordPeripheral, IBytePeripheral, IWordPeripheral, IKnownSize
    {
        public ITM() { Reset(); }
        public long Size => 0x1000;
        public void Reset() { lock(sb) sb.Clear(); }

        // Characters written since the last call (port 0 only).
        public string Drain() { lock(sb) { var s = sb.ToString(); sb.Clear(); return s; } }

        public uint ReadDoubleWord(long offset)
        {
            if(offset < 0x80) return 1;          // stimulus port FIFO ready
            if(offset == 0xE00) return 0xFFFFFFFF;  // TER: all ports enabled
            if(offset == 0xE80) return 0x00010001;  // TCR: ITMENA, BUSY clear
            return 0;
        }
        public void WriteDoubleWord(long offset, uint value) { if(offset == 0) Put((byte)value); }
        public byte ReadByte(long offset) => (byte)ReadDoubleWord(offset & ~3);
        public void WriteByte(long offset, byte value) { if(offset == 0) Put(value); }
        public ushort ReadWord(long offset) => (ushort)ReadDoubleWord(offset & ~3);
        public void WriteWord(long offset, ushort value) { if(offset == 0) Put((byte)value); }

        void Put(byte b) { lock(sb) { if(sb.Length < 65536) sb.Append((char)b); } }
        readonly StringBuilder sb = new StringBuilder();
    }
}
