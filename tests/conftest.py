import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from emulator.sim import Simulation  # noqa: E402


class Car:
    """Thin test helper around a Simulation."""

    def __init__(self):
        self.sim = Simulation()
        self.p = self.sim.plant

    def ctl(self, key, value):
        self.sim.commands.put({"cmd": "control", "id": key, "value": value})

    def cable(self, cid, plugged):
        self.sim.commands.put({"cmd": "cable", "id": cid, "plugged": plugged})

    def run(self, seconds):
        end = self.sim.host.time_ms + seconds * 1000
        while self.sim.host.time_ms < end:
            self.sim.step_once()

    def run_until(self, cond, within_s, step_s=0.2):
        end = self.sim.host.time_ms + within_s * 1000
        while self.sim.host.time_ms < end:
            self.run(step_s)
            if cond():
                return self.sim.host.time_ms
        raise AssertionError(f"condition not met within {within_s} s (t={self.sim.host.time_ms / 1000:.1f} s)")

    def values(self):
        self.sim._publish()
        return self.sim.snapshot["values"]

    def frame(self, can_id):
        return self.sim.can.last.get(can_id)

    def restart(self):
        self.sim.commands.put({"cmd": "sim", "action": "restart"})
        self.run(0.1)

    def start_car(self):
        self.ctl("STARTUP_SWITCH.pos", "ON")
        self.run_until(lambda: self.p.hvc_state() == "MONITORING", 75)
        self.run_until(lambda: all(self.p.powered.values()), 5)


@pytest.fixture(scope="session")
def car():
    return Car()
