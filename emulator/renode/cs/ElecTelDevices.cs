// I2C sensor models for the TEL board:
//  - BNO086 9-DOF IMU (SHTP/SH-2 over I2C, addr 0x4B on TEL I2C1, nRST input + INTN output)
//  - UbloxGps u-blox M9 GNSS receiver (DDC + UBX binary protocol over I2C, addr 0x42 on TEL I2C2)
using System;
using System.Collections.Generic;
using Antmicro.Renode.Core;
using Antmicro.Renode.Peripherals.I2C;

namespace Antmicro.Renode.Peripherals.ElecEmu
{
    // ---------------------------------------------------------------- BNO086 (TEL I2C1, 0x4B)
    // SHTP over I2C with nRST (GPIO input 0, active low) and INTN (GPIO output, active low when
    // a packet is queued). The host advances time with Tick(ms) to trigger enabled sensor reports.
    public class BNO086 : ElecI2CDevice, IGPIOReceiver
    {
        const byte ShtpChannelExe = 1;
        const byte ShtpChannelControl = 2;
        const byte ShtpChannelReports = 3;

        const byte Sh2CmdSetFeature = 0xFD;
        const byte Sh2ReportAccelRaw = 0x01;
        const byte Sh2ReportAccel = 0x04;
        const byte Sh2ReportGyro = 0x02;
        const byte Sh2ReportMag = 0x03;
        const byte Sh2BaseTimestampRef = 0xFB;

        const int MaxQueuedPackets = 32;

        public BNO086()
        {
            Int = new GPIO();
            Reset();
        }

        // INTN output: active LOW when at least one SHTP packet is queued for reading.
        public GPIO Int { get; }

        // Plant-controlled sensor readings (SI / uT units).
        public double AccelX { get; set; } = 0.0;
        public double AccelY { get; set; } = 0.0;
        public double AccelZ { get; set; } = 9.81;
        public double GyroX { get; set; } = 0.0;
        public double GyroY { get; set; } = 0.0;
        public double GyroZ { get; set; } = 0.0;
        public double MagX { get; set; } = 20.0;
        public double MagY { get; set; } = 0.0;
        public double MagZ { get; set; } = -40.0;

        // GPIO input 0 = nRST (active low). Rising edge after reset boots the hub and queues
        // the SHTP reset-complete and initialization-complete packets.
        public void OnGPIO(int number, bool value)
        {
            if(number != 0) return;
            if(!value)
            {
                inReset = true;
                ClearChipState();
                UpdateInt();
            }
            else if(inReset)
            {
                inReset = false;
                Boot();
            }
        }

        // Advance simulated time by ms and queue an input-report packet whenever any enabled
        // sensor's report interval elapses.
        public void Tick(double ms)
        {
            if(inReset || ms <= 0.0) return;

            bool accelDue = AdvanceSensor(ref accelEnabled, accelIntervalMs, ref accelElapsedMs, ms);
            bool gyroDue = AdvanceSensor(ref gyroEnabled, gyroIntervalMs, ref gyroElapsedMs, ms);
            bool magDue = AdvanceSensor(ref magEnabled, magIntervalMs, ref magElapsedMs, ms);

            if(!accelDue && !gyroDue && !magDue) return;
            // Full: drop the oldest report so readers always get fresh data (unless it is being read)
            if(txQueue.Count >= MaxQueuedPackets) { if(readPos == 0) txQueue.Dequeue(); else return; }

            int recordCount = (accelDue ? 1 : 0) + (gyroDue ? 1 : 0) + (magDue ? 1 : 0);
            var payload = new byte[5 + recordCount * 10];
            int off = 0;

            // 0xFB Base Timestamp Reference (5 bytes: id + 4-byte LE delta)
            payload[off++] = Sh2BaseTimestampRef;
            payload[off++] = 0;
            payload[off++] = 0;
            payload[off++] = 0;
            payload[off++] = 0;

            if(accelDue)
            {
                WriteSensorRecord(payload, off, accelReportId, accelSeq++,
                    ToQ(AccelX, 256.0), ToQ(AccelY, 256.0), ToQ(AccelZ, 256.0));
                off += 10;
            }
            if(gyroDue)
            {
                WriteSensorRecord(payload, off, Sh2ReportGyro, gyroSeq++,
                    ToQ(GyroX, 512.0), ToQ(GyroY, 512.0), ToQ(GyroZ, 512.0));
                off += 10;
            }
            if(magDue)
            {
                WriteSensorRecord(payload, off, Sh2ReportMag, magSeq++,
                    ToQ(MagX, 16.0), ToQ(MagY, 16.0), ToQ(MagZ, 16.0));
            }

            EnqueueShtp(ShtpChannelReports, payload);
        }

