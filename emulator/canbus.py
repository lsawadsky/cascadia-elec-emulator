"""The CAN bus: which nodes can hear each other (follows the harness), delivery between emulated
boards, and the off-the-shelf nodes that aren't running our firmware (Mitsuba motor controller,
Elmar MPPTs, Kvaser Memorator, a USB-CAN dongle in the UI).

Topology. Each harness that carries CANH/CANL joins two nodes. Unplug one and the bus splits into
segments; frames only reach nodes in the sender's segment. A node also has to be powered (its
transceiver is dead otherwise).
ASSUMPTION: the Mitsuba controller's CAN runs inside the MDI<->MC 37-pin harness.
"""

from __future__ import annotations

import collections
import threading
import time
from pathlib import Path

from . import config
from .renode_host import CanFrame

DBC_PATH = Path.home() / "solar" / "sunlink" / "dbc" / "cascadia.dbc"

# (cable id, node a, node b) for every harness carrying CAN
CAN_LINKS = [
    ("JCT-DIST", "JCT", "DIST"), ("DIST-DRD", "DIST", "DRD"),
    ("DIST-MDI", "DIST", "MDI"), ("DIST-TEL", "DIST", "TEL"), ("DRD-STR", "DRD", "STR"),
    ("TEL-MEM", "TEL", "MEM"), ("MDI-MC", "MDI", "MC"),
    ("JCT-MPPT", "JCT", "MPPT_A"), ("MPPT-A-B", "MPPT_A", "MPPT_B"), ("MPPT-B-C", "MPPT_B", "MPPT_C"),
    ("MPPT-C-D", "MPPT_C", "MPPT_D"),
    ("MST-HVC", "MST", "HVC"),       # MST's CAN goes through J400 onto HVC
    ("HVC-JCT", "HVC", "JCT"),       # and leaves the pack through HVC J1801 -> JCT J3.3 (likely)
]
INTERNAL: dict[str, str] = {}
TERMINATORS = {"STR", "MPPT_D"}   # 120 ohm at STR (split) and MPPT D


class CanBus:
    def __init__(self, sim):
        self.sim = sim
        self.lock = threading.Lock()
        self.log: collections.deque = collections.deque(maxlen=5000)   # all frames on any segment
        self.pending_ui: list = []                                       # frames not yet sent to the UI
        self.last: dict[int, CanFrame] = {}
        self.segment_of: dict[str, int] = {}
        self.counts = collections.Counter()
        self.memorator_count = 0
        self.db = None
        try:
            import cantools
            self.db = cantools.database.load_file(str(DBC_PATH), strict=False)
        except Exception as e:  # decoding is a nicety; the bus works without it
            sim.log("sim", f"DBC not loaded ({e}); CAN frames won't be decoded")
        self._msg_cache = {}
        for b in sim.host.boards.values():
            b.on_can_tx(self._from_board)

    # ------------------------------------------------------------------ topology
    def recompute(self, cables: dict[str, bool], powered_nodes: set[str]):
        parent = {}

        def find(x):
            parent.setdefault(x, x)
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        for cid, a, b in CAN_LINKS:
            find(a), find(b)
            if cables.get(cid, True):
                parent[find(a)] = find(b)
        for node, hub in INTERNAL.items():
            parent[find(node)] = find(hub)
        seg = {n: find(n) for n in list(parent)}
        self.physical_segment = seg      # connectivity regardless of power (terminators are passive)
        self.segment_of = {n: s for n, s in seg.items() if n in powered_nodes or n in ("JCT", "DIST")}
        self.powered_nodes = powered_nodes

    def segment_members(self, node: str):
        s = self.segment_of.get(node)
        return [n for n, x in self.segment_of.items() if x == s and n in self.powered_nodes] if s else []

    def termination_ok(self, node="DIST") -> bool:
        """At least one 120 ohm terminator on the node's (physically connected) segment.
        Two is correct; one usually still works on a short bench bus."""
        seg = getattr(self, "physical_segment", {})
        return any(seg.get(t) == seg.get(node) for t in TERMINATORS)

    # ------------------------------------------------------------------ traffic
    def _from_board(self, f: CanFrame):
        """Renode callback (runs on Renode's thread while the emulation steps)."""
        f.src = f.src.upper()
        self._deliver(f)

    def inject(self, src: str, can_id: int, data: bytes, extended: bool):
        """A frame from a Python-side node (MC, MPPT, the UI's dongle)."""
        if src not in self.segment_of and src != "UI":
            return
        f = CanFrame(can_id, bytes(data), extended, self.sim.host.time_ms, src)
        self._deliver(f)

    def _deliver(self, f: CanFrame):
        node = f.src if f.src != "UI" else self.sim.ui_can_node
        members = self.segment_members(node)
        if not members:
            return
        for n in members:
            if n == f.src:
                continue
            b = self.sim.host.boards.get(n.lower())
            if b is not None:
                b.can_deliver(f)
            elif n == "MC":
                self.sim.mc_node.on_frame(f)
            elif n == "MEM":
                self.memorator_count += 1
        with self.lock:
            self.log.append(f)
            self.pending_ui.append(f)
            self.last[f.can_id] = f
            self.counts[f.can_id] += 1

    # ------------------------------------------------------------------ decoding
    def decode(self, f: CanFrame):
        if self.db is None:
            return None, None
        key = f.can_id
        msg = self._msg_cache.get(key, 0)
        if msg == 0:
            try:
                msg = self.db.get_message_by_frame_id(f.can_id)
            except KeyError:
                msg = None
            self._msg_cache[key] = msg
        if msg is None:
            return None, None
        try:
            sig = msg.decode(f.data, decode_choices=True, scaling=True, allow_truncated=True)
            return msg.name, {k: (str(v) if not isinstance(v, (int, float)) else round(v, 4)) for k, v in sig.items()}
        except Exception:
            return msg.name, None

    def encode(self, name: str, signals: dict) -> tuple[int, bytes, bool]:
        msg = self.db.get_message_by_name(name)
        full = {s.name: 0 for s in msg.signals}
        full.update(signals)
        return msg.frame_id, msg.encode(full, strict=False), msg.is_extended_frame

    def take_ui_frames(self, limit=400):
        with self.lock:
            out, self.pending_ui = self.pending_ui[-limit:], []
        return out


