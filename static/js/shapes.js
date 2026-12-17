// Copyright (C) 2026 hidefbi
import { $, getJson, hexToRgb, state, t, toast } from "./core.js";
import { scaleFactor } from "./view.js";
import { applyOps, setTool } from "./tools.js";
import { groupHas, pickMember, shapeMember, startGroupDrag } from "./group.js";
import { runAction } from "./files.js";
import { placeBox } from "./editor.js";
import { sameBox } from "./images.js";
import { hideMenu, showMenu } from "./menu.js";
import { clearSelection, syncSelectionDom } from "./selection.js";
import { hideStyleBar } from "./stylebar.js";

const HIT_PT = 4;
const MIN_PT = 0.05;
const NUDGE_IDLE_MS = 200;
const ARROW_DIRS = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
let nudge = null;
const RECT_HANDLES = [
  ["nw", 0, 0], ["n", 0.5, 0], ["ne", 1, 0], ["e", 1, 0.5],
  ["se", 1, 1], ["s", 0.5, 1], ["sw", 0, 1], ["w", 0, 0.5],
];
const CLOSED = ["rect", "ellipse", "triangle"];
const SHAPE_KINDS = ["line", "arrow", "rect", "ellipse", "triangle"];
const boxShapes = new WeakMap();

export async function ensureShapes() {
  const key = `${state.docId}:${state.page}:${state.info.version}`;
  if (state.shapeCache.key !== key) {
    const res = await getJson(`/api/docs/${state.docId}/pages/${state.page}/shapes`);
    state.shapeCache = { key, shapes: res.shapes, clipped: res.clipped };
    if (res.clipped) toast(t("shape_clipped"));
  }
  return state.shapeCache;
}

export function isSelectable(shape) {
  return SHAPE_KINDS.includes(shape.kind);
}

export function hitBox(shape) {
  const [x0, y0, x1, y1] = shape.rect;
  const px = x1 - x0 < 2 * HIT_PT ? HIT_PT : 0;
  const py = y1 - y0 < 2 * HIT_PT ? HIT_PT : 0;
  return [x0 - px, y0 - py, x1 + px, y1 + py];
}

export function shapeOfBox(box) {
  return boxShapes.get(box) || null;
}

export function isShapeSelected(shape) {
  const sel = state.shapeSel;
  return Boolean(sel && shape && sel.page === state.page && sel.kind === shape.kind && sameBox(sel.rect, shape.rect));
}

export function restoreShapeSelection(shapes) {
  const sel = state.shapeSel;
  if (!sel || sel.page !== state.page) {
    state.shapeSel = null;
    return;
  }
  const cx = (sel.rect[0] + sel.rect[2]) / 2;
  const cy = (sel.rect[1] + sel.rect[3]) / 2;
  let best = null;
  let bestDist = 20;
  shapes.forEach((s) => {
    if (s.kind !== sel.kind) return;
    const d = Math.hypot((s.rect[0] + s.rect[2]) / 2 - cx, (s.rect[1] + s.rect[3]) / 2 - cy);
    if (d < bestDist) { bestDist = d; best = s; }
  });
  state.shapeSel = best ? { page: state.page, kind: best.kind, rect: best.rect, points: best.points || null } : null;
  syncSelectionDom();
}

export function currentShape() {
  return state.shapeSel ? state.shapeCache.shapes.find((s) => isShapeSelected(s)) || null : null;
}

function rgbHex(c) {
  return `#${c.map((v) => Math.round(v * 255).toString(16).padStart(2, "0")).join("")}`;
}

export function syncShapeBar() {
  const bar = $("#shape-bar");
  const shape = state.tool === "select" ? currentShape() : null;
  if (!shape) {
    bar.hidden = true;
    return;
  }
  const closed = CLOSED.includes(shape.kind);
  $("#shape-stroke-on").hidden = !closed;
  $("#shape-stroke-on").checked = Boolean(shape.color);
  $("#shape-stroke").value = rgbHex(shape.color || [0, 0, 0]);
  $("#shape-fill-field").hidden = !closed;
  $("#shape-fill-on").checked = Boolean(shape.fill);
  $("#shape-fill").value = rgbHex(shape.fill || [1, 1, 1]);
  $("#shape-width").value = shape.width || 1;
  bar.hidden = false;
  const [x0, y0, x1, y1] = hitBox(shape);
  const s = scaleFactor();
  const h = bar.offsetHeight || 38;
  const w = bar.offsetWidth || 300;
  const pageWidth = $("#page-img").clientWidth;
  let top = y0 / s - h - 8;
  if (top < 4) top = y1 / s + 36;
  bar.style.left = `${Math.max(4, Math.min(x0 / s, pageWidth - w - 4))}px`;
  bar.style.top = `${top}px`;
}