        public override void Write(byte[] data)
        {
            if(inReset || data == null || data.Length == 0) return;
            WriteCount++;

            // Expect SHTP header (4 bytes) + SH-2 Set Feature payload (17 bytes = 21 total).
            if(data.Length < 13) return;
            byte channel = data[2];
            if(channel != ShtpChannelControl) return;
            if(data[4] != Sh2CmdSetFeature) return;

            byte reportId = data[5];
            uint intervalUs = (uint)(data[9] | (data[10] << 8) | (data[11] << 16) | (data[12] << 24));
            bool enabled = intervalUs > 0;
            double intervalMs = intervalUs / 1000.0;

            switch(reportId)
            {
                case Sh2ReportAccelRaw:
                case Sh2ReportAccel:
                    accelReportId = reportId;
                    accelEnabled = enabled;
                    accelIntervalMs = intervalMs;
                    accelElapsedMs = 0.0;
                    break;
                case Sh2ReportGyro:
                    gyroEnabled = enabled;
                    gyroIntervalMs = intervalMs;
                    gyroElapsedMs = 0.0;
                    break;
                case Sh2ReportMag:
                    magEnabled = enabled;
                    magIntervalMs = intervalMs;
                    magElapsedMs = 0.0;
                    break;
            }
        }

        protected override byte ReadByte()
        {
            if(inReset || txQueue.Count == 0) return 0;
            var pkt = txQueue.Peek();
            byte b = (readPos < pkt.Length) ? pkt[readPos] : (byte)0;
            readPos++;
            return b;
        }

        public override void FinishTransmission()
        {
            if(txQueue.Count > 0)
            {
                var pkt = txQueue.Peek();
                // The driver first peeks the 4-byte SHTP header, then re-reads the full packet.
                // Consume the packet only once the full packet length has been read.
                if(readPos >= pkt.Length)
                {
                    txQueue.Dequeue();
                    UpdateInt();
                }
            }
            readPos = 0;
        }

        public override void Reset()
        {
            inReset = false;
            ClearChipState();
            UpdateInt();
        }

        void ClearChipState()
        {
            txQueue.Clear();
            readPos = 0;
            Array.Clear(chanSeq, 0, chanSeq.Length);
            accelEnabled = gyroEnabled = magEnabled = false;
            accelIntervalMs = gyroIntervalMs = magIntervalMs = 0.0;
            accelElapsedMs = gyroElapsedMs = magElapsedMs = 0.0;
            accelReportId = Sh2ReportAccel;
            accelSeq = gyroSeq = magSeq = 0;
        }

        void Boot()
        {
            ClearChipState();

            // 1) Executable channel (1): Reset Complete (0x01)
            EnqueueShtp(ShtpChannelExe, new byte[] { 0x01 });

            // 2) Control channel (2): Command Response (0xF1) for Unsolicited Initialize (0x04)
            var initResp = new byte[16];
            initResp[0] = 0xF1;
            initResp[1] = 0x00;
            initResp[2] = 0x04;
            EnqueueShtp(ShtpChannelControl, initResp);
        }

        void EnqueueShtp(byte channel, byte[] payload)
        {
            int totalLen = 4 + payload.Length;
            var pkt = new byte[totalLen];
            pkt[0] = (byte)(totalLen & 0xFF);
            pkt[1] = (byte)((totalLen >> 8) & 0x7F);
            pkt[2] = channel;
            pkt[3] = (channel < chanSeq.Length) ? chanSeq[channel]++ : (byte)0;
            Array.Copy(payload, 0, pkt, 4, payload.Length);
            txQueue.Enqueue(pkt);
            UpdateInt();
        }

        void UpdateInt()
        {
            bool havePacket = !inReset && txQueue.Count > 0;
            Int.Set(!havePacket);
        }

