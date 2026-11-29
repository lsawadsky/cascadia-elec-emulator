// Deliver a CAN frame to another machine's controller the way Renode's own CANHub does: as a
// time-domain event on the receiver, so it lands at the right virtual time on the receiver's own
// thread instead of poking its controller while that machine is executing.
using Antmicro.Renode.Core;
using Antmicro.Renode.Core.CAN;
using Antmicro.Renode.Peripherals.CAN;
using Antmicro.Renode.Time;

namespace Antmicro.Renode.Peripherals.ElecEmu
{
    public static class CanRouter
    {
        public static void Deliver(IMachine machine, ICAN target, CANMessageFrame frame)
        {
            // From a Renode CPU thread (a board's CAN TX): schedule on the receiver's time domain.
            // From the host thread between emulation steps (Python-side nodes): nothing is
            // executing, so hand it over directly.
            if(TimeDomainsManager.Instance.TryGetVirtualTimeStamp(out var ts))
                machine.HandleTimeDomainEvent<CANMessageFrame>(target.OnFrameReceived, frame, ts);
            else
                target.OnFrameReceived(frame);
        }
    }
}