function bindShapePicker() {
  $("#shape-pop").addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-kind]");
    if (!btn) return;
    state.shapeTool = btn.dataset.kind;
    setTool("shape");
    $("#shape-pop").hidden = true;
  });
}

export function bindShapeBar() {
  bindShapeMenu();
  bindShapePicker();
  const apply = () => {
    const shape = currentShape();
    if (!shape) return;
    const width = Number($("#shape-width").value);
    if (!(width >= 0.1 && width <= 50)) {
      syncShapeBar();
      return;
    }
    const stroke = $("#shape-stroke-on").checked ? hexToRgb($("#shape-stroke").value) : null;
    const fill = CLOSED.includes(shape.kind) && $("#shape-fill-on").checked ? hexToRgb($("#shape-fill").value) : null;
    runAction(() => reshapeShape(shape, geometryOf(shape), { stroke, fill, width }));
  };
  ["shape-stroke-on", "shape-stroke", "shape-fill-on", "shape-fill", "shape-width"].forEach((id) => {
    $(`#${id}`).addEventListener("change", apply);
  });
}

function geometryOf(shape) {
  return shape.points ? { points: shape.points, rect: shape.rect } : { rect: shape.rect };
}

export function selectShape(shape) {
  flushShapeNudge();
  state.group = [];
  state.selected = null;
  state.imageSel = null;
  state.shapeSel = { page: state.page, kind: shape.kind, rect: shape.rect, points: shape.points || null };
  hideStyleBar();
  syncSelectionDom();
}

export function bindShapeBox(box, shape) {
  boxShapes.set(box, shape);
  box.addEventListener("pointerdown", (e) => {
    if (e.button !== 0 || state.tool !== "select") return;
    e.preventDefault();
    hideMenu();
    if (e.shiftKey || e.metaKey || e.ctrlKey) {
      pickMember(shapeMember(shape));
      return;
    }
    if (groupHas(shapeMember(shape))) {
      startGroupDrag(e);
      return;
    }
    selectShape(shape);
    startShapeDrag(e, shape, "move");
  });
  box.addEventListener("contextmenu", (e) => {
    if (state.tool !== "select") return;
    e.preventDefault();
    hideMenu();
    selectShape(shape);
    showMenu(e.clientX, e.clientY, "shape");
  });
}

export function syncShapeHandles(el, on) {
  el.querySelectorAll(".shape-handle").forEach((h) => h.remove());
  if (!on) return;
  const shape = boxShapes.get(el);
  const [bx0, by0, bx1, by1] = hitBox(shape);
  const bw = bx1 - bx0;
  const bh = by1 - by0;
  const place = (name, x, y) => {
    const handle = document.createElement("div");
    handle.className = `shape-handle h-${name}`;
    handle.style.left = `${((x - bx0) / bw) * 100}%`;
    handle.style.top = `${((y - by0) / bh) * 100}%`;
    handle.addEventListener("pointerdown", (e) => startShapeDrag(e, shape, name));
    el.appendChild(handle);
  };
  if (shape.kind === "line" || shape.kind === "arrow") {
    place("p1", ...shape.points[0]);
    place("p2", ...shape.points[1]);
    return;
  }
  const [x0, y0, x1, y1] = shape.rect;
  RECT_HANDLES.forEach(([name, fx, fy]) => place(name, x0 + fx * (x1 - x0), y0 + fy * (y1 - y0)));
}

function boundsOf(points) {
  const xs = points.map((p) => p[0]);
  const ys = points.map((p) => p[1]);
  return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
}

function nextRect(rect, handle, dx, dy) {
  let [x0, y0, x1, y1] = rect;
  if (handle === "move") return [x0 + dx, y0 + dy, x1 + dx, y1 + dy];
  if (handle.includes("w")) x0 = Math.min(x0 + dx, x1 - MIN_PT);
  if (handle.includes("e")) x1 = Math.max(x1 + dx, x0 + MIN_PT);
  if (handle.includes("n")) y0 = Math.min(y0 + dy, y1 - MIN_PT);
  if (handle.includes("s")) y1 = Math.max(y1 + dy, y0 + MIN_PT);
  return [x0, y0, x1, y1];
}

function nextGeometry(shape, handle, dx, dy) {
  if (shape.kind === "line" || shape.kind === "arrow") {
    const points = shape.points.map(([x, y]) => [x, y]);
    if (handle === "move") {
      points.forEach((p) => { p[0] += dx; p[1] += dy; });
    } else {
      const p = points[handle === "p1" ? 0 : 1];
      p[0] += dx;
      p[1] += dy;
    }
    return { points, rect: boundsOf(points) };
  }
  return { rect: nextRect(shape.rect, handle, dx, dy) };
}

