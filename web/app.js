// Main UI entry point: WebSocket/mock transport, top bar, side inspector, bottom tabs.
import { createTableRenderer, formatValue } from "./table.js";
import { getLedPalette, renderSt7565, createHex2Widget, updateHex2Widget } from "./displays.js";
import { startMockBackend } from "./mock.js";
import { attachPanZoom } from "./panzoom.js";

const MAX_ROWS = 2000;
const RECONNECT_MS = 2000;

// --- DOM refs ---
const elConnDot = document.getElementById("conn-dot");
const elMockBadge = document.getElementById("mock-badge");
const elBanner = document.getElementById("disconnected-banner");
const elSimTime = document.getElementById("sim-time");
const elSimSpeed = document.getElementById("sim-speed");
const elBtnPause = document.getElementById("btn-pause");
const elBtnRestart = document.getElementById("btn-restart");
const elBtnRestartBare = document.getElementById("btn-restart-bare");
const elAlertsBar = document.getElementById("alerts-bar");

const elBenchSvg = document.getElementById("bench-svg");
const elTooltip = document.getElementById("table-tooltip");
const elSideEmpty = document.getElementById("side-empty");
const elSideContent = document.getElementById("side-content");

const elBottomResizer = document.getElementById("bottom-resizer");
const elBottomPanel = document.getElementById("bottom-panel");
const elBtnCollapse = document.getElementById("btn-collapse-bottom");

const elCanCount = document.getElementById("can-count");
const elCanFilter = document.getElementById("can-filter");
const elCanPause = document.getElementById("can-pause");
const elCanClear = document.getElementById("can-clear");
const elCanSendForm = document.getElementById("can-send-form");
const elCanSendId = document.getElementById("can-send-id");
const elCanSendExt = document.getElementById("can-send-ext");
const elCanSendData = document.getElementById("can-send-data");
const elCanSendErr = document.getElementById("can-send-err");
const elCanIdList = document.getElementById("can-id-list");
const elCanWrap = document.getElementById("can-table-wrap");
const elCanTbody = document.getElementById("can-tbody");

const elLogsCount = document.getElementById("logs-count");
const elLogsFilter = document.getElementById("logs-filter");
const elLogsPause = document.getElementById("logs-pause");
const elLogsClear = document.getElementById("logs-clear");
const elLogsOut = document.getElementById("logs-output");

const elTelCount = document.getElementById("tel-count");
const elTelSummary = document.getElementById("tel-summary");
const elTelFilter = document.getElementById("tel-filter");
const elTelPause = document.getElementById("tel-pause");
const elTelClear = document.getElementById("tel-clear");
const elTelOut = document.getElementById("tel-output");

// --- App state ---
let layout = null;
let latestState = null;
let selectedDeviceId = null;
let sideUpdaters = null;
let lastAlertsKey = "";

const isMock = new URLSearchParams(window.location.search).get("mock") === "1";
let ws = null;
let reconnectTimer = null;
let mockHandle = null;

function sendCommand(cmd) {
  if (isMock && mockHandle) {
    mockHandle.sendCommand(cmd);
    return;
  }
  if (ws && ws.readyState === WebSocket.OPEN) {
    ws.send(JSON.stringify(cmd));
  }
}

// --- SVG Table Renderer ---
const panZoom = attachPanZoom(elBenchSvg, document.getElementById("table-pane"));
const table = createTableRenderer(elBenchSvg, elTooltip, {
  onSelectDevice(devId) {
    selectDevice(devId);
  },
  onToggleCable(cableId) {
    const current = latestState?.cables?.[cableId] !== false;
    sendCommand({ cmd: "cable", id: cableId, plugged: !current });
  },
  onControlChange(fullId, value) {
    sendCommand({ cmd: "control", id: fullId, value });
  },
});

// Clicking empty table background deselects
elBenchSvg.addEventListener("click", () => selectDevice(null));

// --- Top bar controls ---
elBtnPause.addEventListener("click", () => {
  const running = latestState ? latestState.running !== false : true;
  sendCommand({ cmd: "sim", action: running ? "pause" : "resume" });
});

elBtnRestartBare.addEventListener("click", () => {
  sendCommand({ cmd: "sim", action: "restart", unplugged: true });
});
elBtnRestart.addEventListener("click", () => {
  sendCommand({ cmd: "sim", action: "restart" });
});

const pathsButton = document.getElementById("btn-paths");
const pathsDialog = document.getElementById("paths-dialog");
const firmwarePath = document.getElementById("firmware-path");
const sunlinkPath = document.getElementById("sunlink-path");
const pathsStatus = document.getElementById("paths-status");
const pathsSave = document.getElementById("paths-save");
let restartingForPaths = false;

