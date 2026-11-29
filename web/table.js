// Interactive SVG bench renderer for the emulator table.
import { getLedPalette, renderSt7565, createHex2Widget, updateHex2Widget } from "./displays.js";

const SVG_NS = "http://www.w3.org/2000/svg";

function svgEl(tag, attrs = {}) {
  const el = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v !== undefined && v !== null) el.setAttribute(k, String(v));
  }
  return el;
}

// Split "<device>.<subId>" on the FIRST dot (connector IDs like "J6.1" contain dots).
export function splitScopedId(scoped) {
  const idx = scoped.indexOf(".");
  if (idx < 0) return [scoped, ""];
  return [scoped.slice(0, idx), scoped.slice(idx + 1)];
}

export function formatValue(val) {
  if (val === undefined || val === null) return "—";
  if (typeof val === "number") {
    if (!Number.isFinite(val)) return String(val);
    if (Number.isInteger(val)) return String(val);
    return Number(val.toFixed(2)).toString();
  }
  return String(val);
}

function connectorGeometry(dev, conn) {
  const pos = typeof conn.pos === "number" ? conn.pos : 0.5;
  switch (conn.side) {
    case "n": return { x: dev.x + dev.w * pos, y: dev.y, nx: 0, ny: -1 };
    case "s": return { x: dev.x + dev.w * pos, y: dev.y + dev.h, nx: 0, ny: 1 };
    case "w": return { x: dev.x, y: dev.y + dev.h * pos, nx: -1, ny: 0 };
    case "e": return { x: dev.x + dev.w, y: dev.y + dev.h * pos, nx: 1, ny: 0 };
    default:  return { x: dev.x + dev.w * 0.5, y: dev.y, nx: 0, ny: -1 };
  }
}

function cableCurvePath(a, b, pullBack = 0) {
  const ax = a.x + a.nx * pullBack;
  const ay = a.y + a.ny * pullBack;
  const bx = b.x + b.nx * pullBack;
  const by = b.y + b.ny * pullBack;
  const dist = Math.hypot(bx - ax, by - ay);
  const handle = Math.max(4, Math.min(24, dist * 0.32));
  const c1x = ax + a.nx * handle;
  const c1y = ay + a.ny * handle;
  const c2x = bx + b.nx * handle;
  const c2y = by + b.ny * handle;
  return {
    d: `M ${ax.toFixed(2)} ${ay.toFixed(2)} C ${c1x.toFixed(2)} ${c1y.toFixed(2)}, ${c2x.toFixed(2)} ${c2y.toFixed(2)}, ${bx.toFixed(2)} ${by.toFixed(2)}`,
    ax, ay, bx, by,
  };
}

const CABLE_STYLES = {
  power_can: { stroke: "#525e6b", width: 1.15, dash: null, stripe: "#22c55e", stripeWidth: 0.42, stripeDash: "2.2 2.2" },
  power:     { stroke: "#dc2626", width: 0.85, dash: null },
  signal:    { stroke: "#38bdf8", width: 0.52, dash: null },
  hv:        { stroke: "#f97316", width: 1.2,  dash: null },
  rf:        { stroke: "#94a3b8", width: 0.55, dash: "2.2 1.6" },
};

