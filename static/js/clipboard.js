// Copyright (C) 2026 hidefbi
import { $, PASTE_OFFSET, api, hexToRgb, state, t, toast } from "./core.js";
import { toPdf } from "./view.js";
import { applyOps } from "./tools.js";
import { runAction } from "./files.js";
import { currentColor, currentSize } from "./toolbar.js";
import { pictureAction } from "./images.js";
import { showMenu } from "./menu.js";
import { deleteShape, currentShape } from "./shapes.js";
import { clearSelection, flushNudge, selectedItems, shiftBox, unionBox } from "./selection.js";

const ownTexts = [];

export function copyAny(cut) {
  if (selectedItems().length) return copySelection(cut);
  if (state.imageSel) return copyPicture(cut);
  if (state.shapeSel) return copyShape(cut);
}

export function copySelection(cut) {
  flushNudge();
  const items = selectedItems();
  if (!items.length) return;
  const box = unionBox(items);
  const text = items.map((ln) => ln.text).join("\n");
  const clip = {
    kind: "text",
    docId: state.docId,
    ref: [box[0], box[1]],
    size: [box[2] - box[0], box[3] - box[1]],
    items: items.map((ln) => ({ ...ln })),
    text,
    written: false,
  };
  state.clipboard = clip;
  ownTexts.push(text);
  if (ownTexts.length > 20) ownTexts.shift();
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(text).then(() => { clip.written = true; }).catch(() => {});
  }
  if (!cut) return;
  clearSelection();
  runAction(() => applyOps(items.map((ln) => ({ type: "erase_text", page: state.page, rect: ln.bbox, origin: ln.origin }))));
}

function writeImage(box, clip) {
  if (!navigator.clipboard || !window.ClipboardItem) return;
  const [x0, y0, x1, y1] = box;
  const png = api(`/api/docs/${state.docId}/pages/${state.page}/crop?x0=${x0}&y0=${y0}&x1=${x1}&y1=${y1}`)
    .then((res) => res.blob());
  png.catch(() => {});
  navigator.clipboard.write([new ClipboardItem({ "image/png": png })])
    .then(() => { clip.written = true; })
    .catch(() => {});
}

export function copyPicture(cut) {
  const sel = state.imageSel;
  if (!sel || sel.page !== state.page) return;
  const [x0, y0, x1, y1] = sel.bbox;
  const clip = {
    kind: "picture",
    docId: state.docId,
    xref: sel.xref,
    ref: [x0, y0],
    size: [x1 - x0, y1 - y0],
    items: [],
    text: "",
    written: false,
  };
  state.clipboard = clip;
  writeImage(sel.bbox, clip);
  if (cut) pictureAction("delete");
}

export function copyShape(cut) {
  const sh = currentShape();
  if (!sh) return;
  const pad = (sh.width || 1) / 2 + 1;
  const [x0, y0, x1, y1] = sh.rect;
  const box = [x0 - pad, y0 - pad, x1 + pad, y1 + pad];
  const clip = {
    kind: "shape",
    docId: state.docId,
    shape: { kind: sh.kind, rect: sh.rect, points: sh.points || null, color: sh.color, fill: sh.fill, width: sh.width || 1 },
    ref: [box[0], box[1]],
    size: [box[2] - box[0], box[3] - box[1]],
    items: [],
    text: "",
    written: false,
  };
  state.clipboard = clip;
  writeImage(box, clip);
  if (cut) deleteShape();
}

export function pointerInPage() {
  const p = state.pointer;
  const img = $("#page-img").getBoundingClientRect();
  if (!p || p[0] < img.left || p[0] > img.right || p[1] < img.top || p[1] > img.bottom) return null;
  return toPdf(p[0], p[1]);
}

export async function pasteText(text) {
  const page = state.info.pages[state.page];
  const size = currentSize(12);
  const lines = text.split(/\r?\n/);
  const width = Math.min(page.width - 72, Math.max(...lines.map((l) => l.length)) * size * 0.6 + 8);
  const height = lines.length * size * 1.2;
  let [x, y] = pointerInPage() || [36, 36];
  x = Math.max(0, Math.min(page.width - width, x));
  y = Math.max(0, Math.min(page.height - height, y));
  await applyOps([{
    type: "text",
    page: state.page,
    rect: [x, y, x + width, y + height],
    text: lines.join("\n"),
    font: $("#font").value || "auto",
    size,
    color: hexToRgb(currentColor()),
  }]);
}

