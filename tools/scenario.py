"""Headless drive of the whole car: startup -> drive -> faults. Prints what happens.
Usage: .venv/bin/python tools/scenario.py"""
import sys, time
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[1]))
from emulator.sim import Simulation

sim = Simulation()
p = sim.plant
last = {}

def run(sec, note=""):
    end = sim.host.time_ms + sec * 1000
    while sim.host.time_ms < end:
        sim.step_once()
        snap = {"hvc": p.hvc_state(), "pow": "".join(n[0].upper() if on else "." for n, on in p.powered.items()),
                "K": "".join(k[0] if v else "." for k, v in p.k.items()), "dis": p.discharge_closed}
        if snap != last.get("s"):
            print(f"{sim.host.time_ms/1000:7.2f}s  HVC={snap['hvc']:22s} powered={snap['pow']} contactors={snap['K']} "
                  f"vmot={p.v_motor:5.1f} vmppt={p.v_mppt:5.1f} lv={p.lv_source}", flush=True)
            last["s"] = snap
    for e in list(sim.logs)[last.get("log", 0):]:
        if not e["source"].startswith("swo") or "--v" in sys.argv:
            print(f"        [{e['source']}] {e['text']}")
    last["log"] = len(sim.logs)
    if note:
        print(f"--- {note} (t={sim.host.time_ms/1000:.1f}s) alerts={p.alerts}")

def ctl(k, v): sim.commands.put({"cmd": "control", "id": k, "value": v})

t0 = time.time()
run(1, "idle, startup switch OFF")
ctl("STARTUP_SWITCH.pos", "ON")
run(int(__import__("os").environ.get("RUNS", "50")), "after startup")
print("traps:", {n: b.traps for n, b in sim.host.boards.items() if b.traps})
print(f"wall {time.time()-t0:.0f}s for {sim.host.time_ms/1000:.0f}s emulated")
for cid in (0x201, 0x328, 0x327, 0x32A, 0x325, 0x321, 0x200):
    f = sim.can.last.get(cid)
    if f: print(hex(cid), f.data.hex(), sim.can.decode(f))
print("pit frames:", sim.pit_count, "mst uart lines:", sum(1 for e in sim.logs if e["source"] == "uart:mst"))
print("last uart:mst:", [e["text"] for e in sim.logs if e["source"] == "uart:mst"][-3:])
