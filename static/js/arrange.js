// Copyright (C) 2026 hidefbi
import { AUTO_LINE_HEIGHT } from "./spacing.js";

export function rowBaseline(items) {
  const anchor = items.reduce((a, b) => (b.bbox[0] < a.bbox[0] ? b : a));
  return items.map((ln) => ({ ln, dx: 0, dy: anchor.origin[1] - ln.origin[1] }));
}

export function fitsPage(moves, size) {
  return moves.every(({ ln, dx, dy }) => {
    const b = ln.bbox;
    return b[0] + dx >= 0 && b[1] + dy >= 0 && b[2] + dx <= size.width && b[3] + dy <= size.height;
  });
}

export function stackMoves(lines, leading) {
  let y = lines[0].origin[1];
  return lines.map((ln, i) => {
    if (i) y += leading;
    return { ln, dx: 0, dy: y - ln.origin[1] };
  });
}
