"""The simulation: owns Renode, the plant and the CAN bus, and runs them in one thread.

Loop (every config.STEP_MS of emulated time):
    apply queued commands from the UI -> plant.drive_inputs -> host.step -> plant.read_outputs
    -> off-the-shelf CAN nodes -> collect logs -> pace to wall clock

Everything that touches Renode happens on this thread. The web server only puts commands in
`self.commands` and reads `self.snapshot` (replaced atomically each publish).
"""

from __future__ import annotations

import collections
import os
import queue
import struct
import subprocess
import threading
import time
import traceback
from pathlib import Path

from . import config, layout
from .canbus import CanBus, MitsubaController, Mppts
from .plant import PINS, Plant
from .renode_host import Host


MIN_PRESS_MS = 100


def elf_path(board: str) -> Path:
    return config.FIRMWARE_DIR / "firmware" / "components" / board / "build" / config.BUILD_TYPE / f"{board}.elf"


class Simulation:
    def __init__(self):
        self.commands: queue.Queue = queue.Queue()
        self.logs: collections.deque = collections.deque(maxlen=2000)
        self.log_cursor = 0
        self.snapshot: dict = {}
        self.running = True
        self.speed = 0.0
        self.ui_can_node = "DIST"
        self.flashing: set[str] = set()
        self._thread = None
        self._stop = False
        self._uart_lines: dict = collections.defaultdict(bytearray)
        self.pit_frames: collections.deque = collections.deque(maxlen=500)
        self.pit_count = 0
        self._tel_buf = bytearray()
        self._pressed_at: dict[str, float] = {}
        self._pending_release: dict[str, float] = {}
        self.src_mtime: dict[str, float] = {}
        self._build()

    # ------------------------------------------------------------------ setup
    def _build(self):
        self.host = Host()
        self.loaded_mtime = {}
        for name in config.BOARDS:
            elf = elf_path(name)
            if not elf.exists():
                self.log("sim", f"{name}: no {config.BUILD_TYPE} build yet, building it...")
                ok, _ = self._build_firmware(name)
                if not ok:
                    raise RuntimeError(f"could not build {name}")
            self.host.add_board(name, config.ROOT / "emulator" / "renode" / "boards" / f"{name}.resc", elf)
            self.loaded_mtime[name] = elf.stat().st_mtime
        self.host.finish_setup()
        self.plant = Plant(self)
        self.can = CanBus(self)
        self.mc_node = MitsubaController(self)
        self.mppts = Mppts(self)
        for d in layout.DEVICES:
            for c in d.get("controls", []):
                if "default" in c:
                    self.plant.inputs.values[f"{d['id']}.{c['id']}"] = c["default"]
        self.plant.cables = {c["id"]: True for c in layout.CABLES}
        for name, b in self.host.boards.items():
            b.on_uart(lambda uart, data, name=name: self._on_uart(name, uart, data))

    def log(self, source: str, text: str):
        self.logs.append({"source": source, "text": text, "t": time.time()})

    # ------------------------------------------------------------------ thread
    def start(self):
        self._thread = threading.Thread(target=self._run, name="sim", daemon=True)
        self._thread.start()
        threading.Thread(target=self._watch_sources, name="src-watch", daemon=True).start()

    def _watch_sources(self):
        """Every few seconds: newest source file per board (its component dir minus build/, plus
        firmware/common), so the UI can say "source changed since this firmware was flashed"."""
        common = config.FIRMWARE_DIR / "firmware" / "common"

        def newest(root: Path) -> float:
            best = 0.0
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = [d for d in dirnames if d not in ("build", ".git")]
                for f in filenames:
                    if f.endswith((".c", ".h", ".s", ".S", ".txt", ".cmake", ".json", ".ld")):
                        try:
                            best = max(best, os.stat(os.path.join(dirpath, f)).st_mtime)
                        except OSError:
                            pass
            return best

        while not self._stop:
            c = newest(common)
            for b in config.BOARDS:
                self.src_mtime[b] = max(c, newest(config.FIRMWARE_DIR / "firmware" / "components" / b))
            time.sleep(3)

    def stop(self):
        self._stop = True

    def _run(self):
        step = config.STEP_MS
        wall0, virt0 = time.monotonic(), self.host.time_ms
        last_pub = 0.0
        speed_win = collections.deque(maxlen=50)
        while not self._stop:
            self._apply_commands()
            if not self.running:
                time.sleep(0.05)
                wall0, virt0 = time.monotonic(), self.host.time_ms
                self._publish()
                continue
            t0 = time.monotonic()
            try:
                self.step_once(step)
            except Exception as e:
                self.log("sim", f"simulation error: {e!r}\n{traceback.format_exc()}")
                self.running = False
                continue
            speed_win.append((time.monotonic() - t0, step / 1000))
            wall = sum(w for w, _ in speed_win)
            self.speed = sum(v for _, v in speed_win) / wall if wall else 0
            # Pace: don't run ahead of the wall clock
            ahead = (self.host.time_ms - virt0) / 1000 - (time.monotonic() - wall0)
            if ahead > 0:
                time.sleep(min(ahead, 0.1))
            elif ahead < -1.0:  # fell behind (slower than real time): don't try to catch up
                wall0, virt0 = time.monotonic(), self.host.time_ms
            if time.monotonic() - last_pub > 0.1:
                self._publish()
                last_pub = time.monotonic()

    def step_once(self, step: float = config.STEP_MS):
        self._apply_commands()
        for key, due in list(self._pending_release.items()):
            if self.host.time_ms >= due:
                self.plant.inputs.values[key] = False
                del self._pending_release[key]
        self.plant.drive_inputs(step)
        self.can.recompute(self.plant.cables, self._can_nodes())
        self.host.step(step)
        self.plant.read_outputs(step)
        self.mc_node.step()
        self.mppts.step(self.host.time_ms)
        self._drain_itm()

    def _can_nodes(self) -> set[str]:
        p = self.plant
        nodes = {n.upper() for n, on in p.powered.items() if on}
        if p.mc_on:
            nodes.add("MC")
        for u in "ABCD":
            if p.mppt_powered(u):
                nodes.add(f"MPPT_{u}")
        if p.powered["tel"] and p.cable("TEL-MEM"):
            nodes.add("MEM")
        return nodes

    # ------------------------------------------------------------------ commands from the UI
    def _apply_commands(self):
        while True:
            try:
                cmd = self.commands.get_nowait()
            except queue.Empty:
                return
            try:
                self._command(cmd)
            except Exception as e:
                self.log("sim", f"command {cmd} failed: {e!r}")

    def _command(self, c: dict):
        kind = c.get("cmd")
        if kind == "control":
            key, value = c["id"], c["value"]
            # Momentary buttons: a mouse click can press and release within one 20 ms step, and the
            # firmware would never see the edge. Hold every press for >= 100 ms of car time.
            if value is True:
                self._pressed_at[key] = self.host.time_ms
                self._pending_release.pop(key, None)
            elif value is False and key in self._pressed_at:
                due = self._pressed_at.pop(key) + MIN_PRESS_MS
                if self.host.time_ms < due:
                    self._pending_release[key] = due
                    return
            self.plant.inputs.values[key] = value
        elif kind == "cable":
            self.plant.cables[c["id"]] = bool(c["plugged"])
            self.log("sim", f"cable {c['id']} {'plugged in' if c['plugged'] else 'unplugged'}")
        elif kind == "flash":
            self.flash(c["board"])
        elif kind == "_load_elf":
            board = self.host.boards[c["board"]]
            board.flash(Path(c["elf"]))
            self.loaded_mtime[c["board"]] = Path(c["elf"]).stat().st_mtime
            self.flashing.discard(c["board"])
            self.plant._pushed = {k: v for k, v in self.plant._pushed.items() if k[0] != c["board"]}
            if board.powered:
                self.plant._on_boot(c["board"])
            self.log(f"flash:{c['board']}", f"Flashed {Path(c['elf']).name} and reset {c['board'].upper()}.")
        elif kind == "reset":
            b = self.host.boards[c["board"]]
            if b.powered:
                b.power_off()
                b.power_on()
                self.plant._pushed = {k: v for k, v in self.plant._pushed.items() if k[0] != c["board"]}
                self.plant._on_boot(c["board"])
                self.log("sim", f"{c['board'].upper()} reset (button)")
        elif kind == "can_send":
            data = bytes.fromhex(c.get("data", ""))[:8]
            self.can.inject("UI", int(c["id"]), data, bool(c.get("ext")))
        elif kind == "sim":
            act = c.get("action")
            if act == "pause":
                self.running = False
            elif act == "resume":
                self.running = True
            elif act == "restart":
                for b in self.host.boards.values():
                    b.power_off()
                self.plant.__init__(self)
                bare = bool(c.get("unplugged"))
                self.plant.cables = {cb["id"]: not bare for cb in layout.CABLES}
                for d in layout.DEVICES:
                    for ctl in d.get("controls", []):
                        if "default" in ctl:
                            self.plant.inputs.values[f"{d['id']}.{ctl['id']}"] = ctl["default"]
                for b in self.host.boards.values():
                    b.traps.clear()
                self.running = True
                self.log("sim", "Restarted: everything unpowered, " + ("every cable UNPLUGGED (set up the bench yourself)"
                                                                   if bare else "all cables plugged") + ", controls at defaults.")

    # ------------------------------------------------------------------ flashing
    def _build_firmware(self, board: str) -> tuple[bool, str]:
        src = config.FIRMWARE_DIR / "firmware" / "components" / board
        build = src / "build" / config.BUILD_TYPE
        env = dict(os.environ)
        env["PATH"] = f"{config.ARM_TOOLCHAIN_BIN}{os.pathsep}{env.get('PATH', '')}"
        steps = []
        if not (build / "CMakeCache.txt").exists():
            steps.append(["cmake", "--preset", config.BUILD_TYPE, "-S", str(src)])
        steps.append(["cmake", "--build", str(build)])
        out_all = ""
        for cmd in steps:
            self.log(f"flash:{board}", "$ " + " ".join(cmd))
            p = subprocess.run(cmd, capture_output=True, text=True, env=env, cwd=config.FIRMWARE_DIR)
            out = (p.stdout + p.stderr).strip()
            out_all += out
            for line in out.splitlines()[-40:]:
                self.log(f"flash:{board}", line)
            if p.returncode != 0:
                self.log(f"flash:{board}", f"BUILD FAILED (exit {p.returncode}); {board.upper()} keeps its old firmware.")
                return False, out_all
        return True, out_all

    def flash(self, board: str):
        """Build in a background thread, then load on the sim thread (like ST-LINK flash + reset)."""
        if board in self.flashing:
            return
        self.flashing.add(board)

        def work():
            ok, _ = self._build_firmware(board)
            if ok:
                self.commands.put({"cmd": "_load_elf", "board": board, "elf": str(elf_path(board))})
            else:
                self.flashing.discard(board)

        threading.Thread(target=work, daemon=True).start()

    # ------------------------------------------------------------------ UART / SWO / telemetry
    def _on_uart(self, board: str, uart: str, data: bytes):
        if board == "tel" and uart in ("usart2", "usart4"):
            self._tel_buf += data
            if len(self._tel_buf) > 65536:
                del self._tel_buf[:-4096]
            return
        buf = self._uart_lines[(board, uart)]
        for byte in data:
            if byte == 10 or len(buf) > 200:
                text = buf.decode(errors="replace").rstrip("\r")
                buf.clear()
                if text:
                    self.log(f"uart:{board}", f"[{uart}] {text}")
            else:
                buf.append(byte)

    def _drain_itm(self):
        for b in self.host.boards.values():
            b.drain_uarts()
        for name, b in self.host.boards.items():
            itm = b.peripheral("itm") if not hasattr(b, "_itm") else b._itm
            b._itm = itm
            if itm is None:
                continue
            s = itm.Drain()
            if s:
                buf = self._uart_lines[(name, "swo")]
                for ch in s:
                    if ch == "\n" or len(buf) > 200:
                        text = buf.decode(errors="replace").rstrip("\r")
                        buf.clear()
                        if text:
                            self.log(f"swo:{name}", text)
                    else:
                        buf.append(ord(ch) & 0xFF)
        self._decode_tel()

    def _decode_tel(self):
        """TEL's 24-byte frames: [8B reversed double ts]['#'][4B reversed id][8B data][dlc]['\\r\\n']"""
        buf = self._tel_buf
        while len(buf) >= 24:
            i = buf.find(b"#")
            if i < 0:
                buf.clear()
                break
            if i < 8:
                del buf[: i + 1]
                continue
            frame = bytes(buf[i - 8: i + 16])
            if len(frame) < 24:
                break
            del buf[: i + 16]
            if frame[22:24] != b"\r\n":
                continue
            ts = struct.unpack(">d", frame[0:8])[0]
            cid = int.from_bytes(frame[9:13], "big")
            dlc = frame[21] & 0x0F
            data = frame[13:13 + min(dlc, 8)]
            self.pit_count += 1
            self.pit_frames.append({"ts": ts, "id": cid, "data": data.hex(), "dlc": dlc})

    # ------------------------------------------------------------------ publishing
    def _publish(self):
        p = self.plant
        values = p.snapshot()
        values.update({k: v for k, v in p.inputs.values.items()})
        st = self.can.last.get(0x403)
        if st and len(st.data) > 5 and p.powered["drd"]:
            values["DRD.drive_state"] = {1: "FORWARD", 2: "CRUISE", 3: "PARK", 4: "REVERSE"}.get(st.data[5], "?")
        else:
            values["DRD.drive_state"] = "—"
        values["MOTOR_CONTROLLER.why"] = p.motor_blocker(values["DRD.drive_state"]) or "Making torque."
        values["MEM.logged"] = self.can.memorator_count
        values["PIT.rx"] = self.pit_count
        last = self.pit_frames[-1] if self.pit_frames else None
        values["PIT.last"] = f"0x{last['id']:X}" if last else "—"
        values["TEL.link_frames"] = self.pit_count
        boards = {}
        for n, b in self.host.boards.items():
            elf = elf_path(n)
            try:
                mtime = elf.stat().st_mtime
            except FileNotFoundError:
                mtime = 0
            boards[n] = {"powered": b.powered, "uptime_ms": round(self.host.time_ms - b.boot_time_ms) if b.powered else 0,
                         "boots": b.boot_count, "pc": b.symbol_at_pc() if b.powered else "",
                         "elf": str(b.elf), "elf_mtime": mtime,
                         # ELF rebuilt elsewhere, or sources edited since the loaded ELF was built
                         "fw_changed": max(mtime, self.src_mtime.get(n, 0)) > self.loaded_mtime.get(n, 0) + 0.5,
                         "flashing": n in self.flashing, "traps": b.traps[-5:],
                         "pins": {net: [f"P{port}{pin}", int(b.powered and b.gpio_get(port, pin))]
                                  for net, (port, pin) in PINS.get(n, {}).items()}}
        alerts = list(p.alerts)
        why = values["MOTOR_CONTROLLER.why"]
        if float(p.inputs.get("PEDAL_SENSOR.pos", 0) or 0) > 1 and why != "Making torque.":
            alerts.append("Throttle pressed but no torque: " + why)
        if not self.can.termination_ok("DIST") and p.powered["dist"]:
            alerts.append("CAN segment at DIST has no terminator")
        self.snapshot = {"type": "state", "t": round(self.host.time_ms, 1), "speed": round(self.speed, 2),
                         "running": self.running, "values": values, "boards": boards,
                         "cables": dict(p.cables), "alerts": alerts}