export function createTableRenderer(svgRoot, tooltipEl, callbacks) {
  let layout = null;
  let selectedId = null;

  // Fast-update registries keyed by ID
  const deviceNodes = new Map();  // devId -> { g, dev, fwBadge, fwText }
  const ledNodes = new Map();     // "DEV.LED" -> { circle, color, dev }
  const readoutNodes = new Map(); // "DEV.RO" -> { valSpan, unit }
  const displayNodes = new Map(); // "DEV.DISP" -> { type, canvas?, hex2?, textEl?, dev }
  const inlineCtrls = new Map();  // "DEV.CTRL" -> { ctrl, update(val), isDragging? }
  const cableNodes = new Map();   // cableId -> { g, hit, base, stripe, plugA, plugB, geomA, geomB, style, cable, plugged }

  function showTooltip(evt, text) {
    if (!tooltipEl) return;
    const paneRect = tooltipEl.parentElement.getBoundingClientRect();
    tooltipEl.textContent = text;
    tooltipEl.classList.remove("hidden");
    const left = Math.min(paneRect.width - tooltipEl.offsetWidth - 8, evt.clientX - paneRect.left + 12);
    const top = Math.max(6, evt.clientY - paneRect.top - 26);
    tooltipEl.style.left = `${Math.max(6, left)}px`;
    tooltipEl.style.top = `${top}px`;
  }

  function hideTooltip() {
    if (tooltipEl) tooltipEl.classList.add("hidden");
  }

  function renderLayout(newLayout) {
    layout = newLayout;
    deviceNodes.clear();
    ledNodes.clear();
    readoutNodes.clear();
    displayNodes.clear();
    inlineCtrls.clear();
    cableNodes.clear();

    const tw = layout.table?.w || 300;
    const th = layout.table?.h || 180;
    svgRoot.setAttribute("viewBox", `0 0 ${tw} ${th}`);
    svgRoot.innerHTML = "";

    // Defs: LED glow filter + per-device clip paths
    const defs = svgEl("defs");
    const glow = svgEl("filter", { id: "led-glow", x: "-80%", y: "-80%", width: "260%", height: "260%" });
    glow.appendChild(svgEl("feGaussianBlur", { stdDeviation: "0.75", result: "blur" }));
    const merge = svgEl("feMerge");
    merge.appendChild(svgEl("feMergeNode", { in: "blur" }));
    merge.appendChild(svgEl("feMergeNode", { in: "SourceGraphic" }));
    glow.appendChild(merge);
    defs.appendChild(glow);
    svgRoot.appendChild(defs);

    const layerEnclosures = svgEl("g", { id: "layer-enclosures" });
    const layerDevices = svgEl("g", { id: "layer-devices" });
    const layerCables = svgEl("g", { id: "layer-cables" });
    svgRoot.append(layerEnclosures, layerDevices, layerCables);

    // Connector lookup for cable endpoints
    const connIndex = new Map();

    // 1. Enclosures first (behind everything)
    const enclosures = (layout.devices || []).filter(d => d.kind === "enclosure");
    for (const dev of enclosures) {
      const g = svgEl("g", { class: "svg-device kind-enclosure", "data-id": dev.id });
      g.appendChild(svgEl("rect", {
        class: "svg-enclosure-rect",
        x: dev.x, y: dev.y, width: dev.w, height: dev.h, rx: 2,
      }));
      const lbl = svgEl("text", { class: "svg-enclosure-label", x: dev.x + 2, y: dev.y + 3.5 });
      lbl.textContent = dev.label || dev.id;
      g.appendChild(lbl);
      g.addEventListener("click", (e) => {
        e.stopPropagation();
        callbacks.onSelectDevice(dev.id);
      });
      layerEnclosures.appendChild(g);
      deviceNodes.set(dev.id, { g, dev });
    }

    // 2. Boards, devices, controls
    const nonEnclosures = (layout.devices || []).filter(d => d.kind !== "enclosure");
    for (const dev of nonEnclosures) {
      const clipId = `clip-${dev.id.replace(/[^a-zA-Z0-9_-]/g, "_")}`;
      const cp = svgEl("clipPath", { id: clipId });
      cp.appendChild(svgEl("rect", { x: dev.x + 0.5, y: dev.y + 0.5, width: Math.max(1, dev.w - 1), height: Math.max(1, dev.h - 1), rx: 1.2 }));
      defs.appendChild(cp);

      const g = svgEl("g", { class: `svg-device kind-${dev.kind || "device"}`, "data-id": dev.id });

      // Box background
      g.appendChild(svgEl("rect", {
        class: "svg-device-rect",
        x: dev.x, y: dev.y, width: dev.w, height: dev.h, rx: 1.5,
      }));

      // Clipped interior
      const inner = svgEl("g", { "clip-path": `url(#${clipId})` });
      const headerH = Math.min(4.4, dev.h * 0.38);
      inner.appendChild(svgEl("rect", {
        class: "svg-device-header",
        x: dev.x, y: dev.y, width: dev.w, height: headerH,
      }));
      const title = svgEl("text", {
        class: "svg-device-title",
        x: dev.x + 1.5, y: dev.y + headerH - 1.1,
      });
      title.textContent = dev.label || dev.id;
      inner.appendChild(title);

      // Firmware changed / flashing badge for boards
      let fwBadge = null, fwText = null;
      if (dev.board) {
        fwBadge = svgEl("rect", {
          class: "svg-fw-badge hidden",
          x: dev.x + dev.w - 7.5, y: dev.y + 0.7, width: 6.5, height: 2.9, rx: 0.7,
        });
        fwText = svgEl("text", {
          class: "svg-fw-badge-text hidden",
          x: dev.x + dev.w - 4.25, y: dev.y + 2.75, "text-anchor": "middle",
        });
        fwText.textContent = "FW";
        inner.append(fwBadge, fwText);
      }

      // Lay out displays, LEDs, readouts, and optional inline control inside box
      let curY = dev.y + headerH + 1.2;
      const maxY = dev.y + dev.h - 1.0;

      // Displays
      if (dev.displays && dev.displays.length) {
        for (const disp of dev.displays) {
          const fullId = `${dev.id}.${disp.id}`;
          if (disp.type === "st7565") {
            const availW = dev.w - 3.6;
            const availH = Math.min((maxY - curY) * 0.56, availW * 0.5);
            const dw = Math.min(availW, availH * 2);
            const dh = dw * 0.5;
            const dx = dev.x + (dev.w - dw) / 2;
            const fo = svgEl("foreignObject", { x: dx, y: curY, width: dw, height: dh });
            const canvas = document.createElement("canvas");
            canvas.width = 128;
            canvas.height = 64;
            canvas.className = "st7565-canvas";
            canvas.style.width = "100%";
            canvas.style.height = "100%";
            canvas.style.borderRadius = "1px";
            fo.appendChild(canvas);
            inner.appendChild(fo);
            renderSt7565(canvas, null, true);
            displayNodes.set(fullId, { type: "st7565", canvas, dev });
            curY += dh + 1.5;
          } else if (disp.type === "hex2") {
            const dw = Math.min(dev.w - 6, 20);
            const dh = dw * (42 / 54);
            const dx = dev.x + (dev.w - dw) / 2;
            const widget = createHex2Widget(dw, dh);
            widget.el.setAttribute("x", String(dx));
            widget.el.setAttribute("y", String(curY));
            inner.appendChild(widget.el);
            displayNodes.set(fullId, { type: "hex2", hex2: widget, dev });
            curY += dh + 1.8;
          } else if (disp.type === "text") {
            const tEl = svgEl("text", { class: "svg-readout", x: dev.x + 2, y: curY + 2.4 });
            tEl.textContent = "—";
            inner.appendChild(tEl);
            displayNodes.set(fullId, { type: "text", textEl: tEl, dev });
            curY += 3.6;
          }
        }
      }

      // LEDs
      if (dev.leds && dev.leds.length && curY + 2.4 <= maxY) {
        const count = dev.leds.length;
        const cols = dev.w >= 48 ? Math.min(count, 3) : (dev.w >= 30 && count > 1 ? 2 : 1);
        const colW = (dev.w - 3) / cols;
        const rowH = 3.2;
        for (let i = 0; i < count; i++) {
          const led = dev.leds[i];
          const col = i % cols;
          const row = Math.floor(i / cols);
          const ly = curY + row * rowH + 1.3;
          if (ly + 1.2 > maxY) break;
          const lx = dev.x + 2.4 + col * colW;
          const [, , offColor] = getLedPalette(led.color);
          const circle = svgEl("circle", {
            cx: lx, cy: ly, r: 1.05,
            fill: offColor, stroke: "rgba(255,255,255,0.22)", "stroke-width": 0.2,
          });
          inner.appendChild(circle);
          if (dev.w >= 14) {
            const lText = svgEl("text", { class: "svg-led-label", x: lx + 1.8, y: ly + 0.65 });
            lText.textContent = led.label || led.id;
            inner.appendChild(lText);
          }
          ledNodes.set(`${dev.id}.${led.id}`, { circle, color: led.color, dev });
        }
        const rowsUsed = Math.min(Math.ceil(count / cols), Math.max(1, Math.floor((maxY - curY) / rowH)));
        curY += rowsUsed * rowH + 1.0;
      }

      // Reserve bottom space for inline control if applicable
      const showInlineCtrl = dev.controls && dev.controls.length === 1 &&
        (dev.kind === "control" || (maxY - curY >= 6.0));
      const ctrlReserve = showInlineCtrl ? Math.min(7.5, Math.max(5.0, maxY - curY)) : 0;

      // Readouts
      if (dev.readouts && dev.readouts.length && curY + 2.6 <= maxY - ctrlReserve) {
        const lineH = 2.95;
        for (const ro of dev.readouts.filter(r => !r.panel)) {
          if (curY + lineH > maxY - ctrlReserve + 0.6) break;
          const tEl = svgEl("text", { class: "svg-readout", x: dev.x + 1.8, y: curY + 2.1 });
          if (ro.label) {
            const kSpan = svgEl("tspan", { class: "svg-readout-key" });
            kSpan.textContent = `${ro.label}: `;
            tEl.appendChild(kSpan);
          }
          const vSpan = svgEl("tspan");
          vSpan.textContent = "—";
          tEl.appendChild(vSpan);
          inner.appendChild(tEl);
          readoutNodes.set(`${dev.id}.${ro.id}`, { valSpan: vSpan, unit: ro.unit || "" });
          curY += lineH;
        }
      }

      // Inline control (for control-kind devices or spacious single-control devices)
      if (showInlineCtrl) {
        const ctrl = dev.controls[0];
        const fullId = `${dev.id}.${ctrl.id}`;
        const ctrlW = Math.max(4, dev.w - 2.8);
        const ctrlH = Math.min(7.2, Math.max(4.6, maxY - curY));
        const ctrlX = dev.x + 1.4;
        const ctrlY = Math.max(curY, maxY - ctrlH);
        const scale = 4; // Render HTML controls at 4x CSS resolution then scale down
        const fo = svgEl("foreignObject", {
          x: 0, y: 0, width: ctrlW * scale, height: ctrlH * scale,
          transform: `translate(${ctrlX}, ${ctrlY}) scale(${1 / scale})`,
        });
        const wrap = buildInlineControl(fullId, ctrl, callbacks.onControlChange);
        fo.appendChild(wrap.el);
        inner.appendChild(fo);
        inlineCtrls.set(fullId, wrap);
      }

      g.appendChild(inner);

      // Connectors on edges
      if (dev.connectors) {
        for (const conn of dev.connectors) {
          const geom = connectorGeometry(dev, conn);
          connIndex.set(`${dev.id}.${conn.id}`, geom);
          g.appendChild(svgEl("rect", {
            class: "svg-connector-rect",
            x: geom.x - 0.9, y: geom.y - 0.9, width: 1.8, height: 1.8, rx: 0.25,
          }));
          // Tiny connector label positioned just outside the edge
          const lblAttr = { class: "svg-connector-label" };
          if (conn.side === "n") {
            lblAttr.x = geom.x; lblAttr.y = geom.y - 1.5; lblAttr["text-anchor"] = "middle";
          } else if (conn.side === "s") {
            lblAttr.x = geom.x; lblAttr.y = geom.y + 2.6; lblAttr["text-anchor"] = "middle";
          } else if (conn.side === "w") {
            lblAttr.x = geom.x - 1.5; lblAttr.y = geom.y + 0.5; lblAttr["text-anchor"] = "end";
          } else {
            lblAttr.x = geom.x + 1.5; lblAttr.y = geom.y + 0.5; lblAttr["text-anchor"] = "start";
          }
          const cLbl = svgEl("text", lblAttr);
          cLbl.textContent = conn.label || conn.id;
          g.appendChild(cLbl);
        }
      }

      g.addEventListener("click", (e) => {
        e.stopPropagation();
        callbacks.onSelectDevice(dev.id);
      });
      g.addEventListener("mousemove", (e) => {
        if (e.target.closest(".svg-inline-ctrl")) return;
        showTooltip(e, `${dev.label || dev.id} (${dev.id})`);
      });
      g.addEventListener("mouseleave", hideTooltip);

      layerDevices.appendChild(g);
      deviceNodes.set(dev.id, { g, dev, fwBadge, fwText });
    }

    // 3. Cables
    for (const cable of layout.cables || []) {
      const geomA = connIndex.get(cable.a);
      const geomB = connIndex.get(cable.b);
      if (!geomA || !geomB) continue;

      const style = CABLE_STYLES[cable.kind] || CABLE_STYLES.signal;
      const g = svgEl("g", { class: "svg-cable-group", "data-cable": cable.id });
      const { d, ax, ay, bx, by } = cableCurvePath(geomA, geomB, 0);

      const base = svgEl("path", {
        class: "svg-cable-base",
        d,
        stroke: style.stroke,
        "stroke-width": style.width,
        "stroke-dasharray": style.dash || undefined,
      });
      g.appendChild(base);

      let stripe = null;
      if (style.stripe) {
        stripe = svgEl("path", {
          class: "svg-cable-stripe",
          d,
          stroke: style.stripe,
          "stroke-width": style.stripeWidth,
          "stroke-dasharray": style.stripeDash,
        });
        g.appendChild(stripe);
      }

      // Plug end caps (shown pulled back when unplugged)
      const plugA = svgEl("rect", {
        class: "svg-cable-plug hidden",
        x: ax - 0.8, y: ay - 0.8, width: 1.6, height: 1.6, rx: 0.3,
      });
      const plugB = svgEl("rect", {
        class: "svg-cable-plug hidden",
        x: bx - 0.8, y: by - 0.8, width: 1.6, height: 1.6, rx: 0.3,
      });
      g.append(plugA, plugB);

      const hit = svgEl("path", { class: "svg-cable-hit", d });
      g.appendChild(hit);

      const entry = { g, hit, base, stripe, plugA, plugB, geomA, geomB, style, cable, plugged: true };
      cableNodes.set(cable.id, entry);

      g.addEventListener("click", (e) => {
        e.stopPropagation();
        callbacks.onToggleCable(cable.id);
      });
      g.addEventListener("mousemove", (e) => {
        const status = entry.plugged ? "plugged" : "UNPLUGGED";
        showTooltip(e, `${cable.label || cable.id} [${cable.id}] — ${status} (click to toggle)`);
      });
      g.addEventListener("mouseleave", hideTooltip);

      layerCables.appendChild(g);
    }

    if (selectedId) setSelected(selectedId);
  }

  function buildInlineControl(fullId, ctrl, onChange) {
    const el = document.createElement("div");
    el.className = "svg-inline-ctrl";
    el.addEventListener("click", (e) => e.stopPropagation());

    if (ctrl.type === "toggle") {
      let current = Boolean(ctrl.default);
      const btn = document.createElement("button");
      btn.type = "button";
      const render = () => {
        btn.classList.toggle("on", current);
        btn.textContent = `${ctrl.label || ctrl.id}: ${current ? "ON" : "OFF"}`;
      };
      render();
      btn.addEventListener("click", () => {
        current = !current;
        render();
        onChange(fullId, current);
      });
      el.appendChild(btn);
      return {
        el,
        update(val) {
          if (val === undefined) return;
          current = Boolean(val);
          render();
        },
      };
    }

    if (ctrl.type === "button") {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.textContent = ctrl.label || ctrl.id;
      let pressed = false;
      const release = () => {
        if (!pressed) return;
        pressed = false;
        btn.classList.remove("on");
        onChange(fullId, false);
      };
      btn.addEventListener("pointerdown", (e) => {
        e.stopPropagation();
        pressed = true;
        btn.classList.add("on");
        onChange(fullId, true);
      });
      btn.addEventListener("pointerup", release);
      btn.addEventListener("pointerleave", release);
      btn.addEventListener("pointercancel", release);
      el.appendChild(btn);
      return { el, update() {} };
    }

    if (ctrl.type === "select") {
      const sel = document.createElement("select");
      for (const opt of ctrl.options || []) {
        const o = document.createElement("option");
        o.value = opt;
        o.textContent = opt;
        sel.appendChild(o);
      }
      if (ctrl.default !== undefined) sel.value = String(ctrl.default);
      sel.addEventListener("change", () => onChange(fullId, sel.value));
      el.appendChild(sel);
      return {
        el,
        update(val) {
          if (val !== undefined && sel.value !== String(val)) sel.value = String(val);
        },
      };
    }

    // slider
    const range = document.createElement("input");
    range.type = "range";
    range.min = ctrl.min ?? 0;
    range.max = ctrl.max ?? 100;
    range.step = ctrl.step ?? 1;
    range.value = ctrl.default ?? range.min;
    const valSpan = document.createElement("span");
    valSpan.className = "svg-inline-val";
    valSpan.textContent = `${range.value}${ctrl.unit || ""}`;

    let dragging = false;
    range.addEventListener("pointerdown", () => { dragging = true; });
    const endDrag = () => { dragging = false; };
    range.addEventListener("pointerup", endDrag);
    range.addEventListener("pointercancel", endDrag);
    range.addEventListener("change", endDrag);
    range.addEventListener("input", () => {
      const num = Number(range.value);
      valSpan.textContent = `${formatValue(num)}${ctrl.unit || ""}`;
      onChange(fullId, num);
    });
    el.append(range, valSpan);
    return {
      el,
      update(val) {
        if (dragging || val === undefined || val === null) return;
        range.value = String(val);
        valSpan.textContent = `${formatValue(val)}${ctrl.unit || ""}`;
      },
    };
  }

  function isDevicePowered(dev, boards) {
    if (!dev || !dev.board || !boards) return true;
    const b = boards[dev.board];
    return b ? b.powered !== false : true;
  }

  function updateState(state) {
    if (!layout || !state) return;
    const values = state.values || {};
    const boards = state.boards || {};
    const cables = state.cables || {};

    // Boards power dimming + fw_changed / flashing badge
    for (const { g, dev, fwBadge, fwText } of deviceNodes.values()) {
      if (!dev.board) continue;
      const b = boards[dev.board];
      const powered = b ? b.powered !== false : true;
      g.classList.toggle("unpowered", !powered);
      if (fwBadge && fwText) {
        const show = Boolean(b && (b.fw_changed || b.flashing));
        fwBadge.classList.toggle("hidden", !show);
        fwText.classList.toggle("hidden", !show);
        if (show) fwText.textContent = b.flashing ? "FL…" : "FW";
      }
    }

    // LEDs
    for (const [fullId, entry] of ledNodes.entries()) {
      const powered = isDevicePowered(entry.dev, boards);
      const raw = powered ? Number(values[fullId] || 0) : 0;
      const brightness = Math.max(0, Math.min(1, Number.isFinite(raw) ? raw : 0));
      const [onColor, , offColor] = getLedPalette(entry.color);
      if (brightness > 0.05) {
        entry.circle.setAttribute("fill", onColor);
        entry.circle.setAttribute("fill-opacity", String(0.35 + 0.65 * brightness));
        entry.circle.setAttribute("filter", "url(#led-glow)");
      } else {
        entry.circle.setAttribute("fill", offColor);
        entry.circle.setAttribute("fill-opacity", "1");
        entry.circle.removeAttribute("filter");
      }
    }

    // Readouts
    for (const [fullId, entry] of readoutNodes.entries()) {
      const v = values[fullId];
      const formatted = formatValue(v);
      entry.valSpan.textContent = entry.unit && formatted !== "—"
        ? `${formatted} ${entry.unit}`
        : formatted;
    }

    // Displays
    for (const [fullId, entry] of displayNodes.entries()) {
      const powered = isDevicePowered(entry.dev, boards);
      const v = values[fullId];
      if (entry.type === "st7565") {
        renderSt7565(entry.canvas, v, powered);
      } else if (entry.type === "hex2") {
        updateHex2Widget(entry.hex2, v, powered);
      } else if (entry.type === "text") {
        entry.textEl.textContent = powered ? formatValue(v) : "";
      }
    }

    // Inline controls
    for (const [fullId, ctrl] of inlineCtrls.entries()) {
      if (Object.prototype.hasOwnProperty.call(values, fullId)) {
        ctrl.update(values[fullId]);
      }
    }

    // Cables
    for (const [cableId, entry] of cableNodes.entries()) {
      const plugged = cables[cableId] !== false;
      if (entry.plugged === plugged) continue;
      entry.plugged = plugged;
      entry.g.classList.toggle("unplugged", !plugged);

      const pull = plugged ? 0 : 2.3;
      const { d, ax, ay, bx, by } = cableCurvePath(entry.geomA, entry.geomB, pull);
      entry.base.setAttribute("d", d);
      entry.hit.setAttribute("d", d);
      if (entry.stripe) {
        entry.stripe.setAttribute("d", d);
        entry.stripe.classList.toggle("hidden", !plugged);
      }
      if (plugged) {
        if (entry.style.dash) entry.base.setAttribute("stroke-dasharray", entry.style.dash);
        else entry.base.removeAttribute("stroke-dasharray");
      } else {
        entry.base.setAttribute("stroke-dasharray", "2.4 2.0");
      }
      entry.plugA.classList.toggle("hidden", plugged);
      entry.plugB.classList.toggle("hidden", plugged);
      if (!plugged) {
        entry.plugA.setAttribute("x", (ax - 0.8).toFixed(2));
        entry.plugA.setAttribute("y", (ay - 0.8).toFixed(2));
        entry.plugB.setAttribute("x", (bx - 0.8).toFixed(2));
        entry.plugB.setAttribute("y", (by - 0.8).toFixed(2));
      }
    }
  }

  function setSelected(deviceId) {
    selectedId = deviceId;
    for (const [id, { g }] of deviceNodes.entries()) {
      g.classList.toggle("selected", id === selectedId);
    }
  }

  return { renderLayout, updateState, setSelected };
}
