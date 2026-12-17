// Copyright (C) 2026 hidefbi
import { bindClipMenu, copyAny, onPasteEvent } from "./clipboard.js";
import { $, api, getJson, hexToRgb, showError, state } from "./core.js";
import { openLineEditor, placeBox } from "./editor.js";
import { runAction } from "./files.js";
import { bindImageBox, bindPictureMenu, ensureImages, imageOfBox, isImageSelected, pictureAction, pictureUnderPoint, restoreImageSelection, selectImage, syncImageHandles } from "./images.js";
import { bindMenu, hideMenu, showMenu } from "./menu.js";
import { bindShapeBox, deleteShape, ensureShapes, hitBox, isSelectable, isShapeSelected, restoreShapeSelection, selectShape, shapeOfBox, syncShapeBar, syncShapeHandles } from "./shapes.js";
import { deleteGroup, groupActive, groupHas, groupSingle, pictureMember, restoreGroup, shapeMember, startGroupDrag } from "./group.js";
import { hideStyleBar, showStyleBar } from "./stylebar.js";
import { applyOps, queueWrite, sendOps, writesBusy } from "./tools.js";
import { scaleFactor } from "./view.js";

export async function ensureLines() {
  const key = `${state.docId}:${state.page}:${state.info.version}`;
  if (state.lineCache.key !== key) {
    const res = await getJson(`/api/docs/${state.docId}/pages/${state.page}/lines`);
    state.lineCache = { key, lines: res.lines };
  }
  return state.lineCache.lines;
}

let layerRun = 0;
let movingGhosts = [];
const lineBoxes = new WeakMap();
let marqueeLines = [];
let marqueeObjects = { images: [], shapes: [] };
let marqueeBound = false;

export async function drawTextLayer() {
  clearGhosts();
  const run = ++layerRun;
  const layer = $("#textlayer");
  const active = (state.tool === "replace" || state.tool === "select") && Boolean(state.info);
  layer.classList.toggle("active", active);
  if (!active) {
    layer.replaceChildren();
    return;
  }
  const img = $("#page-img");
  layer.style.width = `${img.clientWidth}px`;
  layer.style.height = `${img.clientHeight}px`;
  const [lines, images, shapes] = await Promise.all([
    ensureLines(),
    ensureImages(),
    state.tool === "select" ? ensureShapes() : { shapes: [] },
  ]);
  if (run !== layerRun || (state.tool !== "replace" && state.tool !== "select")) return;
  layer.replaceChildren();
  if (state.tool === "select") {
    images.forEach((pic) => {
      const box = document.createElement("div");
      box.className = "img-box";
      placeBox(box, pic.bbox);
      bindImageBox(box, pic);
      layer.appendChild(box);
    });
    shapes.shapes.filter(isSelectable).forEach((shape) => {
      const box = document.createElement("div");
      box.className = "shape-box";
      placeBox(box, hitBox(shape));
      bindShapeBox(box, shape);
      layer.appendChild(box);
    });
  }
  lines.forEach((ln) => {
    const box = document.createElement("div");
    box.className = "tl-box";
    box.title = ln.text;
    lineBoxes.set(box, ln);
    placeBox(box, ln.bbox);
    bindLineBox(box, ln, lines);
    layer.appendChild(box);
  });
  bindMarquee(layer, lines, images, shapes.shapes);
  restoreSelection(lines);
  restoreImageSelection(images);
  if (state.tool === "select") {
    restoreShapeSelection(shapes.shapes);
    restoreGroup(images, shapes.shapes);
  }
}

export const BOLD_NAME = /bold|black|heavy|semibold|demi/i;
export const ITALIC_NAME = /italic|oblique/i;
export const SELECT_SLOP = 3; // screen pixels a press may move before it counts as a drag
export const SAME_LINE_TOLERANCE = 14; // points: how far a line may move on redraw and still be the same line

export function isBoldFont(name) {
  return BOLD_NAME.test(name || "");
}

export function isBoldLine(ln) {
  return ln.runs ? ln.runs.every((r) => r.bold) : isBoldFont(ln.base_font);
}

