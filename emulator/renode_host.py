"""Runs every board's real firmware ELF in one Renode emulation.

Renode (a .NET program) is loaded into this Python process with pyrenode3, so Python holds the same
objects a .resc script does (machines, CPUs, CAN controllers, GPIO ports, our C# device models) and
can call their methods and subscribe to their events.

Threading rule: everything here is called from the simulation thread only (see sim.py). Renode
callbacks (CAN frame sent, GPIO changed) fire on Renode's threads *during* step(); they only append
to lists / call the registered Python callbacks, which must be quick and thread-safe.

Board lifecycle, as on the real bench:
  power_off()  -> CPU halted, CAN transceiver silent, outputs read as "off" by the plant
  power_on()   -> machine reset, firmware boots from the flash vector table (cold boot)
  flash(elf)   -> new ELF written to flash, then a reset (like an ST-LINK/J-Link flash + reset)
"""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import config

_loaded = False
R = None  # namespace with the .NET types, filled by load()


class _Ns:
    pass


def load():
    """Load Renode into this process once."""
    global _loaded, R
    if _loaded:
        return
    os.environ.setdefault("PYRENODE_PATH", str(config.RENODE_DIR))
    if not (Path(os.environ["PYRENODE_PATH"]) / "Renode.dll").exists():
        raise RuntimeError(
            f"Renode not found in {os.environ['PYRENODE_PATH']}. Run firmware_v4/sim/setup/setup.sh "
            "once (it installs the pinned Renode build), or set PYRENODE_PATH.")
    from pyrenode3.conversion import interface_to_class
    from pyrenode3.wrappers import Emulation, Monitor
    from Antmicro.Renode.Core import EmulationManager
    from Antmicro.Renode.Core.CAN import CANMessageFrame
    from System import Action, Array, Boolean, Byte, UInt64

    Emulation()
    ns = _Ns()
    ns.monitor = Monitor()
    ns.manager = EmulationManager.Instance
    ns.cast = interface_to_class
    ns.CANMessageFrame = CANMessageFrame
    ns.Action, ns.Array, ns.Boolean, ns.Byte, ns.UInt64 = Action, Array, Boolean, Byte, UInt64
    R = ns
    _loaded = True


def run(cmd: str) -> str:
    out, err = R.monitor.execute(cmd)
    if err:
        raise RuntimeError(f"Renode: {cmd}\n{err}")
    return out


@dataclass
class CanFrame:
    can_id: int
    data: bytes
    extended: bool
    t_ms: float
    src: str  # board name or off-the-shelf node ("MC", "MPPT_A", "UI", ...)

    def to_json(self):
        return {"id": self.can_id, "data": self.data.hex(), "ext": self.extended, "t": round(self.t_ms, 2),
                "src": self.src}


PORTS = "ABCDE"
CS_DIR = config.ROOT / "emulator" / "renode" / "cs"
RENODE_DIR = config.ROOT / "emulator" / "renode"
RESC_OUT = config.RUN_DIR / "resc"


def _merged_cs() -> Path:
    """All emulator/renode/cs/*.cs as one compilation unit (Renode compiles each `include`d .cs file
    as its own assembly, so models in different files couldn't use each other otherwise)."""
    usings, bodies = [], []
    for cs in sorted(CS_DIR.glob("*.cs")):
        lines = cs.read_text().splitlines()
        usings += [l for l in lines if l.startswith("using ")]
        bodies.append(f"// ---- {cs.name}\n" + "\n".join(l for l in lines if not l.startswith("using ")))
    out = RESC_OUT / "ElecEmu.cs"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(dict.fromkeys(usings)) + "\n" + "\n".join(bodies))
    return out


def _preprocess(resc: Path) -> Path:
    """Board scripts write @{FW_SIM}/... and @{CS}/... (Renode can't join a variable and a path);
    fill in the absolute paths and include the result from run/."""
    text = (resc.read_text().replace("{FW_SIM}", config.FW_SIM_DIR.as_posix()).replace("{CS}", CS_DIR.as_posix())
            .replace("{ROOT}", RESC_OUT.as_posix()))
    out = RESC_OUT / resc.name
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text)
    return out


