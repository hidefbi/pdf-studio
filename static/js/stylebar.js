// Copyright (C) 2026 hidefbi
import { $, endEdit, hexToRgb, state, t, toast } from "./core.js";
import { fontKey, hasEditSelection, isCustomFont, openSelectionEditor, toggleSelectionBold } from "./editor.js";
import { runAction } from "./files.js";
import { rowBaseline, fitsPage } from "./arrange.js";
import { alignGroup, groupActive, groupMembers } from "./group.js";
import { alignOf, isBoldLine, isItalicFont, placeLines, sameLine, selectedItems, selectionAlign, sizesMixed, unionBox } from "./selection.js";
import { setSizeInput } from "./toolbar.js";
import { applyOps } from "./tools.js";
import { scaleFactor } from "./view.js";

export function showStyleBar() {
  const bar = $("#style-bar");
  const items = selectedItems();
  const usable = state.tool === "select" || state.tool === "replace";
  if (!usable || (!items.length && !groupActive())) {
    hideStyleBar();
    return;
  }
  if (groupActive()) {
    showGroupBar(bar);
    return;
  }
  bar.classList.remove("group-mode");
  bar.hidden = false;
  const every = (fn) => items.every(fn);
  bar.querySelector('[data-act="bold"]').classList.toggle("active", every((ln) => isBoldLine(ln)));
  bar.querySelector('[data-act="italic"]').classList.toggle("active", every((ln) => isItalicFont(ln.base_font)));
  bar.querySelector('[data-act="underline"]').classList.toggle("active", every((ln) => Boolean(ln.underlined)));
  const alignable = items.length > 1 || Boolean(alignOf(items[0]));
  const align = items.length > 1 ? selectionAlign(items) : alignOf(items[0]);
  bar.querySelectorAll("[data-align]").forEach((btn) => {
    btn.disabled = !alignable;
    btn.classList.toggle("active", alignable && btn.dataset.align === align);
    btn.title = t(alignable ? btn.dataset.i18nTitle : "style_align_hint");
  });
  bar.querySelector('[data-act="row-baseline"]').disabled = Boolean(state.edit) || items.length < 2;
  bar.querySelector('[data-act="edit-selection"]').disabled = Boolean(state.edit) || items.length < 2;
  const count = bar.querySelector(".style-count");
  count.hidden = items.length < 2;
  count.textContent = t("selected_lines", { n: items.length });
  const custom = isCustomFont(fontKey());
  bar.querySelector('[data-act="bold"]').disabled = custom;
  bar.querySelector('[data-act="italic"]').disabled = custom;
  if (state.edit?.multi) bar.querySelectorAll("button").forEach((btn) => { btn.disabled = true; });
  const size = state.selected.size;
  bar.querySelector(".style-size").textContent = String(size);
  bar.querySelector(".style-mixed").hidden = !sizesMixed(items);
  setSizeInput(size);

  placeStyleBar(bar, unionBox(items));
}

function showGroupBar(bar) {
  const members = groupMembers();
  bar.hidden = false;
  bar.classList.add("group-mode");
  const count = bar.querySelector(".style-count");
  count.hidden = false;
  count.textContent = t("selected_lines", { n: members.length });
  placeStyleBar(bar, unionBox(members));
}

function placeStyleBar(bar, box) {
  const s = scaleFactor();
  const h = bar.offsetHeight || 38;
  const w = bar.offsetWidth || 360;
  const pageWidth = $("#page-img").clientWidth;
  let top = box[1] / s - h - 8;
  if (top < 4) top = box[3] / s + 36; // no room above: sit below the selection and its ok/cancel buttons
  bar.style.left = `${Math.max(4, Math.min(box[0] / s, pageWidth - w - 4))}px`;
  bar.style.top = `${top}px`;
}

export function hideStyleBar() {
  $("#style-bar").hidden = true;
}

export function styleOp(ln, text, runs = ln.runs ?? null) {
  return {
    type: "replace_span",
    page: state.page,
    rect: ln.bbox,
    origin: ln.origin,
    text,
    runs,
    font: fontKey(),
    base_font: ln.base_font,
    font_xref: fontKey() === "auto" ? ln.font_xref : 0,
    size: ln.size,
    color: hexToRgb(ln.color),
    align: alignOf(ln),
    block: ln.block || null,
    tracking: ln.tracking ?? 0,
    leading: ln.leading ?? null,
  };
}

async function arrangeLines(act, items) {
  if (state.edit) return;
  const moves = rowBaseline(items);
  if (!moves || !fitsPage(moves, state.info.pages[state.page])) {
    toast(t("arrange_no_room"), true);
    return;
  }
  if (moves.every(({ dx, dy }) => Math.abs(dx) < 0.5 && Math.abs(dy) < 0.5)) return;
  await runAction(() => placeLines(moves, state.page));
}

export async function applyStyle(act, value) {
  const items = selectedItems();
  if (!items.length) return;
  if (act === "row-baseline") return arrangeLines(act, items);
  if (act === "edit-selection") return openSelectionEditor(items);
  let target = null;
  if (act === "larger") target = state.selected.size + 1;
  if (act === "smaller") target = Math.max(1, state.selected.size - 1);
  if (act === "size") target = value;
  if (act === "bold" && state.edit && !state.edit.multi && hasEditSelection(state.edit.el)) {
    toggleSelectionBold(state.edit.el, state.edit.base);
    return;
  }
  let editedLn = null;
  let editedText = null;
  let editedRuns = null;
  if (state.edit) {
    editedLn = state.edit.ln;
    editedText = state.edit.text();
    editedRuns = state.edit.runs();
    endEdit(false);
  }
  const ops = [];
  if (act === "underline") {
    const enable = !items.every((ln) => ln.underlined);
    items.forEach((ln) => ops.push({ type: "set_underline", page: state.page, rect: ln.bbox, enabled: enable }));
  } else {
    const toggleBold = !items.every((ln) => isBoldLine(ln));
    const toggleItalic = !items.every((ln) => isItalicFont(ln.base_font));
    items.forEach((ln) => {
      const edited = editedLn && sameLine(ln, editedLn);
      const text = edited ? editedText : ln.text;
      if (!text.trim()) return;
      const runs = edited ? editedRuns : ln.runs ?? null;
      const op = styleOp(ln, text, runs && act === "bold" ? runs.map((r) => ({ ...r, bold: toggleBold })) : runs);
      if (target !== null) op.size = target;
      if (act === "bold") op.bold = toggleBold;
      if (act === "italic") op.italic = toggleItalic;
      if (act.startsWith("align-")) {
        op.align = act.slice(6);
        if (items.length > 1) op.block = unionBox(items);
      } else if (items.length > 1) {
        op.align = null;
        op.block = null;
      }
      ops.push(op);
    });
  }
  if (!ops.length) return;
  if (target !== null && state.selected) state.selected.size = target;
  await runAction(() => applyOps(ops));
}

export function bindStyleBar() {
  const bar = $("#style-bar");
  bar.addEventListener("mousedown", (e) => e.preventDefault());
  bar.addEventListener("click", (e) => {
    const obj = e.target.closest("button[data-objalign]");
    if (obj) return alignGroup(obj.dataset.objalign);
    const btn = e.target.closest("button[data-act]");
    if (btn) applyStyle(btn.dataset.act);
  });
  $("#size").addEventListener("change", (e) => {
    if (state.editor || !selectedItems().length) return;
    const value = Number(e.target.value);
    if (value >= 1 && value <= 400) applyStyle("size", value);
    else setSizeInput(state.selected.size);
  });
}