export function isItalicFont(name) {
  return ITALIC_NAME.test(name || "");
}

export function sameLine(a, b) {
  return Boolean(a && b) && a.bbox.every((v, i) => Math.abs(v - b.bbox[i]) < 0.01);
}

export function selectedItems() {
  const sel = state.selected;
  return sel && sel.page === state.page ? sel.items : [];
}

export function isSelected(ln) {
  return selectedItems().some((item) => sameLine(item, ln));
}

export function unionBox(items) {
  return [
    Math.min(...items.map((ln) => ln.bbox[0])),
    Math.min(...items.map((ln) => ln.bbox[1])),
    Math.max(...items.map((ln) => ln.bbox[2])),
    Math.max(...items.map((ln) => ln.bbox[3])),
  ];
}

export function alignOf(ln) {
  const b = ln.block;
  if (!b) return null;
  if (Math.abs((b[3] - b[1]) - (ln.bbox[3] - ln.bbox[1])) < 2) return null;
  const tol = 1.5;
  if (Math.abs(ln.bbox[0] - b[0]) < tol) return "left";
  if (Math.abs((ln.bbox[0] + ln.bbox[2]) / 2 - (b[0] + b[2]) / 2) < tol) return "center";
  if (Math.abs(ln.bbox[2] - b[2]) < tol) return "right";
  return null;
}

export function selectionAlign(items) {
  const tol = 1.5;
  const same = (vals) => Math.max(...vals) - Math.min(...vals) < tol;
  if (same(items.map((ln) => ln.bbox[0]))) return "left";
  if (same(items.map((ln) => (ln.bbox[0] + ln.bbox[2]) / 2))) return "center";
  if (same(items.map((ln) => ln.bbox[2]))) return "right";
  return null;
}

export function roundedSize(size) {
  return Math.max(1, Math.round(size));
}

export function majoritySize(items) {
  const counts = new Map();
  items.forEach((ln) => {
    const s = roundedSize(ln.size);
    counts.set(s, (counts.get(s) || 0) + 1);
  });
  let best = null;
  let bestCount = 0;
  counts.forEach((count, s) => {
    if (count > bestCount || (count === bestCount && s > best)) {
      best = s;
      bestCount = count;
    }
  });
  return best;
}

export function sizesMixed(items) {
  return new Set(items.map((ln) => roundedSize(ln.size))).size > 1;
}

export function setSelection(items, anchor, keep = false) {
  flushNudge();
  if (!keep) {
    state.group = [];
    state.imageSel = null;
    state.shapeSel = null;
  }
  state.selected = {
    page: state.page,
    items,
    anchor: anchor || items[items.length - 1] || null,
    size: majoritySize(items),
  };
  syncSelectionDom();
  showStyleBar();
}

export function selectOnly(ln) {
  setSelection([ln], ln);
}

export function deleteSelection() {
  flushNudge();
  const items = selectedItems();
  if (!items.length) return;
  clearSelection();
  runAction(() => applyOps(items.map((ln) => ({ type: "erase_text", page: state.page, rect: ln.bbox, origin: ln.origin }))));
}

export function bindTextMenu() {
  $("#ctx-menu").addEventListener("click", (e) => {
    if (e.target.closest("button[data-text]")) deleteSelection();
  });
}

export function clearSelection() {
  flushNudge();
  state.group = [];
  state.selected = null;
  state.imageSel = null;
  state.shapeSel = null;
  syncSelectionDom();
  hideStyleBar();
}

export function syncSelectionDom() {
  document.querySelectorAll(".tl-box").forEach((el) => el.classList.toggle("selected", isSelected(lineBoxes.get(el))));
  document.querySelectorAll(".img-box").forEach((el) => {
    const img = imageOfBox(el);
    const on = isImageSelected(img);
    el.classList.toggle("selected", on || groupHas(pictureMember(img)));
    syncImageHandles(el, on);
  });
  document.querySelectorAll(".shape-box").forEach((el) => {
    const shape = shapeOfBox(el);
    const on = isShapeSelected(shape);
    el.classList.toggle("selected", on || groupHas(shapeMember(shape)));
    syncShapeHandles(el, on);
  });
  syncShapeBar();
}