const localUi = ["localhost", "127.0.0.1", "[::1]"].includes(window.location.hostname);
pathsButton.classList.toggle("hidden", isMock || !localUi);

pathsButton.addEventListener("click", async () => {
  pathsSave.disabled = true;
  pathsStatus.textContent = "Loading paths…";
  pathsDialog.showModal();
  try {
    const response = await fetch("/paths", { cache: "no-store" });
    if (!response.ok) throw new Error("Could not load checkout paths.");
    const paths = await response.json();
    firmwarePath.value = paths.firmware;
    sunlinkPath.value = paths.sunlink;
    pathsStatus.textContent = paths.startup_error || "";
    pathsSave.disabled = false;
    firmwarePath.focus();
  } catch (error) {
    pathsStatus.textContent = error.message;
  }
});

document.getElementById("paths-cancel").addEventListener("click", () => pathsDialog.close());
document.getElementById("paths-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  pathsSave.disabled = true;
  pathsStatus.textContent = "Saving paths…";
  try {
    const response = await fetch("/paths", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ firmware: firmwarePath.value, sunlink: sunlinkPath.value }),
    });
    if (!response.ok) {
      const { error } = await response.json();
      throw new Error(error || "Could not save checkout paths.");
    }
    restartingForPaths = true;
    pathsDialog.close();
    setConnectionState("disconnected");
  } catch (error) {
    pathsStatus.textContent = error.message;
    pathsSave.disabled = false;
  }
});

function formatSimTime(ms) {
  const totalMs = Math.max(0, Number(ms) || 0);
  const hours = Math.floor(totalMs / 3600000);
  const mins = Math.floor((totalMs % 3600000) / 60000);
  const secs = Math.floor((totalMs % 60000) / 1000);
  const rem = Math.floor(totalMs % 1000);
  const base = `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}.${String(rem).padStart(3, "0")}`;
  return hours > 0 ? `${hours}:${base}` : base;
}

function updateTopBar(state) {
  elSimTime.textContent = formatSimTime(state.t);
  const spd = typeof state.speed === "number" ? state.speed : 0;
  elSimSpeed.textContent = `${spd.toFixed(2)}× real time`;

  const running = state.running !== false;
  elBtnPause.textContent = running ? "Pause" : "Resume";
  elBtnPause.classList.toggle("btn-primary", !running);

  const alerts = Array.isArray(state.alerts) ? state.alerts : [];
  const key = alerts.join("\0");
  if (key !== lastAlertsKey) {
    lastAlertsKey = key;
    elAlertsBar.innerHTML = "";
    for (const msg of alerts) {
      const pill = document.createElement("span");
      pill.className = "alert-pill";
      pill.textContent = msg;
      elAlertsBar.appendChild(pill);
    }
  }
}

// --- Side Panel Inspector ---
function selectDevice(devId) {
  selectedDeviceId = devId;
  table.setSelected(devId);
  if (!devId || !layout) {
    sideUpdaters = null;
    elSideContent.classList.add("hidden");
    elSideEmpty.classList.remove("hidden");
    return;
  }
  const dev = (layout.devices || []).find(d => d.id === devId);
  if (!dev) {
    selectDevice(null);
    return;
  }
  elSideEmpty.classList.add("hidden");
  elSideContent.classList.remove("hidden");
  buildSidePanel(dev);
  if (latestState) updateSidePanel(latestState);
}

function formatUptime(ms) {
  if (ms == null) return "—";
  if (ms < 1000) return `${Math.round(ms)} ms`;
  return `${(ms / 1000).toFixed(1)} s`;
}

function formatMtime(sec) {
  if (!sec) return "—";
  try {
    return new Date(sec * 1000).toLocaleTimeString();
  } catch {
    return String(sec);
  }
}

