// Mock backend for ?mock=1 mode: hard-coded copy of emulator/layout.py + synthetic timers.

function C(id, side, pos, label = null) {
  return { id, label: label || id, side, pos };
}

const MOCK_LAYOUT = {
  type: "layout",
  table: { w: 300, h: 180 },
  boards: ["dist", "hvc", "mst", "drd", "str", "tel", "mdi"],
  can_ids: {
    "0x101": "BmsStatus",
    "0x102": "BmsCellStats",
    "0x201": "HvcState",
    "0x210": "DistPower",
    "0x300": "StrButtons",
    "0x401": "MotorCommand",
    "0x402": "MotorFeedback",
    "0x600": "MpptAStatus",
    "0x610": "MpptBStatus",
  },
  devices: [
    // battery box (left)
    { id: "PACK", label: "Battery pack (32S13P)", kind: "enclosure", x: 4, y: 40, w: 96, h: 104,
      desc: "Everything inside the battery box. MST/HVC/slaveboards live here." },
    { id: "MST", label: "MST (BMS master)", kind: "board", board: "mst", x: 8, y: 46, w: 40, h: 26,
      connectors: [], leds: [{ id: "LED_OUT", label: "LED", color: "red" }],
      controls: [{ id: "BALANCE_EN", label: "Balance enable", type: "toggle" },
                 { id: "SCRUTINEERING_EN", label: "Scrutineering", type: "toggle" }],
      readouts: [{ id: "FAULT_OUT", label: "FAULT_OUT", unit: "" },
                 { id: "LLIM_DIS", label: "LLIM_DIS", unit: "" },
                 { id: "HLIM_DIS", label: "HLIM_DIS", unit: "" },
                 { id: "CONTACTOR_DIS", label: "CONT_DIS", unit: "" }] },
    { id: "SLAVES", label: "Slaveboards (2x ADBMS1818)", kind: "device", x: 8, y: 76, w: 40, h: 22,
      controls: [{ id: "isospi_ok", label: "isoSPI link", type: "toggle", default: true }],
      readouts: [{ id: "vmin", label: "Vmin", unit: "mV" }, { id: "vmax", label: "Vmax", unit: "mV" },
                 { id: "tmax", label: "Tmax", unit: "°C" }] },
    { id: "HVC", label: "HVC (HV controller)", kind: "board", board: "hvc", x: 54, y: 46, w: 42, h: 40,
      leds: [{ id: "ESTOP_LED", label: "ESTOP", color: "red" },
             { id: "FAULT_LED", label: "FAULT", color: "red" },
             { id: "SUPP_LOW_LED", label: "SUPP LOW", color: "amber" },
             { id: "DEBUG_LED", label: "DBG", color: "green" }],
      readouts: [{ id: "state", label: "FSM", unit: "" }],
      controls: [{ id: "IMD_FAULT", label: "IMD insulation fault", type: "toggle" }] },
    { id: "CONTACTORS", label: "Contactors & precharge", kind: "device", x: 54, y: 90, w: 42, h: 50,
      leds: [{ id: "NEG", label: "NEG", color: "blue" }, { id: "POS", label: "POS", color: "blue" },
             { id: "MOTOR_PC", label: "Motor PC", color: "amber" }, { id: "LLIM", label: "LLIM", color: "blue" },
             { id: "MPPT_PC", label: "MPPT PC", color: "amber" }, { id: "HLIM", label: "HLIM", color: "blue" },
             { id: "DISCHARGE", label: "Discharge rly", color: "red" }, { id: "FAN", label: "Fans", color: "green" }],
      readouts: [{ id: "v_pack", label: "Pack", unit: "V" }, { id: "v_motor", label: "Motor bus", unit: "V" },
                 { id: "v_mppt", label: "MPPT bus", unit: "V" }, { id: "i_pack", label: "Pack I", unit: "A" },
                 { id: "soc", label: "SoC", unit: "%" }] },
    { id: "SUPP_BATT", label: "Supp battery (in pack)", kind: "device", x: 8, y: 102, w: 40, h: 18,
      controls: [{ id: "v", label: "Supp V", type: "slider", min: 9.0, max: 14.6, step: 0.1, unit: "V", default: 13.2 }],
      readouts: [{ id: "src", label: "LV from", unit: "" }] },
    { id: "JCT", label: "JCT (pack junction)", kind: "device", x: 8, y: 124, w: 40, h: 16,
      connectors: [C("J2.5", "e", 0.3, "J2.5 DIST"), C("J2.4", "n", 0.5, "J2.4 MPPT"), C("J2.7", "e", 0.8, "J2.7 ESTOP")] },
    { id: "HV_ANDERSONS", label: "HV Andersons", kind: "device", x: 100, y: 128, w: 20, h: 14,
      connectors: [C("MOTOR", "s", 0.3, "MOTOR"), C("ARR", "n", 0.7, "ARR")] },

    // DIST + driver controls (middle)
    { id: "DIST", label: "DIST (LV distribution)", kind: "board", board: "dist", x: 128, y: 70, w: 40, h: 46,
      connectors: [C("J2.1", "w", 0.6, "J2.1 JCT"), C("J6.12", "w", 0.85, "J6.12 ESTOP"), C("J6.1", "e", 0.15, "J6.1 DRD"),
                   C("J6.7", "e", 0.3, "J6.7 FLT"), C("J6.3", "s", 0.3, "J6.3 MDI"), C("J6.5", "e", 0.75, "J6.5 TEL"),
                   C("J6.10", "n", 0.2, "J6.10 STARTUP"), C("J6.11", "n", 0.5, "J6.11 ESTOP"), C("J6.8", "n", 0.8, "J6.8 SUPP")],
      leds: [{ id: "DEBUG", label: "STATUS", color: "green" },
             { id: "RAIL_DRD", label: "DRD rail", color: "green" }, { id: "RAIL_MDI", label: "MDI rail", color: "green" },
             { id: "RAIL_TEL", label: "TEL rail", color: "green" }],
      readouts: [{ id: "state", label: "FSM", unit: "" }],
      controls: [{ id: "FUSE_TRIP_DRD", label: "Trip DRD eFuse", type: "button" },
                 { id: "FUSE_TRIP_MDI", label: "Trip MDI eFuse", type: "button" }] },
    { id: "STARTUP_SWITCH", label: "Startup switch", kind: "control", x: 124, y: 40, w: 18, h: 14,
      connectors: [C("OUT", "s", 0.5)],
      controls: [{ id: "pos", label: "Startup", type: "select", options: ["OFF", "ON"], default: "ON" }] },
    { id: "DRIVER_ESTOP", label: "Driver E-stop", kind: "control", x: 146, y: 40, w: 16, h: 14,
      connectors: [C("OUT", "s", 0.5)], controls: [{ id: "pressed", label: "PRESS", type: "toggle" }] },
    { id: "EXTERNAL_ESTOP", label: "Canopy E-stop", kind: "control", x: 104, y: 100, w: 16, h: 14,
      connectors: [C("OUT", "e", 0.5)], controls: [{ id: "pressed", label: "PRESS", type: "toggle" }] },
    { id: "SUPP_PCB", label: "SUPP PCB (horn)", kind: "device", x: 168, y: 30, w: 26, h: 18,
      connectors: [C("DIST", "s", 0.3), C("HORN_EN", "e", 0.5), C("12V_SUPP", "n", 0.3), C("HORN", "n", 0.8)] },
    { id: "HORN_SUPP", label: "Horn aux battery", kind: "device", x: 168, y: 6, w: 18, h: 14,
      connectors: [C("POWER", "s", 0.5)], readouts: [{ id: "v", label: "", unit: "V" }] },
    { id: "HORN", label: "Horn", kind: "device", x: 192, y: 6, w: 14, h: 14,
      connectors: [C("OUT", "s", 0.5)], leds: [{ id: "sound", label: "HONK", color: "amber" }] },

    // PAS boards (right)
    { id: "DRD", label: "DRD (dashboard)", kind: "board", board: "drd", x: 200, y: 56, w: 56, h: 56,
      connectors: [C("J1.1", "w", 0.15, "J1.1 PWR/CAN"), C("J1.3", "w", 0.3, "J1.3 FLT"), C("J1.8", "e", 0.5, "J1.8 STR"),
                   C("J1.9", "s", 0.2, "J1.9 ACCEL"), C("J1.6", "s", 0.4, "J1.6 BRAKE"), C("J1.4", "n", 0.3, "J1.4 F/S LTS"),
                   C("J1.5", "n", 0.7, "J1.5 BRK/CANOPY"), C("J1.7", "s", 0.85, "J1.7 CAM"), C("J7", "s", 0.65, "J7 RADIO")],
      displays: [{ id: "lcd", type: "st7565" }],
      leds: [{ id: "ESTOP", label: "BPS/ESTOP", color: "red" }, { id: "FLT_MCU", label: "MOTOR FLT", color: "red" },
             { id: "BMS_FLT", label: "BMS FLT", color: "red" },
             { id: "LTS_OUT", label: "◀ LTS", color: "amber" }, { id: "RTS_OUT", label: "RTS ▶", color: "amber" },
             { id: "BRK_OUT", label: "BRK", color: "red" }, { id: "DEBUG_LEDA1", label: "HB", color: "green" }],
      controls: [{ id: "HAZARD", label: "Hazards", type: "toggle" },
                 { id: "ECO", label: "Eco / Power", type: "select", options: ["ECO", "POWER"], default: "ECO" },
                 { id: "NEXT", label: "Drive ▶ (next)", type: "button" },
                 { id: "PREV", label: "◀ Drive (prev)", type: "button" }],
      readouts: [{ id: "drive_state", label: "Drive", unit: "" }] },
    { id: "STR", label: "STR (steering wheel)", kind: "board", board: "str", x: 262, y: 56, w: 34, h: 56,
      connectors: [C("J1.1", "w", 0.5, "J1.1")],
      displays: [{ id: "hex", type: "hex2" }],
      leds: [{ id: "DEBUG_LED", label: "HB", color: "green" }],
      controls: [{ id: "LTS", label: "Left signal", type: "toggle" }, { id: "RTS", label: "Right signal", type: "toggle" },
                 { id: "HORN", label: "Horn", type: "button" }, { id: "REGEN", label: "Regen", type: "toggle" },
                 { id: "PTT", label: "Push to talk", type: "button" }, { id: "NEXT_PAGE", label: "Next page", type: "button" },
                 { id: "CRUISE", label: "Cruise", type: "button" }, { id: "CRUISE_INC", label: "Cruise +", type: "button" },
                 { id: "CRUISE_DEC", label: "Cruise −", type: "button" }] },
    { id: "TEL", label: "TEL (telemetry)", kind: "board", board: "tel", x: 200, y: 122, w: 44, h: 34,
      connectors: [C("J1.1", "w", 0.3, "J1.1 PWR/CAN"), C("J1.2", "s", 0.3, "J1.2 MEM"), C("J1.4", "s", 0.7, "J1.4 USB-PD"),
                   C("GPS", "e", 0.3, "GPS ant")],
      leds: [{ id: "DEBUG_LED_1", label: "HB", color: "green" }],
      controls: [{ id: "LINK", label: "Link", type: "select", options: ["RADIO", "CELLULAR"], default: "RADIO" },
                 { id: "IMU_PRESENT", label: "IMU fitted", type: "toggle", default: true },
                 { id: "GPS_FIX", label: "GPS sky view", type: "toggle", default: true }],
      readouts: [{ id: "link_frames", label: "Frames out", unit: "" }] },
    { id: "MEM", label: "Kvaser Memorator", kind: "device", x: 200, y: 162, w: 26, h: 14,
      connectors: [C("DB9", "n", 0.5)], readouts: [{ id: "logged", label: "Logged", unit: "frames" }] },
    { id: "PIT", label: "Pit (SunLink)", kind: "device", x: 250, y: 132, w: 46, h: 24,
      readouts: [{ id: "rx", label: "Frames rx", unit: "" }, { id: "last", label: "Last", unit: "" }] },
    { id: "GPS_ANTENNA", label: "GPS antenna", kind: "device", x: 252, y: 118, w: 18, h: 10,
      connectors: [C("OUT", "w", 0.5)] },

    // driver inputs & lights
    { id: "PEDAL_SENSOR", label: "Accel pedal", kind: "control", x: 200, y: 4, w: 22, h: 22,
      connectors: [C("OUT", "s", 0.5)],
      controls: [{ id: "pos", label: "Throttle", type: "slider", min: 0, max: 100, step: 1, unit: "%", default: 28 }] },
    { id: "BRAKE_SENSOR", label: "Brake pedal", kind: "control", x: 226, y: 4, w: 18, h: 22,
      connectors: [C("OUT", "s", 0.5)], controls: [{ id: "pressed", label: "Brake", type: "toggle" }] },
    { id: "LIGHTS_FRONT", label: "Front/side truflexes", kind: "device", x: 250, y: 4, w: 46, h: 22,
      connectors: [C("IN", "s", 0.3)],
      leds: [{ id: "FL", label: "F-L", color: "amber" }, { id: "SL", label: "S-L", color: "amber" },
             { id: "FR", label: "F-R", color: "amber" }, { id: "SR", label: "S-R", color: "amber" }] },
    { id: "LIGHTS_REAR", label: "Rear + canopy lights", kind: "device", x: 250, y: 30, w: 46, h: 20,
      connectors: [C("IN", "s", 0.5)],
      leds: [{ id: "BL", label: "B-L", color: "red" }, { id: "BR", label: "B-R", color: "red" },
             { id: "CANOPY_BRK", label: "Canopy BRK", color: "red" }, { id: "CANOPY_FLT", label: "Canopy FLT", color: "white" }] },

    // drivetrain (bottom)
    { id: "MDI", label: "MDI (motor interface)", kind: "board", board: "mdi", x: 128, y: 128, w: 40, h: 30,
      connectors: [C("J0.1", "n", 0.3, "J0.1 PWR/CAN"), C("J5.1", "s", 0.3, "J5.1 MC"), C("J5.2", "e", 0.3, "J5.2 MC_EN"),
                   C("RTD", "s", 0.75, "RTD")],
      leds: [{ id: "FWD_LED", label: "FWD", color: "green" }, { id: "REV_LED", label: "REV", color: "amber" },
             { id: "ECO_LED", label: "ECO", color: "green" }, { id: "REGEN_LED", label: "REGEN", color: "blue" },
             { id: "RTD_LED", label: "RTD", color: "red" }, { id: "DEBUG_LED", label: "HB", color: "green" }],
      readouts: [{ id: "accel_v", label: "ACCEL out", unit: "V" }, { id: "regen_v", label: "REGEN out", unit: "V" }] },
    { id: "MC_ENABLE", label: "MC enable", kind: "control", x: 172, y: 132, w: 18, h: 12,
      connectors: [C("OUT", "w", 0.5)], controls: [{ id: "on", label: "MC on", type: "toggle", default: true }] },
    { id: "MOTOR_CONTROLLER", label: "Mitsuba M2096 controller", kind: "device", x: 100, y: 150, w: 44, h: 26,
      connectors: [C("37POS", "n", 0.7, "37-pos"), C("HV", "w", 0.3, "HV in"), C("PHASES", "e", 0.5, "A/B/C")],
      readouts: [{ id: "state", label: "", unit: "" }, { id: "i_bus", label: "Bus I", unit: "A" },
                 { id: "fet_t", label: "FET", unit: "°C" }] },
    { id: "MOTOR", label: "Motor M2096-DIII", kind: "device", x: 150, y: 160, w: 34, h: 18,
      connectors: [C("PHASES", "w", 0.5, "A/B/C"), C("RTD", "n", 0.7, "RTD")],
      controls: [{ id: "grade", label: "Road grade", type: "slider", min: -8, max: 8, step: 0.5, unit: "%", default: 0 }],
      readouts: [{ id: "speed", label: "Speed", unit: "km/h" }, { id: "rpm", label: "", unit: "rpm" },
                 { id: "temp", label: "Winding", unit: "°C" }] },

    // arrays (top left)
    { id: "MPPTS", label: "MPPT A–D (Elmar)", kind: "device", x: 8, y: 6, w: 80, h: 26,
      connectors: [C("CAN_IN", "s", 0.1, "12V/CAN"), C("BAT", "e", 0.6, "BAT")],
      controls: [{ id: "sun", label: "Irradiance", type: "slider", min: 0, max: 1000, step: 10, unit: "W/m²", default: 800 }],
      readouts: [{ id: "p_total", label: "Array P", unit: "W" }] },
  ],
  cables: [
    { id: "JCT-DIST", a: "JCT.J2.5", b: "DIST.J2.1", kind: "power_can", label: "JCT↔DIST trunk (12V, CAN, supp)" },
    { id: "ESTOP-LOOP", a: "JCT.J2.7", b: "DIST.J6.12", kind: "signal", label: "ESTOP loop" },
    { id: "EXT-ESTOP", a: "EXTERNAL_ESTOP.OUT", b: "DIST.J6.12", kind: "signal", label: "Canopy E-stop" },
    { id: "JCT-MPPT", a: "JCT.J2.4", b: "MPPTS.CAN_IN", kind: "power_can", label: "MPPT 12V + CAN chain" },
    { id: "HV-ARRAY", a: "HV_ANDERSONS.ARR", b: "MPPTS.BAT", kind: "hv", label: "Array HV (ARR+/-)" },
    { id: "HV-MOTOR", a: "HV_ANDERSONS.MOTOR", b: "MOTOR_CONTROLLER.HV", kind: "hv", label: "Motor HV (MOTOR+/-)" },
    { id: "MOTOR-PHASES", a: "MOTOR_CONTROLLER.PHASES", b: "MOTOR.PHASES", kind: "hv", label: "Phases A/B/C + hall" },
    { id: "DIST-DRD", a: "DIST.J6.1", b: "DRD.J1.1", kind: "power_can", label: "DIST→DRD power + CAN" },
    { id: "DIST-DRD-FAULT", a: "DIST.J6.7", b: "DRD.J1.3", kind: "signal", label: "BMS fault → DRD" },
    { id: "DIST-MDI", a: "DIST.J6.3", b: "MDI.J0.1", kind: "power_can", label: "DIST→MDI power + CAN" },
    { id: "DIST-TEL", a: "DIST.J6.5", b: "TEL.J1.1", kind: "power_can", label: "DIST→TEL power + CAN" },
    { id: "DIST-STARTUP", a: "DIST.J6.10", b: "STARTUP_SWITCH.OUT", kind: "signal", label: "Startup switch" },
    { id: "DIST-DRIVER_ESTOP", a: "DIST.J6.11", b: "DRIVER_ESTOP.OUT", kind: "signal", label: "Driver E-stop" },
    { id: "DIST-SUPP", a: "DIST.J6.8", b: "SUPP_PCB.DIST", kind: "power", label: "DIST↔SUPP" },
    { id: "HORN_SUPP-SUPP", a: "HORN_SUPP.POWER", b: "SUPP_PCB.12V_SUPP", kind: "power", label: "Horn aux battery" },
    { id: "SUPP-HORN", a: "SUPP_PCB.HORN", b: "HORN.OUT", kind: "power", label: "Horn" },
    { id: "SUPP-STR", a: "SUPP_PCB.HORN_EN", b: "STR.J1.1", kind: "signal", label: "Horn enable (STR)" },
    { id: "DRD-STR", a: "DRD.J1.8", b: "STR.J1.1", kind: "power_can", label: "DRD↔STR quick-connect" },
    { id: "DRD-ACCEL", a: "DRD.J1.9", b: "PEDAL_SENSOR.OUT", kind: "signal", label: "Accel pedal" },
    { id: "DRD-BRAKE", a: "DRD.J1.6", b: "BRAKE_SENSOR.OUT", kind: "signal", label: "Brake switch" },
    { id: "DRD-FRONT-LIGHTS", a: "DRD.J1.4", b: "LIGHTS_FRONT.IN", kind: "signal", label: "Front/side lights" },
    { id: "DRD-REAR-LIGHTS", a: "DRD.J1.5", b: "LIGHTS_REAR.IN", kind: "signal", label: "Rear/canopy lights" },
    { id: "MDI-MC", a: "MDI.J5.1", b: "MOTOR_CONTROLLER.37POS", kind: "signal", label: "MDI→MC 37-pos" },
    { id: "MDI-MC_ENABLE", a: "MC_ENABLE.OUT", b: "MDI.J5.2", kind: "signal", label: "MC enable" },
    { id: "MOTOR-RTD", a: "MOTOR.RTD", b: "MDI.RTD", kind: "signal", label: "Motor RTD (PT1000)" },
    { id: "TEL-MEM", a: "TEL.J1.2", b: "MEM.DB9", kind: "power_can", label: "TEL→Memorator" },
    { id: "TEL-GPS-ANT", a: "GPS_ANTENNA.OUT", b: "TEL.GPS", kind: "rf", label: "GPS antenna" },
  ],
};

