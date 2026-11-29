"""The integration-test table: where every board / device sits, its connectors, controls, LEDs,
displays and readouts. The web UI renders this generically (it knows nothing about Cascadia), so
everything car-specific lives here and in plant.py.

Coordinates are in "table units" (1 unit ~ 1 cm), origin top-left. The table is 300 x 180.
Layout follows a real bench integration test: battery box on the left (BMS boards inside), DIST in
the middle, PAS boards on the right like the driver side, motor + controller at the bottom,
MPPTs/arrays along the top.

Element kinds (all optional per device):
  connectors: [{id, label, side: n|s|e|w, pos: 0..1 along that side}]
  leds:      [{id, label, color}]               value in state: 0..1 brightness
  controls:  [{id, label, type, ...}]           type: button (momentary), toggle, slider{min,max,step,unit},
                                                select{options}
  displays:  [{id, type}]                       type: st7565 (128x64 mono, base64 1024 bytes, 8 pages x 128
                                                cols, LSB = top row of the page), hex2 ([str, str]), text
  readouts:  [{id, label, unit}]                value in state: number or string
Every id is namespaced by the device when sent: "<device>.<id>".
"""

TABLE = {"w": 388, "h": 186}


def C(id, side, pos, label=None):
    return {"id": id, "label": label or id, "side": side, "pos": pos}


# Slaveboard Rev 2.1 connector placement, from the PcbDoc (board ~4.5 x 5.4 in): J2.1-J2.4 along one long
# edge, J2.5-J2.8 along the opposite one, isoSPI J6.1/J6.2 together on a short edge, J9.1 (scrutineering)
# on the other. Positions are fractions along each edge, read left->right with J2.1-4 on top.
_SLAVE_CONN = ([(f"J2.{k}", "n", p) for k, p in zip(range(1, 5), (0.08, 0.34, 0.58, 0.84))]
               + [(f"J2.{k}", "s", p) for k, p in zip(range(5, 9), (0.15, 0.41, 0.66, 0.92))]
               + [("J6.1", "w", 0.47), ("J6.2", "w", 0.56), ("J9.1", "e", 0.40)])
_ROT_CCW = {"n": "w", "w": "s", "s": "e", "e": "n"}


def slave_connectors(rotate_ccw=False):
    """The slaveboard's connectors; rotate_ccw draws the same board turned 90 degrees anticlockwise."""
    out = []
    for cid, side, pos in _SLAVE_CONN:
        if rotate_ccw:
            # a point at fraction p along the top edge (left->right) lands at 1-p along the left edge (top->bottom)
            new_side = _ROT_CCW[side]
            pos = 1 - pos if side in ("n", "s") else pos
            side = new_side
        label = {"J6.1": "J6.1 isoSPI", "J6.2": "J6.2", "J9.1": "J9.1 scrut."}.get(cid, " ")
        out.append(C(cid, side, pos, label))
    return out


MOD_X0, MOD_PITCH, MOD_W = 8.5, 10.4, 9.6