function buildSidePanel(dev) {
  elSideContent.innerHTML = "";
  const updaters = [];

  // Header
  const header = document.createElement("div");
  header.className = "side-header";
  header.innerHTML = `
    <div>
      <div class="side-title"></div>
      <div class="side-sub mono"></div>
    </div>
  `;
  header.querySelector(".side-title").textContent = dev.label || dev.id;
  header.querySelector(".side-sub").textContent = `${dev.id} · ${dev.kind}${dev.board ? ` (${dev.board})` : ""}`;
  elSideContent.appendChild(header);

  if (dev.desc) {
    const p = document.createElement("p");
    p.className = "side-desc";
    p.textContent = dev.desc;
    elSideContent.appendChild(p);
  }

  // Board status + Flash / Reset
  if (dev.board) {
    const sec = document.createElement("div");
    sec.className = "side-section";
    sec.innerHTML = `<div class="side-section-title">Board MCU</div>`;

    const grid = document.createElement("div");
    grid.className = "kv-grid mono";
    const mkRow = (label) => {
      const k = document.createElement("div");
      k.className = "kv-key";
      k.textContent = label;
      const v = document.createElement("div");
      v.className = "kv-val";
      v.textContent = "—";
      grid.append(k, v);
      return v;
    };
    const vPower = mkRow("Power");
    const vUptime = mkRow("Uptime");
    const vBoots = mkRow("Boots");
    const vPc = mkRow("PC");
    const vElf = mkRow("Firmware");
    const vMtime = mkRow("ELF mtime");
    sec.appendChild(grid);

    const actions = document.createElement("div");
    actions.className = "board-actions";
    const btnFlash = document.createElement("button");
    btnFlash.type = "button";
    btnFlash.className = "btn btn-sm";
    btnFlash.textContent = "Flash";
    btnFlash.addEventListener("click", () => sendCommand({ cmd: "flash", board: dev.board }));

    const btnReset = document.createElement("button");
    btnReset.type = "button";
    btnReset.className = "btn btn-sm";
    btnReset.textContent = "Reset";
    btnReset.addEventListener("click", () => sendCommand({ cmd: "reset", board: dev.board }));

    actions.append(btnFlash, btnReset);
    sec.appendChild(actions);
    elSideContent.appendChild(sec);

    updaters.push((state) => {
      const b = state.boards?.[dev.board];
      if (!b) return;
      const powered = b.powered !== false;
      vPower.innerHTML = `<span class="power-pill ${powered ? "power-on" : "power-off"}">${powered ? "POWERED" : "OFF"}</span>`;
      vUptime.textContent = formatUptime(b.uptime_ms);
      vBoots.textContent = b.boots ?? "—";
      vPc.textContent = b.pc || "—";
      vElf.textContent = b.elf || "—";
      vMtime.textContent = formatMtime(b.elf_mtime);

      btnFlash.disabled = Boolean(b.flashing);
      btnFlash.classList.toggle("btn-flash-alert", Boolean(b.fw_changed && !b.flashing));
      btnFlash.textContent = b.flashing ? "Flashing…" : (b.fw_changed ? "Flash (updated)" : "Flash");
      btnReset.disabled = !powered || Boolean(b.flashing);
    });

    // Pins: every named MCU net with its live level (a virtual multimeter on the board)
    const pinSec = document.createElement("div");
    pinSec.className = "side-section";
    pinSec.innerHTML = `<div class="side-section-title">MCU pins (net · pin · level)</div>`;
    const pinGrid = document.createElement("div");
    pinGrid.className = "pin-grid mono";
    pinSec.appendChild(pinGrid);
    const trapBox = document.createElement("div");
    trapBox.className = "trap-box mono";
    pinSec.appendChild(trapBox);
    elSideContent.appendChild(pinSec);
    updaters.push((state) => {
      const b = state.boards?.[dev.board];
      if (!b || !b.pins) return;
      const rows = Object.entries(b.pins).map(([net, [pin, level]]) =>
        `<div class="pin-row"><span class="pin-dot ${level ? "pin-hi" : "pin-lo"}"></span>` +
        `<span class="pin-net">${net}</span><span class="pin-name">${pin}</span>` +
        `<span class="pin-lvl">${b.powered ? (level ? "HIGH" : "low") : "—"}</span></div>`);
      pinGrid.innerHTML = rows.join("");
      trapBox.innerHTML = (b.traps || []).map(t =>
        `<div class="trap">⚠ ${(t.t / 1000).toFixed(2)} s: ${t.handler} ← ${t.caller}</div>`).join("");
    });
  }

  // Displays
  if (dev.displays && dev.displays.length) {
    const sec = document.createElement("div");
    sec.className = "side-section";
    sec.innerHTML = `<div class="side-section-title">Displays</div>`;

    for (const disp of dev.displays) {
      const fullId = `${dev.id}.${disp.id}`;
      const box = document.createElement("div");
      box.className = "display-box";

      if (disp.type === "st7565") {
        const canvas = document.createElement("canvas");
        canvas.width = 128;
        canvas.height = 64;
        canvas.className = "st7565-canvas";
        canvas.style.width = "256px";
        canvas.style.height = "128px";
        box.appendChild(canvas);
        updaters.push((state) => {
          const powered = !dev.board || state.boards?.[dev.board]?.powered !== false;
          renderSt7565(canvas, state.values?.[fullId], powered);
        });
      } else if (disp.type === "hex2") {
        const widget = createHex2Widget(120, 94);
        box.appendChild(widget.el);
        updaters.push((state) => {
          const powered = !dev.board || state.boards?.[dev.board]?.powered !== false;
          updateHex2Widget(widget, state.values?.[fullId], powered);
        });
      } else {
        const div = document.createElement("div");
        div.className = "text-display";
        box.appendChild(div);
        updaters.push((state) => {
          const powered = !dev.board || state.boards?.[dev.board]?.powered !== false;
          div.textContent = powered ? formatValue(state.values?.[fullId]) : "";
        });
      }
      sec.appendChild(box);
    }
    elSideContent.appendChild(sec);
  }

  // Controls
  if (dev.controls && dev.controls.length) {
    const sec = document.createElement("div");
    sec.className = "side-section";
    sec.innerHTML = `<div class="side-section-title">Controls</div>`;
    const list = document.createElement("div");
    list.className = "ctrl-list";

    for (const ctrl of dev.controls) {
      const fullId = `${dev.id}.${ctrl.id}`;

      if (ctrl.type === "button") {
        const row = document.createElement("div");
        row.className = "ctrl-row";
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "btn btn-sm";
        btn.style.width = "100%";
        btn.textContent = ctrl.label || ctrl.id;
        let pressed = false;
        const release = () => {
          if (!pressed) return;
          pressed = false;
          btn.classList.remove("btn-toggled");
          sendCommand({ cmd: "control", id: fullId, value: false });
        };
        btn.addEventListener("pointerdown", () => {
          pressed = true;
          btn.classList.add("btn-toggled");
          sendCommand({ cmd: "control", id: fullId, value: true });
        });
        btn.addEventListener("pointerup", release);
        btn.addEventListener("pointerleave", release);
        btn.addEventListener("pointercancel", release);
        row.appendChild(btn);
        list.appendChild(row);
      } else if (ctrl.type === "toggle") {
        const row = document.createElement("div");
        row.className = "ctrl-row";
        const lbl = document.createElement("span");
        lbl.className = "ctrl-label";
        lbl.textContent = ctrl.label || ctrl.id;
        let current = Boolean(ctrl.default);
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "btn btn-sm mono";
        btn.style.minWidth = "64px";
        const render = () => {
          btn.textContent = current ? "ON" : "OFF";
          btn.classList.toggle("btn-toggled", current);
        };
        render();
        btn.addEventListener("click", () => {
          current = !current;
          render();
          sendCommand({ cmd: "control", id: fullId, value: current });
        });
        row.append(lbl, btn);
        list.appendChild(row);
        updaters.push((state) => {
          if (state.values && Object.prototype.hasOwnProperty.call(state.values, fullId)) {
            current = Boolean(state.values[fullId]);
            render();
          }
        });
      } else if (ctrl.type === "select") {
        const row = document.createElement("div");
        row.className = "ctrl-row";
        const lbl = document.createElement("span");
        lbl.className = "ctrl-label";
        lbl.textContent = ctrl.label || ctrl.id;
        const sel = document.createElement("select");
        sel.className = "ctrl-select";
        for (const opt of ctrl.options || []) {
          const o = document.createElement("option");
          o.value = opt;
          o.textContent = opt;
          sel.appendChild(o);
        }
        if (ctrl.default !== undefined) sel.value = String(ctrl.default);
        sel.addEventListener("change", () => sendCommand({ cmd: "control", id: fullId, value: sel.value }));
        row.append(lbl, sel);
        list.appendChild(row);
        updaters.push((state) => {
          if (state.values && Object.prototype.hasOwnProperty.call(state.values, fullId)) {
            const v = String(state.values[fullId]);
            if (sel.value !== v) sel.value = v;
          }
        });
      } else if (ctrl.type === "slider") {
        const row = document.createElement("div");
        row.className = "ctrl-row-col";
        const head = document.createElement("div");
        head.className = "ctrl-slider-head";
        const lbl = document.createElement("span");
        lbl.className = "ctrl-label";
        lbl.textContent = ctrl.label || ctrl.id;
        const valSpan = document.createElement("span");
        valSpan.className = "mono";
        head.append(lbl, valSpan);

        const range = document.createElement("input");
        range.type = "range";
        range.min = ctrl.min ?? 0;
        range.max = ctrl.max ?? 100;
        range.step = ctrl.step ?? 1;
        range.value = ctrl.default ?? range.min;
        valSpan.textContent = `${formatValue(Number(range.value))}${ctrl.unit ? " " + ctrl.unit : ""}`;

        let dragging = false;
        range.addEventListener("pointerdown", () => { dragging = true; });
        const endDrag = () => { dragging = false; };
        range.addEventListener("pointerup", endDrag);
        range.addEventListener("pointercancel", endDrag);
        range.addEventListener("change", endDrag);
        range.addEventListener("input", () => {
          const num = Number(range.value);
          valSpan.textContent = `${formatValue(num)}${ctrl.unit ? " " + ctrl.unit : ""}`;
          sendCommand({ cmd: "control", id: fullId, value: num });
        });
        row.append(head, range);
        list.appendChild(row);
        updaters.push((state) => {
          if (dragging) return;
          if (state.values && Object.prototype.hasOwnProperty.call(state.values, fullId)) {
            const num = Number(state.values[fullId]);
            if (Number.isFinite(num)) {
              range.value = String(num);
              valSpan.textContent = `${formatValue(num)}${ctrl.unit ? " " + ctrl.unit : ""}`;
            }
          }
        });
      }
    }
    sec.appendChild(list);
    elSideContent.appendChild(sec);
  }

  // LEDs
  if (dev.leds && dev.leds.length) {
    const sec = document.createElement("div");
    sec.className = "side-section";
    sec.innerHTML = `<div class="side-section-title">LEDs</div>`;
    const grid = document.createElement("div");
    grid.className = "led-grid";

    for (const led of dev.leds) {
      const fullId = `${dev.id}.${led.id}`;
      const item = document.createElement("div");
      item.className = "led-item mono";
      const dot = document.createElement("span");
      dot.className = "led-dot";
      const lbl = document.createElement("span");
      lbl.textContent = led.label || led.id;
      item.append(dot, lbl);
      grid.appendChild(item);

      const [onColor, glowColor, offColor] = getLedPalette(led.color);
      updaters.push((state) => {
        const powered = !dev.board || state.boards?.[dev.board]?.powered !== false;
        const raw = powered ? Number(state.values?.[fullId] || 0) : 0;
        const b = Math.max(0, Math.min(1, Number.isFinite(raw) ? raw : 0));
        if (b > 0.05) {
          dot.style.background = onColor;
          dot.style.boxShadow = `0 0 ${Math.round(4 + b * 6)}px ${glowColor}`;
        } else {
          dot.style.background = offColor;
          dot.style.boxShadow = "none";
        }
      });
    }
    sec.appendChild(grid);
    elSideContent.appendChild(sec);
  }

  // Readouts
  if (dev.readouts && dev.readouts.length) {
    const sec = document.createElement("div");
    sec.className = "side-section";
    sec.innerHTML = `<div class="side-section-title">Readouts</div>`;
    const grid = document.createElement("div");
    grid.className = "kv-grid mono";

    for (const ro of dev.readouts) {
      const fullId = `${dev.id}.${ro.id}`;
      const k = document.createElement("div");
      k.className = "kv-key";
      k.textContent = ro.panel_label || ro.label || ro.id;
      const v = document.createElement("div");
      v.className = "kv-val";
      v.textContent = "—";
      grid.append(k, v);
      updaters.push((state) => {
        const val = formatValue(state.values?.[fullId]);
        v.textContent = ro.unit && val !== "—" ? `${val} ${ro.unit}` : val;
      });
    }
    sec.appendChild(grid);
    elSideContent.appendChild(sec);
  }

  sideUpdaters = updaters;
}

