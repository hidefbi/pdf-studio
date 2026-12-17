// Copyright (C) 2026 hidefbi
import { $, endEdit, hexToRgb, state, t, toast } from "./core.js";
import { runAction } from "./files.js";
import { moveOpsFor, alignOf, isBoldLine, selectOnly, unionBox } from "./selection.js";
import { stackMoves } from "./arrange.js";
import { AUTO_LINE_HEIGHT, KERNING_MAX, KERNING_MIN, LEADING_MAX, LEADING_MIN, buildSpacingPanel, clampTo, readNumber } from "./spacing.js";
import { currentColor, currentSize, setColor, setSizeInput, stepSize } from "./toolbar.js";
import { applyOps } from "./tools.js";
import { scaleFactor } from "./view.js";

export const CJK_FONT = '"Noto Sans CJK SC", "PingFang SC", "Microsoft YaHei", sans-serif';

export function fontKey() {
  return $("#font").value || "auto";
}

export function isCustomFont(key) {
  return key !== "auto" && !(state.fonts.builtin || []).some((f) => f.id === key);
}

export function placeBox(el, bbox) {
  const s = scaleFactor();
  el.style.left = `${bbox[0] / s}px`;
  el.style.top = `${bbox[1] / s}px`;
  el.style.width = `${(bbox[2] - bbox[0]) / s}px`;
  el.style.height = `${(bbox[3] - bbox[1]) / s}px`;
}

export function sampleBackground(bbox) {
  const img = $("#page-img");
  if (!img.naturalWidth) return "#ffffff";
  const k = img.naturalWidth / state.info.pages[state.page].width;
  const canvas = document.createElement("canvas");
  canvas.width = img.naturalWidth;
  canvas.height = img.naturalHeight;
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  ctx.drawImage(img, 0, 0);
  const m = 4;
  const x0 = Math.max(0, Math.floor((bbox[0] - m) * k));
  const y0 = Math.max(0, Math.floor((bbox[1] - m) * k));
  const x1 = Math.min(canvas.width - 1, Math.ceil((bbox[2] + m) * k));
  const y1 = Math.min(canvas.height - 1, Math.ceil((bbox[3] + m) * k));
  const w = x1 - x0 + 1;
  const h = y1 - y0 + 1;
  if (w < 2 || h < 2) return "#ffffff";
  const data = ctx.getImageData(x0, y0, w, h).data;
  const reds = [], greens = [], blues = [];
  const add = (x, y) => {
    const i = (y * w + x) * 4;
    reds.push(data[i]); greens.push(data[i + 1]); blues.push(data[i + 2]);
  };
  for (let x = 0; x < w; x++) { add(x, 0); add(x, h - 1); }
  for (let y = 0; y < h; y++) { add(0, y); add(w - 1, y); }
  const median = (a) => a.sort((p, q) => p - q)[Math.floor(a.length / 2)];
  return `rgb(${median(reds)}, ${median(greens)}, ${median(blues)})`;
}

function charRuns(el, base) {
  const runs = [];
  const push = (text, bold) => {
    const last = runs[runs.length - 1];
    if (last && last.bold === bold) last.text += text;
    else runs.push({ text, bold });
  };
  const walk = (node, bold) => {
    node.childNodes.forEach((child) => {
      if (child.nodeType === Node.TEXT_NODE) push(child.data, bold);
      else if (child.nodeName === "B") walk(child, true);
      else if (child.dataset.plain !== undefined) walk(child, false);
      else walk(child, bold);
    });
  };
  walk(el, base);
  return runs;
}

function setRuns(el, runs, base) {
  el.replaceChildren(...runs.map(({ text, bold }) => {
    if (bold === base) return document.createTextNode(text);
    const node = document.createElement(bold ? "b" : "span");
    node.textContent = text;
    if (!bold) {
      node.dataset.plain = "";
      node.style.fontWeight = "400";
    }
    return node;
  }));
}