        static bool AdvanceSensor(ref bool enabled, double intervalMs, ref double elapsedMs, double dtMs)
        {
            if(!enabled || intervalMs <= 0.0) return false;
            elapsedMs += dtMs;
            if(elapsedMs < intervalMs) return false;
            elapsedMs %= intervalMs;
            return true;
        }

        static void WriteSensorRecord(byte[] buf, int off, byte reportId, byte seq, short x, short y, short z)
        {
            buf[off + 0] = reportId;
            buf[off + 1] = seq;
            buf[off + 2] = 0x03; // high accuracy status
            buf[off + 3] = 0x00; // delay
            buf[off + 4] = (byte)(x & 0xFF);
            buf[off + 5] = (byte)((x >> 8) & 0xFF);
            buf[off + 6] = (byte)(y & 0xFF);
            buf[off + 7] = (byte)((y >> 8) & 0xFF);
            buf[off + 8] = (byte)(z & 0xFF);
            buf[off + 9] = (byte)((z >> 8) & 0xFF);
        }

        static short ToQ(double val, double scale)
        {
            double scaled = Math.Round(val * scale);
            if(scaled > short.MaxValue) return short.MaxValue;
            if(scaled < short.MinValue) return short.MinValue;
            return (short)scaled;
        }

        readonly Queue<byte[]> txQueue = new Queue<byte[]>();
        readonly byte[] chanSeq = new byte[6];
        bool inReset;
        int readPos;

        bool accelEnabled, gyroEnabled, magEnabled;
        double accelIntervalMs, gyroIntervalMs, magIntervalMs;
        double accelElapsedMs, gyroElapsedMs, magElapsedMs;
        byte accelReportId = Sh2ReportAccel;
        byte accelSeq, gyroSeq, magSeq;
    }

    // ---------------------------------------------------------------- UbloxGps (TEL I2C2, 0x42)
    // u-blox M9 DDC (I2C) interface with UBX binary framing:
    //  - 0xFD / 0xFE: bytes available in TX stream (16-bit big-endian)
    //  - 0xFF:        TX data stream (returns 0xFF when empty)
    //  - Writes of >=2 bytes: UBX input frames (CFG-VALSET -> ACK-ACK, NAV-PVT/NAV-SAT polls)
    public class UbloxGps : ElecI2CDevice
    {
        const byte RegAvailHi = 0xFD;
        const byte RegAvailLo = 0xFE;
        const byte RegDataStream = 0xFF;

        const byte UbxSync1 = 0xB5;
        const byte UbxSync2 = 0x62;
        const byte UbxClassNav = 0x01;
        const byte UbxClassAck = 0x05;
        const byte UbxClassCfg = 0x06;
        const byte UbxIdAckAck = 0x01;
        const byte UbxIdNavPvt = 0x07;
        const byte UbxIdNavSat = 0x35;
        const byte UbxIdCfgValset = 0x8A;

        const int MaxTxBytes = 16384;

        public UbloxGps()
        {
            Reset();
        }

        // Plant-controlled GNSS solution fields.
        public bool Fix { get; set; }
        public double Lat { get; set; }
        public double Lon { get; set; }
        public double HeightMsl { get; set; }
        public double GroundSpeed { get; set; }
        public double Heading { get; set; }
        public int NumSv { get; set; }
        public int UtcYear { get; set; } = 2026;
        public int UtcMonth { get; set; } = 1;
        public int UtcDay { get; set; } = 1;
        public int UtcHour { get; set; }
        public int UtcMinute { get; set; }
        public int UtcSecond { get; set; }

        public override void Write(byte[] data)
        {
            if(data == null || data.Length == 0) return;
            WriteCount++;

            if(data.Length == 1)
            {
                regPtr = data[0];
                if(regPtr == RegAvailHi || regPtr == RegAvailLo)
                {
                    latchedAvail = (ushort)Math.Min(txQueue.Count, 0xFFFF);
                }
                return;
            }

            // Writes of >=2 bytes not starting with a register pointer are UBX input messages.
            // If a host prefixes writes with 0xFF (data stream register), skip that prefix byte.
            int start = (data[0] == RegDataStream && data[1] == UbxSync1) ? 1 : 0;
            for(int i = start; i < data.Length; i++)
            {
                ParseUbxByte(data[i]);
            }
        }