function updateSidePanel(state) {
  if (!sideUpdaters) return;
  for (const fn of sideUpdaters) fn(state);
}

// --- Bottom panel tabs, collapse & drag-resize ---
document.querySelectorAll(".tab").forEach((btn) => {
  btn.addEventListener("click", () => {
    const tab = btn.dataset.tab;
    document.querySelectorAll(".tab").forEach(b => {
      const active = b === btn;
      b.classList.toggle("active", active);
      b.setAttribute("aria-selected", String(active));
    });
    document.querySelectorAll(".tab-pane").forEach(p => {
      p.classList.toggle("active", p.id === `tab-${tab}`);
    });
    if (elBottomPanel.classList.contains("collapsed")) {
      elBottomPanel.classList.remove("collapsed");
      elBtnCollapse.textContent = "▾";
    }
  });
});

elBtnCollapse.addEventListener("click", () => {
  const collapsed = elBottomPanel.classList.toggle("collapsed");
  elBtnCollapse.textContent = collapsed ? "▴" : "▾";
});

// Vertical drag resizer
(() => {
  let startY = 0;
  let startH = 0;
  let dragging = false;

  elBottomResizer.addEventListener("pointerdown", (e) => {
    dragging = true;
    startY = e.clientY;
    startH = elBottomPanel.getBoundingClientRect().height;
    elBottomResizer.classList.add("dragging");
    elBottomResizer.setPointerCapture(e.pointerId);
  });
  elBottomResizer.addEventListener("pointermove", (e) => {
    if (!dragging) return;
    const dy = startY - e.clientY;
    const maxH = Math.floor(window.innerHeight * 0.75);
    const nextH = Math.max(80, Math.min(maxH, startH + dy));
    elBottomPanel.classList.remove("collapsed");
    elBtnCollapse.textContent = "▾";
    elBottomPanel.style.height = `${nextH}px`;
  });
  const stopDrag = () => {
    dragging = false;
    elBottomResizer.classList.remove("dragging");
  };
  elBottomResizer.addEventListener("pointerup", stopDrag);
  elBottomResizer.addEventListener("pointercancel", stopDrag);
})();