// Compact 5x7 font subset for mock ST7565 LCD rendering (column-major, 5 bytes/char, LSB top).
const FONT5X7 = {
  " ": [0x00, 0x00, 0x00, 0x00, 0x00],
  "-": [0x08, 0x08, 0x08, 0x08, 0x08],
  ".": [0x00, 0x60, 0x60, 0x00, 0x00],
  ":": [0x00, 0x36, 0x36, 0x00, 0x00],
  "%": [0x23, 0x13, 0x08, 0x64, 0x62],
  "/": [0x20, 0x10, 0x08, 0x04, 0x02],
  "0": [0x3e, 0x51, 0x49, 0x45, 0x3e],
  "1": [0x00, 0x42, 0x7f, 0x40, 0x00],
  "2": [0x42, 0x61, 0x51, 0x49, 0x46],
  "3": [0x21, 0x41, 0x45, 0x4b, 0x31],
  "4": [0x18, 0x14, 0x12, 0x7f, 0x10],
  "5": [0x27, 0x45, 0x45, 0x45, 0x39],
  "6": [0x3c, 0x4a, 0x49, 0x49, 0x30],
  "7": [0x01, 0x71, 0x09, 0x05, 0x03],
  "8": [0x36, 0x49, 0x49, 0x49, 0x36],
  "9": [0x06, 0x49, 0x49, 0x29, 0x1e],
  "A": [0x7e, 0x11, 0x11, 0x11, 0x7e],
  "B": [0x7f, 0x49, 0x49, 0x49, 0x36],
  "C": [0x3e, 0x41, 0x41, 0x41, 0x22],
  "D": [0x7f, 0x41, 0x41, 0x22, 0x1c],
  "E": [0x7f, 0x49, 0x49, 0x49, 0x41],
  "F": [0x7f, 0x09, 0x09, 0x09, 0x01],
  "G": [0x3e, 0x41, 0x49, 0x49, 0x7a],
  "H": [0x7f, 0x08, 0x08, 0x08, 0x7f],
  "I": [0x00, 0x41, 0x7f, 0x41, 0x00],
  "K": [0x7f, 0x08, 0x14, 0x22, 0x41],
  "L": [0x7f, 0x40, 0x40, 0x40, 0x40],
  "M": [0x7f, 0x02, 0x0c, 0x02, 0x7f],
  "N": [0x7f, 0x04, 0x08, 0x10, 0x7f],
  "O": [0x3e, 0x41, 0x41, 0x41, 0x3e],
  "P": [0x7f, 0x09, 0x09, 0x09, 0x06],
  "R": [0x7f, 0x09, 0x19, 0x29, 0x46],
  "S": [0x46, 0x49, 0x49, 0x49, 0x31],
  "T": [0x01, 0x01, 0x7f, 0x01, 0x01],
  "U": [0x3f, 0x40, 0x40, 0x40, 0x3f],
  "V": [0x1f, 0x20, 0x40, 0x20, 0x1f],
  "W": [0x3f, 0x40, 0x38, 0x40, 0x3f],
};

