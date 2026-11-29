// Pure display renderers for st7565 (128x64 monochrome LCD) and hex2 (2x 7-segment).

const SVG_NS = "http://www.w3.org/2000/svg";

// Map layout LED color names to [onColor, glowColor, offColor].
const LED_PALETTE = {
  red:   ["#ef4444", "#ff4d4d", "#3a1616"],
  amber: ["#f59e0b", "#fbbf24", "#3a2910"],
  green: ["#22c55e", "#4ade80", "#12351e"],
  blue:  ["#3b82f6", "#60a5fa", "#142642"],
  white: ["#f1f5f9", "#ffffff", "#2e3640"],
};

export function getLedPalette(colorName) {
  const key = (colorName || "green").toLowerCase();
  return LED_PALETTE[key] || [colorName, colorName, "#252c34"];
}

// Decode base64 into Uint8Array safely.
function decodeBase64(b64) {
  if (!b64 || typeof b64 !== "string") return null;
  try {
    const bin = atob(b64);
    const out = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
    return out;
  } catch {
    return null;
  }
}

/**
 * Draw a 128x64 ST7565 monochrome LCD framebuffer onto a <canvas>.
 * Protocol: base64 of 1024 bytes; page p (0..7), col c (0..127) = byte p*128 + c,
 * bit b (0..7) = pixel row p*8 + b (LSB top). 1 = dark pixel.
 */
export function renderSt7565(canvas, base64Data, powered = true) {
  if (!canvas) return;
  if (canvas.width !== 128 || canvas.height !== 64) {
    canvas.width = 128;
    canvas.height = 64;
  }
  const ctx = canvas.getContext("2d");
  if (!ctx) return;

  if (!powered) {
    ctx.fillStyle = "#1c241e";
    ctx.fillRect(0, 0, 128, 64);
    return;
  }

  const bytes = decodeBase64(base64Data);
  const img = ctx.createImageData(128, 64);
  const data = img.data;

  // Classic transflective green-grey LCD backlight palette
  const bgR = 148, bgG = 178, bgB = 138;
  const fgR = 20,  fgG = 34,  fgB = 22;

  for (let p = 0; p < 8; p++) {
    const pageOffset = p * 128;
    for (let c = 0; c < 128; c++) {
      const byte = bytes && pageOffset + c < bytes.length ? bytes[pageOffset + c] : 0;
      for (let b = 0; b < 8; b++) {
        const y = p * 8 + b;
        const idx = (y * 128 + c) * 4;
        const on = (byte >> b) & 1;
        data[idx]     = on ? fgR : bgR;
        data[idx + 1] = on ? fgG : bgG;
        data[idx + 2] = on ? fgB : bgB;
        data[idx + 3] = 255;
      }
    }
  }
  ctx.putImageData(img, 0, 0);
}

// 7-segment bitmask: bit 0=a (top), 1=b (TR), 2=c (BR), 3=d (bot), 4=e (BL), 5=f (TL), 6=g (mid)
const SEG_MAP = {
  "0": 0b0111111,
  "1": 0b0000110,
  "2": 0b1011011,
  "3": 0b1001111,
  "4": 0b1100110,
  "5": 0b1101101,
  "6": 0b1111101,
  "7": 0b0000111,
  "8": 0b1111111,
  "9": 0b1101111,
  "A": 0b1110111,
  "B": 0b1111100,
  "C": 0b0111001,
  "D": 0b1011110,
  "E": 0b1111001,
  "F": 0b1110001,
  "H": 0b1110110,
  "I": 0b0000110,
  "L": 0b0111000,
  "N": 0b1010100,
  "O": 0b1011100,
  "P": 0b1110011,
  "R": 0b1010000,
  "S": 0b1101101,
  "T": 0b1111000,
  "U": 0b0111110,
  "-": 0b1000000,
  "_": 0b0001000,
  " ": 0b0000000,
  "":  0b0000000,
};

// Segment polygon points in a 22x36 digit coordinate box.
const SEG_POLYS = [
  "4,2 18,2 16,5 6,5",          // a (top)
  "19,3 20,16 17,15 16,6",      // b (top-right)
  "20,20 19,33 16,30 17,21",    // c (bottom-right)
  "6,31 16,31 18,34 4,34",      // d (bottom)
  "2,20 5,21 6,30 3,33",        // e (bottom-left)
  "3,3 6,6 5,15 2,16",          // f (top-left)
  "4,18 6,16 16,16 18,18 16,20 6,20", // g (middle)
];

/**
 * Create a self-contained SVG element rendering 2 red 7-segment digits.
 * Returns { el, segs: [Polygon[7], Polygon[7]] }.
 */
export function createHex2Widget(width, height) {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", "0 0 54 42");
  if (width != null) svg.setAttribute("width", String(width));
  if (height != null) svg.setAttribute("height", String(height));
  svg.style.display = "block";

  const bg = document.createElementNS(SVG_NS, "rect");
  bg.setAttribute("x", "0");
  bg.setAttribute("y", "0");
  bg.setAttribute("width", "54");
  bg.setAttribute("height", "42");
  bg.setAttribute("rx", "3");
  bg.setAttribute("fill", "#100808");
  bg.setAttribute("stroke", "#3d2222");
  bg.setAttribute("stroke-width", "1");
  svg.appendChild(bg);

  const segs = [[], []];
  const offsets = [3, 29];
  for (let d = 0; d < 2; d++) {
    const g = document.createElementNS(SVG_NS, "g");
    g.setAttribute("transform", `translate(${offsets[d]}, 3)`);
    for (let s = 0; s < 7; s++) {
      const poly = document.createElementNS(SVG_NS, "polygon");
      poly.setAttribute("points", SEG_POLYS[s]);
      poly.setAttribute("fill", "#2c1111");
      g.appendChild(poly);
      segs[d].push(poly);
    }
    svg.appendChild(g);
  }

  return { el: svg, segs };
}

export function updateHex2Widget(widget, value, powered = true) {
  if (!widget) return;
  const pair = Array.isArray(value) ? value : ["", ""];
  for (let d = 0; d < 2; d++) {
    const ch = powered && pair[d] != null ? String(pair[d]).trim().toUpperCase().slice(0, 1) : "";
    const mask = powered ? (SEG_MAP[ch] ?? 0) : 0;
    for (let s = 0; s < 7; s++) {
      const on = (mask >> s) & 1;
      const poly = widget.segs[d][s];
      poly.setAttribute("fill", on ? "#ff2a2a" : "#261010");
    }
  }
}