function clampGeometry(geo, page) {
  const cx = (v) => Math.min(Math.max(v, 0), page.width);
  const cy = (v) => Math.min(Math.max(v, 0), page.height);
  if (geo.points) {
    const points = geo.points.map(([x, y]) => [cx(x), cy(y)]);
    return { points, rect: boundsOf(points) };
  }
  const [x0, y0, x1, y1] = geo.rect;
  return { rect: [cx(x0), cy(y0), cx(x1), cy(y1)] };
}

export function startShapeDrag(e, shape, handle) {
  if (e.button !== 0) return;
  flushShapeNudge();
  e.preventDefault();
  e.stopPropagation();
  const s = scaleFactor();
  const start = { x: e.clientX, y: e.clientY };
  const page = state.info.pages[state.page];
  const ghost = document.createElement("div");
  ghost.className = "tl-ghost";
  placeBox(ghost, hitBox(shape));
  $("#stage").append(ghost);
  let geo = null;
  let dist = 0;
  const onMove = (ev) => {
    const dx = (ev.clientX - start.x) * s;
    const dy = (ev.clientY - start.y) * s;
    dist = Math.hypot(dx, dy);
    geo = clampGeometry(nextGeometry(shape, handle, dx, dy), page);
    placeBox(ghost, hitBox({ kind: shape.kind, rect: geo.rect }));
  };
  const onUp = () => {
    window.removeEventListener("pointermove", onMove);
    window.removeEventListener("pointerup", onUp);
    if (geo && dist > 0) runAction(() => reshapeShape(shape, geo).finally(() => ghost.remove()));
    else ghost.remove();
  };
  window.addEventListener("pointermove", onMove);
  window.addEventListener("pointerup", onUp);
}

export async function reshapeShape(shape, geo, paint = null) {
  const page = state.page;
  state.shapeSel = { page, kind: shape.kind, rect: geo.rect, points: geo.points || null };
  await applyOps([{
    type: "reshape_shape",
    page,
    kind: shape.kind,
    rect: shape.rect,
    ...(geo.points ? { points: [geo.points] } : { dest: geo.rect }),
    ...(paint ? { paint: true, stroke: paint.stroke, fill: paint.fill, width: paint.width } : {}),
  }]);
}

function ghostAt(rect) {
  const el = document.createElement("div");
  el.className = "tl-ghost";
  placeBox(el, hitBox({ rect }));
  $("#stage").append(el);
  return el;
}

export function arrowShape(e) {
  const dir = ARROW_DIRS[e.key];
  const sel = state.shapeSel;
  if (!dir || !sel || sel.page !== state.page || state.tool !== "select" || state.editor) return false;
  if (e.ctrlKey || e.metaKey || e.altKey) return false;
  e.preventDefault();
  if (!nudge) nudge = { shape: { kind: sel.kind, rect: sel.rect, points: sel.points }, dx: 0, dy: 0, ghost: null, geo: null, timer: 0 };
  const step = e.shiftKey ? 10 : 1;
  nudge.dx += dir[0] * step;
  nudge.dy += dir[1] * step;
  const geo = clampGeometry(nextGeometry(nudge.shape, "move", nudge.dx, nudge.dy), state.info.pages[state.page]);
  if (nudge.ghost) placeBox(nudge.ghost, hitBox({ rect: geo.rect }));
  else nudge.ghost = ghostAt(geo.rect);
  nudge.geo = geo;
  clearTimeout(nudge.timer);
  nudge.timer = setTimeout(flushShapeNudge, NUDGE_IDLE_MS);
  return true;
}

export function flushShapeNudge() {
  if (!nudge) return;
  const { shape, geo, ghost, timer } = nudge;
  nudge = null;
  clearTimeout(timer);
  if (!geo || geo.rect.every((v, i) => Math.abs(v - shape.rect[i]) < 0.001)) {
    ghost?.remove();
    return;
  }
  runAction(() => reshapeShape(shape, geo).finally(() => ghost.remove()));
}

export function cancelShapeNudge() {
  if (!nudge) return;
  nudge.ghost?.remove();
  clearTimeout(nudge.timer);
  nudge = null;
}

export function deleteShape() {
  const sel = state.shapeSel;
  hideMenu();
  cancelShapeNudge();
  if (!sel || sel.page !== state.page) return;
  clearSelection();
  runAction(() => applyOps([{ type: "delete_shape", page: state.page, kind: sel.kind, rect: sel.rect }]));
}

function layerShape(z) {
  const sel = state.shapeSel;
  hideMenu();
  cancelShapeNudge();
  if (!sel || sel.page !== state.page) return;
  runAction(() => applyOps([{ type: "set_shape_layer", page: state.page, kind: sel.kind, rect: sel.rect, z }]));
}

function bindShapeMenu() {
  $("#ctx-menu").addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-shape]");
    if (!btn) return;
    if (btn.dataset.shape === "delete") deleteShape();
    else layerShape(btn.dataset.shape);
  });
}