DEVICES = [
    # ------------------------------------------------------------------ battery box (left)
    # Physical arrangement: 32 discrete 13P modules, each with a 4-pos Mini-Fit (V taps + thermistor);
    # a Y-harness joins two adjacent modules into each of a slaveboard's eight 6-pos slots. The BMS boards
    # sit together on the control board (a composite plate), apart from the modules. JCT is on top of the
    # battery case. Drawn: modules 1-16 down the left edge (into slaveboard A), 17-32 along the bottom
    # (into slaveboard B), with the supp battery in the "33rd module" spot.
    {"id": "PACK", "label": "Battery pack (32S13P, Molicel M35A)", "kind": "enclosure", "x": 4, "y": 29, "w": 184, "h": 153,
     "controls": [{"id": "ambient", "label": "Pack ambient", "type": "slider", "min": -5, "max": 45, "step": 1, "unit": "°C", "default": 25}]},
    {"id": "CONTROL_BOARD", "label": "Control board (composite plate)", "kind": "enclosure",
     "x": 30, "y": 33, "w": 156, "h": 135},
    {"id": "SLAVE_A", "label": "Slaveboard A", "kind": "device", "x": 38, "y": 84, "w": 32, "h": 36,
     "connectors": slave_connectors(),
     "readouts": [{"id": "vmin", "label": "Vmin", "unit": "mV"}, {"id": "vmax", "label": "Vmax", "unit": "mV"},
                  {"id": "tmax", "label": "Tmax", "unit": "°C"}, {"id": "link", "label": "isoSPI", "unit": ""}]},
    {"id": "SLAVE_B", "label": "Slaveboard B", "kind": "device", "x": 90, "y": 130, "w": 34, "h": 34,
     "connectors": slave_connectors(rotate_ccw=True),
     "readouts": [{"id": "vmin", "label": "Vmin", "unit": "mV"}, {"id": "vmax", "label": "Vmax", "unit": "mV"},
                  {"id": "tmax", "label": "Tmax", "unit": "°C"}, {"id": "link", "label": "isoSPI", "unit": ""}]},
    # MST is a daughterboard: its J400 (12-pos 1.27 mm socket) plugs onto HVC J1804. That one connector
    # carries 3.3 V, SWD, CAN, FAULT and the CONTACTOR/HLIM/LLIM enable lines (MST PCB pad nets).
    {"id": "MST", "label": "MST (BMS master, on HVC)", "kind": "board", "board": "mst", "x": 74, "y": 37, "w": 46, "h": 26,
     "connectors": [C("J400", "s", 0.5, "J400"), C("J601", "w", 0.3, "J601"), C("J600", "w", 0.8, "J600")],
     "leds": [{"id": "LED_OUT", "label": "LED", "color": "red"}],
     "controls": [{"id": "BALANCE_EN", "label": "Balance enable (J205)", "type": "toggle"},
                  {"id": "SCRUTINEERING_EN", "label": "Scrutineering (J204)", "type": "toggle"}],
     "readouts": [{"id": "FAULT_OUT", "label": "FAULT", "unit": ""},
                  {"id": "LLIM_DIS", "label": "LLIM_DIS", "unit": ""},
                  {"id": "HLIM_DIS", "label": "HLIM_DIS", "unit": ""},
                  {"id": "CONTACTOR_DIS", "label": "CONT_DIS", "unit": ""}]},
    # HVC's harness connectors (HVC DR): shunt (own connector), NEG + supp (2-pin), DCDC (4-pin),
    # JCT (20-pin), fans + POS board (12-pin Mini-Fits).
    {"id": "HVC", "label": "HVC (HV controller)", "kind": "board", "board": "hvc", "x": 74, "y": 67, "w": 46, "h": 44,
     "connectors": [C("J1804", "n", 0.5, "J1804"), C("DCDC", "e", 0.1, "J1807 DCDC"), C("FAN", "e", 0.25, "J1806 fans"),
                    C("J1801", "e", 0.45, "J1801 JCT"), C("POS", "e", 0.8, "J1802 POS"), C("NEG", "w", 0.35, "J1803 NEG"),
                    C("SHUNT", "w", 0.6, "J1811 shunt")],
     "leds": [{"id": "ESTOP_LED", "label": "ESTOP", "color": "red"},
              {"id": "FAULT_LED", "label": "FAULT", "color": "red"},
              {"id": "SUPP_LOW_LED", "label": "SUPP LOW", "color": "amber"},
              {"id": "DEBUG_LED", "label": "DBG", "color": "green"}],
     "readouts": [{"id": "state", "label": "FSM", "unit": ""}, {"id": "explain", "label": "", "panel_label": "Waiting for", "unit": "", "panel": True}],
     "controls": [{"id": "IMD_FAULT", "label": "IMD fault (IMD not fitted yet)", "type": "toggle"}]},
    # POS board: POS, LLIM (motor) and HLIM (array) contactors, precharge relays/resistors, motor discharge
    # relay. NEG board: the NEG contactor (black connector). Shunt + breakout on the negative leg.
    {"id": "POS_BOARD", "label": "POS board (contactors)", "kind": "device", "x": 126, "y": 82, "w": 56, "h": 40,
     "connectors": [C("CTRL", "w", 0.4, "ctrl"), C("B+", "s", 0.9, "B+"), C("ARR", "e", 0.15, "ARR"), C("MOT", "e", 0.8, "MOTOR"),
                    C("DCDC", "n", 0.2, "DCDC")],
     "leds": [{"id": "POS", "label": "POS", "color": "blue"}, {"id": "LLIM", "label": "LLIM", "color": "blue"},
              {"id": "HLIM", "label": "HLIM", "color": "blue"}, {"id": "MOTOR_PC", "label": "Motor PC", "color": "amber"},
              {"id": "MPPT_PC", "label": "MPPT PC", "color": "amber"}, {"id": "DISCHARGE", "label": "Discharge", "color": "red"}],
     "readouts": [{"id": "v_pack", "label": "Pack", "unit": "V"}, {"id": "v_motor", "label": "Motor bus", "unit": "V"},
                  {"id": "v_mppt", "label": "MPPT bus", "unit": "V"}]},
    {"id": "NEG_BOARD", "label": "NEG board", "kind": "device", "x": 36, "y": 37, "w": 24, "h": 18,
     "connectors": [C("CTRL", "e", 0.5, " "), C("B-", "w", 0.5, " "), C("OUT", "s", 0.5, " ")],
     "leds": [{"id": "NEG", "label": "NEG", "color": "blue"}]},
    {"id": "SHUNT", "label": "Shunt + brkout", "kind": "device", "x": 36, "y": 59, "w": 30, "h": 20,
     "connectors": [C("J1", "e", 0.5, "J1"), C("NEG", "n", 0.3, " ")],
     "readouts": [{"id": "i_pack", "label": "I", "unit": "A"}, {"id": "soc", "label": "SoC", "unit": "%"}]},
    {"id": "DCDC", "label": "DC/DC", "kind": "device", "x": 126, "y": 40, "w": 26, "h": 18,
     "connectors": [C("HV", "s", 0.7, " "), C("LV", "w", 0.5, " ")]},
    {"id": "FANS", "label": "Pack fans", "kind": "device", "x": 156, "y": 40, "w": 26, "h": 18,
     "connectors": [C("IN", "s", 0.3, " ")], "leds": [{"id": "FAN", "label": "on", "color": "green"}]},
    {"id": "SUPP_BATT", "label": "Supp", "kind": "device", "x": 177.4, "y": 171, "w": 8.6, "h": 8,
     "connectors": [C("OUT", "e", 0.5, " ")],
     "controls": [{"id": "v", "label": "Supp V", "type": "slider", "min": 9.0, "max": 14.6, "step": 0.1, "unit": "V", "default": 13.2}],
     "readouts": [{"id": "src", "label": "LV from", "unit": "", "panel": True}]},
] + [
    {"id": f"MOD{n}", "label": f"M{n}", "kind": "module",
     **({"x": 8, "y": 35 + (n - 1) * 8.4, "w": 18, "h": 8} if n <= 16 else
        {"x": 31 + (n - 17) * 9.15, "y": 171, "w": 8.6, "h": 8}),
     "connectors": [C("TAP", "e" if n <= 16 else "n", 0.5, " ")]
                   + ([C("B-", "e", 0.15, " ")] if n == 1 else []) + ([C("B+", "s", 0.5, " ")] if n == 32 else []),
     "controls": [{"id": "dv", "label": "ΔV (fault inject)", "type": "slider", "min": -1.5, "max": 0.6, "step": 0.01, "unit": "V", "default": 0},
                  {"id": "dt", "label": "ΔT (fault inject)", "type": "slider", "min": -30, "max": 50, "step": 1, "unit": "°C", "default": 0}],
     "readouts": [{"id": "v", "label": "", "panel_label": "Voltage", "unit": "" if n > 16 else "V"},
                  {"id": "t", "label": "Temperature", "unit": "°C", "panel": True},
                  {"id": "bal", "label": "Balancing", "unit": "", "panel": True}]}
    for n in range(1, 33)
] + [
    {"id": "JCT", "label": "JCT (on case)", "kind": "device", "x": 191, "y": 62, "w": 22, "h": 20,
     "connectors": [C("J3.3", "w", 0.5, " "), C("J3.2", "s", 0.3, " "), C("J2.5", "e", 0.3, "J2.5"), C("J2.4", "e", 0.6, "J2.4"),
                    C("J2.7", "s", 0.5, "J2.7")]},
    {"id": "ANDERSON_MOTOR", "label": "MOTOR Anderson (red)", "kind": "device", "x": 191, "y": 129, "w": 22, "h": 14,
     "connectors": [C("IN", "w", 0.5, " "), C("OUT", "s", 0.3, " ")]},
    {"id": "ANDERSON_ARRAY", "label": "ARRAY Anderson", "kind": "device", "x": 192, "y": 14, "w": 24, "h": 14,
     "connectors": [C("IN", "s", 0.3, " "), C("OUT", "n", 0.3, " ")]},

    # ------------------------------------------------------------------ DIST + driver controls (middle)
    {"id": "DIST", "label": "DIST (LV distribution)", "kind": "board", "board": "dist", "x": 216, "y": 70, "w": 40, "h": 46,
     # DIST Rev 1.1 (Altium): J2.1 trunk from JCT, J6.1 DRD (12 V, CAN, BMS_FAULT, SUPP_FAULT), J6.3 MDI,
     # J6.5 TEL (12 V MUX), J6.7 SUPP (12V_SUPP + 12V), J6.8 startup switch (STARTUP_GND, DISCHARGE_TOGGLE_ON,
     # 12 V, E-stop loop), J6.9 E-stop.
     "connectors": [C("J2.1", "w", 0.6, "J2.1 JCT"), C("J6.1", "e", 0.15, "J6.1 DRD"),
                    C("J6.3", "s", 0.3, "J6.3 MDI"), C("J6.5", "e", 0.75, "J6.5 TEL"),
                    C("J6.8", "n", 0.2, "J6.8 STARTUP"), C("J6.9", "n", 0.5, "J6.9 ESTOP")],
     "leds": [{"id": "DEBUG", "label": "STATUS", "color": "green"}, {"id": "LED_FAULT", "label": "FAULT (IS31 OUT6)", "color": "red"},
              {"id": "RAIL_DRD", "label": "DRD rail", "color": "green"}, {"id": "RAIL_MDI", "label": "MDI rail", "color": "green"},
              {"id": "RAIL_TEL", "label": "TEL rail", "color": "green"}],
     "readouts": [{"id": "state", "label": "FSM", "unit": ""}],
     "controls": [{"id": "FUSE_TRIP_DRD", "label": "Trip DRD eFuse", "type": "button"},
                  {"id": "FUSE_TRIP_MDI", "label": "Trip MDI eFuse", "type": "button"}]},
    {"id": "STARTUP_SWITCH", "label": "Startup switch", "kind": "control", "x": 192, "y": 44, "w": 18, "h": 16,
     "connectors": [C("OUT", "s", 0.5)],
     "controls": [{"id": "pos", "label": "Startup", "type": "select", "options": ["OFF", "MID", "ON"], "default": "OFF"}]},
    {"id": "DRIVER_ESTOP", "label": "Driver E-stop", "kind": "control", "x": 214, "y": 44, "w": 18, "h": 16,
     "connectors": [C("OUT", "s", 0.5)], "controls": [{"id": "pressed", "label": "PRESS", "type": "toggle"}]},
    {"id": "EXTERNAL_ESTOP", "label": "Canopy E-stop", "kind": "control", "x": 192, "y": 84, "w": 18, "h": 16,
     "connectors": [C("IN", "w", 0.5, " "), C("OUT", "n", 0.5, " ")], "controls": [{"id": "pressed", "label": "PRESS", "type": "toggle"}]},
    {"id": "SUPP_PCB", "label": "Horn PCB", "kind": "device", "x": 238, "y": 26, "w": 38, "h": 16,
     "connectors": [C("HORN_EN", "e", 0.5), C("12V_SUPP", "n", 0.3), C("HORN", "n", 0.8)]},
    {"id": "HORN_SUPP", "label": "Horn aux battery", "kind": "device", "x": 238, "y": 4, "w": 18, "h": 16,
     "connectors": [C("POWER", "s", 0.5)], "readouts": [{"id": "v", "label": "", "unit": "V"}]},
    {"id": "HORN", "label": "Horn", "kind": "device", "x": 260, "y": 4, "w": 16, "h": 16,
     "connectors": [C("OUT", "s", 0.5)], "leds": [{"id": "sound", "label": "HONK", "color": "amber"}]},

    # ------------------------------------------------------------------ PAS boards (right)
    {"id": "DRD", "label": "DRD (dashboard)", "kind": "board", "board": "drd", "x": 288, "y": 56, "w": 56, "h": 56,
     "connectors": [C("J1.1", "w", 0.15, "J1.1 PWR/CAN/FLT"), C("J1.3", "e", 0.5, "J1.3 STR"),
                    C("J1.8", "s", 0.2, "J1.8 ACCEL"), C("J1.6", "s", 0.4, "J1.6 BRAKE"), C("J1.4", "n", 0.3, "J1.4 F/S LTS"),
                    C("J1.5", "n", 0.7, "J1.5 BRK/CANOPY"), C("J1.7", "s", 0.85, "J1.7 CAM"), C("J7", "s", 0.65, "J7 RADIO")],
     "displays": [{"id": "lcd", "type": "st7565"}],
     "leds": [{"id": "ESTOP", "label": "BPS/ESTOP", "color": "red"}, {"id": "FLT_MCU", "label": "MOTOR FLT", "color": "red"},
              {"id": "BMS_FLT", "label": "BMS FLT", "color": "red"},
              {"id": "LTS_OUT", "label": "◀ LTS", "color": "amber"}, {"id": "RTS_OUT", "label": "RTS ▶", "color": "amber"},
              {"id": "BRK_OUT", "label": "BRK", "color": "red"}, {"id": "PTT_EN", "label": "PTT", "color": "blue"},
              {"id": "DEBUG_LEDA1", "label": "HB", "color": "green"}],
     "controls": [{"id": "HAZARD", "label": "Hazards", "type": "toggle"},
                  {"id": "ECO", "label": "Eco / Power", "type": "select", "options": ["ECO", "POWER"], "default": "ECO"},
                  {"id": "NEXT", "label": "Drive ▶ (next)", "type": "button"},
                  {"id": "PREV", "label": "◀ Drive (prev)", "type": "button"}],
     "readouts": [{"id": "drive_state", "label": "Drive", "unit": ""}]},
    {"id": "STR", "label": "STR (steering wheel)", "kind": "board", "board": "str", "x": 350, "y": 56, "w": 34, "h": 56,
     "connectors": [C("J1.1", "w", 0.5, "J1.1")],
     "displays": [{"id": "hex", "type": "hex2"}],
     "leds": [{"id": "DEBUG_LED", "label": "HB", "color": "green"}],
     "controls": [{"id": "LTS", "label": "Left signal", "type": "toggle"}, {"id": "RTS", "label": "Right signal", "type": "toggle"},
                  {"id": "HORN", "label": "Horn", "type": "button"}, {"id": "REGEN", "label": "Regen", "type": "toggle"},
                  {"id": "PTT", "label": "Push to talk", "type": "button"}, {"id": "NEXT_PAGE", "label": "Next page", "type": "button"},
                  {"id": "CRUISE", "label": "Cruise", "type": "button"}, {"id": "CRUISE_INC", "label": "Cruise +", "type": "button"},
                  {"id": "CRUISE_DEC", "label": "Cruise −", "type": "button"}]},
    {"id": "TEL", "label": "TEL (telemetry)", "kind": "board", "board": "tel", "x": 288, "y": 120, "w": 44, "h": 34,
     "connectors": [C("J1.1", "w", 0.3, "J1.1 PWR/CAN"), C("J1.2", "s", 0.3, "J1.2 MEM"), C("J1.4", "s", 0.7, "J1.4 USB-PD"),
                    C("GPS_HDR", "e", 0.25, "GPS hdr"), C("IMU_HDR", "e", 0.7, "IMU hdr")],
     "leds": [{"id": "DEBUG_LED_1", "label": "HB", "color": "green"}],
     "controls": [{"id": "LINK", "label": "Link", "type": "select", "options": ["RADIO", "CELLULAR"], "default": "RADIO"},
                  {"id": "GPS_FIX", "label": "GPS sky view", "type": "toggle", "default": True}],
     "readouts": [{"id": "link_frames", "label": "Frames out", "unit": ""}]},
    {"id": "MEM", "label": "Kvaser Memorator", "kind": "device", "x": 288, "y": 160, "w": 26, "h": 14,
     "connectors": [C("DB9", "n", 0.5)], "readouts": [{"id": "logged", "label": "Logged", "unit": "frames"}]},
    {"id": "PIT", "label": "Pit (SunLink)", "kind": "device", "x": 364, "y": 132, "w": 20, "h": 24,
     "readouts": [{"id": "rx", "label": "Frames rx", "unit": ""}, {"id": "last", "label": "Last", "unit": ""}]},
    # GPS (u-blox) and IMU (BNO086) are breakout boards on TEL's 0.1" headers; the antenna lands on GPS J0.4.
    {"id": "GPS_BRD", "label": "GPS breakout", "kind": "device", "x": 338, "y": 113, "w": 22, "h": 16,
     "connectors": [C("J0.1", "w", 0.4, " "), C("J0.4", "e", 0.5, "J0.4")]},
    {"id": "IMU_BRD", "label": "IMU breakout", "kind": "device", "x": 338, "y": 160, "w": 22, "h": 14,
     "connectors": [C("J4.1", "w", 0.5, " ")]},
    {"id": "GPS_ANTENNA", "label": "GPS antenna", "kind": "device", "x": 364, "y": 113, "w": 20, "h": 10,
     "connectors": [C("OUT", "s", 0.5)]},

    # ------------------------------------------------------------------ driver inputs & lights
    {"id": "PEDAL_SENSOR", "label": "Accel pedal", "kind": "control", "x": 284, "y": 4, "w": 22, "h": 22,
     "connectors": [C("OUT", "s", 0.5)],
     "controls": [{"id": "pos", "label": "Throttle", "type": "slider", "min": 0, "max": 100, "step": 1, "unit": "%", "default": 0}]},
    {"id": "BRAKE_SENSOR", "label": "Brake pedal", "kind": "control", "x": 309, "y": 4, "w": 18, "h": 22,
     "connectors": [C("OUT", "s", 0.5)], "controls": [{"id": "pressed", "label": "Brake", "type": "toggle"}]},
    {"id": "LIGHTS_FRONT", "label": "Front/side truflexes", "kind": "device", "x": 332, "y": 4, "w": 52, "h": 20,
     "connectors": [C("IN", "s", 0.3)],
     "leds": [{"id": "FL", "label": "F-L", "color": "amber"}, {"id": "SL", "label": "S-L", "color": "amber"},
              {"id": "FR", "label": "F-R", "color": "amber"}, {"id": "SR", "label": "S-R", "color": "amber"}]},
    {"id": "LIGHTS_REAR", "label": "Rear + canopy lights", "kind": "device", "x": 332, "y": 28, "w": 52, "h": 20,
     "connectors": [C("IN", "s", 0.5)],
     "leds": [{"id": "BL", "label": "B-L", "color": "red"}, {"id": "BR", "label": "B-R", "color": "red"},
              {"id": "CANOPY_BRK", "label": "Canopy BRK", "color": "red"}, {"id": "CANOPY_FLT", "label": "Canopy BPS", "color": "amber"}]},

    # ------------------------------------------------------------------ drivetrain (bottom)
    {"id": "MDI", "label": "MDI (motor interface)", "kind": "board", "board": "mdi", "x": 218, "y": 120, "w": 40, "h": 30,
     "connectors": [C("J0.1", "n", 0.3, "J0.1 PWR/CAN"), C("J5.1", "s", 0.3, "J5.1 MC"), C("J5.2", "e", 0.3, "J5.2 MC_EN"),
                    C("RTD", "s", 0.75, "RTD brd J0.3")],
     "leds": [{"id": "FWD_LED", "label": "FWD", "color": "green"}, {"id": "REV_LED", "label": "REV", "color": "amber"},
              {"id": "ECO_LED", "label": "ECO", "color": "green"}, {"id": "REGEN_LED", "label": "REGEN", "color": "blue"},
              {"id": "RTD_LED", "label": "RTD", "color": "red"}, {"id": "DEBUG_LED", "label": "HB", "color": "green"}],
     "readouts": [{"id": "accel_v", "label": "ACCEL out", "unit": "V"}, {"id": "regen_v", "label": "REGEN out", "unit": "V"}]},
    {"id": "MC_ENABLE", "label": "MC enable", "kind": "control", "x": 262, "y": 126, "w": 18, "h": 14,
     "connectors": [C("OUT", "w", 0.5)], "controls": [{"id": "on", "label": "MC on", "type": "toggle", "default": True}]},
    {"id": "MOTOR_CONTROLLER", "label": "Mitsuba M2096 controller", "kind": "device", "x": 188, "y": 154, "w": 44, "h": 26,
     "connectors": [C("37POS", "n", 0.7, "37-pos"), C("HV", "w", 0.3, "HV in"), C("PHASES", "e", 0.4, "A/B/C"), C("HALL", "e", 0.8, "hall")],
     "controls": [{"id": "fault", "label": "Inject MC fault", "type": "select",
                   "options": ["none", "OverCurrentError", "OverVoltageError", "FETThermistorError", "MotorSystemError",
                               "MotorLock", "HallSensorOpen"], "default": "none"}],
     "readouts": [{"id": "state", "label": "", "panel_label": "State", "unit": ""}, {"id": "i_bus", "label": "Bus I", "unit": "A"},
                  {"id": "fet_t", "label": "FET", "unit": "°C"},
                  {"id": "why", "label": "", "panel_label": "Why no torque?", "unit": "", "panel": True}]},
    {"id": "MOTOR", "label": "Motor M2096-DIII", "kind": "device", "x": 238, "y": 158, "w": 34, "h": 18,
     "connectors": [C("PHASES", "w", 0.4, "A/B/C"), C("HALL", "w", 0.8, "hall"), C("RTD", "n", 0.7, "RTD")],
     "controls": [{"id": "grade", "label": "Road grade", "type": "slider", "min": -8, "max": 8, "step": 0.5, "unit": "%", "default": 0},
                  {"id": "temp_offset", "label": "Winding ΔT", "type": "slider", "min": -20, "max": 120, "step": 1, "unit": "°C", "default": 0}],
     "readouts": [{"id": "speed", "label": "Speed", "unit": "km/h"}, {"id": "rpm", "label": "", "unit": "rpm"},
                  {"id": "temp", "label": "Winding", "unit": "°C"}]},

    # ------------------------------------------------------------------ arrays (top left)
    # Four Elmar MPPTs, one per array string (A rightmost, next to JCT). LV/CAN daisy-chains JCT -> A -> B -> C -> D
    # (terminated at D); each has its own branch to the ARRAY Anderson and its own string input.
    {"id": "ARRAY", "label": "Solar array (4 strings)", "kind": "device", "x": 8, "y": 8, "w": 40, "h": 20,
     "connectors": [C(f"S{u}", "n", 0.2 + 0.2 * i, " ") for i, u in enumerate("DCBA")],
     "controls": [{"id": "sun", "label": "Irradiance", "type": "slider", "min": 0, "max": 1000, "step": 10, "unit": "W/m²", "default": 800}],
     "readouts": [{"id": "p_total", "label": "Array P", "unit": "W"}]},
    {"id": "MPPT_D", "label": "MPPT D", "kind": "device", "x": 52, "y": 8, "w": 31, "h": 20,
     "connectors": [C("ARR", "n", 0.25, " "), C("BAT", "n", 0.75, " "), C("CAN_IN", "e", 0.7, " "), C("CAN_OUT", "w", 0.7, " ")],
     "readouts": [{"id": "p", "label": "P", "unit": "W"}, {"id": "state", "label": "", "unit": ""}]},
    {"id": "MPPT_C", "label": "MPPT C", "kind": "device", "x": 86, "y": 8, "w": 31, "h": 20,
     "connectors": [C("ARR", "n", 0.25, " "), C("BAT", "n", 0.75, " "), C("CAN_IN", "e", 0.7, " "), C("CAN_OUT", "w", 0.7, " ")],
     "readouts": [{"id": "p", "label": "P", "unit": "W"}, {"id": "state", "label": "", "unit": ""}]},
    {"id": "MPPT_B", "label": "MPPT B", "kind": "device", "x": 120, "y": 8, "w": 31, "h": 20,
     "connectors": [C("ARR", "n", 0.25, " "), C("BAT", "n", 0.75, " "), C("CAN_IN", "e", 0.7, " "), C("CAN_OUT", "w", 0.7, " ")],
     "readouts": [{"id": "p", "label": "P", "unit": "W"}, {"id": "state", "label": "", "unit": ""}]},
    {"id": "MPPT_A", "label": "MPPT A", "kind": "device", "x": 154, "y": 8, "w": 31, "h": 20,
     "connectors": [C("ARR", "n", 0.25, " "), C("BAT", "n", 0.75, " "), C("CAN_IN", "e", 0.7, " "), C("CAN_OUT", "w", 0.7, " ")],
     "readouts": [{"id": "p", "label": "P", "unit": "W"}, {"id": "state", "label": "", "unit": ""}]},
]