class SymbolTable:
    """Function/object symbols of an ELF (via arm-none-eabi-nm), for "where is the CPU" and
    reading firmware variables by name."""

    def __init__(self, elf: Path):
        import bisect, subprocess
        self._bisect = bisect
        nm = config.ARM_TOOLCHAIN_BIN / "arm-none-eabi-nm"
        out = subprocess.run([str(nm) if nm.exists() else "arm-none-eabi-nm", "-S", "--defined-only", str(elf)],
                             capture_output=True, text=True).stdout
        funcs, self.objects = [], {}
        for line in out.splitlines():
            parts = line.split()
            if len(parts) == 4:
                addr, size, kind, name = int(parts[0], 16), int(parts[1], 16), parts[2], parts[3]
                if kind in "tTwW":
                    funcs.append((addr & ~1, size, name))
                elif kind in "bBdDrR":
                    self.objects[name] = (addr, size)
        funcs.sort()
        self._starts = [f[0] for f in funcs]
        self._funcs = funcs

    def lookup(self, pc: int) -> str:
        i = self._bisect.bisect_right(self._starts, pc & ~1) - 1
        if i >= 0:
            start, size, name = self._funcs[i]
            if pc - start < max(size, 1):
                return name
        return f"0x{pc:08x}"

    def function(self, name: str):
        for start, size, n in self._funcs:
            if n == name:
                return start
        return None

    def address(self, name: str):
        return self.objects.get(name, (None, None))[0]