export function extendSelection(lines, ln, range, toggle) {
  groupSingle();
  const sel = state.selected && state.selected.page === state.page ? state.selected : null;
  const anchor = sel && sel.anchor;
  if (range && anchor) {
    const a = lines.findIndex((l) => sameLine(l, anchor));
    const b = lines.indexOf(ln);
    if (a >= 0 && b >= 0) {
      setSelection(lines.slice(Math.min(a, b), Math.max(a, b) + 1), anchor, true);
      return;
    }
  }
  if (toggle) {
    const items = selectedItems();
    if (items.some((item) => sameLine(item, ln))) {
      const rest = items.filter((item) => !sameLine(item, ln));
      setSelection(rest, rest[rest.length - 1] || null, true);
    } else {
      setSelection([...items, ln], ln, true);
    }
    return;
  }
  setSelection([...selectedItems().filter((item) => !sameLine(item, ln)), ln], ln, true);
}

export function nearestLine(lines, bbox, used) {
  const cy = (b) => (b[1] + b[3]) / 2;
  const cx = (b) => (b[0] + b[2]) / 2;
  let best = null;
  let bestScore = Infinity;
  lines.forEach((ln) => {
    if (used.has(ln)) return;
    const dy = Math.abs(cy(ln.bbox) - cy(bbox));
    if (dy > SAME_LINE_TOLERANCE) return;
    const score = dy + Math.abs(cx(ln.bbox) - cx(bbox)) * 0.1;
    if (score < bestScore) { bestScore = score; best = ln; }
  });
  return best;
}

export function clearTextSelection() {
  state.selected = null;
  syncSelectionDom();
  hideStyleBar();
}

export function restoreSelection(lines) {
  const sel = state.selected;
  if (!sel || sel.page !== state.page || !sel.items.length) {
    clearTextSelection();
    return;
  }
  const used = new Set();
  const found = [];
  let anchor = null;
  sel.items.forEach((old) => {
    const best = nearestLine(lines, old.bbox, used);
    if (!best) return;
    used.add(best);
    found.push(best);
    if (sel.anchor && sameLine(old, sel.anchor)) anchor = best;
  });
  if (!found.length) {
    clearTextSelection();
    return;
  }
  const size = sel.size ?? majoritySize(found);
  state.selected = { page: state.page, items: found, anchor: anchor || found[found.length - 1], size };
  syncSelectionDom();
  showStyleBar();
}

export function bindLineBox(box, ln, lines) {
  box.addEventListener("pointerdown", (e) => {
    if (e.button !== 0 || boxIsStale()) return;
    const modifier = e.shiftKey || e.metaKey || e.ctrlKey;
    if (modifier) {
      e.preventDefault();
      extendSelection(lines, ln, e.shiftKey, e.metaKey || e.ctrlKey);
      return;
    }
    if (state.tool !== "select") return; // replace tool: the click handler opens the state.editor
    e.preventDefault();
    if (groupActive() && isSelected(ln)) {
      startGroupDrag(e);
      return;
    }
    if (!isSelected(ln) || groupActive()) selectOnly(ln);
    startGroupMove(e, ln);
  });
  box.addEventListener("click", (e) => {
    if (boxIsStale()) return;
    if (state.tool === "replace" && !(e.shiftKey || e.metaKey || e.ctrlKey)) openLineEditor(ln);
  });
  box.addEventListener("contextmenu", (e) => {
    e.preventDefault();
    if (boxIsStale()) return;
    const picture = state.tool === "select" ? pictureUnderPoint(e) : null;
    if (picture) {
      selectImage(imageOfBox(picture));
      showMenu(e.clientX, e.clientY, "image");
      return;
    }
    if (!isSelected(ln)) selectOnly(ln);
    showMenu(e.clientX, e.clientY, "text");
  });
  box.addEventListener("dblclick", () => {
    if (state.tool === "select" && !boxIsStale()) openLineEditor(ln);
  });
}