export function onPasteEvent(e) {
  if (e.target.matches("input, select, textarea") || e.target.isContentEditable) return;
  if (!state.info || state.editor) return;
  const text = (e.clipboardData && e.clipboardData.getData("text/plain")) || "";
  const clip = state.clipboard;
  if (clip && clip.kind && clip.kind !== "text" && !text.trim()) {
    e.preventDefault();
    runAction(pasteInternal);
    return;
  }
  // Our own lines win when the system clipboard holds our text, has no text,
  // or never took our copy (then its text may be older than the copy).
  if (clip && clip.items.length && (!text.trim() || ownTexts.includes(text) || !clip.written)) {
    e.preventDefault();
    runAction(pasteClipboard);
  } else if (text.trim()) {
    e.preventDefault();
    runAction(() => pasteText(text));
  }
}

export async function pasteInternal() {
  const clip = state.clipboard;
  if (!clip || !state.info) return;
  if (clip.kind === "text") return pasteClipboard();
  if (clip.kind === "picture" && clip.docId !== state.docId) {
    toast(t("paste_other_file"), true);
    return;
  }
  const page = state.info.pages[state.page];
  const [w, h] = clip.size;
  let [x, y] = pointerInPage() || [clip.ref[0] + PASTE_OFFSET, clip.ref[1] + PASTE_OFFSET];
  x = Math.max(0, Math.min(page.width - w, x));
  y = Math.max(0, Math.min(page.height - h, y));
  if (clip.kind === "picture") {
    await applyOps([{ type: "paste_picture", page: state.page, xref: clip.xref, rect: [x, y, x + w, y + h] }]);
    return;
  }
  const sh = clip.shape;
  const dx = x - clip.ref[0];
  const dy = y - clip.ref[1];
  const line = sh.kind === "line" || sh.kind === "arrow";
  await applyOps([{
    type: "add_shape",
    page: state.page,
    kind: sh.kind,
    dest: line ? null : sh.rect.map((v, i) => v + (i % 2 ? dy : dx)),
    points: line ? [sh.points.map(([px, py]) => [px + dx, py + dy])] : null,
    stroke: sh.color,
    fill: sh.fill,
    width: sh.width,
  }]);
}

export function bindClipMenu() {
  $("#ctx-menu").addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-clip]");
    if (btn) copyAny(btn.dataset.clip === "cut");
    if (e.target.closest("button[data-paste]")) runAction(pasteInternal);
  });
  document.addEventListener("contextmenu", (e) => {
    if (e.defaultPrevented || !state.info || state.editor || !state.clipboard) return;
    if (!e.target.closest("#stage")) return;
    e.preventDefault();
    showMenu(e.clientX, e.clientY, "paste");
  });
}

export async function pasteClipboard() {
  const clip = state.clipboard;
  if (!clip || !state.info) return;
  const page = state.info.pages[state.page];
  const [w, h] = clip.size;
  let [x, y] = pointerInPage() || [clip.ref[0] + PASTE_OFFSET, clip.ref[1] + PASTE_OFFSET];
  x = Math.max(0, Math.min(page.width - w, x));
  y = Math.max(0, Math.min(page.height - h, y));
  const dx = x - clip.ref[0];
  const dy = y - clip.ref[1];
  const sameDoc = clip.docId === state.docId;
  const items = clip.items.map((ln) => ({
    ...ln,
    bbox: shiftBox(ln.bbox, dx, dy),
    origin: [ln.origin[0] + dx, ln.origin[1] + dy],
    block: ln.block ? shiftBox(ln.block, dx, dy) : null,
  }));
  state.selected = { page: state.page, items, anchor: null };
  await applyOps(items.map((ln) => ({
    type: "write_text",
    page: state.page,
    rect: ln.bbox,
    origin: ln.origin,
    dest: ln.origin,
    text: ln.text,
    font: "auto",
    base_font: ln.base_font,
    font_xref: sameDoc ? ln.font_xref : 0,
    size: ln.size,
    color: hexToRgb(ln.color),
    tracking: ln.tracking ?? 0,
    leading: ln.leading ?? null,
  })));
}
