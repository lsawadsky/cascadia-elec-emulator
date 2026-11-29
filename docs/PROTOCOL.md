# UI ↔ server protocol

The web UI is a static page (`web/index.html`, `web/app.js`, `web/style.css`, no build step, no
framework, no CDN) served by `emulator/server.py`. It opens one WebSocket to `/ws`.

The UI is **generic**: it knows nothing about Cascadia. Everything it draws comes from the
`layout` message; everything that changes comes from `state` messages.

## Server → client

### `layout` (once, on connect)
```json
{"type": "layout",
 "table": {"w": 300, "h": 180},
 "devices": [ <device>, ... ],
 "cables":  [ {"id": "DIST-DRD", "a": "DIST.J6.1", "b": "DRD.J1.1", "kind": "power_can", "label": "..."}, ... ],
 "boards":  ["dist","hvc","mst","drd","str","tel","mdi"],
 "can_ids": {"0x401": "MotorCommand", ...}}
```
`<device>` = `{id, label, kind: board|device|control|enclosure, x, y, w, h, board?, desc?,
connectors?: [{id,label,side:n|s|e|w,pos:0..1}], leds?: [{id,label,color}],
controls?: [{id,label,type:button|toggle|slider|select, min?,max?,step?,unit?,options?,default?}],
displays?: [{id,type:st7565|hex2|text}], readouts?: [{id,label,unit}]}`.
See `emulator/layout.py` for the real list. Coordinates are table units (draw the table scaled to
fit the window; keep aspect ratio). `enclosure` devices are drawn behind the others (a box outline
with a label). A cable endpoint `"DIST.J6.1"` = device `DIST`, connector `J6.1`; its position is
on that device's edge (`side`, `pos` fraction along the side).

Cable kinds and colours: `power_can` (thick, dark grey with a green CAN stripe), `power` (red),
`signal` (thin blue), `hv` (thick orange), `rf` (dashed grey).

### `state` (~10 Hz)
```json
{"type": "state",
 "t": 12345.6,            // emulated time, ms
 "speed": 0.93,           // emulated seconds per wall second (show as "0.93× real time")
 "running": true,
 "values": {               // keyed "<device>.<id>" for leds (0..1), readouts (number|string),
   "HVC.FAULT_LED": 1,     // controls (current value, to sync widgets), displays (see below)
   "HVC.state": "MONITORING",
   "DRD.lcd": "<base64 of 1024 bytes>",    // st7565: page p (0..7), column c (0..127) = byte p*128+c,
                                           // bit b = pixel row p*8+b (LSB top). 1 = dark pixel.
   "STR.hex": ["4", "2"],                  // hex2: two characters to draw as 7-segment digits ("-" ok, "" = blank)
   "PEDAL_SENSOR.pos": 0, ...},
 "boards": {"drd": {"powered": true, "uptime_ms": 5000, "boots": 1, "pc": "prvIdleTask",
                    "elf": "drd.elf", "elf_mtime": 1764400000, "fw_changed": false, "flashing": false}, ...},
 "cables": {"DIST-DRD": true, ...},        // true = plugged
 "alerts": ["HVC: FAULT (estop)", ...]}    // short strings worth showing prominently
```
A board with `powered: false` is drawn dimmed (its LEDs off). `fw_changed: true` means the ELF on disk
is newer than what's flashed: show a highlighted "Flash" button.

### `can` (batched, up to ~20 Hz)
```json
{"type": "can", "frames": [{"t": 1234.5, "id": 1025, "ext": false, "data": "e803000001", "src": "drd",
   "name": "MotorCommand", "signals": {"ThrottleDAC": 1000, "Direction": "Forward"}}]}
```
`src` is the sending node (board name, or `MC`, `MPPT_A`, `UI`...).

### `log` (any time)
```json
{"type": "log", "source": "flash:drd" | "uart:mst" | "sim" | "telemetry", "text": "..."}
```

## Client → server
```json
{"cmd": "control", "id": "PEDAL_SENSOR.pos", "value": 35}     // slider/select/toggle value, or button: true on press, false on release
{"cmd": "cable", "id": "DIST-DRD", "plugged": false}
{"cmd": "flash", "board": "drd"}                               // rebuild from the firmware repo + load + reset
{"cmd": "reset", "board": "drd"}                               // press the board's reset (if powered)
{"cmd": "can_send", "id": 768, "ext": false, "data": "0102030405"}   // inject a frame like a USB-CAN dongle
{"cmd": "sim", "action": "pause" | "resume" | "restart", "unplugged": false}   // unplugged: restart with every cable out
```

## UI requirements
- Main view: the table (SVG). Devices as rounded boxes (boards: PCB green; devices: grey; controls:
  dark; enclosure: dashed outline). Label at top. Connectors as small squares on the edge with tiny labels.
- Cables as smooth curves between connector positions; unplugged = drawn faded/dashed with the
  plug ends pulled slightly apart. Click a cable to toggle. Hover shows its label.
- LEDs as small circles (glow when on, colour from layout), readouts as small `label: value unit` text.
- Controls: rendered inside/under the device box when space allows, or in a side panel when the
  device is selected (click device → side panel shows all its controls, LEDs, readouts, displays, and for
  boards: power/uptime/PC/firmware + Flash and Reset buttons). Buttons are momentary (send true on
  mousedown, false on mouseup/leave).
- DRD LCD (st7565) drawn on a canvas inside the DRD box (and larger in the side panel). STR hex2 drawn as
  two red 7-segment digits.
- Bottom panel with tabs: **CAN** (scrolling table: time, src, id hex, name, data hex, decoded signals;
  filter box by id/name/src; pause button; a "send frame" form), **Logs** (flash/build output, UART),
  **Telemetry** (frames the pit received).
- Top bar: emulated time, speed factor, pause/resume, restart, alerts.
- Must work in current Chrome/Firefox, plain ES modules, no external network requests.
