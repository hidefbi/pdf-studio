// Copyright (C) 2026 hidefbi
import { $, state, t, toast } from "./core.js";
import { fitsPage } from "./arrange.js";
import { placeBox } from "./editor.js";
import { runAction } from "./files.js";
import { sameBox } from "./images.js";
import { SELECT_SLOP, clearGhosts, clearSelection, holdGhosts, moveOpsFor, selectedItems, shiftBox, syncSelectionDom, unionBox } from "./selection.js";
import { showStyleBar } from "./stylebar.js";
import { applyOps, queueWrite, sendOps } from "./tools.js";
import { scaleFactor } from "./view.js";

export function pictureMember(img) {
  return img && { kind: "picture", page: state.page, xref: img.xref, bbox: img.bbox };
}

export function shapeMember(shape) {
  return shape && { kind: "shape", page: state.page, shapeKind: shape.kind, rect: shape.rect, points: shape.points || null };
}

function sameMember(a, b) {
  if (a.kind !== b.kind || a.page !== b.page) return false;
  if (a.kind === "picture") return a.xref === b.xref && sameBox(a.bbox, b.bbox);
  return a.shapeKind === b.shapeKind && sameBox(a.rect, b.rect);
}

export function groupHas(m) {
  return Boolean(m) && state.group.some((x) => sameMember(x, m));
}

export function groupActive() {
  return state.group.some((m) => m.page === state.page);
}

export function groupMembers() {
  const texts = selectedItems().map((ln) => ({ kind: "text", ln, bbox: ln.bbox, base: ln.origin[1] }));
  const others = state.group
    .filter((m) => m.page === state.page)
    .map((m) => {
      const bbox = m.kind === "picture" ? m.bbox : m.rect;
      return { ...m, bbox, base: bbox[3] };
    });
  return [...texts, ...others];
}

export function groupSingle() {
  const img = state.imageSel;
  const shape = state.shapeSel;
  if (img) state.group.push({ kind: "picture", page: img.page, xref: img.xref, bbox: img.bbox });
  if (shape) state.group.push({ kind: "shape", page: shape.page, shapeKind: shape.kind, rect: shape.rect, points: shape.points });
  state.imageSel = null;
  state.shapeSel = null;
}

export function pickMember(m) {
  groupSingle();
  const i = state.group.findIndex((x) => sameMember(x, m));
  if (i >= 0) state.group.splice(i, 1);
  else state.group.push(m);
  if (!selectedItems().length && state.group.length < 2) {
    const [only] = state.group;
    state.group = [];
    if (only?.kind === "picture") state.imageSel = { page: only.page, xref: only.xref, bbox: only.bbox };
    if (only?.kind === "shape") state.shapeSel = { page: only.page, kind: only.shapeKind, rect: only.rect, points: only.points };
  }
  syncSelectionDom();
  showStyleBar();
}

export function deleteGroup() {
  const members = groupMembers();
  if (!members.length) return;
  const ops = members.map((m) => {
    if (m.kind === "text") return { type: "erase_text", page: state.page, rect: m.ln.bbox, origin: m.ln.origin };
    if (m.kind === "picture") return { type: "delete_image", page: state.page, xref: m.xref, rect: m.bbox };
    return { type: "delete_shape", page: state.page, kind: m.shapeKind, rect: m.rect };
  });
  clearSelection();
  runAction(() => applyOps(ops));
}

function alignMoves(members, mode) {
  const u = unionBox(members);
  const cx = (u[0] + u[2]) / 2;
  const cy = (u[1] + u[3]) / 2;
  const anchor = members.reduce((a, b) => (b.bbox[0] < a.bbox[0] ? b : a));
  return members
    .map((m) => {
      const [x0, y0, x1, y1] = m.bbox;
      let dx = 0;
      let dy = 0;
      if (mode === "left") dx = u[0] - x0;
      if (mode === "right") dx = u[2] - x1;
      if (mode === "hcenter") dx = cx - (x0 + x1) / 2;
      if (mode === "top") dy = u[1] - y0;
      if (mode === "bottom") dy = u[3] - y1;
      if (mode === "vmiddle") dy = cy - (y0 + y1) / 2;
      if (mode === "baseline") dy = anchor.base - m.base;
      return { m, dx, dy };
    })
    .filter(({ dx, dy }) => Math.abs(dx) >= 0.5 || Math.abs(dy) >= 0.5);
}

function moveOps(moves) {
  const texts = moves.filter(({ m }) => m.kind === "text").map(({ m, dx, dy }) => ({ ln: m.ln, dx, dy }));
  const ops = texts.length ? moveOpsFor(texts, state.page) : [];
  moves.forEach(({ m, dx, dy }) => {
    if (m.kind === "picture") {
      ops.push({ type: "move_image", page: state.page, xref: m.xref, rect: m.bbox, dest: [m.bbox[0] + dx, m.bbox[1] + dy] });
    } else if (m.kind === "shape") {
      const geo = m.points
        ? { points: [m.points.map(([x, y]) => [x + dx, y + dy])] }
        : { dest: [m.rect[0] + dx, m.rect[1] + dy, m.rect[2] + dx, m.rect[3] + dy] };
      ops.push({ type: "reshape_shape", page: state.page, kind: m.shapeKind, rect: m.rect, ...geo });
    }
  });
  return ops;
}