        protected override byte ReadByte()
        {
            switch(regPtr)
            {
                case RegAvailHi:
                    regPtr = RegAvailLo;
                    return (byte)(latchedAvail >> 8);
                case RegAvailLo:
                    regPtr = RegDataStream;
                    return (byte)(latchedAvail & 0xFF);
                case RegDataStream:
                    return txQueue.Count > 0 ? txQueue.Dequeue() : (byte)0xFF;
                default:
                    regPtr++;
                    return 0xFF;
            }
        }

        public override void FinishTransmission()
        {
            regPtr = RegDataStream;
        }

        public override void Reset()
        {
            txQueue.Clear();
            regPtr = RegDataStream;
            latchedAvail = 0;
            ResetRxParser();
        }

        void ResetRxParser()
        {
            rxState = RxState.Sync1;
            rxCls = rxId = 0;
            rxLen = rxIdx = 0;
            rxCkA = rxCkB = 0;
        }

        void ParseUbxByte(byte c)
        {
            if(rxState >= RxState.Class && rxState <= RxState.Payload)
            {
                rxCkA = (byte)(rxCkA + c);
                rxCkB = (byte)(rxCkB + rxCkA);
            }

            switch(rxState)
            {
                case RxState.Sync1:
                    if(c == UbxSync1) rxState = RxState.Sync2;
                    break;
                case RxState.Sync2:
                    if(c == UbxSync2)
                    {
                        rxCkA = 0;
                        rxCkB = 0;
                        rxState = RxState.Class;
                    }
                    else if(c != UbxSync1)
                    {
                        rxState = RxState.Sync1;
                    }
                    break;
                case RxState.Class:
                    rxCls = c;
                    rxState = RxState.Id;
                    break;
                case RxState.Id:
                    rxId = c;
                    rxState = RxState.LenLo;
                    break;
                case RxState.LenLo:
                    rxLen = c;
                    rxState = RxState.LenHi;
                    break;
                case RxState.LenHi:
                    rxLen |= (ushort)(c << 8);
                    rxIdx = 0;
                    if(rxLen > 1024)
                    {
                        rxState = RxState.Sync1;
                    }
                    else
                    {
                        rxState = (rxLen == 0) ? RxState.CkA : RxState.Payload;
                    }
                    break;
                case RxState.Payload:
                    rxIdx++;
                    if(rxIdx >= rxLen) rxState = RxState.CkA;
                    break;
                case RxState.CkA:
                    rxState = (c == rxCkA) ? RxState.CkB : RxState.Sync1;
                    break;
                case RxState.CkB:
                    if(c == rxCkB) HandleUbxMessage(rxCls, rxId);
                    rxState = RxState.Sync1;
                    break;
            }
        }

        void HandleUbxMessage(byte cls, byte id)
        {
            if(cls == UbxClassCfg && id == UbxIdCfgValset)
            {
                EnqueueUbx(UbxClassAck, UbxIdAckAck, new byte[] { cls, id });
            }
            else if(cls == UbxClassNav && id == UbxIdNavPvt)
            {
                EnqueueUbx(UbxClassNav, UbxIdNavPvt, BuildNavPvtPayload());
            }
            else if(cls == UbxClassNav && id == UbxIdNavSat)
            {
                EnqueueUbx(UbxClassNav, UbxIdNavSat, BuildNavSatPayload());
            }
        }