function selectedOffsets(el) {
  const sel = window.getSelection();
  if (!sel.rangeCount) return null;
  const range = sel.getRangeAt(0);
  if (!el.contains(range.startContainer) || !el.contains(range.endContainer)) return null;
  const offsetOf = (node, offset) => {
    const pre = document.createRange();
    pre.selectNodeContents(el);
    pre.setEnd(node, offset);
    return pre.toString().length;
  };
  const start = offsetOf(range.startContainer, range.startOffset);
  const end = offsetOf(range.endContainer, range.endOffset);
  return start < end ? { start, end } : null;
}

function selectOffsets(el, start, end) {
  const locate = (offset) => {
    const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    let left = offset;
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      if (left <= node.data.length) return [node, left];
      left -= node.data.length;
    }
    return [el, el.childNodes.length];
  };
  const range = document.createRange();
  range.setStart(...locate(start));
  range.setEnd(...locate(end));
  const sel = window.getSelection();
  sel.removeAllRanges();
  sel.addRange(range);
}

export function hasEditSelection(el) {
  return selectedOffsets(el) !== null;
}

export function toggleSelectionBold(el, base) {
  const range = selectedOffsets(el);
  if (!range) return;
  const units = charRuns(el, base).flatMap(({ text, bold }) => text.split("").map((c) => ({ c, bold })));
  const on = !units.slice(range.start, range.end).every((u) => u.bold);
  for (let i = range.start; i < range.end; i++) units[i].bold = on;
  const runs = [];
  units.forEach(({ c, bold }) => {
    const last = runs[runs.length - 1];
    if (last && last.bold === bold) last.text += c;
    else runs.push({ text: c, bold });
  });
  setRuns(el, runs, base);
  selectOffsets(el, range.start, range.end);
}

export function openLineEditor(ln) {
  selectOnly(ln);
  setSizeInput(ln.size);
  setColor(ln.color, false);
  startEditor({
    bbox: ln.bbox,
    text: ln.text,
    size: ln.size,
    color: ln.color,
    bold: isBoldLine(ln),
    bg: sampleBackground(ln.bbox),
    kerning: ln.tracking ?? 0,
    leading: ln.leading ?? null,
    runs: ln.runs ?? null,
    onCommit: (value, settings, page, runs) => {
      const size = currentSize(ln.size);
      const color = currentColor();
      const changedRuns = JSON.stringify(runs) !== JSON.stringify(ln.runs ?? [{ text: ln.text, bold: isBoldLine(ln) }]);
      if (value === ln.text && size === ln.size && color === ln.color && fontKey() === "auto"
        && settings.kerning === (ln.tracking ?? 0) && settings.leading === (ln.leading ?? null) && !changedRuns) return null;
      const op = {
        type: "replace_span",
        page,
        rect: ln.bbox,
        origin: ln.origin,
        text: value,
        font: fontKey(),
        base_font: ln.base_font,
        font_xref: fontKey() === "auto" ? ln.font_xref : 0,
        size,
        color: hexToRgb(color),
        align: alignOf(ln),
        block: ln.block || null,
        tracking: settings.kerning,
        leading: settings.leading,
      };
      if (ln.runs || changedRuns) op.runs = runs;
      return [op];
    },
  });
  if (state.edit) state.edit.ln = ln;
}

// Line handlers prevent default, so the state.editor never blurs; commit it here.
export function onPagePress(e) {
  if (e.target.closest(".toolbar, #style-bar")) return;
  const active = document.activeElement;
  if (active && active.closest(".toolbar")) active.blur();
  if (!state.edit || state.editor.contains(e.target) || e.target.closest(".tl-tools")) return;
  endEdit(true);
}