export function holdGhosts(list) {
  movingGhosts = list;
  setTimeout(() => { if (movingGhosts === list) clearGhosts(); }, 4000);
}

export function clearGhosts() {
  movingGhosts.forEach((g) => g.remove());
  movingGhosts = [];
}

function boxIsStale() {
  return Boolean(nudge) || writesBusy();
}

function makeGhosts(items) {
  return items.map((ln) => {
    const ghost = document.createElement("div");
    ghost.className = "tl-ghost";
    placeBox(ghost, ln.bbox);
    $("#stage").append(ghost);
    return ghost;
  });
}

export function startGroupMove(e, pressed) {
  flushNudge(); // a pending arrow move lands first, so the drag reads the real positions
  const items = selectedItems();
  const start = { x: e.clientX, y: e.clientY };
  const ghosts = makeGhosts(items);
  let dx = 0, dy = 0;
  const onMove = (ev) => {
    dx = ev.clientX - start.x;
    dy = ev.clientY - start.y;
    ghosts.forEach((g) => { g.style.transform = `translate(${dx}px, ${dy}px)`; });
  };
  const onUp = () => {
    window.removeEventListener("pointermove", onMove);
    window.removeEventListener("pointerup", onUp);
    if (Math.hypot(dx, dy) > SELECT_SLOP) {
      holdGhosts(ghosts);
      const s = scaleFactor();
      runAction(() => moveLines(items, dx * s, dy * s));
    } else {
      ghosts.forEach((g) => g.remove());
      selectOnly(pressed);
    }
  };
  window.addEventListener("pointermove", onMove);
  window.addEventListener("pointerup", onUp);
}

const memberKey = (m) => (m.kind === "picture" ? `p${m.xref}` : `s${m.shapeKind}${m.rect.join(",")}`);

export function bindMarquee(layer, lines, images, shapes) {
  marqueeLines = lines;
  marqueeObjects = { images, shapes: shapes.filter(isSelectable) };
  if (marqueeBound) return;
  marqueeBound = true;
  layer.addEventListener("pointerdown", (e) => {
    if (e.target !== layer || e.button !== 0) return;
    if (state.tool !== "select" && state.tool !== "replace") return;
    e.preventDefault();
    const origin = layer.getBoundingClientRect();
    const x0 = e.clientX - origin.left;
    const y0 = e.clientY - origin.top;
    const modified = e.shiftKey || e.metaKey || e.ctrlKey;
    const keep = modified ? selectedItems().slice() : [];
    const mark = document.createElement("div");
    mark.className = "tl-marquee";
    layer.append(mark);
    let dragged = false;
    const draw = (x, y) => {
      mark.style.left = `${Math.min(x0, x)}px`;
      mark.style.top = `${Math.min(y0, y)}px`;
      mark.style.width = `${Math.abs(x - x0)}px`;
      mark.style.height = `${Math.abs(y - y0)}px`;
    };
    const onMove = (ev) => {
      const x = ev.clientX - origin.left;
      const y = ev.clientY - origin.top;
      if (!dragged && Math.hypot(x - x0, y - y0) <= SELECT_SLOP) return;
      dragged = true;
      draw(x, y);
    };
    const onUp = (ev) => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      mark.remove();
      if (!dragged) {
        if (!keep.length) clearSelection();
        return;
      }
      const x = ev.clientX - origin.left;
      const y = ev.clientY - origin.top;
      const s = scaleFactor();
      const rect = [Math.min(x0, x) * s, Math.min(y0, y) * s, Math.max(x0, x) * s, Math.max(y0, y) * s];
      const hit = marqueeLines.filter((ln) => {
        const xOverlap = ln.bbox[2] > rect[0] && ln.bbox[0] < rect[2];
        const top = Math.max(ln.bbox[1], rect[1]);
        const bottom = Math.min(ln.bbox[3], rect[3]);
        return xOverlap && bottom - top > 0.5 * (ln.bbox[3] - ln.bbox[1]);
      });
      const inside = (b) => (b[0] + b[2]) / 2 >= rect[0] && (b[0] + b[2]) / 2 <= rect[2] && (b[1] + b[3]) / 2 >= rect[1] && (b[1] + b[3]) / 2 <= rect[3];
      const pics = marqueeObjects.images.filter((img) => inside(img.bbox));
      const shs = marqueeObjects.shapes.filter((sh) => inside(sh.rect));
      const items = keep.concat(hit.filter((ln) => !keep.some((k) => sameLine(k, ln))));
      const others = [...pics.map(pictureMember), ...shs.map(shapeMember)];
      const kept = modified ? state.group.slice() : [];
      if (!items.length && !kept.length && others.length === 1) {
        if (pics.length) selectImage(pics[0]);
        else selectShape(shs[0]);
        return;
      }
      if (items.length || others.length) {
        setSelection(items, hit[0] || keep[keep.length - 1], modified);
        const seen = new Set(kept.map(memberKey));
        state.group = kept.concat(others.filter((m) => !seen.has(memberKey(m))));
        syncSelectionDom();
        showStyleBar();
      } else clearSelection();
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  });
}