        byte[] BuildNavPvtPayload()
        {
            var p = new byte[92];
            int svCount = Clamp(NumSv, 0, 255);

            // UTC date/time
            WriteU2(p, 4, (ushort)Clamp(UtcYear, 0, 65535));
            p[6] = (byte)Clamp(UtcMonth, 0, 255);
            p[7] = (byte)Clamp(UtcDay, 0, 255);
            p[8] = (byte)Clamp(UtcHour, 0, 255);
            p[9] = (byte)Clamp(UtcMinute, 0, 255);
            p[10] = (byte)Clamp(UtcSecond, 0, 255);
            p[11] = Fix ? (byte)0x07 : (byte)0x00; // validDate | validTime | fullyResolved

            // Fix status
            p[20] = Fix ? (byte)3 : (byte)0;       // fixType: 3 = 3D fix, 0 = no fix
            p[21] = Fix ? (byte)0x01 : (byte)0x00; // flags: gnssFixOK
            p[23] = (byte)svCount;

            // Position & velocity
            int lonE7 = (int)Math.Round(Lon * 1e7);
            int latE7 = (int)Math.Round(Lat * 1e7);
            int hMslMm = (int)Math.Round(HeightMsl * 1000.0);
            uint hAccMm = Fix ? 1500u : 999999u;
            int gSpeedMmS = (int)Math.Round(GroundSpeed * 1000.0);
            int headE5 = (int)Math.Round(Heading * 1e5);
            ushort pDopE2 = Fix ? (ushort)150 : (ushort)9999;

            WriteI4(p, 24, lonE7);
            WriteI4(p, 28, latE7);
            WriteI4(p, 32, hMslMm);                // height above ellipsoid (mm)
            WriteI4(p, 36, hMslMm);                // height above mean sea level (mm)
            WriteU4(p, 40, hAccMm);
            WriteI4(p, 60, gSpeedMmS);
            WriteI4(p, 64, headE5);
            WriteU2(p, 76, pDopE2);

            return p;
        }

        byte[] BuildNavSatPayload()
        {
            int svCount = Clamp(NumSv, 0, 255);
            var p = new byte[8 + 12 * svCount];
            p[4] = 0x01;                           // version
            p[5] = (byte)svCount;                  // numSvs

            uint flags = Fix ? 0x0000001Du : 0x00000014u;
            for(int i = 0; i < svCount; i++)
            {
                int off = 8 + i * 12;
                p[off + 0] = 0;                    // gnssId: GPS
                p[off + 1] = (byte)(i + 1);        // svId
                p[off + 2] = 35;                   // cno (dBHz > 0 so driver counts sv_heard)
                p[off + 3] = 45;                   // elev (deg)
                WriteU2(p, off + 4, (ushort)((i * 30) % 360)); // azim (deg)
                WriteU4(p, off + 8, flags);
            }

            return p;
        }

        void EnqueueUbx(byte cls, byte id, byte[] payload)
        {
            int len = payload != null ? payload.Length : 0;
            if(txQueue.Count + len + 8 > MaxTxBytes) return;

            var frame = new byte[len + 8];
            frame[0] = UbxSync1;
            frame[1] = UbxSync2;
            frame[2] = cls;
            frame[3] = id;
            frame[4] = (byte)(len & 0xFF);
            frame[5] = (byte)((len >> 8) & 0xFF);
            if(len > 0) Array.Copy(payload, 0, frame, 6, len);

            byte ckA = 0, ckB = 0;
            for(int i = 2; i < 6 + len; i++)
            {
                ckA = (byte)(ckA + frame[i]);
                ckB = (byte)(ckB + ckA);
            }
            frame[6 + len] = ckA;
            frame[7 + len] = ckB;

            for(int i = 0; i < frame.Length; i++) txQueue.Enqueue(frame[i]);
        }

        static void WriteU2(byte[] buf, int off, ushort v)
        {
            buf[off + 0] = (byte)(v & 0xFF);
            buf[off + 1] = (byte)((v >> 8) & 0xFF);
        }

        static void WriteU4(byte[] buf, int off, uint v)
        {
            buf[off + 0] = (byte)(v & 0xFF);
            buf[off + 1] = (byte)((v >> 8) & 0xFF);
            buf[off + 2] = (byte)((v >> 16) & 0xFF);
            buf[off + 3] = (byte)((v >> 24) & 0xFF);
        }

        static void WriteI4(byte[] buf, int off, int v)
        {
            WriteU4(buf, off, unchecked((uint)v));
        }

        static int Clamp(int v, int lo, int hi)
        {
            return v < lo ? lo : (v > hi ? hi : v);
        }

        enum RxState
        {
            Sync1 = 0,
            Sync2,
            Class,
            Id,
            LenLo,
            LenHi,
            Payload,
            CkA,
            CkB
        }

        readonly Queue<byte> txQueue = new Queue<byte>();
        byte regPtr = RegDataStream;
        ushort latchedAvail;

        RxState rxState;
        byte rxCls, rxId;
        ushort rxLen, rxIdx;
        byte rxCkA, rxCkB;
    }
}
