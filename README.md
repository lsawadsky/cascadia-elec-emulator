# Cascadia electrical system emulator

An interactive emulation of a solar car's electrical system laid out like an integration test: every
custom board runs its **real firmware** in [Renode](https://renode.io), wired together on a virtual
table, with the battery, contactors, motor controller, motor, MPPTs, pedals, switches and lights
modelled around them. Plug and unplug cables, flip switches, inject faults, and edit the firmware and
press **Flash** to reload a board while the rest keep running.

![layout](docs/screenshot.png)

```
./run.sh            # then open http://127.0.0.1:8642
```

## Using it

- Click a board or device to inspect it (live MCU pins, debug console, controls); click a cable to
  plug/unplug it. **Restart unplugged** starts with every cable out.
- Scroll to zoom, drag to pan, `0` / *Fit* to see everything.
- Tabs at the bottom: CAN traffic (decoded with a DBC if available; you can also send frames), logs
  (each board's SWO/printf console, UARTs, build output) and telemetry.
- **Flash** rebuilds the selected board from the firmware repo and resets only that board.

## How it works

```
web/ (browser UI, generic: draws whatever layout.py describes)
   │  WebSocket, docs/PROTOCOL.md
emulator/server.py ── emulator/sim.py (one thread, 20 ms steps paced to wall clock)
                         ├─ plant.py     power network, contactors/precharge, pack, pedals, switches,
                         │               lights, motor controller + vehicle, MPPTs, sensors
                         ├─ canbus.py    CAN segments from the cabling, off-the-shelf CAN nodes, DBC
                         └─ renode_host.py ── Renode (in-process via pyrenode3)
                               STM32F103 machines, each running its real ELF, plus C# peripheral
                               models in emulator/renode/cs/ (I2C/SPI masters, ADC + F1 DMA, ITM/SWO,
                               UART taps, CAN routing, DACs, RTD, LCD, LED drivers, cell monitors,
                               current sensor, IMU, GPS)
```

- `emulator/layout.py`: devices, connectors and cables on the table.
- `emulator/plant.py`: everything outside the MCUs; `PINS` maps nets to MCU pins.
- `emulator/renode/boards/*.resc`: per-board Renode scripts.
- `docs/RENODE_NOTES.md`: Renode quirks found along the way and their workarounds.

### Speed and limits

The boards don't all fit in real time: expect ~0.5–0.7× real time (the top bar shows the factor).
Firmware timing is unaffected because every board sees correct virtual time. Not emulated: the CAN
physical layer (no ACK/error frames or bus-off), watchdog resets, analog noise. Boards without
firmware in the firmware repo are behavioural models.

## Setup

The default checkouts are `~/solar/firmware_v4` and `~/solar/sunlink`. Open **Paths** in the
emulator's local web interface to change them. **Save and restart** applies both paths and resets
the bench. Saved paths take precedence over `ELEC_FIRMWARE_DIR` and `ELEC_SUNLINK_DIR`.
The Sunlink checkout supplies `dbc/cascadia.dbc`.

1. `~/solar/firmware_v4/sim/setup/setup.sh`: installs the pinned Renode build.
2. Arm GCC in `~/.local/opt/arm-gnu-toolchain-14.3.rel1-x86_64-arm-none-eabi` (or set
   `ELEC_ARM_TOOLCHAIN` to a `bin/` dir).
3. `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`
4. `./run.sh` (builds any board that hasn't been built yet).

Knobs: `ELEC_BUILD_TYPE` (Debug), `ELEC_BOARD_MIPS` (e.g. `drd=48`), `ELEC_STEP_MS`, `ELEC_QUANTUM_S`
(keep ≤ 1 ms), `ELEC_HVC_ADC_DECIMATION`.

## Tests

`.venv/bin/pytest tests -v` boots the whole system and runs end-to-end scenarios (~12 min).