// --- CAN Tab (batched RAF append, 2000-row cap) ---
let canFrames = [];
let canPending = [];
let canPaused = false;
let canFilterText = "";
let canRafScheduled = false;

function formatCanId(id, ext) {
  const n = Number(id) || 0;
  const width = ext ? 8 : 3;
  return `0x${n.toString(16).toUpperCase().padStart(width, "0")}`;
}

function formatCanData(hexStr) {
  if (!hexStr) return "";
  const clean = String(hexStr).replace(/\s+/g, "").toUpperCase();
  return clean.replace(/(.{2})(?=.)/g, "$1 ");
}

function formatSignals(sig) {
  if (!sig || typeof sig !== "object") return "";
  const parts = [];
  for (const [k, v] of Object.entries(sig)) {
    parts.push(`${k}=${formatValue(v)}`);
  }
  return parts.join(", ");
}

function frameMatchesFilter(f, q) {
  if (!q) return true;
  const idHex = formatCanId(f.id, f.ext).toLowerCase();
  const idBare = idHex.slice(2);
  const name = (f.name || "").toLowerCase();
  const src = (f.src || "").toLowerCase();
  return idHex.includes(q) || idBare.includes(q) || String(f.id).includes(q) || name.includes(q) || src.includes(q);
}

function createCanRow(f) {
  const tr = document.createElement("tr");
  const idStr = formatCanId(f.id, f.ext);
  const name = f.name || layout?.can_ids?.[idStr.toLowerCase()] || layout?.can_ids?.[idStr] || "";
  const cells = [
    [typeof f.t === "number" ? f.t.toFixed(1) : String(f.t ?? ""), ""],
    [f.src || "", "can-src-cell"],
    [idStr, "can-id-cell"],
    [name, ""],
    [formatCanData(f.data), "can-data-cell"],
    [formatSignals(f.signals), "can-sig-cell"],
  ];
  for (const [text, cls] of cells) {
    const td = document.createElement("td");
    if (cls) td.className = cls;
    td.textContent = text;
    if (text) td.title = text;
    tr.appendChild(td);
  }
  return tr;
}

