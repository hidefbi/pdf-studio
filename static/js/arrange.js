export function rowBaseline(items) {
  const anchor = items.reduce((a, b) => (b.bbox[0] < a.bbox[0] ? b : a));
  return items.map((ln) => ({ ln, dx: 0, dy: anchor.origin[1] - ln.origin[1] }));
}

export function spreadMoves(items) {
  if (items.length < 3) return null;
  const sorted = [...items].sort((a, b) => a.bbox[0] - b.bbox[0]);
  const first = sorted[0];
  const last = sorted[sorted.length - 1];
  const width = (ln) => ln.bbox[2] - ln.bbox[0];
  const gap = (last.bbox[2] - first.bbox[0] - sorted.reduce((sum, ln) => sum + width(ln), 0)) / (sorted.length - 1);
  if (gap < 0) return null;
  const moves = [];
  let x = first.bbox[2] + gap;
  sorted.slice(1, -1).forEach((ln) => {
    moves.push({ ln, dx: x - ln.bbox[0], dy: 0 });
    x += width(ln) + gap;
  });
  return moves;
}

export function fitsPage(moves, size) {
  return moves.every(({ ln, dx, dy }) => {
    const b = ln.bbox;
    return b[0] + dx >= 0 && b[1] + dy >= 0 && b[2] + dx <= size.width && b[3] + dy <= size.height;
  });
}
