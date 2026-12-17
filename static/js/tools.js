// Copyright (C) 2026 hidefbi
import { $, HIGHLIGHT_COLOR, api, hexToRgb, normRect, postJson, showError, state, t, toast, endEdit } from "./core.js";
import { renderAll, scaleFactor, svgShape, toPdf } from "./view.js";
import { scrollSnapshot } from "./events.js";
import { fontKey, startEditor } from "./editor.js";
import { drawTextLayer, ensureLines, clearSelection, flushNudge } from "./selection.js";
import { hideStyleBar } from "./stylebar.js";
import { currentColor, currentSize } from "./toolbar.js";

export function setTool(tool) {
  hideStyleBar();
  state.tool = tool;
  document.querySelectorAll(".tool").forEach((b) => b.classList.toggle("active", b.dataset.tool === tool));
  $("#overlay").classList.toggle("active", tool !== "select" && tool !== "replace");
  $("#shape-pop").hidden = tool !== "shape";
  endEdit(true);
  drawTextLayer().catch(showError);
  if (tool === "replace") toast(t("hint_replace"));
  if (tool === "select" && state.info) toast(t("hint_select"));
  if (tool === "text") toast(t("hint_text"));
}

export function drawPreview() {
  const svg = $("#overlay");
  const s = scaleFactor();
  const d = state.drag;
  let shape = null;
  if (state.tool === "ink" && state.ink) {
    const pts = state.ink.map(([x, y]) => `${x / s},${y / s}`).join(" ");
    shape = svgShape("polyline", { points: pts, fill: "none", stroke: $("#color").value, "stroke-width": 2 });
  } else if (state.tool === "shape" && d && d.moved) {
    shape = shapePreview(state.shapeTool, d, s);
  } else if (d && d.moved) {
    const [x0, y0, x1, y1] = normRect(d.start, d.last);
    shape = svgShape("rect", {
      class: "preview", x: x0 / s, y: y0 / s, width: (x1 - x0) / s, height: (y1 - y0) / s,
    });
  }
  svg.replaceChildren(...(shape ? [shape] : []));
}

function shapeDraft(kind, a, b, shift) {
  const [x0, y0] = a;
  let [x1, y1] = b;
  if (kind === "line" || kind === "arrow") {
    if (shift) {
      const len = Math.hypot(x1 - x0, y1 - y0);
      const ang = Math.round(Math.atan2(y1 - y0, x1 - x0) / (Math.PI / 4)) * (Math.PI / 4);
      x1 = x0 + len * Math.cos(ang);
      y1 = y0 + len * Math.sin(ang);
    }
    return { points: [[x0, y0], [x1, y1]] };
  }
  if (shift) {
    const m = Math.max(Math.abs(x1 - x0), Math.abs(y1 - y0));
    x1 = x0 + (x1 < x0 ? -m : m);
    y1 = y0 + (y1 < y0 ? -m : m);
  }
  return { rect: normRect([x0, y0], [x1, y1]) };
}

function shapePreview(kind, d, s) {
  const g = shapeDraft(kind, d.start, d.last, d.shift);
  if (g.points) {
    const [[x1, y1], [x2, y2]] = g.points;
    return svgShape("line", { class: "preview", x1: x1 / s, y1: y1 / s, x2: x2 / s, y2: y2 / s });
  }
  const [x0, y0, x1, y1] = g.rect;
  if (kind === "ellipse") {
    return svgShape("ellipse", {
      class: "preview", cx: (x0 + x1) / 2 / s, cy: (y0 + y1) / 2 / s, rx: (x1 - x0) / 2 / s, ry: (y1 - y0) / 2 / s,
    });
  }
  if (kind === "triangle") {
    const pts = `${(x0 + x1) / 2 / s},${y0 / s} ${x1 / s},${y1 / s} ${x0 / s},${y1 / s}`;
    return svgShape("polygon", { class: "preview", points: pts });
  }
  return svgShape("rect", { class: "preview", x: x0 / s, y: y0 / s, width: (x1 - x0) / s, height: (y1 - y0) / s });
}

const RELAYOUT_OPS = new Set(["delete_page", "move_page", "rotate_page"]);

let writeQueue = Promise.resolve();
let pendingWrites = 0;

export function queueWrite(job) {
  pendingWrites += 1;
  const run = writeQueue.then(job);
  writeQueue = run.catch(() => {}).then(() => { pendingWrites -= 1; });
  return run;
}

export function writesBusy() {
  return pendingWrites > 0;
}

export function applyOps(ops) {
  flushNudge();
  return queueWrite(() => sendOps(ops));
}