function makeFakeLcdBase64(speedKmh, soc, vPack, driveState, tick) {
  const buf = new Uint8Array(1024);
  const drawText = (page, col, str) => {
    let x = col;
    for (const ch of str.toUpperCase()) {
      const glyph = FONT5X7[ch] || FONT5X7[" "];
      for (let i = 0; i < 5 && x < 128; i++, x++) {
        buf[page * 128 + x] = glyph[i];
      }
      x++;
    }
  };
  // Top border & header
  for (let c = 0; c < 128; c++) buf[c] = 0x01;
  drawText(1, 4, `SPD ${String(Math.round(speedKmh)).padStart(2, "0")} KMH   ${driveState}`);
  drawText(3, 4, `PACK ${vPack.toFixed(1)}V  SOC ${Math.round(soc)}%`);
  // Animated power bar on page 5
  const barLen = Math.min(120, Math.max(4, Math.round((speedKmh / 90) * 120)));
  for (let c = 4; c < 124; c++) {
    buf[5 * 128 + c] = (c === 4 || c === 123) ? 0x7e : (c - 4 < barLen ? 0x7e : 0x42);
  }
  // Animated heartbeat wave on page 7
  for (let c = 0; c < 128; c++) {
    const bit = Math.round(3.5 + 2.5 * Math.sin((c + tick * 4) * 0.14));
    buf[7 * 128 + c] = 1 << Math.max(0, Math.min(7, bit));
  }

  let bin = "";
  for (let i = 0; i < buf.length; i++) bin += String.fromCharCode(buf[i]);
  return btoa(bin);
}

