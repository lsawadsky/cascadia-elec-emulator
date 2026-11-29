"""Everything outside the MCUs: the physical car on the integration-test table.

Each step the simulation calls, in order:
    plant.drive_inputs(dt)   -> push switch levels, ADC voltages, sensor values into the boards
    host.step(dt)            -> firmware runs for dt (ms)
    plant.read_outputs(dt)   -> read GPIO outputs / device models, advance the physics

Pin numbers, polarities, ADC scalings and FSM facts come from firmware_v4 (main.h / .ioc / driver
code). Where the wiring between boards isn't known for sure, the code says ASSUMPTION or UNCERTAIN.
"""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass, field

from . import config

# ------------------------------------------------------------------------------------------- pins
# (port, pin) per board, by net name in the board's main.h
PINS = {
    "hvc": {
        "THERMISTOR": ("A", 1), "MASTERBOARD_FAULT": ("A", 6), "DEBUG_LED": ("A", 8), "MPPT_CTRL": ("A", 9),
        "DIST_CTRL": ("A", 10), "SUPP_ACTIVE": ("B", 0), "FAN_CTRL": ("B", 9), "POS_CTRL": ("B", 10),
        "LLIM_CTRL": ("B", 11), "MOTOR_PC_CTRL": ("B", 12), "HLIM_CTRL": ("B", 13), "MPPT_PC_CTRL": ("B", 14),
        "DISCHARGE_TOGGLE_OFF": ("B", 15), "IMD_GPIO_IN": ("C", 2), "ESTOP": ("C", 4), "DCDC_ACTIVE": ("C", 5),
        "NEG_CTRL": ("C", 6), "ESTOP_LED": ("C", 7), "FAULT_LED": ("C", 8), "SUPP_LOW_LED": ("C", 9),
        "HV_CURRENT_ALERT": ("C", 10), "IMD_CTRL": ("C", 11),
    },
    "mst": {
        "LED_OUT": ("B", 1), "BALANCE_EN_IN": ("C", 0), "SCRUTINEERING_EN_IN": ("C", 1), "FAULT_OUT": ("C", 9),
        "LLIM_DIS_OUT": ("C", 10), "HLIM_DIS_OUT": ("C", 11), "CONTACTOR_DIS_OUT": ("C", 12),
    },
    "dist": {
        "SPARE_MUX_CTRL": ("A", 8), "SPARE_CTRL": ("A", 10), "MDI_CTRL": ("A", 11), "DRD_CTRL": ("A", 12),
        "MUX_STATUS": ("B", 5), "LED_TOGGLE": ("B", 10), "DRD_FUSE": ("B", 12), "MDI_FUSE": ("B", 13),
        "SPARE_CTRL_FUSE": ("B", 14), "SPARE_FUSE": ("B", 15), "ESTOP_GPIO": ("C", 0), "SPARE_MUX_FUSE": ("C", 6),
        "DEBUG": ("C", 9),
    },
    "drd": {
        "DEBUG_LED": ("A", 0), "DEBUG_LEDA1": ("A", 1), "DRIVE_STATE_NEXT": ("A", 10), "DRIVE_STATE_PREV": ("A", 11),
        "PTT_EN": ("B", 5), "HAZARD": ("B", 6), "ECO_POWER": ("B", 7), "RTS_OUT": ("B", 12), "BRK_OUT": ("B", 13),
        "ESTOP": ("B", 14), "BL_LIGHTS": ("B", 15), "BR_LIGHTS": ("C", 6), "FLT_MCU": ("C", 7), "LTS_OUT": ("C", 8),
        "BRK_IN": ("C", 9),
    },
    "str": {
        "RTS_IN": ("A", 0), "LTS_IN": ("A", 1), "NEXT_PAGE": ("A", 2), "HORN_MCU": ("A", 7), "CRUISE_DEC": ("A", 8),
        "CRUISE_INC": ("A", 9), "REGEN": ("A", 12), "PTT_MCU": ("B", 10), "CRUISE_CONTROL": ("B", 13),
        "DEBUG_LED": ("C", 3),
    },
    "tel": {
        "DEBUG_LED_1": ("B", 14), "RADIO_CEL_STATE": ("C", 6), "I_NRST": ("C", 7), "I_INTN": ("C", 8),
        "R_RESET": ("A", 9),
    },
    "mdi": {
        "ACCEL_LED": ("A", 0), "REGEN_LED": ("A", 1), "ECO_LED": ("A", 2), "PWR": ("B", 12), "DIR": ("B", 14),
        "FWD_LED": ("C", 1), "REV_LED": ("C", 2), "DEBUG_LED": ("C", 12), "RTD_LED": ("D", 2),
    },
}

HVC_STATES = ["RESET", "TEL_STARTUP", "MST_HANDSHAKE", "MST_STATUS_CHECK", "FANS_POWERUP", "HV_CONNECT",
              "OPEN_DISCHARGE_RELAY", "MOTOR_PRECHARGE", "MPPT_PRECHARGE", "CLOSE_LLIM", "CLOSE_HLIM",
              "LV_POWERUP", "MONITORING", "FAULT"]
DRD_STATES = {1: "FORWARD", 2: "CRUISE", 3: "PARK", 4: "REVERSE"}
AS1115_CODE_B = "0123456789-EHLP "


# -------------------------------------------------------------------------------- battery cells
# Open-circuit voltage vs SoC for a 3.5 Ah 18650 (the pack uses Molicel INR-18650-M35A; curve approximated
# from the similar NCR18650GA datasheet curve)
_OCV = [(0.00, 2.75), (0.03, 3.10), (0.08, 3.30), (0.15, 3.42), (0.30, 3.55), (0.50, 3.66),
        (0.70, 3.86), (0.85, 4.00), (0.95, 4.12), (1.00, 4.20)]


def ocv(soc: float) -> float:
    soc = min(1.0, max(0.0, soc))
    for (s0, v0), (s1, v1) in zip(_OCV, _OCV[1:]):
        if soc <= s1:
            return v0 + (v1 - v0) * (soc - s0) / (s1 - s0)
    return _OCV[-1][1]


def ntc_ohms(t_c: float, r25=10000.0, beta=3900.0) -> float:
    return r25 * math.exp(beta * (1 / (t_c + 273.15) - 1 / 298.15))


