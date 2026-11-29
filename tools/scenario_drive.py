"""Startup, then drive: brake+NEXT -> FORWARD, throttle, turn signal, regen, fault injection.
Usage: .venv/bin/python tools/scenario_drive.py"""
import sys, time
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[1]))
from emulator.sim import Simulation

sim = Simulation(); p = sim.plant
def ctl(k, v): sim.commands.put({"cmd": "control", "id": k, "value": v})
def run(sec):
    end = sim.host.time_ms + sec * 1000
    while sim.host.time_ms < end:
        sim.step_once()
def status(note):
    sim._publish(); v = sim.snapshot["values"]
    print(f"[{sim.host.time_ms/1000:6.1f}s] {note:28s} HVC={v['HVC.state']:12s} drive={v['DRD.drive_state']:8s} "
          f"accelV={v['MDI.accel_v']:4.2f} regenV={v['MDI.regen_v']:4.2f} MC={v['MOTOR_CONTROLLER.state']:12s} "
          f"speed={v['MOTOR.speed']:5.1f}km/h STRhex={''.join(v['STR.hex'])} I={v['SHUNT.i_pack']:6.1f}A "
          f"lights={[k.split('.')[1] for k, x in v.items() if k.startswith('LIGHTS') and x]} alerts={sim.snapshot['alerts']}", flush=True)

t0 = time.time()
ctl("STARTUP_SWITCH.pos", "ON"); run(55); status("after startup")
ctl("BRAKE_SENSOR.pressed", True); run(0.5); ctl("DRD.NEXT", True); run(0.3); ctl("DRD.NEXT", False); run(0.5)
status("brake + NEXT")
ctl("BRAKE_SENSOR.pressed", False); ctl("PEDAL_SENSOR.pos", 60); run(8); status("60% throttle 8s")
ctl("STR.LTS", True); run(1.0); status("left signal on")
ctl("STR.LTS", False); ctl("PEDAL_SENSOR.pos", 0); run(4); status("coast")
ctl("STR.REGEN", True); run(4); status("regen on")
for e in list(sim.logs):
    if e["source"].startswith("swo:drd") or e["source"].startswith("swo:mdi"): pass
print("traps:", {n: b.traps for n, b in sim.host.boards.items() if b.traps}, f"wall {time.time()-t0:.0f}s")