# Harness id -> which device connectors it joins in the UI.
# The UI draws a cable between the two first endpoints; clicking it toggles plugged/unplugged.
CABLES = [
    {"id": "ISOSPI-MST-A", "a": "MST.J601", "b": "SLAVE_A.J6.1", "kind": "signal", "label": "isoSPI MST J601 (SPI2) → slaveboard A"},
    {"id": "ISOSPI-A-B", "a": "SLAVE_A.J6.2", "b": "SLAVE_B.J6.1", "kind": "signal", "label": "isoSPI slaveboard A → B"},
    {"id": "MST-HVC", "a": "MST.J400", "b": "HVC.J1804", "kind": "signal", "label": "MST J400 ↔ HVC J1804 (board-to-board: 3.3 V, CAN, FAULT, contactor enables)"},
    {"id": "HVC-POS", "a": "HVC.POS", "b": "POS_BOARD.CTRL", "kind": "signal", "label": "HVC J1802 → POS board (coils, precharge sense; 12-pin)"},
    {"id": "HVC-NEG", "a": "HVC.NEG", "b": "NEG_BOARD.CTRL", "kind": "signal", "label": "HVC J1803 → NEG board (coil; 2-pin)"},
    {"id": "SHUNT-HVC", "a": "SHUNT.J1", "b": "HVC.SHUNT", "kind": "signal", "label": "Shunt breakout J1 → HVC J1811 (isolated I2C + ALERT)"},
    {"id": "SUPP-JCT", "a": "SUPP_BATT.OUT", "b": "JCT.J3.2", "kind": "power", "label": "Supp battery → JCT J3.2 (reaches HVC through J3.3 → J1801)"},
    {"id": "DCDC-HVC", "a": "DCDC.LV", "b": "HVC.DCDC", "kind": "power", "label": "DC/DC → HVC J1807 (12V_DCDC + thermistor)"},
    {"id": "DCDC-HV", "a": "POS_BOARD.DCDC", "b": "DCDC.HV", "kind": "hv", "label": "Fused HV → DC/DC"},
    {"id": "HVC-FANS", "a": "HVC.FAN", "b": "FANS.IN", "kind": "power", "label": "HVC J1806 → pack fans (power + PWM; also routed via JCT)"},
    {"id": "HVC-JCT", "a": "HVC.J1801", "b": "JCT.J3.3", "kind": "power_can", "label": "HVC J1801 ↔ JCT J3.3 (12V_SUPP, 12 V, CAN, startup, E-stop, DIST/MPPT switched grounds)"},
    {"id": "BUS-POS", "a": "MOD32.B+", "b": "POS_BOARD.B+", "kind": "hv", "label": "Pack + (module 32) → POS board"},
    {"id": "BUS-NEG", "a": "MOD1.B-", "b": "NEG_BOARD.B-", "kind": "hv", "label": "Pack − (module 1) → NEG board (Surlok B−)"},
    {"id": "SHUNT-NEG", "a": "NEG_BOARD.OUT", "b": "SHUNT.NEG", "kind": "hv", "label": "NEG board → shunt (6 AWG); the shunt feeds MC−, MPPT− and DC/DC−"},
    {"id": "POS-MOTOR-HV", "a": "POS_BOARD.MOT", "b": "ANDERSON_MOTOR.IN", "kind": "hv", "label": "POS board (LLIM side) → MOTOR Anderson"},
    {"id": "POS-ARRAY-HV", "a": "POS_BOARD.ARR", "b": "ANDERSON_ARRAY.IN", "kind": "hv", "label": "POS board (HLIM side) → ARRAY Anderson"},
    {"id": "JCT-DIST", "a": "JCT.J2.5", "b": "DIST.J2.1", "kind": "power_can", "label": "JCT↔DIST trunk (12V, CAN, supp)"},
    # E-stop loop (JCT + DIST Altium): ESTOP_OUTPUT leaves JCT on the trunk, runs through DIST J6.9 and J6.8,
    # the stops in series, and returns to JCT J2.7 as ESTOP_12V_IN. UNCERTAIN: the exact order of the stops.
    {"id": "ESTOP-LOOP", "a": "DIST.J6.8", "b": "EXTERNAL_ESTOP.IN", "kind": "signal", "label": "E-stop loop: DIST → canopy E-stop (inferred)"},
    {"id": "EXT-ESTOP", "a": "EXTERNAL_ESTOP.OUT", "b": "JCT.J2.7", "kind": "signal", "label": "E-stop loop return → JCT J2.7 (ESTOP_12V_IN)"},
    {"id": "JCT-MPPT", "a": "JCT.J2.4", "b": "MPPT_A.CAN_IN", "kind": "power_can", "label": "JCT → MPPT A (12 V + CAN)"},
    {"id": "MPPT-A-B", "a": "MPPT_A.CAN_OUT", "b": "MPPT_B.CAN_IN", "kind": "power_can", "label": "MPPT A → B (12 V + CAN)"},
    {"id": "MPPT-B-C", "a": "MPPT_B.CAN_OUT", "b": "MPPT_C.CAN_IN", "kind": "power_can", "label": "MPPT B → C (12 V + CAN)"},
    {"id": "MPPT-C-D", "a": "MPPT_C.CAN_OUT", "b": "MPPT_D.CAN_IN", "kind": "power_can", "label": "MPPT C → D (12 V + CAN, terminated at D)"},
    {"id": "HV-ARRAY-A", "a": "ANDERSON_ARRAY.OUT", "b": "MPPT_A.BAT", "kind": "hv", "label": "ARRAY Anderson → MPPT A output"},
    {"id": "STRING-A", "a": "ARRAY.SA", "b": "MPPT_A.ARR", "kind": "hv", "label": "Array string A → MPPT A input"},
    {"id": "HV-ARRAY-B", "a": "ANDERSON_ARRAY.OUT", "b": "MPPT_B.BAT", "kind": "hv", "label": "ARRAY Anderson → MPPT B output"},
    {"id": "STRING-B", "a": "ARRAY.SB", "b": "MPPT_B.ARR", "kind": "hv", "label": "Array string B → MPPT B input"},
    {"id": "HV-ARRAY-C", "a": "ANDERSON_ARRAY.OUT", "b": "MPPT_C.BAT", "kind": "hv", "label": "ARRAY Anderson → MPPT C output"},
    {"id": "STRING-C", "a": "ARRAY.SC", "b": "MPPT_C.ARR", "kind": "hv", "label": "Array string C → MPPT C input"},
    {"id": "HV-ARRAY-D", "a": "ANDERSON_ARRAY.OUT", "b": "MPPT_D.BAT", "kind": "hv", "label": "ARRAY Anderson → MPPT D output"},
    {"id": "STRING-D", "a": "ARRAY.SD", "b": "MPPT_D.ARR", "kind": "hv", "label": "Array string D → MPPT D input"},
    {"id": "HV-MOTOR", "a": "ANDERSON_MOTOR.OUT", "b": "MOTOR_CONTROLLER.HV", "kind": "hv", "label": "Motor HV (MOTOR+/-)"},
    {"id": "MOTOR-PHASES", "a": "MOTOR_CONTROLLER.PHASES", "b": "MOTOR.PHASES", "kind": "hv", "label": "Motor phases A/B/C"},
    {"id": "MOTOR-HALL", "a": "MOTOR_CONTROLLER.HALL", "b": "MOTOR.HALL", "kind": "signal", "label": "Motor hall sensors"},
    {"id": "DIST-DRD", "a": "DIST.J6.1", "b": "DRD.J1.1", "kind": "power_can", "label": "DIST→DRD: 12 V, CAN, SUPP_FLT + BMS fault (DRD J1.1)"},
    {"id": "DIST-MDI", "a": "DIST.J6.3", "b": "MDI.J0.1", "kind": "power_can", "label": "DIST→MDI power + CAN"},
    {"id": "DIST-TEL", "a": "DIST.J6.5", "b": "TEL.J1.1", "kind": "power_can", "label": "DIST→TEL power + CAN"},
    {"id": "DIST-STARTUP", "a": "DIST.J6.8", "b": "STARTUP_SWITCH.OUT", "kind": "signal", "label": "Startup switch (DIST J6.8: STARTUP_GND, DISCHARGE_TOGGLE_ON)"},
    {"id": "DIST-DRIVER_ESTOP", "a": "DIST.J6.9", "b": "DRIVER_ESTOP.OUT", "kind": "signal", "label": "Driver E-stop (DIST J6.9)"},
    {"id": "HORN_SUPP-SUPP", "a": "HORN_SUPP.POWER", "b": "SUPP_PCB.12V_SUPP", "kind": "power", "label": "Horn aux battery"},
    {"id": "SUPP-HORN", "a": "SUPP_PCB.HORN", "b": "HORN.OUT", "kind": "power", "label": "Horn"},
    {"id": "SUPP-STR", "a": "SUPP_PCB.HORN_EN", "b": "STR.J1.1", "kind": "signal", "label": "STR horn button → Horn PCB (HORN+ / HORN_EN, through the STR quick-connect harness)"},
    {"id": "DRD-STR", "a": "DRD.J1.3", "b": "STR.J1.1", "kind": "power_can", "label": "DRD↔STR quick-connect"},
    {"id": "DRD-ACCEL", "a": "DRD.J1.8", "b": "PEDAL_SENSOR.OUT", "kind": "signal", "label": "Accel pedal"},
    {"id": "DRD-BRAKE", "a": "DRD.J1.6", "b": "BRAKE_SENSOR.OUT", "kind": "signal", "label": "Brake switch"},
    {"id": "DRD-FRONT-LIGHTS", "a": "DRD.J1.4", "b": "LIGHTS_FRONT.IN", "kind": "signal", "label": "Front/side lights"},
    {"id": "DRD-REAR-LIGHTS", "a": "DRD.J1.5", "b": "LIGHTS_REAR.IN", "kind": "signal", "label": "Rear/canopy lights"},
    {"id": "MDI-MC", "a": "MDI.J5.1", "b": "MOTOR_CONTROLLER.37POS", "kind": "signal", "label": "MDI→MC 37-pos"},
    {"id": "MDI-MC_ENABLE", "a": "MC_ENABLE.OUT", "b": "MDI.J5.2", "kind": "signal", "label": "MC enable"},
    {"id": "MOTOR-RTD", "a": "MOTOR.RTD", "b": "MDI.RTD", "kind": "signal", "label": "Motor RTD (PT1000)"},
    {"id": "TEL-MEM", "a": "TEL.J1.2", "b": "MEM.DB9", "kind": "power_can", "label": "TEL→Memorator"},
    {"id": "TEL-GPS-ANT", "a": "GPS_ANTENNA.OUT", "b": "GPS_BRD.J0.4", "kind": "rf", "label": "GPS antenna → GPS breakout J0.4"},
    {"id": "TEL-GPS", "a": "TEL.GPS_HDR", "b": "GPS_BRD.J0.1", "kind": "signal", "label": "GPS breakout on TEL header (I2C2)"},
    {"id": "TEL-IMU", "a": "TEL.IMU_HDR", "b": "IMU_BRD.J4.1", "kind": "signal", "label": "IMU breakout on TEL header (I2C1)"},
] + [
    {"id": f"MOD{n}-TAP", "a": f"MOD{n}.TAP", "b": f"SLAVE_{'A' if n <= 16 else 'B'}.J2.{((n - 1) % 16) // 2 + 1}", "kind": "signal",
     "label": f"Module {n} sense: 4-pos Mini-Fit (V taps + thermistor) → slot J2.{((n - 1) % 16) // 2 + 1}, shared with module {n + 1 if n % 2 else n - 1}"}
    for n in range(1, 33)
]


