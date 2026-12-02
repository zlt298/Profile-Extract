"use strict";
// Display coordinates are (x, -y): model y-up is flipped into SVG's y-down space.

const $ = (id) => document.getElementById(id);
const svg = $("view");
const NS = "http://www.w3.org/2000/svg";

const S = {
  info: null,
  segs: [],
  byId: new Map(),
  view: { x: 0, y: 0, w: 100, h: 100 },
  mode: "region",
  cands: [],
  ci: -1,
  edges: new Set(),
  faces: null,          // faces of the current selection (null for manual selections)
  report: null,
  flip: false,
  history: [],
  hoverId: null,
};

// ------------------------------------------------------------------ Python worker
// The desktop tool talks to a Flask server; here the same Python runs in a Web Worker
// (Pyodide), and api("/api/<name>", body) is forwarded to webapi.<name>(body) there.
const APP_VERSION = "2";
const worker = new Worker(`worker.js?v=${APP_VERSION}`);
const pending = new Map();
let nextId = 0, pyReady = false, pyFatal = null;

worker.onmessage = (evt) => {
  const m = evt.data;
  if (m.progress) { setLoading(m.progress); return; }
  if (m.ready) { pyReady = true; setLoading(null); return; }
  if (m.fatal) { pyFatal = m.fatal; setLoading(null, "Could not start Python: " + m.fatal); return; }
  const p = pending.get(m.id);
  if (!p) return;
  pending.delete(m.id);
  m.error !== undefined ? p.reject(new Error(m.error)) : p.resolve(m.result);
};
worker.onerror = (evt) => setLoading(null, "Could not start Python: " + (evt.message || "worker error"));

function callWorker(method, args, transfer = []) {
  return new Promise((resolve, reject) => {
    const id = ++nextId;
    pending.set(id, { resolve, reject });
    worker.postMessage({ id, method, args }, transfer);
  });
}