export function startEditor({ bbox, text, size, color, bold, bg, kerning = 0, leading = null, runs = null, multi = false, check = null, onCommit }) {
  endEdit(true);
  const page = state.page;
  const s = scaleFactor();
  const ed = document.createElement("div");
  ed.className = "tl-edit";
  ed.contentEditable = "true";
  ed.addEventListener("paste", (e) => {
    e.preventDefault();
    const sel = window.getSelection();
    const text = e.clipboardData.getData("text/plain").replace(/\r\n?/g, "\n");
    const range = sel.getRangeAt(0);
    range.deleteContents();
    const frag = document.createDocumentFragment();
    text.split("\n").forEach((part, i) => {
      if (i) frag.append(document.createElement("br"));
      if (part) frag.append(part);
    });
    const last = frag.lastChild;
    range.insertNode(frag);
    if (last) {
      range.setStartAfter(last);
      range.collapse(true);
      sel.removeAllRanges();
      sel.addRange(range);
    }
    ed.dispatchEvent(new Event("input"));
  });
  ed.spellcheck = false;
  placeBox(ed, bbox);
  ed.style.width = "auto";
  ed.style.height = "auto";
  ed.style.minWidth = `${(bbox[2] - bbox[0]) / s}px`;
  ed.style.minHeight = `${(bbox[3] - bbox[1]) / s}px`;
  ed.style.fontSize = `${size / s}px`;
  ed.style.color = color;
  ed.style.fontWeight = bold ? "700" : "400";
  if (runs) setRuns(ed, runs, bold);
  ed.style.fontFamily = `Helvetica, Arial, ${CJK_FONT}`;
  ed.textContent = text;
  const backdrop = document.createElement("div");
  backdrop.className = "tl-backdrop";
  placeBox(backdrop, bbox);
  backdrop.style.background = bg;

  const { panel: spacingPanel, kerningInput, leadingInput } =
    buildSpacingPanel({ kerning, leading, size }, () => {
      applyPreview();
      placeTools();
    });
  const readSettings = () => {
    const k = readNumber(kerningInput, 0);
    const l = readNumber(leadingInput, null);
    return {
      kerning: clampTo(k === null ? 0 : k, KERNING_MIN, KERNING_MAX),
      leading: l === null ? null : clampTo(l, LEADING_MIN, LEADING_MAX),
    };
  };
  const applyPreview = () => {
    const { kerning: k, leading: l } = readSettings();
    ed.style.letterSpacing = `${((k / 1000) * size) / s}px`;
    const stacked = ed.innerText.includes("\n");
    ed.style.lineHeight = `${((stacked && l !== null) ? l : size * AUTO_LINE_HEIGHT) / s}px`;
  };
  applyPreview();

  // mousedown is prevented, so these buttons do not blur the state.editor. The inputs keep focus.
  const tools = document.createElement("div");
  tools.className = "tl-tools";
  const okBtn = document.createElement("button");
  okBtn.className = "ok";
  okBtn.textContent = "✓";
  okBtn.title = t("editor_save");
  const cancelBtn = document.createElement("button");
  cancelBtn.className = "cancel";
  cancelBtn.textContent = "✕";
  cancelBtn.title = t("editor_cancel");
  tools.append(spacingPanel, okBtn, cancelBtn);
  tools.addEventListener("mousedown", (e) => {
    if (!e.target.closest("input")) e.preventDefault();
  });
  $("#stage").append(backdrop, ed, tools);
  function placeTools() {
    tools.style.left = `${ed.offsetLeft}px`;
    tools.style.top = `${ed.offsetTop + ed.offsetHeight + 4}px`;
  }
  placeTools();
  ed.addEventListener("input", () => {
    applyPreview();
    placeTools();
  });
  state.editor = ed;

  let done = false;
  const finish = (save) => {
    if (done) return;
    const value = ed.innerText.replace(/\n+$/, "");
    if (save && check && !check(value)) return;
    done = true;
    const settings = readSettings();
    ed.remove();
    tools.remove();
    backdrop.remove();
    if (state.editor === ed) state.editor = null;
    if (state.edit && state.edit.el === ed) state.edit = null;
    if (!save) return;
    const ops = onCommit(value, settings, page, charRuns(ed, bold));
    if (ops) runAction(() => applyOps(ops));
  };
  state.edit = {
    el: ed,
    page,
    multi,
    ln: null,
    text: () => ed.innerText.replace(/\n+$/, ""),
    base: bold,
    runs: () => charRuns(ed, bold),
    pending: () => onCommit(ed.innerText.replace(/\n+$/, ""), readSettings(), page, charRuns(ed, bold)),
    finish,
  };
  spacingPanel.addEventListener("keydown", (e) => {
    e.stopPropagation();
    if (e.key === "Enter") {
      e.preventDefault();
      finish(true);
    } else if (e.key === "Escape") {
      e.preventDefault();
      finish(false);
    }
  });
  okBtn.addEventListener("click", () => finish(true));
  cancelBtn.addEventListener("click", () => finish(false));

  // Safari can send the confirming Enter after compositionend, so keyCode alone is not enough.
  let composing = false;
  let composedAt = -Infinity;
  ed.addEventListener("compositionstart", () => { composing = true; });
  ed.addEventListener("compositionend", () => {
    composing = false;
    composedAt = performance.now();
  });

  ed.addEventListener("keydown", (e) => {
    e.stopPropagation();
    if (e.isComposing || composing || e.keyCode === 229) return;
    if (e.key === "Enter" && !e.shiftKey && performance.now() - composedAt < 120) {
      e.preventDefault();
      return;
    }
    if (e.key === "Escape") {
      e.preventDefault();
      finish(false);
    } else if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      finish(true);
    } else if ((e.ctrlKey || e.metaKey) && e.shiftKey && (e.key === "<" || e.key === ">")) {
      e.preventDefault();
      stepSize(e.key === ">" ? 1 : -1);
    } else if ((e.ctrlKey || e.metaKey) && !e.shiftKey && e.key.toLowerCase() === "b" && !multi) {
      e.preventDefault();
      toggleSelectionBold(ed, bold);
    }
  });
  // Safari gives buttons no focus on click, so wait for focus to settle.
  ed.addEventListener("blur", () => {
    setTimeout(() => {
      if (done) return;
      const active = document.activeElement;
      if (active && (active === ed || (active.closest && (active.closest(".toolbar") || active.closest(".tl-spacing"))))) return;
      finish(true);
    }, 0);
  });
  ed.focus();
  const range = document.createRange();
  range.selectNodeContents(ed);
  range.collapse(false);
  const sel = window.getSelection();
  sel.removeAllRanges();
  sel.addRange(range);
}