function isNearBottom(el) {
  return el.scrollHeight - el.scrollTop - el.clientHeight < 32;
}

function flushCanBatch() {
  canRafScheduled = false;
  if (!canPending.length) return;
  const batch = canPending;
  canPending = [];

  const stick = isNearBottom(elCanWrap);
  const frag = document.createDocumentFragment();
  let added = 0;

  for (const f of batch) {
    canFrames.push(f);
    if (frameMatchesFilter(f, canFilterText)) {
      frag.appendChild(createCanRow(f));
      added++;
    }
  }

  if (canFrames.length > MAX_ROWS) {
    canFrames = canFrames.slice(canFrames.length - MAX_ROWS);
  }
  if (added > 0) {
    elCanTbody.appendChild(frag);
    while (elCanTbody.childElementCount > MAX_ROWS) {
      elCanTbody.removeChild(elCanTbody.firstElementChild);
    }
    if (stick) elCanWrap.scrollTop = elCanWrap.scrollHeight;
  }
  elCanCount.textContent = String(canFrames.length);
}

function enqueueCanFrames(frames) {
  if (canPaused || !Array.isArray(frames) || !frames.length) return;
  for (const f of frames) canPending.push(f);
  if (!canRafScheduled) {
    canRafScheduled = true;
    requestAnimationFrame(flushCanBatch);
  }
}