function toHexBytes(arr) {
  return arr.map(b => (b & 0xff).toString(16).padStart(2, "0")).join("");
}

export function startMockBackend(onMessage) {
  let simMs = 12000;
  let running = true;
  let tick = 0;
  let telFrames = 142;
  let memLogged = 8420;

  const ctrlState = {
    "MST.BALANCE_EN": false,
    "MST.SCRUTINEERING_EN": false,
    "SLAVES.isospi_ok": true,
    "HVC.IMD_FAULT": false,
    "SUPP_BATT.v": 13.2,
    "STARTUP_SWITCH.pos": "ON",
    "DRIVER_ESTOP.pressed": false,
    "EXTERNAL_ESTOP.pressed": false,
    "DRD.HAZARD": false,
    "DRD.ECO": "ECO",
    "STR.LTS": false,
    "STR.RTS": false,
    "STR.REGEN": false,
    "STR.HORN": false,
    "TEL.LINK": "RADIO",
    "TEL.IMU_PRESENT": true,
    "TEL.GPS_FIX": true,
    "PEDAL_SENSOR.pos": 28,
    "BRAKE_SENSOR.pressed": false,
    "MC_ENABLE.on": true,
    "MOTOR.grade": 0,
    "MPPTS.sun": 800,
  };

  const cables = {};
  for (const c of MOCK_LAYOUT.cables) cables[c.id] = true;

  const nowSec = Math.floor(Date.now() / 1000);
  const boards = {
    dist: { powered: true, uptime_ms: 12000, boots: 1, pc: "dist_fsm_tick", elf: "dist.elf", elf_mtime: nowSec - 1800, fw_changed: false, flashing: false },
    hvc:  { powered: true, uptime_ms: 11800, boots: 1, pc: "hvc_monitor_task", elf: "hvc.elf", elf_mtime: nowSec - 2400, fw_changed: false, flashing: false },
    mst:  { powered: true, uptime_ms: 11900, boots: 1, pc: "bms_poll_slaves", elf: "mst.elf", elf_mtime: nowSec - 3600, fw_changed: false, flashing: false },
    drd:  { powered: true, uptime_ms: 11500, boots: 1, pc: "prvIdleTask", elf: "drd.elf", elf_mtime: nowSec - 30, fw_changed: true, flashing: false },
    str:  { powered: true, uptime_ms: 11400, boots: 1, pc: "str_scan_keys", elf: "str.elf", elf_mtime: nowSec - 7200, fw_changed: false, flashing: false },
    tel:  { powered: true, uptime_ms: 11200, boots: 1, pc: "tel_tx_loop", elf: "tel.elf", elf_mtime: nowSec - 5400, fw_changed: false, flashing: false },
    mdi:  { powered: true, uptime_ms: 11300, boots: 1, pc: "mdi_dac_update", elf: "mdi.elf", elf_mtime: nowSec - 4000, fw_changed: false, flashing: false },
  };

  // Emit layout immediately
  setTimeout(() => onMessage(MOCK_LAYOUT), 0);

  // State timer (~10 Hz)
  const stateTimer = setInterval(() => {
    if (running) {
      simMs += 100;
      tick += 1;
      for (const b of Object.values(boards)) {
        if (b.powered) b.uptime_ms += 100;
      }
    }

    const estop = Boolean(ctrlState["DRIVER_ESTOP.pressed"] || ctrlState["EXTERNAL_ESTOP.pressed"]);
    const imdFault = Boolean(ctrlState["HVC.IMD_FAULT"]);
    const fault = estop || imdFault;
    const throttle = fault || ctrlState["BRAKE_SENSOR.pressed"] ? 0 : Number(ctrlState["PEDAL_SENSOR.pos"]);
    const speedKmh = Math.max(0, throttle * 0.88 - Number(ctrlState["MOTOR.grade"]) * 1.5);
    const rpm = Math.round(speedKmh * 11.2);
    const sun = Number(ctrlState["MPPTS.sun"]);
    const arrayW = Math.round(sun * 1.08);
    const hb = (tick % 10) < 5 ? 1 : 0;
    const blink = (tick % 8) < 4 ? 1 : 0;
    const ltsOn = (ctrlState["STR.LTS"] || ctrlState["DRD.HAZARD"]) ? blink : 0;
    const rtsOn = (ctrlState["STR.RTS"] || ctrlState["DRD.HAZARD"]) ? blink : 0;
    const brkOn = ctrlState["BRAKE_SENSOR.pressed"] ? 1 : 0;

    // Power gating from cables
    boards.drd.powered = cables["DIST-DRD"] && cables["JCT-DIST"];
    boards.str.powered = boards.drd.powered && cables["DRD-STR"];
    boards.mdi.powered = cables["DIST-MDI"] && cables["JCT-DIST"];
    boards.tel.powered = cables["DIST-TEL"] && cables["JCT-DIST"];
    boards.dist.powered = cables["JCT-DIST"];

    const spdStr = String(Math.min(99, Math.round(speedKmh))).padStart(2, "0");
    const driveState = fault ? "FAULT" : (ctrlState["DRD.ECO"] === "POWER" ? "PWR" : "FWD");

    const alerts = [];
    if (estop) alerts.push("HVC: FAULT (estop)");
    if (imdFault) alerts.push("HVC: IMD insulation fault");
    if (!cables["JCT-DIST"]) alerts.push("DIST: LV trunk unplugged");

    onMessage({
      type: "state",
      t: simMs,
      speed: running ? 0.98 + (Math.sin(tick * 0.2) * 0.02) : 0,
      running,
      values: {
        ...ctrlState,
        "MST.LED_OUT": fault ? 1 : 0,
        "MST.FAULT_OUT": fault ? "LOW" : "HIGH",
        "MST.LLIM_DIS": "OK",
        "MST.HLIM_DIS": "OK",
        "MST.CONTACTOR_DIS": fault ? "OPEN" : "OK",
        "SLAVES.vmin": 3842,
        "SLAVES.vmax": 3856,
        "SLAVES.tmax": 31.4,
        "HVC.ESTOP_LED": estop ? 1 : 0,
        "HVC.FAULT_LED": fault ? 1 : 0,
        "HVC.SUPP_LOW_LED": Number(ctrlState["SUPP_BATT.v"]) < 11.5 ? 1 : 0,
        "HVC.DEBUG_LED": hb,
        "HVC.state": fault ? "FAULT" : "MONITORING",
        "CONTACTORS.NEG": fault ? 0 : 1,
        "CONTACTORS.POS": fault ? 0 : 1,
        "CONTACTORS.MOTOR_PC": 0,
        "CONTACTORS.LLIM": fault ? 0 : 1,
        "CONTACTORS.MPPT_PC": 0,
        "CONTACTORS.HLIM": fault ? 0 : 1,
        "CONTACTORS.DISCHARGE": fault ? 1 : 0,
        "CONTACTORS.FAN": 1,
        "CONTACTORS.v_pack": 123.4,
        "CONTACTORS.v_motor": fault ? 0.2 : 123.1,
        "CONTACTORS.v_mppt": fault ? 0.1 : 123.3,
        "CONTACTORS.i_pack": Number(((throttle * 0.28) - (arrayW / 123.4)).toFixed(1)),
        "CONTACTORS.soc": 82.4,
        "SUPP_BATT.src": Number(ctrlState["SUPP_BATT.v"]) > 12.0 ? "DCDC" : "SUPP",
        "DIST.DEBUG": hb,
        "DIST.RAIL_DRD": boards.drd.powered ? 1 : 0,
        "DIST.RAIL_MDI": boards.mdi.powered ? 1 : 0,
        "DIST.RAIL_TEL": boards.tel.powered ? 1 : 0,
        "DIST.state": fault ? "SAFE" : "RUN",
        "HORN_SUPP.v": 12.8,
        "HORN.sound": ctrlState["STR.HORN"] ? 1 : 0,
        "DRD.lcd": makeFakeLcdBase64(speedKmh, 82.4, 123.4, driveState, tick),
        "DRD.ESTOP": estop ? 1 : 0,
        "DRD.FLT_MCU": 0,
        "DRD.BMS_FLT": fault ? 1 : 0,
        "DRD.LTS_OUT": ltsOn,
        "DRD.RTS_OUT": rtsOn,
        "DRD.BRK_OUT": brkOn,
        "DRD.DEBUG_LEDA1": hb,
        "DRD.drive_state": driveState,
        "STR.hex": fault ? ["-", "-"] : [spdStr[0], spdStr[1]],
        "STR.DEBUG_LED": hb,
        "TEL.DEBUG_LED_1": hb,
        "TEL.link_frames": telFrames,
        "MEM.logged": memLogged,
        "PIT.rx": telFrames,
        "PIT.last": "MotorFeedback",
        "LIGHTS_FRONT.FL": ltsOn,
        "LIGHTS_FRONT.SL": ltsOn,
        "LIGHTS_FRONT.FR": rtsOn,
        "LIGHTS_FRONT.SR": rtsOn,
        "LIGHTS_REAR.BL": brkOn,
        "LIGHTS_REAR.BR": brkOn,
        "LIGHTS_REAR.CANOPY_BRK": brkOn,
        "LIGHTS_REAR.CANOPY_FLT": fault ? blink : 0,
        "MDI.FWD_LED": fault ? 0 : 1,
        "MDI.REV_LED": 0,
        "MDI.ECO_LED": ctrlState["DRD.ECO"] === "ECO" ? 1 : 0,
        "MDI.REGEN_LED": ctrlState["STR.REGEN"] ? 1 : 0,
        "MDI.RTD_LED": 0,
        "MDI.DEBUG_LED": hb,
        "MDI.accel_v": Number((throttle * 0.045).toFixed(2)),
        "MDI.regen_v": ctrlState["STR.REGEN"] ? 1.8 : 0.0,
        "MOTOR_CONTROLLER.state": fault ? "IDLE" : "RUN",
        "MOTOR_CONTROLLER.i_bus": Number((throttle * 0.25).toFixed(1)),
        "MOTOR_CONTROLLER.fet_t": 38.2,
        "MOTOR.speed": Number(speedKmh.toFixed(1)),
        "MOTOR.rpm": rpm,
        "MOTOR.temp": 44.5,
        "MPPTS.p_total": arrayW,
      },
      boards,
      cables,
      alerts,
    });
  }, 100);

  // CAN frames timer (~6 Hz batched)
  const canTimer = setInterval(() => {
    if (!running) return;
    const throttle = Number(ctrlState["PEDAL_SENSOR.pos"]);
    const dac = Math.round(throttle * 35);
    const frames = [
      {
        t: simMs,
        id: 0x401,
        ext: false,
        data: toHexBytes([dac & 0xff, (dac >> 8) & 0xff, 0, 0, ctrlState["DRD.ECO"] === "ECO" ? 1 : 2]),
        src: "drd",
        name: "MotorCommand",
        signals: { ThrottleDAC: dac, Mode: ctrlState["DRD.ECO"] },
      },
      {
        t: simMs + 12,
        id: 0x101,
        ext: false,
        data: toHexBytes([0x04, 0xd2, 0x0f, 0x0a, 0x52, 0x00]),
        src: "mst",
        name: "BmsStatus",
        signals: { PackV: 123.4, Vmin_mV: 3842, SoC: 82.4 },
      },
      {
        t: simMs + 28,
        id: 0x600,
        ext: false,
        data: toHexBytes([0x03, 0x20, 0x00, 0x6c, 0x01, 0x45]),
        src: "MPPT_A",
        name: "MpptAStatus",
        signals: { PowerW: Math.round(Number(ctrlState["MPPTS.sun"]) * 0.27), TempC: 32.5 },
      },
    ];
    memLogged += frames.length;
    onMessage({ type: "can", frames });
  }, 180);

  // Logs & Telemetry timer
  let logStep = 0;
  const logTimer = setInterval(() => {
    if (!running) return;
    logStep++;
    if (logStep % 2 === 0) {
      telFrames++;
      onMessage({
        type: "log",
        source: "telemetry",
        text: `[${ctrlState["TEL.LINK"]}] RX #${telFrames} Pack=123.4V SoC=82.4% Spd=${Math.round(Number(ctrlState["PEDAL_SENSOR.pos"]) * 0.88)}km/h`,
      });
    } else if (logStep % 3 === 0) {
      onMessage({
        type: "log",
        source: "uart:mst",
        text: `BMS tick: vmin=3842mV vmax=3856mV tmax=31.4C isoSPI=${ctrlState["SLAVES.isospi_ok"] ? "OK" : "ERR"}`,
      });
    } else {
      onMessage({
        type: "log",
        source: "sim",
        text: `Heartbeat t=${(simMs / 1000).toFixed(1)}s speed=0.98x`,
      });
    }
  }, 900);

  function sendCommand(cmd) {
    console.log("[mock cmd]", cmd);
    if (!cmd || !cmd.cmd) return;
    if (cmd.cmd === "control") {
      ctrlState[cmd.id] = cmd.value;
    } else if (cmd.cmd === "cable") {
      cables[cmd.id] = Boolean(cmd.plugged);
      onMessage({ type: "log", source: "sim", text: `Cable ${cmd.id} ${cmd.plugged ? "plugged" : "unplugged"}` });
    } else if (cmd.cmd === "sim") {
      if (cmd.action === "pause") running = false;
      else if (cmd.action === "resume") running = true;
      else if (cmd.action === "restart") {
        simMs = 0;
        running = true;
        for (const b of Object.values(boards)) { b.uptime_ms = 0; b.boots += 1; }
        onMessage({ type: "log", source: "sim", text: "Simulation restarted" });
      }
    } else if (cmd.cmd === "reset" && boards[cmd.board]) {
      boards[cmd.board].uptime_ms = 0;
      boards[cmd.board].boots += 1;
      onMessage({ type: "log", source: "sim", text: `Reset board ${cmd.board}` });
    } else if (cmd.cmd === "flash" && boards[cmd.board]) {
      const b = boards[cmd.board];
      b.flashing = true;
      onMessage({ type: "log", source: `flash:${cmd.board}`, text: `Building ${cmd.board}.elf...` });
      setTimeout(() => {
        b.flashing = false;
        b.fw_changed = false;
        b.uptime_ms = 0;
        b.boots += 1;
        b.elf_mtime = Math.floor(Date.now() / 1000);
        onMessage({ type: "log", source: `flash:${cmd.board}`, text: `Flashed ${cmd.board}.elf OK, board reset.` });
      }, 1200);
    } else if (cmd.cmd === "can_send") {
      onMessage({
        type: "can",
        frames: [{
          t: simMs,
          id: cmd.id,
          ext: Boolean(cmd.ext),
          data: cmd.data || "",
          src: "UI",
          name: MOCK_LAYOUT.can_ids[`0x${cmd.id.toString(16)}`] || "",
          signals: {},
        }],
      });
    }
  }

  return {
    sendCommand,
    stop() {
      clearInterval(stateTimer);
      clearInterval(canTimer);
      clearInterval(logTimer);
    },
  };
}
