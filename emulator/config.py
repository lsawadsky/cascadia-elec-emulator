"""Paths and tunables. Override with environment variables."""

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# The firmware_v4 checkout whose boards get "flashed". Edit code there, press Flash in the UI.
FIRMWARE_DIR = Path(os.environ.get("ELEC_FIRMWARE_DIR", Path.home() / "solar" / "firmware_v4"))

# firmware_v4's SIL setup (sim/setup/setup.sh) installs a pinned Renode build; we reuse it and the
# STM32F103RCT6 chip description that lives next to it.
RENODE_DIR = Path(os.environ.get("PYRENODE_PATH", FIRMWARE_DIR / "sim" / ".renode"))
FW_SIM_DIR = FIRMWARE_DIR / "sim" / "emulation"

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

RUN_DIR = ROOT / "run"  # build logs, captured frames, etc. (gitignored)

# HVC's ADC is triggered by TIM3 at 10 kHz (60k DMA transfers/s for 6 channels). The firmware
# averages 100 samples per half buffer and reports the results every 200 ms, so triggering at
# 10 kHz / N only makes its internal averages refresh N times less often (every 10*N ms).
HVC_ADC_DECIMATION = int(os.environ.get("ELEC_HVC_ADC_DECIMATION", "5"))