# ------------------------------------------------------------------------------------------------
# What each thing on the table is, for the side panel. Written for a new member learning the car.
DESCRIPTIONS = {
    **{f"MOD{n}": f"Module {n}: 13 cells in parallel (≈45 Ah), one of 32 in series. Its sense cable carries the module's "
                  f"voltage taps and thermistor to slaveboard {'A' if n <= 16 else 'B'}. Use ΔV/ΔT to inject a fault; "
                  "click the sense cable to unplug it." for n in range(1, 33)},
    "PACK": "The HV battery box: 32 discrete modules in series, each 13 Molicel INR-18650-M35A cells in parallel (32S13P, ~120 V). "
            "Everything inside (MST, slaveboards, HVC, contactors, shunt, DCDC, supplemental battery) is BMS territory.",
    "MST": "Masterboard: the BMS brain, plugged onto HVC as a daughterboard (J400 ↔ J1804: its power, CAN, FAULT and the contactor-enable lines all go through that connector). Talks isoSPI to the two ADBMS1818 slaveboards, checks every module's voltage "
           "(fault ≥4.2 V or ≤2.75 V) and temperature (fault ≥60 °C or ≤0 °C), and drives hardware lines: FAULT_OUT to HVC, "
           "and LLIM/HLIM/CONTACTOR disable lines. Holds FAULT_OUT high for 2 s at boot: that's the 'handshake' HVC waits for. "
           "Try: click a module and push it over 4.2 V.",
    "SLAVE_A": "Slaveboard A: an ADBMS1818 cell monitor for modules 1–16, first on MST's isoSPI daisy chain. Each module "
               "has a 4-pos Mini-Fit (V sense taps + thermistor); a Y-harness joins two modules into each of the board's eight 6-pos "
               "slots (J2.1–J2.8). Thermistors go through 4:1 muxes. J6.1/J6.2 are the two isoSPI ports. "
               "It can bleed charge from a module to balance the pack. "
               "Try: unplug a module's sense cable, or the isoSPI cable from MST (MST gives up after 3 failed reads).",
    "SLAVE_B": "Slaveboard B: an ADBMS1818 for modules 17–32, second on the isoSPI chain (MST talks to it *through* slaveboard A). "
               "Try: unplug the A→B isoSPI cable. A still answers, B doesn't.",
    "CONTROL_BOARD": "The control board: a composite plate in the battery box carrying the BMS boards (MST, slaveboards), HVC, "
                     "the POS and NEG contactor boards, the shunt, the DC/DC, the supplemental battery, the fans and the junction board. The modules "
                     "sit separately and are wired to the slaveboards.",
    "HVC": "High Voltage Controller: owns the contactors. Its state machine brings the pack online step by step: wait for "
           "TEL's heartbeat, MST handshake + health, fans, close NEG then POS, open the discharge relay, precharge the motor "
           "bus then the MPPT bus through resistors (≥15 s and ≥85 % of pack voltage), close LLIM and HLIM, then tell DIST "
           "to power the driver-side boards. Any fault opens everything and latches (blinking FAULT LED) until power-cycled.",
    "POS_BOARD": "POS board: the positive-side contactor board. POS connects the pack; LLIM (motor side) and HLIM (array "
                 "side) are the main contactors; Motor PC / MPPT PC precharge each bus through resistors first; the latching "
                 "discharge relay drains the motor bus when the car is off. HVC drives every coil through its cable, and MST's "
                 "enable lines can block them. Watch the bus voltages climb during precharge.",
    "NEG_BOARD": "NEG board: the negative-side contactor (the board with the black connector). HVC closes it first, before POS.",
    "SHUNT": "Shunt resistor on the negative side after the NEG contactor (it carries the motor, MPPT and DC/DC returns), and its breakout board. The breakout's current-sense chip "
             "(INA237 on the tested setup; the BOM says INA228) is read by HVC over an isolated I2C cable, and its ALERT "
             "line trips HVC's overcurrent interrupt. Try: unplug its cable to HVC.",
    "DCDC": "Pack-voltage-to-12 V converter. Once POS and NEG close it takes over the LV bus from the supplemental battery, "
            "through HVC's power-path prioritiser (status lines SUPP_ACTIVE / DCDC_ACTIVE).",
    "FANS": "Battery-box fans, switched by HVC (FAN_CTRL) in the FANS_ON startup step.",
    "SUPP_BATT": "Sits in the battery box where a 33rd module would go, and plugs into JCT (J3.2). 12 V LiFePO4 supplemental battery inside the pack. Powers HVC and MST during startup; once the pack is "
                 "connected the DCDC takes over (HVC checks the SUPP_ACTIVE / DCDC_ACTIVE status lines). Below 10.5 V HVC lights SUPP LOW.",
    "JCT": "Junction board on top of the battery box: where LV leaves the pack. Carries 12 V, CAN and the supplemental battery "
           "to DIST, the E-stop loop, and 12 V + CAN to the MPPT chain.",
    "ANDERSON_MOTOR": "Red HV Anderson on the pack: motor bus (after LLIM) out to the Mitsuba controller.",
    "ANDERSON_ARRAY": "Blue HV Anderson on the pack: MPPT bus (after HLIM), split wire-side to the four MPPTs.",
    "DIST": "Power distribution: gets 12 V + CAN from the pack and fans it out through eFuses (TPS259631) to DRD, MDI and "
            "spares; TEL is fed whenever DIST is. Waits in STARTUP for HVC's LV-powerup message (0x323), then turns the rails on. "
            "Faults (and cuts the rails) on an HVC fault frame or a tripped eFuse. Note: firmware_v4 has BENCHTOP_TESTING defined, "
            "so DIST ignores its E-stop input.",
    "STARTUP_SWITCH": "3-position startup switch near the driver: connects the supplemental battery to the LV system.",
    "DRIVER_ESTOP": "Driver E-stop (2NC). Part of a normally-closed loop: pressing it, or unplugging any cable in the loop, "
                    "is seen by HVC (ESTOP pin) which opens all contactors.",
    "EXTERNAL_ESTOP": "Canopy / external E-stop, in the same loop as the driver's.",
    "SUPP_PCB": "Horn subassembly PCB (Rev 1.0, rolling chassis): fully isolated from the car's LV. It switches the horn's own "
                "12 V battery when STR's horn button pulls HORN_EN high; no firmware involved. (The older SUPP PCB that also "
                "fed TEL through DIST's power mux was dropped for the rolling chassis.)",
    "HORN_SUPP": "Bioenno 12 V 4.5 Ah LiFePO4 battery just for the horn.", "HORN": "Hella Sharptone horn.",
    "DRD": "Driver display / dashboard. Reads the accelerator pedal (ADC) and brake switch, runs the drive-state machine "
           "(PARK/FORWARD/REVERSE: change it with the brake held and the car stopped), sends the motor command (0x401) every "
           "25 ms, drives the turn/brake lights, mirrors faults on LEDs and shows everything on its 128×64 LCD. Also asks the "
           "motor controller for its data frames (0x08F89540). Pages change with STR's Next page button.",
    "STR": "Steering wheel: buttons and switches (turn signals, horn, regen, cruise, push-to-talk, next page) read by the MCU "
           "and broadcast on CAN 0x580 every 100 ms; a 2-digit display shows speed decoded from the Mitsuba's CAN frame. "
           "Carries one of the two 120 Ω CAN terminations.",
    "TEL": "Telemetry: listens to every CAN frame and forwards each as a 24-byte packet (timestamp, id, data) over the radio "
           "(UART4) or cellular (USART2) link to the pit, plus its own IMU (BNO086) and GPS (u-blox M9) data. Its heartbeat "
           "is the first thing HVC waits for at startup.",
    "MEM": "Kvaser Memorator: logs the whole CAN bus to SD as a backup of the live telemetry.",
    "PIT": "What SunLink at the pit receives from TEL (decoded packets).",
    "GPS_ANTENNA": "GPS antenna for the u-blox on the GPS breakout. Unplug it and the GPS loses its fix.",
    "GPS_BRD": "GPS breakout (u-blox) on one of TEL's headers, read over I2C. Unplug it and TEL's GPS polls go unanswered.",
    "IMU_BRD": "IMU breakout (BNO086) on TEL's header, read over I2C with an interrupt line. Unplug it to see TEL run without an IMU.",
    "PEDAL_SENSOR": "Hall-effect accelerator pedal into DRD's ADC (~0.4 V released … ~3.2 V floored). Unplugged reads 0 V, "
                    "which DRD treats as out of range (no throttle).",
    "BRAKE_SENSOR": "Mechanical brake switch into DRD (BRK_IN). Also needed to change drive state.",
    "LIGHTS_FRONT": "Amber Custom Dynamics Truflex strips: front and side turn signals, driven by DRD.",
    "LIGHTS_REAR": "Red rear strips (brake + turn) and the canopy lights, driven by DRD.",
    "MDI": "Motor Drive Interface, next to the motor controller. Turns DRD's CAN motor command into the analog ACCEL/REGEN "
           "voltages the Mitsuba expects (two DAC7571s over I2C) plus DIR and ECO lines, and reads the motor's PT1000 RTD "
           "(MAX31865). Stops the motor if no command arrives for 100 ms.",
    "MC_ENABLE": "Motor-controller enable: a shorting plug near the canopy that switches the Mitsuba on.",
    "MOTOR_CONTROLLER": "Mitsuba M2096-CII: takes HV from the pack (after precharge) and drives the motor from MDI's "
                        "accel/regen voltages, direction and eco/power lines. Answers CAN data requests with frames 0/1/2.",
    "MOTOR": "Mitsuba M2096-DIII hub motor on the rear-left wheel, with hall sensors and a PT1000 RTD for winding temperature.",
    "ARRAY": "The solar array, split into four strings, one per MPPT. Set the irradiance here.",
    "MPPT_A": "Elmar MPPT A: boosts its array string up to pack voltage and feeds the pack through HLIM. Its 12 V and CAN come "
                "from JCT. "
                "Only runs once HVC has closed HLIM and set MPPT_CTRL.",
    "MPPT_B": "Elmar MPPT B: boosts its array string up to pack voltage and feeds the pack through HLIM. Its 12 V and CAN come "
                "from the MPPT before it in the chain. "
                "Only runs once HVC has closed HLIM and set MPPT_CTRL.",
    "MPPT_C": "Elmar MPPT C: boosts its array string up to pack voltage and feeds the pack through HLIM. Its 12 V and CAN come "
                "from the MPPT before it in the chain. "
                "Only runs once HVC has closed HLIM and set MPPT_CTRL.",
    "MPPT_D": "Elmar MPPT D: boosts its array string up to pack voltage and feeds the pack through HLIM. Its 12 V and CAN come "
                "from the MPPT before it in the chain; the CAN bus is terminated here. "
                "Only runs once HVC has closed HLIM and set MPPT_CTRL.",
}
for _d in DEVICES:
    _d.setdefault("desc", DESCRIPTIONS.get(_d["id"], ""))
    if _d["id"] in DESCRIPTIONS:
        _d["desc"] = DESCRIPTIONS[_d["id"]]