function clampGroup(members, dx, dy) {
  const size = state.info.pages[state.page];
  const box = unionBox(members);
  return [
    Math.max(-box[0], Math.min(size.width - box[2], dx)),
    Math.max(-box[1], Math.min(size.height - box[3], dy)),
  ];
}

function shiftMembers(moves) {
  const delta = (m) => {
    const hit = moves.find((v) => (m.kind === "text" ? v.m.ln === m.ln : sameMember(v.m, m)));
    return hit ? [hit.dx, hit.dy] : [0, 0];
  };
  state.group = state.group.map((m) => {
    if (m.page !== state.page) return m;
    const [dx, dy] = delta(m);
    if (m.kind === "picture") return { ...m, bbox: shiftBox(m.bbox, dx, dy) };
    return { ...m, rect: shiftBox(m.rect, dx, dy), points: m.points && m.points.map(([x, y]) => [x + dx, y + dy]) };
  });
  if (state.selected && state.selected.page === state.page) {
    state.selected = {
      ...state.selected,
      items: state.selected.items.map((ln) => {
        const [dx, dy] = delta({ kind: "text", ln });
        return { ...ln, bbox: shiftBox(ln.bbox, dx, dy), origin: [ln.origin[0] + dx, ln.origin[1] + dy] };
      }),
      anchor: null,
    };
  }
  syncSelectionDom();
}

export function startGroupDrag(e) {
  const members = groupMembers();
  const s = scaleFactor();
  const start = { x: e.clientX, y: e.clientY };
  const ghosts = members.map((m) => {
    const el = document.createElement("div");
    el.className = "tl-ghost";
    placeBox(el, m.bbox);
    $("#stage").append(el);
    return el;
  });
  let dx = 0, dy = 0;
  const onMove = (ev) => {
    dx = ev.clientX - start.x;
    dy = ev.clientY - start.y;
    ghosts.forEach((g) => { g.style.transform = `translate(${dx}px, ${dy}px)`; });
  };
  const onUp = () => {
    window.removeEventListener("pointermove", onMove);
    window.removeEventListener("pointerup", onUp);
    const [pdx, pdy] = clampGroup(members, dx * s, dy * s);
    if (Math.hypot(dx, dy) <= SELECT_SLOP || (Math.abs(pdx) < 0.5 && Math.abs(pdy) < 0.5)) {
      ghosts.forEach((g) => g.remove());
      return;
    }
    const ops = moveOps(members.map((m) => ({ m, dx: pdx, dy: pdy })));
    shiftMembers(members.map((m) => ({ m, dx: pdx, dy: pdy })));
    holdGhosts(ghosts);
    runAction(() => queueWrite(() => sendOps(ops)).catch((err) => {
      clearGhosts();
      throw err;
    }));
  };
  window.addEventListener("pointermove", onMove);
  window.addEventListener("pointerup", onUp);
}

function nearest(list, boxOf, cx, cy) {
  let best = null;
  let bestDist = 20;
  list.forEach((item) => {
    const b = boxOf(item);
    const d = Math.hypot((b[0] + b[2]) / 2 - cx, (b[1] + b[3]) / 2 - cy);
    if (d < bestDist) { bestDist = d; best = item; }
  });
  return best;
}

export function restoreGroup(images, shapes) {
  if (!state.group.length) return;
  state.group = state.group.flatMap((m) => {
    if (m.page !== state.page) return [m];
    const box = m.kind === "picture" ? m.bbox : m.rect;
    const cx = (box[0] + box[2]) / 2;
    const cy = (box[1] + box[3]) / 2;
    if (m.kind === "picture") {
      const img = nearest(images, (i) => i.bbox, cx, cy);
      return img ? [pictureMember(img)] : [];
    }
    const sh = nearest(shapes.filter((x) => x.kind === m.shapeKind), (x) => x.rect, cx, cy);
    return sh ? [shapeMember(sh)] : [];
  });
  syncSelectionDom();
  showStyleBar();
}

export function alignGroup(mode) {
  if (state.edit) return;
  const members = groupMembers();
  if (members.length < 2) return;
  const moves = alignMoves(members, mode);
  if (!moves.length) return;
  const fits = fitsPage(moves.map(({ m, dx, dy }) => ({ ln: { bbox: m.bbox }, dx, dy })), state.info.pages[state.page]);
  if (!fits) {
    toast(t("arrange_no_room"), true);
    return;
  }
  shiftMembers(moves);
  runAction(() => applyOps(moveOps(moves)));
}