class MitsubaController:
    """M2096-CII CAN interface: answers 0x08F89540 data requests with frames 0/1/2."""

    def __init__(self, sim):
        self.sim = sim
        self.requests = 0
        self._queue: list[int] = []

    def on_frame(self, f: CanFrame):
        if f.can_id == 0x08F89540 and f.extended and self.sim.plant.mc_on:
            req = f.data[0] if f.data else 0
            self.requests += 1
            self._queue.append(req)

    def step(self):
        """Send the replies (outside the Renode callback, between emulation steps)."""
        q, self._queue = self._queue, []
        p = self.sim.plant
        bus = self.sim.can
        if bus.db is None:
            return
        for req in q[-3:]:
            if req & 1:
                rpm_kmh = abs(p.speed) * 3.6
                cid, data, ext = bus.encode("Mitsuba_Frame0", {
                    "BatteryVoltage": min(511.5, p.v_motor), "BatteryCurrent": min(511, abs(p.mc_current)),
                    "BatteryCurrentDirection": 1 if p.mc_current < 0 else 0,
                    "MotorCurrentPeakAverage": min(1023, abs(p.mc_current) * 1.4),
                    "FETTemperature": min(155, max(0, p.mc_fet_temp)), "MotorRotatingSpeed": min(436, rpm_kmh),
                    "PWMDuty": min(100, p.accel_v / 5 * 100), "LeadAngle": 0})
                bus.inject("MC", cid, data, ext)
            if req & 2:
                cid, data, ext = bus.encode("Mitsuba_Frame1", {})
                bus.inject("MC", cid, data, ext)
            if req & 4:
                cid, data, ext = bus.encode("Mitsuba_Frame2", {name: 1 for name in p.mc_faults()})
                bus.inject("MC", cid, data, ext)


class Mppts:
    """Four Elmar MPPTs broadcasting their status (IDs 0x6A0.. for A, +0x10 per unit)."""

    def __init__(self, sim):
        self.sim = sim
        self._next = 0.0

    def step(self, t_ms: float):
        p = self.sim.plant
        if t_ms < self._next or not p.mppts_powered() or self.sim.can.db is None:
            return
        self._next = t_ms + 1000
        bus = self.sim.can
        sun = float(p.inputs.get("ARRAY.sun", 800))
        for i, unit in enumerate("ABCD"):
            if not p.mppt_powered(unit):
                continue
            p_unit = getattr(p, "mppt_unit_power", {}).get(unit, 0.0)
            v_in = 95 + 10 * sun / 1000 if sun > 5 else 0
            for name, sig in (
                (f"MPPTInputMeasurements{unit}", {f"InputVoltage{unit}": v_in, f"InputCurrent{unit}": p_unit / v_in if v_in else 0}),
                (f"MPPTOutputMeasurements{unit}", {f"OutputVoltage{unit}": p.v_mppt, f"OutputCurrent{unit}": p_unit / max(p.v_mppt, 1)}),
                (f"MPPTTemperature{unit}", {}),
                (f"MPPTStatus{unit}", {}),
            ):
                try:
                    cid, data, ext = bus.encode(name, {k: v for k, v in sig.items()})
                except Exception:
                    try:
                        cid, data, ext = bus.encode(name, {})
                    except Exception:
                        continue
                bus.inject(f"MPPT_{unit}", cid, data, ext)