# What HVC is doing / waiting for in each state (shown as HVC.explain)
HVC_EXPLAIN = {
    "RESET": "Checking E-stop / IMD / overcurrent / supp lines, opening everything.",
    "TEL_STARTUP": "DIST_CTRL on (powers DIST → TEL). Waiting ≤3 s for TEL's heartbeat 0x750.",
    "MST_HANDSHAKE": "Waiting ≤5 s for MST's FAULT line to go high then low (MST boot handshake).",
    "MST_STATUS_CHECK": "Waiting ≤3 s for a healthy MST status frame (0x200).",
    "FANS_POWERUP": "Fans at 100 % for 1 s, then 50 %.",
    "HV_CONNECT": "Closing NEG, then POS; waiting for the DCDC to take over the LV rail.",
    "OPEN_DISCHARGE_RELAY": "Waiting for the motor bus < 100 V, then pulsing the discharge relay open.",
    "MOTOR_PRECHARGE": "Motor precharge closed: waiting ≥15 s and motor bus ≥ 85 % of MST's pack voltage (timeout 18 s).",
    "MPPT_PRECHARGE": "MPPT precharge closed: waiting ≥15 s and MPPT bus ≥ 85 % of pack voltage (timeout 18 s).",
    "CLOSE_LLIM": "Closing LLIM (motor contactor), then opening the motor precharge.",
    "CLOSE_HLIM": "Closing HLIM (array contactor), opening MPPT precharge, enabling MPPTs.",
    "LV_POWERUP": "Sending 0x323 to DIST every 500 ms; waiting ≤3 s for DIST's 0x3A2 acknowledge.",
    "MONITORING": "Running. Watching heartbeats (TEL, DIST, MST every ≤3 s), MST health, DCDC temperature.",
    "FAULT": "Latched fault: all contactors open, FAULT LED blinking. Power-cycle (startup switch) to clear. See CAN 0x321 for which fault.",
    "off": "No power (startup switch off?).",
}