export function shiftBox(b, dx, dy) {
  return [b[0] + dx, b[1] + dy, b[2] + dx, b[3] + dy];
}

const NUDGE_IDLE_MS = 200;
const ARROW_DIRS = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
let nudge = null; // { items, page, dx, dy, ghosts, timer }

function clampMove(items, page, dx, dy) {
  const size = state.info.pages[page];
  const box = unionBox(items);
  return [
    Math.max(-box[0], Math.min(size.width - box[2], dx)),
    Math.max(-box[1], Math.min(size.height - box[3], dy)),
  ];
}

function tinyMove(dx, dy) {
  return Math.abs(dx) < 0.5 && Math.abs(dy) < 0.5;
}

function dropGhosts(list) {
  list.forEach((g) => g.remove());
  movingGhosts = movingGhosts.filter((g) => !list.includes(g));
}

export function moveOpsFor(moves, page) {
  const ops = moves.map(({ ln }) => ({ type: "erase_text", page, rect: ln.bbox, origin: ln.origin }));
  moves.forEach(({ ln, dx, dy, text = ln.text, tracking = ln.tracking ?? 0, font = null, runs = ln.runs ?? null }) => ops.push({
    type: "write_text",
    page,
    rect: ln.bbox,
    origin: ln.origin,
    dest: [ln.origin[0] + dx, ln.origin[1] + dy],
    text,
    runs,
    font: font ?? "auto",
    base_font: ln.base_font,
    font_xref: font ? 0 : ln.font_xref,
    size: ln.size,
    color: hexToRgb(ln.color),
    tracking,
    leading: ln.leading ?? null,
  }));
  return ops;
}

export function moveOps(items, page, dx, dy) {
  return moveOpsFor(items.map((ln) => ({ ln, dx, dy })), page);
}

export function placeLines(moves, page) {
  state.selected = {
    page,
    items: moves.map(({ ln, dx, dy }) => ({
      ...ln,
      bbox: shiftBox(ln.bbox, dx, dy),
      origin: [ln.origin[0] + dx, ln.origin[1] + dy],
    })),
    anchor: null,
  };
  return queueWrite(() => sendOps(moveOpsFor(moves, page))).catch((err) => {
    clearGhosts();
    throw err;
  });
}

function enqueueMove(items, page, dx, dy) {
  return placeLines(items.map((ln) => ({ ln, dx, dy })), page);
}

export function moveLines(items, dx, dy) {
  flushNudge();
  const page = state.page;
  const [pdx, pdy] = clampMove(items, page, dx, dy);
  if (tinyMove(pdx, pdy)) {
    clearGhosts();
    return Promise.resolve();
  }
  return enqueueMove(items, page, pdx, pdy);
}

function startNudge() {
  const items = selectedItems();
  nudge = { items, page: state.page, dx: 0, dy: 0, ghosts: makeGhosts(items), timer: 0 };
}