function rebuildCanTable() {
  const frag = document.createDocumentFragment();
  for (const f of canFrames) {
    if (frameMatchesFilter(f, canFilterText)) frag.appendChild(createCanRow(f));
  }
  elCanTbody.innerHTML = "";
  elCanTbody.appendChild(frag);
  elCanWrap.scrollTop = elCanWrap.scrollHeight;
}

elCanFilter.addEventListener("input", () => {
  canFilterText = elCanFilter.value.trim().toLowerCase();
  rebuildCanTable();
});

elCanPause.addEventListener("click", () => {
  canPaused = !canPaused;
  elCanPause.textContent = canPaused ? "Resume" : "Pause";
  elCanPause.classList.toggle("btn-primary", canPaused);
});

elCanClear.addEventListener("click", () => {
  canFrames = [];
  canPending = [];
  elCanTbody.innerHTML = "";
  elCanCount.textContent = "0";
});

elCanSendForm.addEventListener("submit", (e) => {
  e.preventDefault();
  elCanSendErr.textContent = "";
  const rawId = elCanSendId.value.trim();
  const ext = elCanSendExt.checked;
  const idNum = /^0x/i.test(rawId) ? parseInt(rawId, 16) : parseInt(rawId, 10);
  const maxId = ext ? 0x1fffffff : 0x7ff;
  if (!Number.isInteger(idNum) || idNum < 0 || idNum > maxId) {
    elCanSendErr.textContent = `Invalid ID (0..0x${maxId.toString(16)})`;
    return;
  }
  const cleanData = elCanSendData.value.replace(/[\s:_-]+/g, "").toLowerCase();
  if (cleanData.length % 2 !== 0 || cleanData.length > 16 || (cleanData && !/^[0-9a-f]+$/.test(cleanData))) {
    elCanSendErr.textContent = "Data must be 0–8 hex bytes";
    return;
  }
  sendCommand({ cmd: "can_send", id: idNum, ext, data: cleanData });
});

// --- Logs & Telemetry Tabs (batched RAF append, 2000-line cap) ---
function createLogStream(outEl, countEl, filterEl, pauseBtn, clearBtn) {
  let lines = [];
  let pending = [];
  let paused = false;
  let filterText = "";
  let rafScheduled = false;

  function sourceClass(src) {
    if (!src) return "log-src-other";
    if (src.startsWith("flash")) return "log-src-flash";
    if (src.startsWith("uart")) return "log-src-uart";
    if (src === "sim") return "log-src-sim";
    if (src.startsWith("telemetry")) return "log-src-telemetry";
    return "log-src-other";
  }

  function matches(item, q) {
    if (!q) return true;
    return (item.source || "").toLowerCase().includes(q) || (item.text || "").toLowerCase().includes(q);
  }

  function createLineEl(item) {
    const row = document.createElement("div");
    row.className = "log-line";
    const src = document.createElement("span");
    src.className = `log-src ${sourceClass(item.source)}`;
    src.textContent = item.source || "log";
    const txt = document.createElement("span");
    txt.className = "log-text";
    txt.textContent = item.text || "";
    row.append(src, txt);
    return row;
  }

  function flush() {
    rafScheduled = false;
    if (!pending.length) return;
    const batch = pending;
    pending = [];

    const stick = isNearBottom(outEl);
    const frag = document.createDocumentFragment();
    let added = 0;
    for (const item of batch) {
      lines.push(item);
      if (matches(item, filterText)) {
        frag.appendChild(createLineEl(item));
        added++;
      }
    }
    if (lines.length > MAX_ROWS) lines = lines.slice(lines.length - MAX_ROWS);
    if (added > 0) {
      outEl.appendChild(frag);
      while (outEl.childElementCount > MAX_ROWS) outEl.removeChild(outEl.firstElementChild);
      if (stick) outEl.scrollTop = outEl.scrollHeight;
    }
    countEl.textContent = String(lines.length);
  }

  function rebuild() {
    const frag = document.createDocumentFragment();
    for (const item of lines) {
      if (matches(item, filterText)) frag.appendChild(createLineEl(item));
    }
    outEl.innerHTML = "";
    outEl.appendChild(frag);
    outEl.scrollTop = outEl.scrollHeight;
  }

  filterEl.addEventListener("input", () => {
    filterText = filterEl.value.trim().toLowerCase();
    rebuild();
  });
  pauseBtn.addEventListener("click", () => {
    paused = !paused;
    pauseBtn.textContent = paused ? "Resume" : "Pause";
    pauseBtn.classList.toggle("btn-primary", paused);
  });
  clearBtn.addEventListener("click", () => {
    lines = [];
    pending = [];
    outEl.innerHTML = "";
    countEl.textContent = "0";
  });

  return {
    push(item) {
      if (paused) return;
      pending.push(item);
      if (!rafScheduled) {
        rafScheduled = true;
        requestAnimationFrame(flush);
      }
    },
  };
}

