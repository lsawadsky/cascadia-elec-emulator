"""Paths and tunables. Override with environment variables."""

import json
import logging
import os
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUN_DIR = ROOT / "run"  # build logs, captured frames, etc. (gitignored)
PATHS_FILE = RUN_DIR / "checkout-paths.json"


def load_checkout_paths() -> dict:
    try:
        paths = json.loads(PATHS_FILE.read_text())
        if not isinstance(paths, dict) or any(not isinstance(p, str) for p in paths.values()):
            raise ValueError("expected checkout paths")
        return paths
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        logging.warning("Could not read %s: %s", PATHS_FILE, exc)
        return {}


_paths = load_checkout_paths()

# The firmware_v4 checkout whose boards get "flashed". Edit code there, press Flash in the UI.
FIRMWARE_DIR = Path(_paths.get("firmware", os.environ.get(
    "ELEC_FIRMWARE_DIR", Path.home() / "solar" / "firmware_v4"))).expanduser().absolute()
SUNLINK_DIR = Path(_paths.get("sunlink", os.environ.get(
    "ELEC_SUNLINK_DIR", Path.home() / "solar" / "sunlink"))).expanduser().absolute()
DBC_REL_PATH = Path("dbc/cascadia.dbc")

# firmware_v4's SIL setup (sim/setup/setup.sh) installs a pinned Renode build; we reuse it and the
# STM32F103RCT6 chip description that lives next to it.
_renode_override = os.environ.get("PYRENODE_PATH")


def renode_dir(firmware: Path) -> Path:
    return Path(_renode_override) if _renode_override else firmware / "sim" / ".renode"


RENODE_DIR = renode_dir(FIRMWARE_DIR)
FW_SIM_DIR = FIRMWARE_DIR / "sim" / "emulation"


def save_checkout_paths(firmware: Path, sunlink: Path):
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=RUN_DIR, delete=False) as temp:
        try:
            json.dump({"firmware": str(firmware), "sunlink": str(sunlink)}, temp)
            temp.close()
            os.replace(temp.name, PATHS_FILE)
        finally:
            Path(temp.name).unlink(missing_ok=True)


# ARM toolchain used by the Flash button (cmake presets call arm-none-eabi-gcc from PATH).
ARM_TOOLCHAIN_BIN = Path(os.environ.get(
    "ELEC_ARM_TOOLCHAIN",
    Path.home() / ".local/opt/arm-gnu-toolchain-14.3.rel1-x86_64-arm-none-eabi/bin"))

BUILD_TYPE = os.environ.get("ELEC_BUILD_TYPE", "Debug")

# Emulated instructions per (virtual) second for each Cortex-M3. The real chips run 72 MHz, but
# Renode can't run 7 of them in real time. Firmware timing comes from SysTick/timers (virtual time),
# so a lower figure only matters for code that is CPU-bound (it then takes more virtual time).
DEFAULT_MIPS = int(os.environ.get("ELEC_MIPS", "12"))
# Per-board budget. Bare-metal superloops (hvc, mdi, dist) spin regardless of work, so a low figure
# just means fewer loop passes per ms (each pass is still well under a millisecond). MST's isoSPI
# loop and DRD's LCD rendering do real computing and get more.
BOARD_MIPS = {"hvc": 24, "mdi": 6, "dist": 6, "str": 8, "tel": 8, "mst": 12, "drd": 24}
if "ELEC_MIPS" in os.environ:
    BOARD_MIPS = {}
# e.g. ELEC_BOARD_MIPS="hvc=24,drd=36"
for _kv in filter(None, os.environ.get("ELEC_BOARD_MIPS", "").split(",")):
    _k, _v = _kv.split("=")
    BOARD_MIPS[_k.strip()] = int(_v)

# How much virtual time the emulation advances per host step; plant models update in between.
STEP_MS = float(os.environ.get("ELEC_STEP_MS", "20"))

# Renode time-sync quantum between machines (seconds of virtual time).
QUANTUM_S = os.environ.get("ELEC_QUANTUM_S", "0.001")  # must be <= SysTick period (1 ms) or ticks get lost

BOARDS = ["dist", "hvc", "mst", "drd", "str", "tel", "mdi"]

# HVC's ADC is triggered by TIM3 at 10 kHz (60k DMA transfers/s for 6 channels). The firmware
# averages 100 samples per half buffer and reports the results every 200 ms, so triggering at
# 10 kHz / N only makes its internal averages refresh N times less often (every 10*N ms).
HVC_ADC_DECIMATION = int(os.environ.get("ELEC_HVC_ADC_DECIMATION", "5"))