@dataclass
class Module:
    soc: float = 0.8
    temp_c: float = 25.0
    dv_fault: float = 0.0     # injected voltage error (V), e.g. a failing cell group
    dt_fault: float = 0.0     # injected temperature offset
    v: float = 3.9

CAPACITY_AH = 13 * 3.5       # 13 Molicel M35A (3.5 Ah) in parallel per module
R_MODULE = 0.0035            # ohms per module (13p)


class Pack:
    N = 32

    def __init__(self):
        self.modules = [Module() for _ in range(self.N)]
        self.current = 0.0    # A, + = discharge
        self.ambient = 25.0
        for i, m in enumerate(self.modules):   # small natural spread
            m.soc = 0.80 + 0.004 * math.sin(i * 1.7)

    def step(self, dt_s: float, balancing: set[int]):
        for i, m in enumerate(self.modules):
            i_bal = 0.15 if i in balancing else 0.0
            m.soc -= (self.current + i_bal) * dt_s / 3600 / CAPACITY_AH
            m.soc = min(1.0, max(0.0, m.soc))
            m.v = ocv(m.soc) - self.current * R_MODULE + m.dv_fault
            heat = (self.current ** 2) * R_MODULE * 0.02
            m.temp_c += ((self.ambient - m.temp_c) / 300.0 + heat) * dt_s

    @property
    def voltage(self) -> float:
        return sum(m.v for m in self.modules)


# ---------------------------------------------------------------------------------- the car
@dataclass
class Inputs:
    """Everything a person on the bench can touch. Keys are '<DEVICE>.<control>' from layout.py."""
    values: dict = field(default_factory=dict)
    held_buttons: set = field(default_factory=set)

    def get(self, key, default=None):
        return self.values.get(key, default)