async function api(path, body) {
  const busy = setTimeout(() => ($("busy").hidden = false), 250);
  try {
    return await callWorker(path.replace(/^\/api\//, ""), body);
  } finally {
    clearTimeout(busy);
    $("busy").hidden = true;
  }
}

function setLoading(text, error) {
  const box = $("loading");
  $("loadingText").textContent = error || text || "";
  box.classList.toggle("error", !!error);
  box.hidden = !text && !error;
  $("btnOpen").disabled = !!pyFatal;
}

// ------------------------------------------------------------------ helpers

function el(tag, attrs = {}, parent) {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  if (parent) parent.appendChild(e);
  return e;
}

const f3 = (v) => (Math.round(v * 1000) / 1000).toString();

function segD(s, sx = 1, ox = 0, oy = 0) {
  // sx/ox/oy allow simple transforms for the preview (scale is applied by viewBox)
  const X = (p) => f3(p[0] * sx + ox), Y = (p) => f3(-(p[1] + oy));
  if (s.k === "l") return `M${X(s.p0)} ${Y(s.p0)}L${X(s.p1)} ${Y(s.p1)}`;
  const large = s.sw > Math.PI ? 1 : 0;
  if (s.sw >= 2 * Math.PI - 1e-9) {
    const m = [s.c[0] + s.r * Math.cos(s.a0 + Math.PI), s.c[1] + s.r * Math.sin(s.a0 + Math.PI)];
    return `M${X(s.p0)} ${Y(s.p0)}A${s.r} ${s.r} 0 1 0 ${X(m)} ${Y(m)}A${s.r} ${s.r} 0 1 0 ${X(s.p1)} ${Y(s.p1)}`;
  }
  return `M${X(s.p0)} ${Y(s.p0)}A${f3(s.r)} ${f3(s.r)} 0 ${large} 0 ${X(s.p1)} ${Y(s.p1)}`;
}

function showDialog(msg, okText = "OK", cancel = true) {
  return new Promise((resolve) => {
    const d = $("dlg");
    $("dlgMsg").textContent = msg;
    $("dlgOk").textContent = okText;
    $("dlgCancel").hidden = !cancel;
    d.onclose = () => resolve(d.returnValue === "ok");
    d.returnValue = "";
    d.showModal();
  });
}

// ------------------------------------------------------------------ view
function applyView() {
  const v = S.view;
  svg.setAttribute("viewBox", `${v.x} ${v.y} ${v.w} ${v.h}`);
  drawMarkers();
}

function pxSize() {
  return S.view.w / Math.max(1, svg.clientWidth);
}

function fit() {
  const e = S.info.frame || S.info.extents;
  const cw = svg.clientWidth || 800, ch = svg.clientHeight || 600;
  const w0 = e[2] - e[0], h0 = e[3] - e[1];
  const pad = 1.04;
  let w = w0 * pad, h = h0 * pad;
  if (w / h > cw / ch) h = w * ch / cw; else w = h * cw / ch;
  S.view = { x: (e[0] + e[2]) / 2 - w / 2, y: -(e[1] + e[3]) / 2 - h / 2, w, h };
  applyView();
}

function onResize() {
  const cw = svg.clientWidth, ch = svg.clientHeight;
  if (!cw || !ch) return;
  const cx = S.view.x + S.view.w / 2, cy = S.view.y + S.view.h / 2;
  S.view.h = S.view.w * ch / cw;
  S.view.x = cx - S.view.w / 2;
  S.view.y = cy - S.view.h / 2;
  applyView();
}

function toModel(evt) {
  const r = svg.getBoundingClientRect();
  const dx = S.view.x + (evt.clientX - r.left) / r.width * S.view.w;
  const dy = S.view.y + (evt.clientY - r.top) / r.height * S.view.h;
  return [dx, -dy];
}

svg.addEventListener("wheel", (evt) => {
  evt.preventDefault();
  const r = svg.getBoundingClientRect();
  const fx = (evt.clientX - r.left) / r.width, fy = (evt.clientY - r.top) / r.height;
  const k = Math.pow(1.0015, evt.deltaY * (evt.deltaMode === 1 ? 30 : 1));
  const v = S.view;
  const mx = v.x + fx * v.w, my = v.y + fy * v.h;
  v.w *= k; v.h *= k;
  v.x = mx - fx * v.w; v.y = my - fy * v.h;
  applyView();
}, { passive: false });

let pan = null, lastMiddle = 0;
svg.addEventListener("pointerdown", (evt) => {
  if (evt.button === 1) {
    evt.preventDefault();
    const now = performance.now();
    if (now - lastMiddle < 350) { fit(); lastMiddle = 0; return; }
    lastMiddle = now;
    pan = { x: evt.clientX, y: evt.clientY, vx: S.view.x, vy: S.view.y };
    svg.setPointerCapture(evt.pointerId);
    svg.classList.add("panning");
  }
});
svg.addEventListener("pointermove", (evt) => {
  if (pan) {
    const k = pxSize();
    S.view.x = pan.vx - (evt.clientX - pan.x) * k;
    S.view.y = pan.vy - (evt.clientY - pan.y) * k;
    applyView();
    return;
  }
  updateHover(evt);
});
svg.addEventListener("pointerup", (evt) => {
  if (pan && evt.button === 1) {
    pan = null;
    svg.releasePointerCapture(evt.pointerId);
    svg.classList.remove("panning");
  }
});
svg.addEventListener("mousedown", (evt) => { if (evt.button === 1) evt.preventDefault(); });
svg.addEventListener("auxclick", (evt) => { if (evt.button === 1) evt.preventDefault(); });
svg.addEventListener("contextmenu", (evt) => evt.preventDefault());
window.addEventListener("resize", onResize);

// ------------------------------------------------------------------ geometry picking
function distToSeg(s, p) {
  if (s.k === "l") {
    const [x0, y0] = s.p0, [x1, y1] = s.p1;
    const dx = x1 - x0, dy = y1 - y0, l2 = dx * dx + dy * dy;
    let t = l2 ? ((p[0] - x0) * dx + (p[1] - y0) * dy) / l2 : 0;
    t = Math.max(0, Math.min(1, t));
    return Math.hypot(p[0] - (x0 + t * dx), p[1] - (y0 + t * dy));
  }
  const a = Math.atan2(p[1] - s.c[1], p[0] - s.c[0]);
  let d = (a - s.a0) % (2 * Math.PI);
  if (d < 0) d += 2 * Math.PI;
  if (d <= s.sw) return Math.abs(Math.hypot(p[0] - s.c[0], p[1] - s.c[1]) - s.r);
  return Math.min(Math.hypot(p[0] - s.p0[0], p[1] - s.p0[1]), Math.hypot(p[0] - s.p1[0], p[1] - s.p1[1]));
}

function nearestSeg(p, px = 8) {
  const tol = px * pxSize();
  let best = null, bd = tol;
  for (const s of S.segs) {
    if (s.v === "axis" && S.mode === "ignore") continue;
    const d = distToSeg(s, p);
    if (d < bd) { bd = d; best = s; }
  }
  return best;
}

function updateHover(evt) {
  const hov = $("hover");
  if (!["edge", "manual", "ignore"].includes(S.mode)) {
    hov.setAttribute("d", "");
    $("hint").textContent = coordText(toModel(evt));
    return;
  }
  const p = toModel(evt);
  const s = nearestSeg(p);
  S.hoverId = s ? s.id : null;
  hov.setAttribute("d", s ? segD(s) : "");
  $("hint").textContent = coordText(p) + (s ? `  ·  ${s.k === "l" ? "line" : "arc R" + f3(s.r)}  ${s.layer}` : "");
}

function coordText(p) {
  const ay = S.info && S.info.axis_y;
  const r = ay == null ? "" : `  r=${f3(Math.abs(p[1] - ay))}`;
  return `x=${f3(p[0])}  y=${f3(p[1])}${r}`;
}

// ------------------------------------------------------------------ click handling
svg.addEventListener("click", async (evt) => {
  if (evt.button !== 0 || !S.info) return;
  const p = toModel(evt);
  try {
    if (S.mode === "region") {
      if (evt.shiftKey && S.faces) await toggleRegion(p);
      else await pickAt({ x: p[0], y: p[1] }, "No closed region here. Try Edge mode, a larger max gap, or Manual mode.");
    } else if (S.mode === "edge") {
      const s = nearestSeg(p);
      if (s) await pickAt({ edge: s.id }, "This element does not bound a closed region.");
    } else if (S.mode === "manual") {
      const s = nearestSeg(p);
      if (s) {
        pushHistory();
        if (S.edges.has(s.id)) S.edges.delete(s.id); else S.edges.add(s.id);
        S.faces = null;
        S.cands = []; S.ci = -1;
        await refreshSelection();
      }
    } else if (S.mode === "axis") {
      await setAxis(p[1]);
    } else if (S.mode === "ignore") {
      const s = nearestSeg(p);
      if (s && s.h) {
        const ign = new Set(S.info.settings.ignored_handles);
        ign.add(s.h);
        await updateSettings({ ignored_handles: [...ign] }, "Element ignored. Selection cleared.");
      }
    }
  } catch (err) {
    showDialog(String(err.message || err), "OK", false);
  }
});

async function pickAt(body, emptyMsg) {
  const res = await api("/api/pick", body);
  pushHistory();
  S.cands = res.candidates;
  if (!S.cands.length) {
    S.ci = -1; S.edges = new Set(); S.faces = null; S.report = null;
    renderSelection();
    setStatus(emptyMsg, "warn");
    renderCands();
    updatePreview();
    return;
  }
  selectCand(0);
}

async function toggleRegion(p) {
  const res = await api("/api/faces_at", { x: p[0], y: p[1] });
  if (!res.region.length) return;
  const cur = new Set(S.faces);
  const inside = res.region.every((f) => cur.has(f));
  for (const f of res.region) inside ? cur.delete(f) : cur.add(f);
  if (!cur.size) { clearSelection(); return; }
  const info = await api("/api/union", { faces: [...cur] });
  pushHistory();
  S.cands = [info, ...S.cands.filter((c) => c.label !== "combined selection")];
  selectCand(0);
}

function selectCand(i) {
  if (!S.cands.length) return;
  S.ci = (i + S.cands.length) % S.cands.length;
  const c = S.cands[S.ci];
  S.edges = new Set(c.edges);
  S.faces = c.faces;
  S.report = c.report;
  renderCands();
  renderSelection();
  updatePreview();
}

function clearSelection() {
  pushHistory();
  S.cands = []; S.ci = -1; S.edges = new Set(); S.faces = null; S.report = null;
  renderCands(); renderSelection(); updatePreview();
  setStatus(modeHelp(), "");
}

function pushHistory() {
  S.history.push({ cands: S.cands, ci: S.ci, edges: new Set(S.edges), faces: S.faces, report: S.report });
  if (S.history.length > 100) S.history.shift();
}

function undo() {
  const h = S.history.pop();
  if (!h) return;
  Object.assign(S, { cands: h.cands, ci: h.ci, edges: h.edges, faces: h.faces, report: h.report });
  renderCands();
  refreshSelection();
}

async function refreshSelection() {
  renderSelection();
  await updatePreview();
}

// ------------------------------------------------------------------ rendering
function renderCands() {
  const ol = $("cands");
  ol.innerHTML = "";
  S.cands.forEach((c, i) => {
    const li = document.createElement("li");
    li.className = i === S.ci ? "on" : "";
    const name = document.createElement("span");
    name.textContent = `${i + 1}. ${c.label || "region"}`;
    const meta = document.createElement("span");
    meta.className = "meta";
    meta.textContent = `${c.report && c.report.closed ? "closed" : "open"} · ${Math.round(c.area)} mm²`;
    li.append(name, meta);
    li.onclick = () => selectCand(i);
    ol.appendChild(li);
  });
}

function renderSelection() {
  const sel = $("selEdges"), virt = $("virtEdges");
  sel.innerHTML = ""; virt.innerHTML = "";
  let real = "";
  for (const id of S.edges) {
    const s = S.byId.get(id);
    if (!s) continue;
    if (s.v) el("path", { d: segD(s), class: s.v }, virt);
    else if (centerlineHandles.has(s.h)) el("path", { d: segD(s), class: "cl" }, virt);
    else real += segD(s);
  }
  if (real) el("path", { d: real }, sel);
  const c = S.cands[S.ci];
  $("candFill").setAttribute("d", c && c.poly ? c.poly : "");
  drawMarkers();
  $("btnSave").disabled = S.edges.size === 0;
  $("btnFlip").disabled = S.edges.size === 0;
}

function drawMarkers() {
  const g = $("markers");
  if (!g) return;
  g.innerHTML = "";
  const rep = S.report;
  const ax = $("axisLine");
  if (S.info && S.info.axis_y != null) {
    const e = S.info.frame || S.info.extents;
    ax.setAttribute("x1", e[0]); ax.setAttribute("x2", e[2]);
    ax.setAttribute("y1", -S.info.axis_y); ax.setAttribute("y2", -S.info.axis_y);
  } else {
    ["x1", "x2", "y1", "y2"].forEach((k) => ax.setAttribute(k, 0));
  }
  if (!rep) return;
  const r = 6 * pxSize();
  for (const p of rep.junctions || []) el("circle", { cx: p[0], cy: -p[1], r: r * 0.7, class: "junction" }, g);
  for (const p of [...(rep.open || []), ...(rep.branches || [])]) el("circle", { cx: p[0], cy: -p[1], r: r * 1.6, class: "open pulse" }, g);
}

function setStatus(text, cls) {
  const st = $("status");
  st.textContent = text;
  st.className = "status " + (cls || "");
}

async function updatePreview() {
  const pv = $("preview");
  pv.innerHTML = "";
  $("count").textContent = "";
  $("orient").textContent = "";
  const notes = $("notes");
  notes.innerHTML = "";
  if (!S.edges.size) {
    if (!S.cands.length) setStatus(modeHelp(), "");
    return;
  }
  const res = await api("/api/preview", { edges: [...S.edges], flip: S.flip });
  S.report = res.report;
  drawMarkers();
  const rep = res.report;
  if (rep.closed) setStatus(`Closed profile · ${res.count} elements. Press Enter to save.`, "ok");
  else {
    const n = rep.open.length + rep.branches.length;
    setStatus(`Profile is not closed: ${n} problem point(s) marked in red.`, "warn");
  }
  const note = (t, cls = "") => { const d = document.createElement("div"); d.textContent = t; if (cls) d.className = cls; notes.appendChild(d); };
  const virt = rep.virtual.map((i) => S.byId.get(i)).filter(Boolean);
  const gaps = virt.filter((s) => s.v === "gap").length;
  const axis = virt.filter((s) => s.v === "axis").length;
  if (axis) note("Closed along the rotation axis (cyan).", "info");
  if (gaps) note(`${gaps} small gap(s) bridged (orange). Check them before saving.`);
  const cl = [...S.edges].filter((i) => { const s = S.byId.get(i); return s && !s.v && centerlineHandles.has(s.h); }).length;
  if (cl) note(`${cl} element(s) drawn in a centre-line linetype are used as outline (dash-dot). Check them before saving.`);
  const c = S.cands[S.ci];
  if (c && c.slivers && c.slivers.length) note("Includes a thin sliver next to the outline (two outlines drawn close together). If that is an old outline, pick the next candidate (Tab).");
  if (rep.junctions.length && S.mode !== "manual") note(`${rep.junctions.length} junction(s) on the outline (yellow). Tab shows other interpretations.`, "info");
  if (res.ambiguous) note("Largest diameter is at both ends; check the orientation and use Flip if needed.");
  if (res.below_axis) note("Lower half selected; it is mirrored onto the top half.", "info");
  $("orient").textContent = res.mirrored ? "mirrored L/R" : "as drawn";
  $("count").textContent = `${res.count} entities`;
  drawPreview(res.segs);
}

function drawPreview(segs) {
  const pv = $("preview");
  if (!segs.length) return;
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const s of segs) {
    const pts = [s.p0, s.p1];
    if (s.k === "a") for (let i = 0; i <= 8; i++) {
      const a = s.a0 + s.sw * i / 8; pts.push([s.c[0] + s.r * Math.cos(a), s.c[1] + s.r * Math.sin(a)]);
    }
    for (const p of pts) { x0 = Math.min(x0, p[0]); x1 = Math.max(x1, p[0]); y0 = Math.min(y0, p[1]); y1 = Math.max(y1, p[1]); }
  }
  y0 = Math.min(y0, 0); x1 = Math.max(x1, 0);
  const w = x1 - x0, h = y1 - y0, pad = Math.max(w, h) * 0.08;
  pv.setAttribute("viewBox", `${x0 - pad} ${-y1 - pad} ${w + 2 * pad} ${h + 2 * pad}`);
  el("line", { x1: x0 - pad, x2: x1 + pad, y1: 0, y2: 0 }, pv);
  el("path", { class: "p", d: segs.map((s) => segD(s)).join("") }, pv);
  el("circle", { cx: 0, cy: 0, r: Math.max(w, h) * 0.012 }, pv);
}

// ------------------------------------------------------------------ settings, axis
async function updateSettings(patch, msg) {
  await api("/api/settings", patch);
  await loadState();
  await loadTopology();
  S.cands = []; S.ci = -1; S.edges = new Set(); S.faces = null; S.report = null; S.history = [];
  renderCands(); renderSelection(); updatePreview();
  setStatus(msg || "Settings applied. Pick the profile again.", "");
}

async function setAxis(yClick) {
  const snapPx = 12 * pxSize();
  let y = yClick;
  for (const c of S.info.axis_candidates) if (Math.abs(c.y - yClick) < snapPx) { y = c.y; break; }
  if (y === yClick) {
    // snap to a horizontal element under the cursor
    for (const s of S.segs) {
      if (s.k === "l" && Math.abs(s.p0[1] - s.p1[1]) < 1e-6 && Math.abs(s.p0[1] - yClick) < snapPx) { y = s.p0[1]; break; }
    }
  }
  await updateSettings({ axis_y: y }, `Axis set to y=${f3(y)}.`);
  setMode("region");
}

function renderSettings() {
  const st = S.info.settings;
  $("tol").value = st.tol;
  $("maxGap").value = st.max_gap;
  $("planarize").checked = st.planarize;
  $("blocks").checked = st.include_blocks;
  $("blocks").disabled = !S.info.has_blocks;
  $("clOutline").checked = st.centerline_outline;
  $("clOutline").disabled = !S.info.centerline_handles.length;
  $("clCount").textContent = S.info.centerline_handles.length ? `(${S.info.centerline_handles.length} found)` : "";
  $("axisVal").textContent = S.info.axis_y == null ? "not set (use Axis mode)" : f3(S.info.axis_y);
  $("ignCount").textContent = st.ignored_handles.length;
  const box = $("layers");
  box.innerHTML = "";
  for (const L of S.info.layers) {
    const lab = document.createElement("label");
    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.checked = !st.disabled_layers.includes(L.name);
    cb.onchange = () => {
      const dis = new Set(S.info.settings.disabled_layers);
      cb.checked ? dis.delete(L.name) : dis.add(L.name);
      updateSettings({ disabled_layers: [...dis] });
    };
    const txt = document.createElement("span");
    txt.textContent = `${L.name} (${L.count})`;
    lab.append(cb, txt);
    box.appendChild(lab);
  }
}

$("tol").onchange = () => updateSettings({ tol: parseFloat($("tol").value) });
$("maxGap").onchange = () => updateSettings({ max_gap: parseFloat($("maxGap").value) });
$("planarize").onchange = () => updateSettings({ planarize: $("planarize").checked });
$("blocks").onchange = () => updateSettings({ include_blocks: $("blocks").checked });
$("clOutline").onchange = () => updateSettings({ centerline_outline: $("clOutline").checked });
$("btnClearIgn").onclick = () => updateSettings({ ignored_handles: [] });

// ------------------------------------------------------------------ modes & keys
function modeHelp() {
  return {
    region: "Click inside the part to pick its profile region.",
    edge: "Click a line or arc of the profile outline.",
    manual: "Click elements to add or remove them from the profile.",
    axis: "Click on the rotation axis (snaps to centre lines).",
    ignore: "Click an element (e.g. a box or symbol over the part) to ignore it.",
  }[S.mode];
}

function setMode(m) {
  S.mode = m;
  document.querySelectorAll(".modes button").forEach((b) => b.classList.toggle("on", b.dataset.mode === m));
  $("hover").setAttribute("d", "");
  if (!S.edges.size) setStatus(modeHelp(), "");
}
document.querySelectorAll(".modes button").forEach((b) => (b.onclick = () => setMode(b.dataset.mode)));

async function save() {
  if (!S.edges.size) return;
  if (S.report && !S.report.closed) {
    if (!(await showDialog("The profile is not closed. Save it anyway?", "Save anyway"))) return;
  }
  const res = await api("/api/save", { edges: [...S.edges], flip: S.flip });
  download(res.saved, res.dxf);
  setStatus(`Downloaded ${res.saved}`, "ok");
  $("outPath").textContent = "Downloaded: " + res.saved;
}

function download(name, text) {
  const url = URL.createObjectURL(new Blob([text], { type: "application/dxf" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
}

$("btnSave").onclick = () => save().catch((e) => showDialog(String(e.message || e), "OK", false));
$("btnFit").onclick = () => { if (S.info) fit(); };
$("btnFlip").onclick = () => { S.flip = !S.flip; updatePreview(); };

window.addEventListener("keydown", (evt) => {
  if (evt.target.tagName === "INPUT" || $("dlg").open) return;
  const k = evt.key.toLowerCase();
  if (k === "o" && (evt.ctrlKey || evt.metaKey)) { evt.preventDefault(); $("fileInput").click(); return; }
  if (!S.info) return;
  if (k === "tab") { evt.preventDefault(); if (S.cands.length) selectCand(S.ci + (evt.shiftKey ? -1 : 1)); }
  else if (k === "escape") clearSelection();
  else if (k === "enter") save().catch((e) => showDialog(String(e.message || e), "OK", false));
  else if (k === "z" && (evt.ctrlKey || evt.metaKey)) { evt.preventDefault(); undo(); }
  else if (evt.ctrlKey || evt.metaKey || evt.altKey) return;
  else if (k === "f") fit();
  else if (k === "x") { if (S.edges.size) { S.flip = !S.flip; updatePreview(); } }
  else if ({ r: 1, e: 1, m: 1, a: 1, i: 1 }[k]) setMode({ r: "region", e: "edge", m: "manual", a: "axis", i: "ignore" }[k]);
});

// ------------------------------------------------------------------ loading
let centerlineHandles = new Set();   // outline elements drawn in a centre-line linetype

async function loadState() {
  S.info = await api("/api/state");
  centerlineHandles = new Set(S.info.settings.centerline_outline ? S.info.centerline_handles : []);
  $("fileName").textContent = S.info.name;
  $("fileName").title = S.info.source;
  document.title = `${S.info.name} · Profile Extractor`;
  $("outPath").textContent = "Downloads as: " + S.info.output;
  renderSettings();
}

async function loadTopology() {
  const t = await api("/api/topology");
  S.segs = t.segs;
  S.byId = new Map(S.segs.map((s) => [s.id, s]));
}

async function loadBackground() {
  const bg = await api("/api/background");
  const g = $("bg");
  g.innerHTML = "";
  for (const f of bg.fills) el("path", { d: f.d, fill: f.color, class: "fill" }, g);
  for (const s of bg.strokes) el("path", { d: s.d, stroke: s.color }, g);
  if (bg.warning) $("hint").textContent = bg.warning;
}

async function init() {
  S.cands = []; S.ci = -1; S.edges = new Set(); S.faces = null; S.report = null; S.history = []; S.flip = false;
  await loadState();
  await Promise.all([loadTopology(), loadBackground()]);
  fit();
  renderCands(); renderSelection(); updatePreview();
  setMode("region");
}

// ------------------------------------------------------------------ opening a local file
// The file is read in the browser and handed to the worker; it is never uploaded.
async function openFile(file) {
  if (!file) return;
  if (!/\.dxf$/i.test(file.name)) {
    const dwg = /\.dwg$/i.test(file.name);
    await showDialog(dwg
      ? "DWG files can't be read in the browser. Save the drawing as DXF in AutoCAD (or another CAD program) and open that."
      : "Please choose a .dxf file.", "OK", false);
    return;
  }
  $("empty").hidden = true;
  const busy = $("busy");
  busy.textContent = `Reading ${file.name}…`;
  busy.hidden = false;
  try {
    const data = await file.arrayBuffer();
    await callWorker("open", { name: file.name, data }, [data]);
    await init();
  } catch (err) {
    if (!S.info) $("empty").hidden = false;
    showDialog(`Could not open ${file.name}:\n${err.message || err}`, "OK", false);
  } finally {
    busy.hidden = true;
    busy.textContent = "Working…";
  }
}

$("btnOpen").onclick = () => $("fileInput").click();
$("btnOpenEmpty").onclick = () => $("fileInput").click();
$("fileInput").onchange = (evt) => {
  const f = evt.target.files[0];
  evt.target.value = "";            // allow re-opening the same file
  openFile(f);
};

const stage = $("stage");
["dragenter", "dragover"].forEach((t) => stage.addEventListener(t, (evt) => {
  evt.preventDefault();
  stage.classList.add("drop");
}));
["dragleave", "drop"].forEach((t) => stage.addEventListener(t, (evt) => {
  evt.preventDefault();
  stage.classList.remove("drop");
}));
stage.addEventListener("drop", (evt) => openFile(evt.dataTransfer.files[0]));
window.addEventListener("dragover", (evt) => evt.preventDefault());
window.addEventListener("drop", (evt) => evt.preventDefault());