export async function sendOps(ops) {
  state.keepScroll = scrollSnapshot();
  if (ops.some((op) => RELAYOUT_OPS.has(op.type))) clearSelection();
  const res = await postJson(`/api/docs/${state.docId}/ops`, { ops });
  if (res.warnings && res.warnings.length) toast(t("overflow_warning"), true);
  state.info = res.info;
  renderAll(pagesTouched(ops));
}

function pagesTouched(ops) {
  if (ops.some((op) => RELAYOUT_OPS.has(op.type))) return null;
  return [...new Set(ops.map((op) => op.page))];
}

export async function finishTool(drag) {
  const tool = state.tool;
  const ink = state.ink;
  state.ink = null;
  $("#overlay").replaceChildren();
  const page = state.page;
  const rect = normRect(drag.start, drag.last);
  const tiny = !drag.moved;
  const color = hexToRgb($("#color").value);
  const size = Number($("#size").value) || 12;

  switch (tool) {
    case "text": {
      const r = tiny
        ? [drag.start[0], drag.start[1], drag.start[0] + 240, drag.start[1] + size * 1.6]
        : rect;
      startEditor({
        bbox: r,
        text: "",
        size,
        color: $("#color").value,
        bg: "transparent",
        onCommit: (value, settings) =>
          value.trim()
            ? [{ type: "text", page, rect: r, text: value, font: fontKey(), size: currentSize(size), color: hexToRgb(currentColor()), tracking: settings.kerning, leading: settings.leading }]
            : null,
      });
      break;
    }
    case "replace":
      break;
    case "highlight":
    case "underline":
    case "strikeout": {
      if (tiny) return;
      await applyOps([{ type: tool, page, rect, color: HIGHLIGHT_COLOR }]);
      break;
    }
    case "shape": {
      if (tiny) return;
      const kind = state.shapeTool;
      const g = shapeDraft(kind, drag.start, drag.last, drag.shift);
      const op = { type: "add_shape", page, kind, stroke: color, fill: null, width: 1.5 };
      if (g.points) op.points = [g.points];
      else op.dest = g.rect;
      await applyOps([op]);
      break;
    }
    case "redact": {
      if (tiny) return;
      if (!confirm(t("confirm_redact"))) return;
      await applyOps([{ type: "redact", page, rect }]);
      toast(t("redact_done"));
      break;
    }
    case "note": {
      const text = prompt(t("prompt_note"));
      if (text) {
        const [x, y] = drag.start;
        await applyOps([{ type: "note", page, rect: [x, y, x, y], text }]);
      }
      break;
    }
    case "image": {
      state.pendingImageRect = tiny
        ? [drag.start[0], drag.start[1], drag.start[0] + 200, drag.start[1] + 150]
        : rect;
      $("#image-input").click();
      break;
    }
    case "ink": {
      if (!ink || ink.length < 2 || tiny) return;
      await applyOps([{ type: "ink", page, points: [ink], color, width: 2 }]);
      break;
    }
    default:
      break;
  }
}

export function bindCanvas() {
  const ov = $("#overlay");
  ov.addEventListener("pointerdown", (e) => {
    if (state.tool === "select" || !state.info) return;
    ov.setPointerCapture(e.pointerId);
    const p = toPdf(e.clientX, e.clientY);
    state.drag = { start: p, last: p, moved: false, screen: [e.clientX, e.clientY] };
    if (state.tool === "ink") state.ink = [p];
  });
  ov.addEventListener("pointermove", (e) => {
    const d = state.drag;
    if (!d) return;
    d.last = toPdf(e.clientX, e.clientY);
    d.shift = e.shiftKey;
    if (Math.hypot(e.clientX - d.screen[0], e.clientY - d.screen[1]) > 4) d.moved = true;
    if (state.tool === "ink" && state.ink) state.ink.push(d.last);
    drawPreview();
  });
  ov.addEventListener("pointerup", async () => {
    const d = state.drag;
    if (!d) return;
    state.drag = null;
    try {
      await finishTool(d);
    } catch (err) {
      showError(err);
    }
  });
}

export async function recognizePage() {
  if (!state.info) return;
  const existing = await ensureLines();
  if (existing.length && !confirm(t("ocr_confirm"))) return;
  toast(t("ocr_busy"));
  let res;
  try {
    res = await postJson(`/api/docs/${state.docId}/pages/${state.page}/ocr`, {});
  } catch (err) {
    if (err.message === "ocr_not_installed") toast(t("ocr_unavailable"), true);
    else showError(err);
    return;
  }
  if (!res.lines.length) {
    toast(t("ocr_none"));
    return;
  }
  await applyOps(res.lines.map((l) => ({
    type: "ocr_text",
    page: state.page,
    rect: l.bbox,
    text: l.text,
    origin: l.origin,
    size: l.size,
    bold: Boolean(l.bold),
  })));
  toast(t("ocr_done", { n: res.lines.length }));
}