class Plant:
    def __init__(self, sim):
        self.sim = sim
        self.host = sim.host
        self.b = sim.host.boards
        self.pack = Pack()
        self.inputs = Inputs()
        self.cables: dict[str, bool] = {}
        # contactors (True = closed)
        self.k = {"POS": False, "NEG": False, "LLIM": False, "HLIM": False, "MOTOR_PC": False, "MPPT_PC": False}
        self.discharge_closed = True
        self.v_motor = 0.0
        self.v_mppt = 0.0
        self.fan_on = False
        self.lv_source = "off"
        self.v_lv = 0.0
        self.dcdc_on = False
        # drivetrain
        self.speed = 0.0          # m/s
        self.motor_temp = 30.0
        self.mc_fet_temp = 30.0
        self.mc_current = 0.0
        self.mc_on = False
        self.mc_dir_fwd = True
        self.mc_eco = True
        self.accel_v = 0.0
        self.regen_v = 0.0
        self.mppt_power = 0.0
        self.horn = False
        self.lights = {}
        self.powered: dict[str, bool] = {n: False for n in self.b}
        self.efuse_tripped = {"DRD": False, "MDI": False}
        self.rails = {"DRD": False, "MDI": False, "TEL": False}
        self.hvc_adc_rate = 0.0
        self._hvc_adc_debt = 0.0
        self._hvc_dma_armed = False
        self.alerts: list[str] = []
        self.values: dict = {}
        # STR toggle switch physical levels; mirror which inputs we already pushed
        self._pushed: dict = {}

    # ------------------------------------------------------------------ helpers
    def cable(self, cid: str) -> bool:
        return self.cables.get(cid, True)

    def pin(self, board: str, net: str) -> bool:
        port, n = PINS[board][net]
        return self.b[board].gpio_get(port, n)

    def set_pin(self, board: str, net: str, high: bool):
        """Drive an MCU input (only when the level changes: each set is an edge for EXTI)."""
        key = (board, net)
        if self._pushed.get(key) == high and self.powered.get(board):
            return
        self._pushed[key] = high
        port, n = PINS[board][net]
        self.b[board].gpio_set(port, n, high)

    def out(self, board: str, net: str) -> bool:
        """An MCU output as the outside world sees it: unpowered boards drive nothing."""
        return self.powered.get(board, False) and self.pin(board, net)

    def adc(self, board: str, adc: int, channel: int, volts: float):
        p = self.b[board].peripheral(f"adc{adc}")
        p.SetChannel(channel, int(round(max(0.0, min(3.3, volts)) / 3.3 * 4095)))

    def dev(self, board: str, path: str):
        cache = self.__dict__.setdefault("_dev_cache", {})
        key = (board, path)
        if key not in cache:
            cache[key] = self.b[board].peripheral(path)
        return cache[key]

    def button(self, key: str) -> bool:
        return bool(self.inputs.get(key, False))

    # ------------------------------------------------------------------ power network
    def compute_power(self):
        """Which boards have 12 V right now (follows the harness and the switching boards)."""
        # The startup switch's wire runs switch -> DIST J6.8 -> trunk (DIST J2.1 / JCT J2.5) -> JCT J3.3 -> HVC J1801 (STARTUP_GND_IN).
        # 3-position switch (HVC DR): OFF / MID / ON. MID holds the motor discharge relay's coil from supp
        # (the team pulls the supp fuse when parked so MID can't drain it); only ON starts the car.
        startup = (self.inputs.get("STARTUP_SWITCH.pos", "OFF") == "ON" and self.cable("DIST-STARTUP")
                   and self.cable("JCT-DIST") and self.cable("HVC-JCT"))
        # Supp plugs into JCT J3.2 and reaches HVC as 12V_SUPP through JCT J3.3 -> HVC J1801.
        supp_v = float(self.inputs.get("SUPP_BATT.v", 13.2)) if self.cable("SUPP-JCT") and self.cable("HVC-JCT") else 0.0
        # Startup signals HVC to connect supp to the LV bus (wiki: HVC docs); once POS+NEG are closed the
        # DCDC takes over through HVC's power-path prioritiser (SUPP_ACTIVE / DCDC_ACTIVE).
        # UNCERTAIN: whether switching OFF kills LV while the DCDC is running (modelled: it does).
        pack_hv = self.k["POS"] and self.k["NEG"] and self.string_ok()
        self.dcdc_on = (startup and pack_hv and self.pack.voltage > 70
                        and self.cable("DCDC-HV") and self.cable("DCDC-HVC"))
        if not startup:
            self.lv_source, self.v_lv = "off", 0.0
        elif self.dcdc_on:
            self.lv_source, self.v_lv = "DCDC", 12.6
        else:
            self.lv_source, self.v_lv = "supp", supp_v if supp_v > 9.5 else 0.0
        lv = self.v_lv > 9.0
        p = {}
        p["hvc"] = lv
        p["mst"] = lv and self.cable("MST-HVC")          # MST runs off HVC's 3.3 V through J400
        out_lv = lv and self.cable("HVC-JCT")            # LV leaves the pack through JCT
        dist_rail = out_lv and self.out("hvc", "DIST_CTRL") and self.cable("JCT-DIST")
        p["dist"] = dist_rail
        p["tel"] = dist_rail and self.cable("DIST-TEL")              # TEL MUX: on whenever DIST has power
        drd_rail = dist_rail and self.out("dist", "DRD_CTRL") and not self.efuse_tripped["DRD"]
        mdi_rail = dist_rail and self.out("dist", "MDI_CTRL") and not self.efuse_tripped["MDI"]
        p["drd"] = drd_rail and self.cable("DIST-DRD")
        p["str"] = p["drd"] and self.cable("DRD-STR")                  # STR is fed through DRD's quick-connect
        p["mdi"] = mdi_rail and self.cable("DIST-MDI")
        self.rails = {"DRD": drd_rail, "MDI": mdi_rail, "TEL": dist_rail}
        return p

    def slave_powered(self, side: str) -> bool:
        """A slaveboard runs off its own module stack (Slaveboard V4 DR: bottom module = GND, top = supply),
        so it needs its first and last module connectors (J2.1, J2.8) plugged in."""
        lo, hi = (1, 16) if side == "A" else (17, 32)
        return self.cable(f"MOD{lo}-TAP") and self.cable(f"MOD{hi}-TAP")

    def isospi_reach(self) -> int:
        """How many slaveboards answer along MST J601 -> A -> B (an unpowered board also breaks the chain)."""
        if not (self.cable("ISOSPI-MST-A") and self.slave_powered("A")):
            return 0
        return 2 if self.cable("ISOSPI-A-B") and self.slave_powered("B") else 1

    def bms_fault_in(self) -> bool:
        """DRD FLT_IN (J1.1 pin 3): HVC's sourcing FAULT_LED wire, run HVC J1801 -> JCT -> trunk -> DIST J6.1 -> DRD
        (HVC DR), so the BPS fault light strobes even if DRD is unpowered."""
        return (self.powered["hvc"] and self.out("hvc", "FAULT_LED") and self.cable("HVC-JCT")
                and self.cable("JCT-DIST") and self.cable("DIST-DRD"))

    def string_ok(self) -> bool:
        """The series string from module 1 to module 32 is complete (busbars + shunt in the negative leg)."""
        return self.cable("BUS-POS") and self.cable("BUS-NEG") and self.cable("SHUNT-NEG")

    def apply_power(self):
        want = self.compute_power()
        for name, on in want.items():
            board = self.b[name]
            if on and not board.powered:
                board.power_on()
                self.powered[name] = True
                self._pushed = {k: v for k, v in self._pushed.items() if k[0] != name}  # re-push inputs after reset
                self._on_boot(name)
                self.sim.log("sim", f"{name.upper()} powered on (boot #{board.boot_count})")
            elif not on and board.powered:
                board.power_off()
                self.powered[name] = False
                self.sim.log("sim", f"{name.upper()} lost power")
        self.powered = {n: self.b[n].powered for n in self.b}

    def _on_boot(self, name):
        """Idle levels of inputs that real hardware pulls up/down, before the firmware samples them."""
        if name == "dist":
            for net in ("DRD_FUSE", "MDI_FUSE", "SPARE_CTRL_FUSE", "SPARE_FUSE", "SPARE_MUX_FUSE"):
                self.set_pin("dist", net, True)
        if name == "drd":
            self.set_pin("drd", "DRIVE_STATE_NEXT", True)
            self.set_pin("drd", "DRIVE_STATE_PREV", True)
        if name == "str":
            for net in ("CRUISE_DEC", "CRUISE_INC", "CRUISE_CONTROL", "PTT_MCU", "REGEN", "RTS_IN", "LTS_IN"):
                self.set_pin("str", net, True)

    # ------------------------------------------------------------------ inputs -> boards
    def drive_inputs(self, dt_ms: float):
        self.apply_power()
        g = self.inputs.get
        estop = self.estop_active()

        if self.powered["hvc"]:
            # UNCERTAIN: what HVC's MASTERBOARD_FAULT input reads with MST unplugged (modelled: fault).
            self.set_pin("hvc", "MASTERBOARD_FAULT", self.out("mst", "FAULT_OUT") if self.powered["mst"] else True)
            self.set_pin("hvc", "ESTOP", estop)
            self.set_pin("hvc", "IMD_GPIO_IN", bool(g("HVC.IMD_FAULT", False)))
            # Power-path prioritiser status lines (active LOW = that source is supplying LV)
            self.set_pin("hvc", "SUPP_ACTIVE", self.lv_source != "supp")
            self.set_pin("hvc", "DCDC_ACTIVE", self.lv_source != "DCDC")
            shunt = self.dev("hvc", "i2c1.shunt")
            shunt_link = self.cable("SHUNT-HVC")
            shunt.Present = shunt_link                       # unplugged: the chip's address NACKs
            in_path = self.string_ok()
            shunt.ShuntVolts = self.pack.current * 100.496e-6 if in_path else 0.0
            shunt.BusVolts = self.pack.voltage if in_path else 0.0
            # Firmware limits (hvc_defs.h): +60 A discharge, -20 A charge
            alert = shunt_link and (self.pack.current > 60 or self.pack.current < -20)
            shunt.AlertOvercurrent = alert
            self.set_pin("hvc", "HV_CURRENT_ALERT", alert)
            # ADC1 scan inputs (pin voltages through the board's dividers)
            self.adc("hvc", 1, 1, 3.3 * 10000 / (10000 + ntc_ohms(30.0)))   # DCDC NTC: high-side, 10k low-side
            self.adc("hvc", 1, 4, self.v_motor / 63.127)
            self.adc("hvc", 1, 5, self.v_mppt / 63.858)
            self.adc("hvc", 1, 7, float(g("SUPP_BATT.v", 13.2)) / 5.7)
            lv_amps = sum(0.12 for n, on in self.powered.items() if on) + (0.8 if self.fan_on else 0)
            self.adc("hvc", 1, 9, 0.330 + 0.200 * lv_amps)
            self.adc("hvc", 1, 10, self.v_lv / 5.7)
            self._run_hvc_adc(dt_ms)

        if self.powered["mst"]:
            self.set_pin("mst", "BALANCE_EN_IN", bool(g("MST.BALANCE_EN", False)))
            self.set_pin("mst", "SCRUTINEERING_EN_IN", bool(g("MST.SCRUTINEERING_EN", False)))
            self._drive_slaves()

        if self.powered["dist"]:
            # ESTOP_GPIO: low = asserted. (Note: dist_main.h defines BENCHTOP_TESTING, so the
            # current firmware ignores this pin.)
            self.set_pin("dist", "ESTOP_GPIO", not estop)
            for fuse in ("DRD", "MDI"):
                self.set_pin("dist", f"{fuse}_FUSE", not self.efuse_tripped[fuse])
            self.set_pin("dist", "MUX_STATUS", True)
            amps = {"drd": 0.25 if self.powered["drd"] else 0, "mdi": 0.08 if self.powered["mdi"] else 0}
            amps["drd"] += 0.07 if self.powered["str"] else 0
            amps["drd"] += 0.3 * sum(1 for v in self.lights.values() if v)
            self.adc("dist", 1, 14, (amps["drd"] * 0.961085 - 0.00328378) * 653e-6 * 910)
            self.adc("dist", 1, 7, amps["mdi"] * 653e-6 * 7500)
            self.adc("dist", 1, 15, 0.250 + 0.400 * (0.35 if self.powered["tel"] else 0))
            self.adc("dist", 1, 9, self.v_lv / 5.7)

        if self.powered["drd"]:
            accel_ok = self.cable("DRD-ACCEL")
            pedal = float(g("PEDAL_SENSOR.pos", 0)) / 100.0
            # Hall pedal: ~0.42 V released .. ~3.15 V floored on the 3.3 V ADC; unplugged reads 0 V
            self.adc("drd", 1, 8, (0.42 + 2.73 * pedal) if accel_ok else 0.0)
            self.adc("drd", 2, 9, (0.42 + 2.73 * pedal) if accel_ok else 0.0)
            brake = bool(g("BRAKE_SENSOR.pressed", False)) and self.cable("DRD-BRAKE")
            self.set_pin("drd", "BRK_IN", brake)
            self.set_pin("drd", "HAZARD", bool(g("DRD.HAZARD", False)))
            self.set_pin("drd", "ECO_POWER", g("DRD.ECO", "ECO") == "ECO")
            self.set_pin("drd", "DRIVE_STATE_NEXT", not self.button("DRD.NEXT"))
            self.set_pin("drd", "DRIVE_STATE_PREV", not self.button("DRD.PREV"))

        if self.powered["str"]:
            # Toggle switches / buttons pull the MCU pin low when closed.
            # Physical LEFT lever is on the RTS_IN net ("switched in hardware, corrected in code").
            self.set_pin("str", "RTS_IN", not bool(g("STR.LTS", False)))
            self.set_pin("str", "LTS_IN", not bool(g("STR.RTS", False)))
            self.set_pin("str", "REGEN", not bool(g("STR.REGEN", False)))
            self.set_pin("str", "PTT_MCU", not self.button("STR.PTT"))
            self.set_pin("str", "HORN_MCU", not self.button("STR.HORN"))
            self.set_pin("str", "NEXT_PAGE", not self.button("STR.NEXT_PAGE"))
            self.set_pin("str", "CRUISE_CONTROL", not self.button("STR.CRUISE"))
            # Silkscreen CRUISE_INC/DEC are swapped vs function; the + button is on CRUISE_DEC's net
            self.set_pin("str", "CRUISE_DEC", not self.button("STR.CRUISE_INC"))
            self.set_pin("str", "CRUISE_INC", not self.button("STR.CRUISE_DEC"))

        if self.powered["tel"]:
            self.set_pin("tel", "RADIO_CEL_STATE", g("TEL.LINK", "RADIO") == "CELLULAR")
            self._drive_tel_sensors(dt_ms)

        if self.powered["mdi"]:
            rtd = self.dev("mdi", "spi1.rtd")
            rtd.Open = not self.cable("MOTOR-RTD")
            rtd.RtdOhms = 1000.0 * (1 + 0.00385 * self.winding_temp())

    def _drive_tel_sensors(self, dt_ms):
        imu = self.dev("tel", "i2c1.imu")
        imu.Present = self.cable("TEL-IMU")
        a_long = getattr(self, "accel_long", 0.0)
        imu.AccelX, imu.AccelY, imu.AccelZ = a_long, 0.0, 9.81
        imu.Tick(dt_ms)
        gps = self.dev("tel", "i2c2.gps")
        gps.Present = self.cable("TEL-GPS")
        sky = bool(self.inputs.get("TEL.GPS_FIX", True)) and self.cable("TEL-GPS-ANT")
        gps.Fix, gps.NumSv = sky, (14 if sky else 0)
        # Start on the Ozarks International Raceway pit straight; integrate the car's motion.
        if not hasattr(self, "pos"):
            self.pos = [38.0172, -92.7943]
        heading = 90.0
        self.pos[1] += self.speed * dt_ms / 1000 / (111320 * math.cos(math.radians(self.pos[0])))
        gps.Lat, gps.Lon, gps.HeightMsl = self.pos[0], self.pos[1], 268.0
        gps.GroundSpeed, gps.Heading = abs(self.speed), heading
        t = getattr(self, "_epoch0", None) or self.__dict__.setdefault("_epoch0", __import__("time").time())
        t += self.sim.host.time_ms / 1000
        import datetime
        d = datetime.datetime.fromtimestamp(t, datetime.timezone.utc)
        gps.UtcYear, gps.UtcMonth, gps.UtcDay = d.year, d.month, d.day
        gps.UtcHour, gps.UtcMinute, gps.UtcSecond = d.hour, d.minute, d.second

    def winding_temp(self) -> float:
        return self.motor_temp + float(self.inputs.get("MOTOR.temp_offset", 0))

    def motor_blocker(self, drive_state: str) -> str:
        """Plain-English reason the motor makes no torque (first link in the chain that is broken), or ''."""
        g = self.inputs.get
        st = self.hvc_state()
        if st == "FAULT":
            return "HVC is in FAULT, so the contactors are open. Fix the cause, then cycle the Startup switch."
        if st != "MONITORING":
            return ("Car not started: the motor only gets HV, and MDI/DRD only get power, once HVC reaches "
                    f"MONITORING (now {st}). Set the Startup switch ON and wait about 50 s of car time.")
        if not self.cable("HV-MOTOR"):
            return "Motor HV cable unplugged."
        if self.v_motor < 60:
            return f"Motor bus only {self.v_motor:.0f} V: LLIM/motor precharge not closed yet."
        if not (bool(g("MC_ENABLE.on", True)) and self.cable("MDI-MC_ENABLE")):
            return "MC enable switch is off (or its cable is unplugged): the controller is asleep."
        if not self.powered["mdi"]:
            return "MDI is unpowered (DIST hasn't enabled MDI_CTRL, or the DIST→MDI cable is out)."
        if not self.cable("MDI-MC"):
            return "MDI→MC 37-pin cable unplugged: no ACCEL/REGEN voltages reach the controller."
        if self.mc_faults():
            return "Controller fault: " + ", ".join(sorted(self.mc_faults())) + "."
        if not self.powered["drd"]:
            return "DRD is unpowered, so nobody is sending motor commands."
        brake = bool(g("BRAKE_SENSOR.pressed", False)) and self.cable("DRD-BRAKE")
        if drive_state == "PARK":
            return ("DRD is in PARK, so it sends 0 throttle. To select Drive: hold Brake, click Drive ▶, "
                    "then release Brake.")
        if brake:
            return "Brake is pressed: DRD sends 0 throttle while the brake is on."
        pedal = float(g("PEDAL_SENSOR.pos", 0))
        if pedal <= 1:
            return f"In {drive_state}: push the Throttle."
        if not self.cable("DRD-ACCEL"):
            return "Accel pedal cable unplugged: DRD reads 0 V."
        if self.accel_v < 0.35:
            return "DRD wants throttle, but MDI's ACCEL output is still ~0 V (check 0x401 on CAN, MDI's DAC)."
        return ""

    def mc_faults(self) -> set[str]:
        """Active Mitsuba error flags (Frame2 signal names)."""
        f = set()
        sel = self.inputs.get("MOTOR_CONTROLLER.fault", "none")
        if sel and sel != "none":
            f.add(sel)
        if not self.cable("MOTOR-HALL"):
            f.add("HallSensorOpen")
        return f

    def _run_hvc_adc(self, dt_ms):
        """HVC's ADC is triggered by TIM3 TRGO; do the conversions that happened during dt."""
        adc = self.dev("hvc", "adc1")
        if not adc.ExternalTrigger:
            return
        bus = self.b["hvc"]
        cr1 = bus.read_u32(0x40000400)
        if not cr1 & 1:
            return
        psc, arr = bus.read_u32(0x40000428), bus.read_u32(0x4000042C)
        rate = 72e6 / ((psc + 1) * (arr + 1)) / max(1, config.HVC_ADC_DECIMATION)
        self.hvc_adc_rate = rate
        self._hvc_adc_debt += rate * dt_ms / 1000
        n = int(self._hvc_adc_debt)
        self._hvc_adc_debt -= n
        adc.RunSequences(n)

    def _drive_slaves(self):
        g = self.inputs.get
        for i, m in enumerate(self.pack.modules):
            m.dv_fault = float(g(f"MOD{i + 1}.dv", 0) or 0)
            m.dt_fault = float(g(f"MOD{i + 1}.dt", 0) or 0)
        self.pack.ambient = float(g("PACK.ambient", 25))
        chain = self.dev("mst", "spi2.chain")
        # isoSPI daisy chain MST -> slaveboard A -> slaveboard B: a device answers only if every link up to it is in
        chain.Reachable = self.isospi_reach()
        # Slaveboard Rev 2.1: each module brings ONE fused tap (V_n, its + terminal) and a thermistor; the
        # ADBMS1818 measures cell n = V_n - V_(n-1) (V_0 = stack GND via J2.1). A missing tap floats, so the
        # reading collapses onto its neighbour: cell n reads ~0 and cell n+1 reads both modules (the classic
        # open-wire symptom). ASSUMPTION: the floating input settles at the tap below it.
        for dev in range(2):
            taps, v = [], 0.0
            for idx in range(16):
                m = self.pack.modules[dev * 16 + idx]
                v += max(0.0, m.v)
                taps.append(v if self.cable(f"MOD{dev * 16 + idx + 1}-TAP") else None)
            prev = 0.0
            for idx in range(16):
                i = dev * 16 + idx
                m = self.pack.modules[i]
                tap = taps[idx] if taps[idx] is not None else prev     # floating -> follows the tap below
                cell = idx if idx < 15 else 15      # groups A-E hold 0..14, group F slot 0 = module 15
                chain.SetCellCode(dev, cell, int(max(0.0, tap - prev) * 10000))
                prev = tap
                # Thermistors: 10k pull-up to 3.0 V, NTC to ground, muxed 4:1 onto GPIO3..6; unplugged = open
                t_c = m.temp_c + m.dt_fault
                v_t = 3.0 * ntc_ohms(t_c) / (10000 + ntc_ohms(t_c)) if taps[idx] is not None else 3.0
                gpio, mux = 3 + idx // 4, idx % 4
                chain.SetAuxCode(dev, gpio, mux, int(v_t * 10000))

    def estop_active(self) -> bool:
        pressed = bool(self.inputs.get("DRIVER_ESTOP.pressed")) or bool(self.inputs.get("EXTERNAL_ESTOP.pressed"))
        # Normally-closed loop: unplugging any part of it is the same as pressing a stop
        # The loop leaves JCT on the trunk (ESTOP_OUTPUT), runs through DIST and the stops, and returns to JCT J2.7.
        loop_open = not (self.cable("DIST-DRIVER_ESTOP") and self.cable("ESTOP-LOOP") and self.cable("EXT-ESTOP")
                         and self.cable("JCT-DIST"))
        return pressed or loop_open

    # ------------------------------------------------------------------ boards -> physics
    def read_outputs(self, dt_ms: float):
        dt = dt_ms / 1000.0
        self._contactors(dt)
        self._motor_controller(dt)
        self._mppts(dt)
        balancing = self._balancing()
        self.pack.current = self.mc_current - self.mppt_power / max(self.pack.voltage, 1) \
            + (0.6 if self.dcdc_on else 0.0)
        self.pack.step(dt, balancing)
        self._lights_and_horn()
        self._efuses()
        self._alerts()

    def _contactors(self, dt):
        on = self.powered["hvc"]
        mst_ok = self.powered["mst"]                      # its enable lines reach HVC only through J400
        # MST's CONTACTOR_EN / HLIM_EN / LLIM_EN are pulled down on HVC, so an unpowered or unplugged MST holds
        # every contactor open in hardware (MST DR).
        cont_dis = (not mst_ok) or self.out("mst", "CONTACTOR_DIS_OUT")
        llim_dis = (not mst_ok) or self.out("mst", "LLIM_DIS_OUT")
        hlim_dis = (not mst_ok) or self.out("mst", "HLIM_DIS_OUT")
        estop = self.estop_active()
        # HVC hardware: CONTACTOR_DIS (the contactor coils' ground) is pulled away by the E-stop loop
        # (ESTOP_OUT), the shunt monitor's ALERT and MST's CONTACTOR_EN line (integration-test notes).
        alert = self.cable("SHUNT-HVC") and (self.pack.current > 60 or self.pack.current < -20)
        allow = on and not estop and not cont_dis and not alert
        pos_link, neg_link = self.cable("HVC-POS"), self.cable("HVC-NEG")
        self.k["NEG"] = allow and neg_link and self.out("hvc", "NEG_CTRL")
        self.k["POS"] = allow and pos_link and self.out("hvc", "POS_CTRL")
        self.k["MOTOR_PC"] = allow and pos_link and self.out("hvc", "MOTOR_PC_CTRL")
        self.k["MPPT_PC"] = allow and pos_link and self.out("hvc", "MPPT_PC_CTRL")
        self.k["LLIM"] = allow and pos_link and not llim_dis and self.out("hvc", "LLIM_CTRL")
        self.k["HLIM"] = allow and pos_link and not hlim_dis and self.out("hvc", "HLIM_CTRL")
        # ASSUMPTION: the latching discharge relay is re-closed by hardware whenever the pack
        # disconnects; HVC opens it with a DISCHARGE_TOGGLE_OFF pulse.
        if not (self.k["POS"] and self.k["NEG"]):
            self.discharge_closed = True
        if self.out("hvc", "DISCHARGE_TOGGLE_OFF"):
            self.discharge_closed = False
        self.fan_on = self.out("hvc", "FAN_CTRL") and self.cable("HVC-FANS")
        vp = self.pack.voltage
        hv = self.k["POS"] and self.k["NEG"] and self.string_ok()

        def bus(v, main, pc, tau_pc, discharging, load_a, cap_f):
            if hv and main:
                return v + (vp - v) * min(1.0, dt / 0.01)
            target, tau = 0.0, 1e9
            if hv and pc:
                target, tau = vp, tau_pc
            if discharging:
                v += (0 - v) * min(1.0, dt / 0.4)
            v += (target - v) * min(1.0, dt / tau) if tau < 1e8 else 0
            v -= load_a * dt / cap_f
            return max(0.0, v)

        mc_load = 0.002 if self.v_motor > 40 else 0   # MC electronics before enable: a few mA
        motor_cable = self.cable("HV-MOTOR") and self.cable("POS-MOTOR-HV")
        self.v_motor = bus(self.v_motor, self.k["LLIM"], self.k["MOTOR_PC"], 2.5,
                           self.discharge_closed, mc_load, 0.002) if motor_cable else \
            bus(self.v_motor, False, False, 1, True, 0, 0.002)
        self.v_mppt = bus(self.v_mppt, self.k["HLIM"], self.k["MPPT_PC"], 2.5, False, 0.0, 0.003) \
            if self.cable("POS-ARRAY-HV") and any(self.cable(f"HV-ARRAY-{u}") for u in "ABCD") else 0.0

    def _motor_controller(self, dt):
        g = self.inputs.get
        mdi = self.powered["mdi"] and self.cable("MDI-MC")
        dac_a = self.dev("mdi", "i2c2.dac_accel")
        dac_r = self.dev("mdi", "i2c1.dac_regen")
        self.accel_v = dac_a.OutputVolts if mdi else 0.0
        self.regen_v = dac_r.OutputVolts if mdi else 0.0
        if mdi:
            # DIR and PWR are open-drain; the Mitsuba pulls them up. Released = FWD / POWER.
            self.mc_dir_fwd = self.pin("mdi", "DIR")
            self.mc_eco = not self.pin("mdi", "PWR")
        mc_enable = bool(g("MC_ENABLE.on", True)) and self.cable("MDI-MC_ENABLE")
        self.mc_on = mc_enable and self.v_motor > 60 and self.cable("HV-MOTOR")
        phases = self.cable("MOTOR-PHASES")
        # Torque model: Mitsuba M2096 ~ up to 100 N*m peak at the wheel (in-hub motor)
        r = 0.283
        torque = 0.0
        if self.mc_on and phases and not self.mc_faults():
            t_max = 60.0 if self.mc_eco else 100.0
            throttle = max(0.0, (self.accel_v - 0.3) / 4.4)
            torque = t_max * min(1.0, throttle) * (1 if self.mc_dir_fwd else -1)
            if self.regen_v > 0.5 and abs(self.speed) > 0.5:
                torque -= 40.0 * min(1.0, self.regen_v / 4.5) * math.copysign(1, self.speed)
        brake = bool(g("BRAKE_SENSOR.pressed"))
        m = 300.0
        grade = float(g("MOTOR.grade", 0)) / 100.0
        f = torque / r - 0.0045 * m * 9.81 * math.copysign(1, self.speed) * (abs(self.speed) > 0.05) \
            - 0.5 * 1.2 * 0.12 * self.speed * abs(self.speed) - m * 9.81 * grade
        if brake:
            f -= 1500 * math.copysign(1, self.speed) * (abs(self.speed) > 0.05)
        self.accel_long = f / m
        self.speed += f / m * dt
        if abs(self.speed) < 0.05 and abs(torque) < 1 and not grade:
            self.speed = 0.0
        p_mech = torque * self.speed / r
        eff = 0.95 if p_mech >= 0 else 1 / 0.9
        p_elec = p_mech / eff + (30 if self.mc_on else 0)
        self.mc_current = p_elec / max(self.v_motor, 1) if self.mc_on else 0.0
        heat = (abs(torque) / 100) ** 2 * 600
        self.motor_temp += (heat - (self.motor_temp - self.pack.ambient) * 2.0) * dt / 400
        self.mc_fet_temp += ((abs(self.mc_current) * 3) - (self.mc_fet_temp - self.pack.ambient) * 1.5) * dt / 200

    MPPT_CHAIN = {"A": ["JCT-MPPT"], "B": ["JCT-MPPT", "MPPT-A-B"], "C": ["JCT-MPPT", "MPPT-A-B", "MPPT-B-C"],
                  "D": ["JCT-MPPT", "MPPT-A-B", "MPPT-B-C", "MPPT-C-D"]}

    def _mppts(self, dt):
        sun = float(self.inputs.get("ARRAY.sun", 800))
        self.mppt_unit_power = {}
        for u in "ABCD":
            ok = (self.mppt_powered(u) and self.k["HLIM"] and self.cable(f"HV-ARRAY-{u}") and self.cable("POS-ARRAY-HV")
                  and self.cable(f"STRING-{u}"))
            self.mppt_unit_power[u] = sun / 1000.0 * 300.0 if ok else 0.0   # ~1200 W array at 1 sun, 4 strings
        self.mppt_power = sum(self.mppt_unit_power.values())

    def mppt_powered(self, unit: str) -> bool:
        # ASSUMPTION: MPPT 12 V (JCT J2.4) is switched by HVC MPPT_CTRL; it daisy-chains A -> B -> C -> D.
        return (self.powered["hvc"] and self.out("hvc", "MPPT_CTRL") and self.cable("HVC-JCT")
                and all(self.cable(c) for c in self.MPPT_CHAIN[unit]))

    def mppts_powered(self) -> bool:
        return any(self.mppt_powered(u) for u in "ABCD")

    def _balancing(self) -> set[int]:
        if not self.powered["mst"]:
            return set()
        chain = self.dev("mst", "spi2.chain")
        bal = set()
        for dev in range(2):
            a = bytes(chain.GetConfigA(dev))
            b = bytes(chain.GetConfigB(dev))
            dcc = a[4] | ((a[5] & 0x0F) << 8) | ((b[0] >> 4) << 12)
            for cell in range(16):
                if dcc >> cell & 1:
                    bal.add(dev * 16 + cell)
        return bal

    def _lights_and_horn(self):
        front = self.cable("DRD-FRONT-LIGHTS")
        rear = self.cable("DRD-REAR-LIGHTS")
        self.lights = {
            "FL": front and self.out("drd", "LTS_OUT"), "SL": front and self.out("drd", "LTS_OUT"),
            "FR": front and self.out("drd", "RTS_OUT"), "SR": front and self.out("drd", "RTS_OUT"),
            "BL": rear and self.out("drd", "BL_LIGHTS"), "BR": rear and self.out("drd", "BR_LIGHTS"),
            "CANOPY_BRK": rear and self.out("drd", "BRK_OUT"), # DRD Rev 2.1: FLT_T- = FLT_IN (BMS fault from DIST) diode-ORed with FLT_MCU (motor fault).
            # UNCERTAIN: which canopy light that output is wired to (modelled: the amber canopy BPS light).
            "CANOPY_FLT": rear and (self.bms_fault_in() or (self.powered["drd"] and self.out("drd", "FLT_MCU"))),
        }
        # The horn is pure hardware: STR's horn button closes HORN_EN on the SUPP PCB, which
        # switches the aux battery into the horn. The STR MCU only reads the button.
        self.horn = (self.button("STR.HORN") and self.cable("SUPP-STR") and self.cable("HORN_SUPP-SUPP")
                     and self.cable("SUPP-HORN"))

    def _efuses(self):
        for fuse in ("DRD", "MDI"):
            if self.button(f"DIST.FUSE_TRIP_{fuse}") and self.rails.get(fuse):
                self.efuse_tripped[fuse] = True
            # TPS259631 auto-retry: clears once DIST turns the channel off
            if self.efuse_tripped[fuse] and self.powered["dist"] and not self.out("dist", f"{fuse}_CTRL"):
                self.efuse_tripped[fuse] = False
            if not self.powered["dist"]:
                self.efuse_tripped[fuse] = False

    def _alerts(self):
        a = []
        if self.estop_active():
            a.append("E-STOP active")
        for n, b in self.b.items():
            if b.traps:
                t = b.traps[-1]
                a.append(f"{n.upper()} hit {t['handler']} (from {t['caller']})")
        if self.powered["hvc"]:
            st = self.hvc_state()
            if st == "FAULT":
                a.append("HVC in FAULT")
        self.alerts = a

    # ------------------------------------------------------------------ read-backs for the UI
    def hvc_state(self) -> str:
        """HVC's FSM state, read from the firmware's own variable (same as CAN 0x324)."""
        b = self.b["hvc"]
        addr = b.symbols.address("g_state")
        if addr is None or not self.powered["hvc"]:
            return "off" if not self.powered["hvc"] else "?"
        v = b.read_u32(addr) & 0xFF
        return HVC_STATES[v] if v < len(HVC_STATES) else str(v)

    def snapshot(self) -> dict:
        """Values for the UI, keyed '<DEVICE>.<id>' as in layout.py."""
        v = {}
        o = self.out
        hvc = self.powered["hvc"]
        v.update({"HVC.ESTOP_LED": o("hvc", "ESTOP_LED"), "HVC.FAULT_LED": o("hvc", "FAULT_LED"),
                  "HVC.SUPP_LOW_LED": o("hvc", "SUPP_LOW_LED"), "HVC.DEBUG_LED": o("hvc", "DEBUG_LED"),
                  "HVC.state": self.hvc_state()})
        from .layout import HVC_EXPLAIN
        v["HVC.explain"] = HVC_EXPLAIN.get(v["HVC.state"], "")
        v.update({"MST.LED_OUT": o("mst", "LED_OUT"),
                  "MST.FAULT_OUT": int(o("mst", "FAULT_OUT")), "MST.LLIM_DIS": int(o("mst", "LLIM_DIS_OUT")),
                  "MST.HLIM_DIS": int(o("mst", "HLIM_DIS_OUT")), "MST.CONTACTOR_DIS": int(o("mst", "CONTACTOR_DIS_OUT"))})
        bal = self._balancing()
        reach = self.isospi_reach()
        for side, rng in (("A", range(0, 16)), ("B", range(16, 32))):
            ms = [self.pack.modules[i] for i in rng]
            v.update({f"SLAVE_{side}.vmin": round(min(m.v for m in ms) * 1000),
                      f"SLAVE_{side}.vmax": round(max(m.v for m in ms) * 1000),
                      f"SLAVE_{side}.tmax": round(max(m.temp_c + m.dt_fault for m in ms), 1),
                      f"SLAVE_{side}.link": "OK" if reach > (0 if side == "A" else 1) else
                      ("unpowered" if not self.slave_powered(side) else "no response")})
        for i, m in enumerate(self.pack.modules):
            v[f"MOD{i + 1}.v"] = f"{m.v:.2f}"
            v[f"MOD{i + 1}.t"] = round(m.temp_c + m.dt_fault, 1)
            v[f"MOD{i + 1}.bal"] = "yes" if i in bal else "no"
        for k_, closed in self.k.items():
            v[f"{'NEG_BOARD' if k_ == 'NEG' else 'POS_BOARD'}.{k_}"] = closed
        v.update({"POS_BOARD.DISCHARGE": self.discharge_closed, "FANS.FAN": self.fan_on,
                  "POS_BOARD.v_pack": round(self.pack.voltage, 1), "POS_BOARD.v_motor": round(self.v_motor, 1),
                  "POS_BOARD.v_mppt": round(self.v_mppt, 1), "SHUNT.i_pack": round(self.pack.current, 1),
                  "SHUNT.soc": round(100 * sum(m.soc for m in self.pack.modules) / 32, 1),
                  "SUPP_BATT.src": self.lv_source})
        dist_state = "off"
        if self.powered["dist"]:
            addr = self.b["dist"].symbols.address("FSM_state")
            dist_state = ["STARTUP", "ACTIVATE_CTRL", "NORMAL", "FAULT"][self.b["dist"].read_bytes(addr, 1)[0] & 3] if addr else "?"
        leds = self.dev("dist", "i2c1.leds")
        v["DIST.LED_FAULT"] = self.powered["dist"] and o("dist", "LED_TOGGLE") and leds.Brightness(6) > 0
        v.update({"DIST.DEBUG": o("dist", "DEBUG"), "DIST.RAIL_DRD": self.rails.get("DRD", False) and self.powered["dist"],
                  "DIST.RAIL_MDI": self.rails.get("MDI", False) and self.powered["dist"],
                  "DIST.RAIL_TEL": self.powered["tel"], "DIST.state": dist_state})
        v.update({"DRD.ESTOP": o("drd", "ESTOP"), "DRD.FLT_MCU": o("drd", "FLT_MCU"),
                  "DRD.LTS_OUT": o("drd", "LTS_OUT"), "DRD.RTS_OUT": o("drd", "RTS_OUT"), "DRD.BRK_OUT": o("drd", "BRK_OUT"),
                  "DRD.DEBUG_LEDA1": o("drd", "DEBUG_LEDA1"), "DRD.PTT_EN": o("drd", "PTT_EN"),
                  "DRD.BMS_FLT": self.bms_fault_in()})
        if self.powered["drd"]:
            lcd = self.dev("drd", "spi1.lcd")
            import base64
            fb = bytes(lcd.GetFramebuffer()) if lcd.DisplayOn else bytes(1024)
            v["DRD.lcd"] = base64.b64encode(fb).decode()
        else:
            v["DRD.lcd"] = ""
        hx = self.dev("str", "i2c1.hex")
        if self.powered["str"] and not hx.Shutdown:
            dm = hx.DecodeMode
            digits = []
            for i in range(2):
                d = hx.Digit(i)
                digits.append(AS1115_CODE_B[d & 0x0F] if dm >> i & 1 else "?")
            v["STR.hex"] = digits
        else:
            v["STR.hex"] = ["", ""]
        v["STR.DEBUG_LED"] = o("str", "DEBUG_LED")
        v["TEL.DEBUG_LED_1"] = o("tel", "DEBUG_LED_1")
        for n in ("FWD_LED", "REV_LED", "ECO_LED", "REGEN_LED", "RTD_LED", "DEBUG_LED"):
            v[f"MDI.{n}"] = o("mdi", n)
        v.update({"MDI.accel_v": round(self.accel_v, 2), "MDI.regen_v": round(self.regen_v, 2)})
        v.update({"MOTOR_CONTROLLER.state": (("FAULT " if self.mc_faults() else "ON ") + ("FWD" if self.mc_dir_fwd else "REV")
                  + (" ECO" if self.mc_eco else " PWR")) if self.mc_on else "OFF", "MOTOR_CONTROLLER.i_bus": round(self.mc_current, 1),
                  "MOTOR_CONTROLLER.fet_t": round(self.mc_fet_temp, 1),
                  "MOTOR.speed": round(self.speed * 3.6, 1), "MOTOR.rpm": round(self.speed / (2 * math.pi * 0.283) * 60),
                  "MOTOR.temp": round(self.winding_temp(), 1), "ARRAY.p_total": round(self.mppt_power)})
        for u in "ABCD":
            v[f"MPPT_{u}.p"] = round(getattr(self, "mppt_unit_power", {}).get(u, 0))
            v[f"MPPT_{u}.state"] = ("tracking" if v[f"MPPT_{u}.p"] > 0 else "on") if self.mppt_powered(u) else "off"
        for k_, on in self.lights.items():
            dev = "LIGHTS_FRONT" if k_ in ("FL", "SL", "FR", "SR") else "LIGHTS_REAR"
            v[f"{dev}.{k_}"] = on
        v["HORN.sound"] = self.horn
        v["HORN_SUPP.v"] = 13.1
        return {k_: (int(x) if isinstance(x, bool) else x) for k_, x in v.items()}
