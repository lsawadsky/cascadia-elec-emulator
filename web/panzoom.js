// Pan and zoom for the bench SVG, done by moving its viewBox.
//   wheel / trackpad pinch: zoom around the cursor
//   drag (left button, anywhere): pan; a drag never counts as a click, so it won't toggle a cable
//   two-finger touch: pinch to zoom, drag to pan
//   buttons: + / − / Fit (also keys + - 0 when the table has focus)

export function attachPanZoom(svg, container) {
  let base = null;            // the full table: {x, y, w, h}
  let view = null;            // current viewBox
  const MIN_W_FRAC = 0.08;    // most zoomed in: 8 % of the table width
  const MAX_W_FRAC = 1.6;     // most zoomed out

  function apply() {
    svg.setAttribute("viewBox", `${view.x} ${view.y} ${view.w} ${view.h}`);
  }

  function setBase(w, h) {
    const same = base && base.w === w && base.h === h;
    base = { x: 0, y: 0, w, h };
    if (!same || !view) view = { ...base };
    apply();
  }

  function fit() {
    if (!base) return;
    view = { ...base };
    apply();
  }

  // Client (px) -> SVG user units, honouring preserveAspectRatio.
  function toSvg(clientX, clientY) {
    const m = svg.getScreenCTM();
    if (!m) return { x: 0, y: 0 };
    const p = new DOMPoint(clientX, clientY).matrixTransform(m.inverse());
    return { x: p.x, y: p.y };
  }

  function zoomAt(clientX, clientY, factor) {
    if (!view) return;
    const w = Math.min(base.w * MAX_W_FRAC, Math.max(base.w * MIN_W_FRAC, view.w / factor));
    const f = view.w / w;
    if (f === 1) return;
    const p = toSvg(clientX, clientY);
    view = { x: p.x - (p.x - view.x) / f, y: p.y - (p.y - view.y) / f, w, h: view.h / f };
    apply();
  }

  function zoomCentre(factor) {
    const r = svg.getBoundingClientRect();
    zoomAt(r.left + r.width / 2, r.top + r.height / 2, factor);
  }

  // ---- wheel (mouse wheel and trackpad pinch, which arrives as ctrl+wheel)
  svg.addEventListener("wheel", (e) => {
    if (!view) return;
    e.preventDefault();
    const k = e.ctrlKey ? 0.01 : 0.0015;
    zoomAt(e.clientX, e.clientY, Math.exp(-e.deltaY * k));
  }, { passive: false });

  // ---- pointer drag / pinch
  const pointers = new Map();     // pointerId -> {x, y}
  let drag = null;                // {startX, startY, view, moved}
  let pinch = null;               // {dist, midX, midY}
  let suppressClick = false;

  function isControl(target) {
    return !!(target.closest && target.closest(".svg-inline-ctrl, input, select, button, textarea"));
  }

  svg.addEventListener("pointerdown", (e) => {
    if (!view || isControl(e.target)) return;
    if (e.pointerType === "mouse" && e.button !== 0 && e.button !== 1) return;
    pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (pointers.size === 1) {
      drag = { startX: e.clientX, startY: e.clientY, view: { ...view }, moved: false, id: e.pointerId };
    } else if (pointers.size === 2) {
      const [a, b] = [...pointers.values()];
      pinch = { dist: Math.hypot(a.x - b.x, a.y - b.y), midX: (a.x + b.x) / 2, midY: (a.y + b.y) / 2 };
      drag = null;
    }
  });

  svg.addEventListener("pointermove", (e) => {
    if (!pointers.has(e.pointerId)) return;
    pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (pinch && pointers.size === 2) {
      const [a, b] = [...pointers.values()];
      const dist = Math.hypot(a.x - b.x, a.y - b.y);
      const midX = (a.x + b.x) / 2, midY = (a.y + b.y) / 2;
      if (pinch.dist > 0) zoomAt(midX, midY, dist / pinch.dist);
      panBy(midX - pinch.midX, midY - pinch.midY);
      pinch = { dist, midX, midY };
      suppressClick = true;
      return;
    }
    if (!drag || e.pointerId !== drag.id) return;
    const dx = e.clientX - drag.startX, dy = e.clientY - drag.startY;
    if (!drag.moved && Math.hypot(dx, dy) < 4) return;
    if (!drag.moved) {
      drag.moved = true;
      svg.setPointerCapture?.(e.pointerId);
      svg.classList.add("panning");
    }
    const s = svgPerPx();
    view = { ...drag.view, x: drag.view.x - dx * s, y: drag.view.y - dy * s };
    apply();
  });

  function svgPerPx() {
    const r = svg.getBoundingClientRect();
    // with "meet", the scale is set by the tighter of the two axes
    return Math.max(view.w / r.width, view.h / r.height);
  }

  function panBy(dxPx, dyPx) {
    const s = svgPerPx();
    view = { ...view, x: view.x - dxPx * s, y: view.y - dyPx * s };
    apply();
  }

  function endPointer(e) {
    if (!pointers.has(e.pointerId)) return;
    pointers.delete(e.pointerId);
    if (drag && drag.moved && e.pointerId === drag.id) suppressClick = true;
    if (pointers.size < 2) pinch = null;
    if (pointers.size === 0) {
      drag = null;
      svg.classList.remove("panning");
    }
  }
  svg.addEventListener("pointerup", endPointer);
  svg.addEventListener("pointercancel", endPointer);

  // A drag shouldn't also select a device or toggle a cable.
  svg.addEventListener("click", (e) => {
    if (suppressClick) {
      e.stopPropagation();
      e.preventDefault();
      suppressClick = false;
    }
  }, true);

  // ---- buttons
  const bar = document.createElement("div");
  bar.id = "zoom-controls";
  for (const [label, title, fn] of [
    ["+", "Zoom in (+)", () => zoomCentre(1.4)],
    ["−", "Zoom out (−)", () => zoomCentre(1 / 1.4)],
    ["Fit", "Fit the whole table (0)", fit],
  ]) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "btn btn-sm";
    b.textContent = label;
    b.title = title;
    b.addEventListener("click", fn);
    bar.appendChild(b);
  }
  container.appendChild(bar);

  window.addEventListener("keydown", (e) => {
    const t = e.target;
    if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable)) return;
    if (e.key === "+" || e.key === "=") zoomCentre(1.4);
    else if (e.key === "-" || e.key === "_") zoomCentre(1 / 1.4);
    else if (e.key === "0") fit();
  });

  svg.addEventListener("dblclick", (e) => {
    // double-click on empty table resets the view
    if (e.target === svg) fit();
  });

  return { setBase, fit };
}