const logsStream = createLogStream(elLogsOut, elLogsCount, elLogsFilter, elLogsPause, elLogsClear);
const telStream = createLogStream(elTelOut, elTelCount, elTelFilter, elTelPause, elTelClear);

// --- Message dispatch ---
function handleMessage(msg) {
  if (!msg || !msg.type) return;

  if (msg.type === "startup_error") {
    elBanner.textContent = localUi ? "Emulator startup failed. Open Paths for details." : "Emulator startup failed.";
    elBanner.classList.remove("hidden");
    return;
  }

  if (msg.type === "layout") {
    layout = msg;
    table.renderLayout(layout);
    panZoom.setBase(layout.table?.w || 300, layout.table?.h || 180);   // keeps the current view on reconnect
    // Populate CAN ID autocomplete datalist
    elCanIdList.innerHTML = "";
    for (const [idHex, name] of Object.entries(layout.can_ids || {})) {
      const opt = document.createElement("option");
      opt.value = idHex;
      opt.label = name;
      elCanIdList.appendChild(opt);
    }
    if (selectedDeviceId) selectDevice(selectedDeviceId);
    return;
  }

  if (msg.type === "state") {
    latestState = msg;
    updateTopBar(msg);
    table.updateState(msg);
    updateSidePanel(msg);
    // Update telemetry summary if PIT/TEL readouts are present
    const v = msg.values || {};
    if (v["PIT.rx"] !== undefined || v["TEL.link_frames"] !== undefined) {
      const parts = [];
      if (v["PIT.rx"] !== undefined) parts.push(`Pit RX: ${v["PIT.rx"]}`);
      if (v["PIT.last"] !== undefined) parts.push(`Last: ${v["PIT.last"]}`);
      if (v["TEL.link_frames"] !== undefined) parts.push(`TEL out: ${v["TEL.link_frames"]}`);
      elTelSummary.textContent = parts.join(" · ");
    }
    return;
  }

  if (msg.type === "can") {
    enqueueCanFrames(msg.frames);
    return;
  }

  if (msg.type === "log") {
    const src = String(msg.source || "");
    if (src === "telemetry" || src.startsWith("telemetry:")) {
      telStream.push(msg);
    } else {
      logsStream.push(msg);
    }
    return;
  }

  // Forward-compatible support if server ever sends a dedicated "telemetry" message type
  if (msg.type === "telemetry") {
    const text = msg.text || JSON.stringify(msg.frame || msg);
    telStream.push({ source: "telemetry", text });
  }
}

// --- WebSocket connection with 2 s reconnect ---
function setConnectionState(state) {
  elConnDot.classList.remove("connected", "disconnected", "mock");
  elConnDot.classList.add(state);
  elBanner.textContent = restartingForPaths
    ? "Restarting the emulator with the saved checkout paths…"
    : "Disconnected from emulator server — retrying every 2 s…";
  elBanner.classList.toggle("hidden", state !== "disconnected");
}

function connectWs() {
  if (reconnectTimer) {
    clearTimeout(reconnectTimer);
    reconnectTimer = null;
  }
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  const url = `${proto}//${window.location.host}/ws`;

  let socket;
  try {
    socket = new WebSocket(url);
  } catch {
    setConnectionState("disconnected");
    scheduleReconnect();
    return;
  }
  ws = socket;

  socket.addEventListener("open", () => {
    restartingForPaths = false;
    setConnectionState("connected");
  });

  socket.addEventListener("message", (evt) => {
    try {
      const msg = JSON.parse(evt.data);
      handleMessage(msg);
    } catch (err) {
      console.warn("Malformed server message:", err);
    }
  });

  socket.addEventListener("close", () => {
    if (ws === socket) ws = null;
    setConnectionState("disconnected");
    scheduleReconnect();
  });

  socket.addEventListener("error", () => {
    // close event will follow and trigger reconnect
  });
}

function scheduleReconnect() {
  if (reconnectTimer || isMock) return;
  reconnectTimer = setTimeout(() => {
    reconnectTimer = null;
    connectWs();
  }, RECONNECT_MS);
}

// --- Boot ---
if (isMock) {
  elMockBadge.classList.remove("hidden");
  setConnectionState("mock");
  mockHandle = startMockBackend(handleMessage);
} else {
  setConnectionState("disconnected");
  connectWs();
}