export function flushNudge() {
  if (!nudge) return;
  const { items, page, dx, dy, ghosts, timer } = nudge;
  nudge = null;
  clearTimeout(timer);
  if (tinyMove(dx, dy)) {
    ghosts.forEach((g) => g.remove());
    return;
  }
  movingGhosts = movingGhosts.concat(ghosts);
  setTimeout(() => dropGhosts(ghosts), 4000);
  runAction(() => enqueueMove(items, page, dx, dy));
}

export function takeNudgeOps() {
  if (!nudge) return [];
  const { items, page, dx, dy, ghosts, timer } = nudge;
  nudge = null;
  clearTimeout(timer);
  ghosts.forEach((g) => g.remove());
  return tinyMove(dx, dy) ? [] : moveOps(items, page, dx, dy);
}

export function arrowNudge(e) {
  const dir = ARROW_DIRS[e.key];
  if (!dir || e.ctrlKey || e.metaKey || e.altKey) return false;
  if (state.tool !== "select" && state.tool !== "replace") return false;
  if (groupActive() && !state.editor) {
    e.preventDefault();
    return true;
  }
  if (state.editor || !selectedItems().length) return false;
  e.preventDefault();
  if (!nudge) startNudge();
  const step = e.shiftKey ? 10 : 1;
  const [dx, dy] = clampMove(nudge.items, nudge.page, nudge.dx + dir[0] * step, nudge.dy + dir[1] * step);
  nudge.dx = dx;
  nudge.dy = dy;
  const s = scaleFactor();
  nudge.ghosts.forEach((g) => { g.style.transform = `translate(${dx / s}px, ${dy / s}px)`; });
  clearTimeout(nudge.timer);
  nudge.timer = setTimeout(flushNudge, NUDGE_IDLE_MS);
  return true;
}

export function bindSelectionKeys() {
  bindMenu();
  bindPictureMenu();
  bindTextMenu();
  bindClipMenu();
  document.addEventListener("paste", onPasteEvent);
  document.addEventListener("pointermove", (e) => { state.pointer = [e.clientX, e.clientY]; });
  document.addEventListener("keydown", (e) => {
    const typing = e.target && (e.target.isContentEditable || /INPUT|TEXTAREA|SELECT/.test(e.target.tagName));
    if ((e.key === "Delete" || e.key === "Backspace") && groupActive() && !state.editor && !typing && state.tool === "select") {
      e.preventDefault();
      deleteGroup();
      return;
    }
    if ((e.key === "Delete" || e.key === "Backspace") && state.imageSel && !state.editor && !typing && state.tool === "select") {
      e.preventDefault();
      pictureAction("delete");
      return;
    }
    if ((e.key === "Delete" || e.key === "Backspace") && state.shapeSel && !state.editor && !typing && state.tool === "select") {
      e.preventDefault();
      deleteShape();
      return;
    }
    if ((e.key === "Delete" || e.key === "Backspace") && selectedItems().length && !state.editor && !typing
      && (state.tool === "select" || state.tool === "replace")) {
      e.preventDefault();
      deleteSelection();
      return;
    }
    if (e.key === "Escape" && !$("#ctx-menu").hidden) {
      hideMenu();
      return;
    }
    if (e.key === "Escape" && !state.editor && (state.selected || state.imageSel || state.shapeSel)) {
      clearSelection();
      return;
    }
    const editable = e.target && (e.target.isContentEditable || /INPUT|TEXTAREA|SELECT/.test(e.target.tagName));
    if ((e.ctrlKey || e.metaKey) && (e.key === "a" || e.key === "A") && !state.editor && !editable
      && state.info && (state.tool === "select" || state.tool === "replace")) {
      e.preventDefault();
      ensureLines().then((lines) => {
        if (lines.length) setSelection(lines.slice(), lines[0]);
      }).catch(showError);
    }
    if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !state.editor && !editable && state.info) {
      const key = e.key.toLowerCase();
      if ((key === "c" || key === "x") && !groupActive() && (selectedItems().length || state.imageSel || state.shapeSel)) {
        e.preventDefault();
        copyAny(key === "x");
      }
    }
  });
}