export function openSelectionEditor(items) {
  const lines = [...items].sort((a, b) => a.bbox[1] - b.bbox[1] || a.bbox[0] - b.bbox[0]);
  const first = lines[0];
  const box = unionBox(lines);
  const initial = Math.round(lines.reduce((sum, ln) => sum + (ln.tracking ?? 0), 0) / lines.length);
  startEditor({
    bbox: box,
    text: lines.map((ln) => ln.text).join("\n"),
    size: first.size,
    color: first.color,
    bold: isBoldLine(first),
    bg: sampleBackground(box),
    kerning: initial,
    multi: true,
    check: (value) => {
      if (value.split("\n").length === lines.length) return true;
      toast(t("edit_lines_mismatch", { n: lines.length }), true);
      return false;
    },
    onCommit: (value, settings, page) => {
      const parts = value.split("\n");
      if (parts.length !== lines.length) return null;
      const track = Math.round(settings.kerning);
      const changed = track !== initial;
      const trackOf = (ln) => (changed ? track : ln.tracking ?? 0);
      const moves = settings.leading === null
        ? lines.map((ln) => ({ ln, dx: 0, dy: 0 }))
        : stackMoves(lines, settings.leading);
      const font = fontKey() === "auto" ? null : fontKey();
      const edits = moves
        .map((m, i) => ({ ...m, text: parts[i], tracking: trackOf(m.ln), font, runs: parts[i] === m.ln.text ? m.ln.runs ?? null : null }))
        .filter(({ ln, dx, dy, text, tracking }) => text !== ln.text || tracking !== (ln.tracking ?? 0)
          || Math.abs(dx) >= 0.5 || Math.abs(dy) >= 0.5);
      return edits.length ? moveOpsFor(edits, page) : null;
    },
  });
}