class Board:
    """One emulated STM32F103 board."""

    def __init__(self, host: "Host", name: str, resc: Path, elf: Path, mips: int):
        self.host = host
        self.name = name
        self.resc = resc
        self.elf = elf
        self.mips = mips
        self.powered = False
        self.boot_count = 0
        self.boot_time_ms = 0.0
        self._can_tx_cbs: list[Callable[[CanFrame], None]] = []
        self._gpio_cbs: list[Callable[[str, int, bool], None]] = []
        self._uart_cbs: list[Callable[[str, int], None]] = []

        run("mach clear")
        run(f'$elf = "{elf.as_posix()}"')
        run(f'include "{_preprocess(resc).as_posix()}"')
        run(f"cpu PerformanceInMips {mips}")
        found, machine = R.manager.CurrentEmulation.TryGetMachineByName(name, None)
        if not found:
            raise RuntimeError(f"{resc} did not create machine '{name}'")
        self.machine = R.cast(machine)
        self.bus = R.cast(self.machine.SystemBus)
        self.cpu = self.peripheral("cpu")
        self.can = self.peripheral("can1")
        self._ports = {p: self.peripheral(f"gpioPort{p}") for p in PORTS}
        self._ports = {k: v for k, v in self._ports.items() if v is not None}
        self._router = None
        self._exti = None
        self.symbols = SymbolTable(elf)
        self.traps: list[dict] = []   # entries into Error_Handler / fault handlers: {t, handler, caller}
        self._trap_hooks()
        self._hook_can()
        self._hook_gpio()
        self._hook_uarts()
        # Start unpowered: the CPU doesn't run until the plant says the board has 12 V.
        self.cpu.IsHalted = True

    # ---- plumbing ------------------------------------------------------------------------
    def peripheral(self, path: str):
        try:
            p = self.machine[f"sysbus.{path}"]
        except Exception:
            return None
        return R.cast(p) if p is not None else None

    def monitor(self, cmd: str) -> str:
        run(f'mach set "{self.name}"')
        return run(cmd)

    @property
    def time_ms(self) -> float:
        return self.machine.ElapsedVirtualTime.TimeElapsed.TotalMilliseconds

    TRAP_SYMBOLS = ("Error_Handler", "HardFault_Handler", "MemManage_Handler", "BusFault_Handler",
                    "UsageFault_Handler", "assert_failed", "vApplicationStackOverflowHook",
                    "vApplicationMallocFailedHook")

    def _trap_hooks(self):
        """Record every entry into an error/fault handler with the function that called it."""
        from Antmicro.Renode.Peripherals.CPU import CpuAddressHook
        for name in self.TRAP_SYMBOLS:
            addr = self.symbols.function(name)
            if addr is None:
                continue

            def hit(cpu, pc, name=name):
                try:
                    if len(self.traps) < 50:
                        lr = int(self.cpu.LR.RawValue)
                        caller = self.symbols.lookup(lr) if lr < 0xF0000000 else "exception"
                        self.traps.append({"t": self.time_ms, "handler": name, "caller": caller})
                except Exception as e:
                    self.host.errors.append(e)

            self.cpu.AddHook(R.UInt64(addr), CpuAddressHook(hit))

    # ---- CAN -----------------------------------------------------------------------------
    def _hook_can(self):
        if self.can is None:
            return

        def on_sent(frame):
            try:
                f = CanFrame(int(frame.Id), bytes(frame.Data), bool(frame.ExtendedFormat), self.time_ms, self.name)
                for cb in self._can_tx_cbs:
                    cb(f)
            except Exception as e:  # never let an exception escape into Renode
                self.host.errors.append(e)

        self.can.FrameSent += on_sent

    def on_can_tx(self, cb):
        self._can_tx_cbs.append(cb)

    def can_deliver(self, f: CanFrame):
        """Hand a frame on the wire to this board's bxCAN (its acceptance filters decide)."""
        if not self.powered or self.can is None:
            return
        frame = R.CANMessageFrame(f.can_id, R.Array[R.Byte](f.data), f.extended, False, False, False)
        if self._router is None:
            from Antmicro.Renode.Peripherals.ElecEmu import CanRouter
            self._router = CanRouter
        self._router.Deliver(self.machine, self.can, frame)

    # ---- GPIO ----------------------------------------------------------------------------
    def _hook_gpio(self):
        if os.environ.get("ELEC_NO_GPIO_HOOKS"):
            return
        for port, gpio in self._ports.items():
            for pin in range(16):
                conn = R.cast(gpio.Connections[pin])

                def changed(high, port=port, pin=pin):
                    try:
                        for cb in self._gpio_cbs:
                            cb(port, pin, bool(high))
                    except Exception as e:
                        self.host.errors.append(e)

                conn.AddStateChangedHook(R.Action[R.Boolean](changed))

    def on_gpio(self, cb):
        """cb(port, pin, high) for every pin level change (outputs the firmware drives, inputs we drive)."""
        self._gpio_cbs.append(cb)

    def gpio_get(self, port: str, pin: int) -> bool:
        return bool(R.cast(self._ports[port].Connections[pin]).IsSet)

    def gpio_set(self, port: str, pin: int, high: bool):
        """Drive an input pin from outside the chip."""
        self._ports[port].OnGPIO(pin, bool(high))
        # Renode's STM32F1AFIO only forwards port A pins to the EXTI, whatever AFIO_EXTICRx selects
        # (PB10, PC9 ... edges never interrupt). Honour EXTICR ourselves for ports B-E.
        if port != "A":
            exticr = self.read_u32(0x40010008 + 4 * (pin // 4))
            if (exticr >> (4 * (pin % 4))) & 0xF == "ABCDEFG".index(port):
                if self._exti is None:
                    self._exti = self.peripheral("exti")
                self._exti.OnGPIO(pin, bool(high))

    # ---- UART ----------------------------------------------------------------------------
    def _hook_uarts(self):
        from Antmicro.Renode.Peripherals.ElecEmu import UartTap
        self._uart_taps = {}
        for name in ("usart1", "usart2", "usart3", "usart4", "usart5"):
            u = self.peripheral(name)
            if u is not None:
                self._uart_taps[name] = UartTap(u)

    def drain_uarts(self):
        """Bytes each UART sent since the last call: {name: bytes}. Fires on_uart callbacks too."""
        out = {}
        for name, tap in self._uart_taps.items():
            data = bytes(tap.Drain())
            if data:
                out[name] = data
                for cb in self._uart_cbs:
                    cb(name, data)
        return out

    def on_uart(self, cb):
        self._uart_cbs.append(cb)

    def uart_send(self, uart: str, data: bytes):
        u = self.peripheral(uart)
        for b in data:
            u.WriteChar(b)

    # ---- memory / symbols ------------------------------------------------------------------
    def symbol_address(self, symbol: str) -> int | None:
        try:
            return int(list(self.bus.GetAllSymbolAddresses(symbol))[0])
        except Exception:
            return None

    def read_u32(self, addr: int) -> int:
        return int(self.bus.ReadDoubleWord(addr))

    def read_bytes(self, addr: int, n: int) -> bytes:
        return bytes(self.bus.ReadByte(addr + i) for i in range(n))

    def symbol_at_pc(self) -> str:
        return self.symbols.lookup(int(self.cpu.PC.RawValue))

    # ---- power / flash -----------------------------------------------------------------
    def power_off(self):
        if not self.powered:
            return
        self.powered = False
        self.cpu.IsHalted = True

    def power_on(self):
        """Cold boot: reset every peripheral, then start from the vector table in flash."""
        if self.powered:
            return
        self._boot()
        self.powered = True

    def _boot(self):
        run(f'mach set "{self.name}"')
        run("machine Reset")
        # Renode's bxCAN ignores INRQ while SLEEP is set (silicon doesn't): start it awake, as the
        # firmware_v4 chip script does at load time.
        run("sysbus WriteDoubleWord 0x40006400 0x00010000")
        for hook in self.host.after_reset_hooks.get(self.name, []):
            hook(self)
        sp = self.read_u32(0x08000000)
        pc = self.read_u32(0x08000004)
        # The F103 boots through an alias of flash at 0x0; Renode's model has no alias and resets
        # VTOR to 0, so point it at flash and load SP/PC the way the core would.
        self.cpu.VectorTableOffset = 0x08000000
        run(f"cpu SP {sp}")
        run(f"cpu PC {pc & ~1}")
        self.cpu.IsHalted = False
        self.boot_count += 1
        self.boot_time_ms = self.time_ms

    def flash(self, elf: Path):
        """Load a new ELF into flash and reset (if powered), like the debugger's flash+reset."""
        self.elf = elf
        self.symbols = SymbolTable(elf)
        run(f'mach set "{self.name}"')
        run(f'sysbus LoadELF "{elf.as_posix()}"')
        self.cpu.RemoveAllHooks()
        self.traps.clear()
        self._trap_hooks()
        if self.powered:
            self._boot()
        else:
            self.cpu.IsHalted = True


class Host:
    """The Renode emulation holding all boards."""

    def __init__(self):
        load()
        run("Clear")
        run("logLevel 3")
        self.boards: dict[str, Board] = {}
        self.errors: list[Exception] = []
        self.after_reset_hooks: dict[str, list] = {}
        # Compile our C# peripherals once (types are global to the emulation), and fill in the
        # shared chip script.
        run(f'include "{_merged_cs().as_posix()}"')
        _preprocess(RENODE_DIR / "chip.resc")

    def add_board(self, name: str, resc: Path, elf: Path, mips: int | None = None) -> Board:
        b = Board(self, name, resc, elf, mips or config.BOARD_MIPS.get(name, config.DEFAULT_MIPS))
        self.boards[name] = b
        return b

    def finish_setup(self):
        # Virtual time may run ahead of the host clock; sim.py paces it to wall-clock itself.
        run("emulation SetGlobalAdvanceImmediately true")
        # Machines synchronise their virtual clocks every quantum. Renode's default is tiny and the
        # sync dominated run time (2.5x slower); 1 ms is plenty for CAN between boards.
        run(f'emulation SetGlobalQuantum "{config.QUANTUM_S}"')
        if os.environ.get("ELEC_PARALLEL"):
            run("emulation SetGlobalSerialExecution false")

    @property
    def time_ms(self) -> float:
        b = next(iter(self.boards.values()))
        return b.time_ms

    def step(self, ms: float):
        run(f'emulation RunFor "{ms / 1000:.6f}"')
        if self.errors:
            e = self.errors[:]
            self.errors.clear()
            raise RuntimeError(f"error in Renode callback: {e[0]!r}") from e[0]
