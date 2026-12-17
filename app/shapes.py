# Copyright (C) 2026 hidefbi
import math
import re

import pymupdf

MIN_PT = 0.05
SAME_PT = 0.5
COVER_PT = 2.0
FILL_OPS = {"f", "F", "f*", "B", "B*", "b", "b*"}
STROKE_OPS = {"S", "s", "B", "B*", "b", "b*"}
PATH_OPS = {"m", "l", "c", "v", "y", "re"}
KINDS = ("line", "arrow", "rect", "ellipse", "triangle")
CLOSED = ("rect", "ellipse", "triangle")
KAPPA = 0.5523
ARM = math.radians(28)
SPACE = b" \t\r\n\f\x00"
DELIM = b"()<>[]{}/%"
IDENT = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
NUM = re.compile(rb"[-+]?(?:\d+\.?\d*|\.\d+)$")
NUMS = re.compile(r"-?\d*\.?\d+")
WORD = re.compile(rb"[^ \t\r\n\f\x00()<>\[\]{}/%]*")
SPACE_RUN = re.compile(rb"[ \t\r\n\f\x00]+")
STR = re.compile(rb"\((?:[^\\()]|\\.)*\)")


def drawings(page: pymupdf.Page, ext=None):
    ext = page.get_drawings(extended=True) if ext is None else ext
    return [d for d in ext if d["type"] in ("f", "s", "fs")]


def axis_quad(d: dict) -> bool:
    pts = [(d["items"][0][1].x, d["items"][0][1].y)] + [(it[2].x, it[2].y) for it in d["items"]]
    if len(pts) == 5 and pts[0] == pts[4]:
        pts = pts[:4]
    if len(pts) != 4:
        return False
    return all(abs(a[0] - b[0]) < 0.05 or abs(a[1] - b[1]) < 0.05
               for a, b in zip(pts, pts[1:] + pts[:1]))


def _near(a, b):
    return abs(a[0] - b[0]) < SAME_PT and abs(a[1] - b[1]) < SAME_PT


def _xy(p):
    return (p.x, p.y)


def _arrow_ok(items):
    if len(items) != 4:
        return False
    tip, left = _xy(items[0][2]), _xy(items[1][2])
    return _near(_xy(items[1][1]), tip) and _near(_xy(items[2][1]), left) \
        and _near(_xy(items[2][2]), tip) and _near(_xy(items[3][1]), tip)


def _ellipse_ok(items, rect):
    x0, y0, x1, y1 = rect
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    ends = [_xy(it[4]) for it in items]
    return all(any(_near(e, w) for e in ends) for w in [(x1, cy), (cx, y1), (x0, cy), (cx, y0)])


def _triangle_ok(items, rect):
    x0, y0, x1, y1 = rect
    pts = []
    for it in items:
        for p in (_xy(it[1]), _xy(it[2])):
            if not any(_near(p, q) for q in pts):
                pts.append(p)
    want = [((x0 + x1) / 2, y0), (x1, y1), (x0, y1)]
    return len(pts) == 3 and all(any(_near(w, p) for p in pts) for w in want)


def base_kind(d: dict) -> str:
    items = d["items"]
    if len(items) == 1 and d["type"] == "s" and items[0][0] == "l":
        return "line"
    if len(items) == 1 and items[0][0] == "re" and d["type"] in ("f", "fs", "s"):
        return "rect"
    if d["type"] == "f" and all(it[0] == "l" for it in items) and axis_quad(d):
        return "rect"
    if d["type"] == "s" and all(it[0] == "l" for it in items) and _arrow_ok(items):
        return "arrow"
    if len(items) == 4 and all(it[0] == "c" for it in items) and _ellipse_ok(items, d["rect"]):
        return "ellipse"
    if len(items) in (3, 4) and all(it[0] == "l" for it in items) and _triangle_ok(items, d["rect"]):
        return "triangle"
    return "other"


def covers(box: pymupdf.Rect, page: pymupdf.Page) -> bool:
    area = page.rect
    return (box.x0 <= area.x0 + COVER_PT and box.y0 <= area.y0 + COVER_PT
            and box.x1 >= area.x1 - COVER_PT and box.y1 >= area.y1 - COVER_PT)


def _blended(d: dict) -> bool:
    return d.get("blendmode") not in (None, "Normal") or d.get("opacity") not in (None, 1.0)


def locked(page: pymupdf.Page, ext=None) -> set:
    if page.rotation % 360:
        return {d["seqno"] for d in drawings(page, ext)}
    stack, out = [], set()
    for d in page.get_drawings(extended=True) if ext is None else ext:
        level = d.get("level", 0)
        if d["type"] == "clip":
            scissor = d.get("scissor")
            stack = stack[:level] + [scissor is not None and not covers(scissor, page)]
        elif d["type"] == "group":
            stack = stack[:level] + [_blended(d)]
        elif d["type"] in ("f", "s", "fs"):
            if d.get("layer") or _blended(d) or any(stack[:level]):
                out.add(d["seqno"])
    return out


def tokens(data: bytes):
    i, n = 0, len(data)
    while i < n:
        c = data[i:i + 1]
        if c in SPACE:
            i = SPACE_RUN.match(data, i).end()
        elif c == b"%":
            while i < n and data[i:i + 1] not in (b"\r", b"\n"):
                i += 1
        elif c == b"(" and STR.match(data, i) and b"(" not in STR.match(data, i).group()[1:-1]:
            j = STR.match(data, i).end()
            yield "other", None, i, j
            i = j
        elif c == b"(":
            depth, j = 0, i
            while j < n:
                ch = data[j:j + 1]
                if ch == b"\\":
                    j += 2
                    continue
                if ch == b"(":
                    depth += 1
                elif ch == b")":
                    depth -= 1
                    if depth == 0:
                        break
                j += 1
            yield "other", None, i, j + 1
            i = j + 1
        elif c == b"<":
            j = i + 2 if data[i:i + 2] == b"<<" else data.find(b">", i) + 1 or n
            yield "other", None, i, j
            i = j
        elif c == b">":
            j = i + 2 if data[i:i + 2] == b">>" else i + 1
            yield "other", None, i, j
            i = j
        elif c in b"[]{}":
            yield "delim", None, i, i + 1
            i += 1
        elif c == b"/":
            j = WORD.match(data, i + 1).end()
            yield "other", None, i, j
            i = j
        else:
            j = WORD.match(data, i).end() or i + 1
            word = data[i:j]
            if NUM.match(word):
                yield "num", float(word), i, j
            else:
                yield "op", word.decode("latin-1"), i, j
            i = j


def _mul(m, n):
    a1, b1, c1, d1, e1, f1 = m
    a2, b2, c2, d2, e2, f2 = n
    return (a1 * a2 + b1 * c2, a1 * b2 + b1 * d2, c1 * a2 + d1 * c2, c1 * b2 + d1 * d2,
            e1 * a2 + f1 * c2 + e2, e1 * b2 + f1 * d2 + f2)


def _pt(ctm, x, y):
    a, b, c, d, e, f = ctm
    return a * x + c * y + e, b * x + d * y + f


def _floats(args, k):
    return len(args) >= k and all(isinstance(v, float) for v in args[-k:])


def paint_events(page: pymupdf.Page):
    cb = page.cropbox
    ctm, saved, path, clip, operands, events = IDENT, [], [], False, [], []
    first = path_start = None
    for kind, value, start, end in tokens(page.read_contents()):
        if kind != "op":
            if not operands:
                first = start
            operands.append(value if kind == "num" else None)
            continue
        args, operands = operands, []
        arg_start = first if args else start
        first = None
        if value == "BI":
            return None
        if value in PATH_OPS and not path:
            path_start = arg_start
        if value == "q":
            saved.append(ctm)
        elif value == "Q" and saved:
            ctm = saved.pop()
        elif value == "cm" and _floats(args, 6):
            ctm = _mul(args[-6:], ctm)
        elif value in ("m", "l") and _floats(args, 2):
            path.append(_pt(ctm, *args[-2:]))
        elif value == "c" and _floats(args, 6):
            path += [_pt(ctm, args[-6], args[-5]), _pt(ctm, args[-4], args[-3]), _pt(ctm, args[-2], args[-1])]
        elif value in ("v", "y") and _floats(args, 4):
            path += [_pt(ctm, args[-4], args[-3]), _pt(ctm, args[-2], args[-1])]
        elif value == "re" and _floats(args, 4):
            x, y, w, h = args[-4:]
            path += [_pt(ctm, px, py) for px, py in ((x, y), (x + w, y), (x + w, y + h), (x, y + h))]
        elif value in ("W", "W*"):
            clip = True
        elif value == "n" or value in FILL_OPS | STROKE_OPS:
            if value != "n" and path and not clip:
                xs = [p[0] for p in path]
                ys = [p[1] for p in path]
                rect = (min(xs) - cb.x0, cb.y1 - max(ys), max(xs) - cb.x0, cb.y1 - min(ys))
                events.append({"rect": rect, "start": path_start, "end": end, "op": value, "ctm": ctm})
            path, clip = [], False
    return events


STYLE_KEYS = ("dashes", "lineCap", "lineJoin", "stroke_opacity", "fill_opacity", "even_odd")


def _style(fd: dict, sd: dict) -> dict:
    style = {"fill": fd["fill"], "color": sd["color"], "width": sd["width"] or 1.0}
    for key in STYLE_KEYS:
        src = fd if key == "fill_opacity" or key == "even_odd" else sd
        if src.get(key) is not None:
            style[key] = src[key]
    return style


def _ops_ok(hits: list, fill: bool, stroke: bool) -> bool:
    ops = [e["op"] for e in hits]
    if len(ops) > 1 and any(op in ("B", "B*", "b", "b*") for op in ops):
        return False
    return sum(op in FILL_OPS for op in ops) == fill and sum(op in STROKE_OPS for op in ops) == stroke


def _key(rect):
    return (round(rect[0] / 4), round(rect[1] / 4))


def _index(pairs):
    out = {}
    for rect, item in pairs:
        out.setdefault(_key(rect), []).append((rect, item))
    return out


def _lookup(index, rect):
    kx, ky = _key(rect)
    return [item for dx in (-1, 0, 1) for dy in (-1, 0, 1)
            for r, item in index.get((kx + dx, ky + dy), [])
            if all(abs(a - b) < SAME_PT for a, b in zip(r, rect))]


def _twins(group: list, hits: list) -> bool:
    if len(group) < 2 or len(hits) != len(group) or any(g["type"] != "s" for g in group):
        return False
    sig = lambda g: (repr(g["items"]), g["width"], tuple(g["color"] or ()), repr(g.get("dashes")))
    return all(sig(g) == sig(group[0]) for g in group) and all(_ops_ok([h], False, True) for h in hits)


def owners(page: pymupdf.Page, ext=None) -> dict:
    events = paint_events(page)
    if events is None:
        return {}
    ev_index = _index([(e["rect"], e) for e in events])
    drawn = drawings(page, ext)
    dr_index = _index([(tuple(d["rect"]), d) for d in drawn])
    out = {}
    for d in drawn:
        rect = tuple(d["rect"])
        group = _lookup(dr_index, rect)
        hits = _lookup(ev_index, rect)
        if len(group) == 1:
            if _ops_ok(hits, d["fill"] is not None, d["color"] is not None):
                out[d["seqno"]] = {"events": hits, "style": _style(d, d)}
        elif len(group) == 2 and sorted(g["type"] for g in group) == ["f", "s"] and _ops_ok(hits, True, True) \
                and hits[0]["ctm"] == hits[1]["ctm"]:
            fd = next(g for g in group if g["type"] == "f")
            sd = next(g for g in group if g["type"] == "s")
            out[fd["seqno"]] = {"events": hits, "style": _style(fd, sd)}
            out[sd["seqno"]] = {"events": hits, "style": None}
        elif _twins(group, hits):
            for g, h in zip(group, hits):
                out[g["seqno"]] = {"events": [h], "style": _style(g, g)}
    return out


def shapes_of(page: pymupdf.Page):
    ext = page.get_drawings(extended=True)
    out, clipped, lock, own = [], False, locked(page, ext), owners(page, ext)
    for d in drawings(page, ext):
        if d["seqno"] in own and own[d["seqno"]]["style"] is None:
            continue
        kind = base_kind(d)
        if kind != "other" and (d["seqno"] in lock or d["seqno"] not in own):
            kind, clipped = "other", True
        item = {
            "kind": kind,
            "rect": [round(v, 2) for v in d["rect"]],
            "width": round(d["width"] or 0, 2),
            "color": list(d["color"]) if d["color"] else None,
            "fill": list(d["fill"]) if d["fill"] else None,
        }
        if kind in ("line", "arrow"):
            a, b = d["items"][0][1], d["items"][0][2]
            item["points"] = [[round(a.x, 2), round(a.y, 2)], [round(b.x, 2), round(b.y, 2)]]
        out.append(item)
    return out, clipped


def find(page: pymupdf.Page, kind: str, rect):
    ext = page.get_drawings(extended=True)
    lock, own = locked(page, ext), owners(page, ext)
    for d in drawings(page, ext):
        if d["seqno"] in own and own[d["seqno"]]["style"] is None:
            continue
        if base_kind(d) == kind and all(abs(a - b) < SAME_PT for a, b in zip(d["rect"], rect)):
            if d["seqno"] in lock or d["seqno"] not in own:
                raise ValueError("shape_clipped")
            return d, own[d["seqno"]]
    raise ValueError("shape_not_found")


def _rgb(value) -> bool:
    return isinstance(value, list) and len(value) == 3 and all(0 <= c <= 1 for c in value)


def _write(page: pymupdf.Page, data: bytes) -> None:
    xrefs = page.get_contents()
    if not xrefs:
        xref = page.parent.get_new_xref()
        page.parent.update_object(xref, "<<>>")
        page.parent.update_stream(xref, data)
        page.set_contents(xref)
        return
    page.parent.update_stream(xrefs[0], data)
    for xref in xrefs[1:]:
        page.parent.update_stream(xref, b"")


def _scale(ctm):
    a, b, c, d = ctm[:4]
    if abs(a * a + b * b - c * c - d * d) > 1e-6 or abs(a * c + b * d) > 1e-6:
        raise ValueError("shape_clipped")
    return math.sqrt(a * a + b * b)


def _inv(m):
    a, b, c, d, e, f = m
    det = a * d - b * c
    return (d / det, -b / det, -c / det, a / det, (c * f - d * e) / det, (b * e - a * f) / det)


def _to_user(ctm, pts, cb):
    inv = _inv(ctm)
    return [_pt(inv, x + cb.x0, cb.y1 - y) for x, y in pts]


def _emit(kind, pts, style, scale, axis):
    out = ["q"]
    fill, color = style["fill"], style["color"]
    if fill is not None:
        out.append("%.4f %.4f %.4f rg" % tuple(fill))
    if color is not None:
        out.append("%.4f %.4f %.4f RG" % tuple(color))
        out.append("%.4f w" % (style["width"] / scale))
        dash = style.get("dashes")
        if dash:
            nums = [float(v) / scale for v in NUMS.findall(dash)]
            if nums:
                out.append("[%s] %.4f d" % (" ".join("%.4f" % v for v in nums[:-1]), nums[-1]))
        cap = style.get("lineCap")
        if cap:
            out.append("%d J" % cap[0])
        join = style.get("lineJoin")
        if join is not None:
            out.append("%d j" % join)
    if kind == "line":
        (x0, y0), (x1, y1) = pts[:2]
        out.append("%.4f %.4f m %.4f %.4f l" % (x0, y0, x1, y1))
    elif kind == "arrow":
        tail, tip, left, right = pts
        out.append("1 J 1 j")
        out.append("%.4f %.4f m %.4f %.4f l %.4f %.4f l %.4f %.4f l %.4f %.4f l" % (*tail, *tip, *left, *tip, *right))
    elif kind == "ellipse":
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
        cx, cy, rx, ry = (x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) / 2, (y1 - y0) / 2
        kx, ky = rx * KAPPA, ry * KAPPA
        out.append(("%.4f %.4f m " + "%.4f %.4f %.4f %.4f %.4f %.4f c " * 4 + "h") % (
            cx + rx, cy,
            cx + rx, cy + ky, cx + kx, cy + ry, cx, cy + ry,
            cx - kx, cy + ry, cx - rx, cy + ky, cx - rx, cy,
            cx - rx, cy - ky, cx - kx, cy - ry, cx, cy - ry,
            cx + kx, cy - ry, cx + rx, cy - ky, cx + rx, cy))
    elif kind == "rect" and axis:
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        out.append("%.4f %.4f %.4f %.4f re" % (min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)))
    else:
        out.append("%.4f %.4f m" % pts[0] + "".join(" %.4f %.4f l" % p for p in pts[1:]) + " h")
    op = "B" if fill is not None and color is not None else "f" if fill is not None else "S"
    if style.get("even_odd") and fill is not None:
        op += "*"
    out.append(op)
    out.append("Q")
    return (" ".join(out) + "\n").encode()


def delete_shape(page: pymupdf.Page, kind: str, rect) -> None:
    if kind not in KINDS or not rect or len(rect) != 4:
        raise ValueError("shape_bad_request")
    _, own = find(page, kind, rect)
    data = page.read_contents()
    for ev in sorted(own["events"], key=lambda e: e["start"], reverse=True):
        data = data[:ev["start"]] + data[ev["end"]:]
    _write(page, data)


def _arms(tail, tip, width):
    dx, dy = tip[0] - tail[0], tip[1] - tail[1]
    n = math.hypot(dx, dy)
    bx, by = -dx / n, -dy / n
    head = max(6.0, 5 * width)
    c, s = math.cos(ARM), math.sin(ARM)
    left = (tip[0] + head * (bx * c - by * s), tip[1] + head * (bx * s + by * c))
    right = (tip[0] + head * (bx * c + by * s), tip[1] + head * (-bx * s + by * c))
    return [left, right]


def _geom(kind, dest, width):
    if kind in ("line", "arrow"):
        if len(dest) != 2:
            raise ValueError("shape_bad_request")
        (x0, y0), (x1, y1) = dest
        if math.hypot(x1 - x0, y1 - y0) < MIN_PT:
            raise ValueError("shape_too_small")
        if kind == "line":
            return [(x0, y0), (x1, y1)]
        return [(x0, y0), (x1, y1)] + _arms((x0, y0), (x1, y1), width)
    if len(dest) != 4:
        raise ValueError("shape_bad_request")
    x0, x1 = min(dest[0], dest[2]), max(dest[0], dest[2])
    y0, y1 = min(dest[1], dest[3]), max(dest[1], dest[3])
    if x1 - x0 < MIN_PT or y1 - y0 < MIN_PT:
        raise ValueError("shape_too_small")
    if kind == "triangle":
        return [((x0 + x1) / 2, y0), (x1, y1), (x0, y1)]
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def add_shape(page: pymupdf.Page, kind: str, dest, stroke, fill, width) -> None:
    if kind not in KINDS or not dest:
        raise ValueError("shape_bad_request")
    if stroke is not None and not _rgb(stroke) or fill is not None and not _rgb(fill):
        raise ValueError("shape_bad_request")
    if not 0.1 <= width <= 50:
        raise ValueError("shape_bad_request")
    if kind in ("line", "arrow"):
        if stroke is None:
            raise ValueError("shape_bad_request")
        fill = None
    elif stroke is None and fill is None:
        raise ValueError("shape_bad_request")
    pts = _geom(kind, dest, width)
    style = {"fill": fill, "color": stroke, "width": width}
    body = _emit(kind, _to_user(IDENT, pts, page.cropbox), style, 1.0, True)
    _write(page, page.read_contents() + b"\n" + body)


def reshape(page: pymupdf.Page, kind: str, rect, dest, paint=None) -> None:
    if kind not in KINDS or not rect or len(rect) != 4 or not dest:
        raise ValueError("shape_bad_request")
    if paint is not None:
        stroke, fill, width = paint
        if kind in ("line", "arrow"):
            fill = None
        if stroke is None and fill is None or stroke is not None and not _rgb(stroke):
            raise ValueError("shape_bad_request")
        if fill is not None and not _rgb(fill) or not 0.1 <= width <= 50:
            raise ValueError("shape_bad_request")
    src, own = find(page, kind, rect)
    style = dict(own["style"])
    for key in ("stroke_opacity", "fill_opacity"):
        if style.get(key) is not None and style[key] < 0.999:
            raise ValueError("shape_clipped")
    if paint is not None:
        style.update(color=stroke, fill=fill, width=width)

    ctm = own["events"][0]["ctm"]
    scale = _scale(ctm)
    axis = abs(ctm[1]) < 1e-9 and abs(ctm[2]) < 1e-9
    if kind == "ellipse" and not axis:
        raise ValueError("shape_clipped")
    pts = _geom(kind, dest, style["width"])
    body = _emit(kind, _to_user(ctm, pts, page.cropbox), style, scale, axis)

    data = page.read_contents()
    evs = sorted(own["events"], key=lambda e: e["start"], reverse=True)
    for i, ev in enumerate(evs):
        piece = body if i == len(evs) - 1 else b""
        data = data[:ev["start"]] + piece + data[ev["end"]:]
    _write(page, data)


LAYERS = ("top", "up", "down", "bottom")


def _ctm_at(data: bytes, pos: int):
    ctm, saved, args = IDENT, [], []
    for kind, value, _, _ in tokens(data[:pos]):
        if kind != "op":
            args.append(value if kind == "num" else None)
            continue
        if value == "q":
            saved.append(ctm)
        elif value == "Q" and saved:
            ctm = saved.pop()
        elif value == "cm" and _floats(args, 6):
            ctm = _mul(args[-6:], ctm)
        args = []
    return ctm


def _clip_at(data: bytes, pos: int) -> bool:
    saved, clip = [], False
    for kind, value, _, _ in tokens(data[:pos]):
        if kind != "op":
            continue
        if value == "q":
            saved.append(clip)
        elif value == "Q" and saved:
            clip = saved.pop()
        elif value in ("W", "W*"):
            clip = True
    return clip


def _dest_of(kind, d):
    if kind in ("line", "arrow"):
        return [_xy(d["items"][0][1]), _xy(d["items"][0][2])]
    return list(d["rect"])


def layer_shape(page: pymupdf.Page, kind: str, rect, z: str) -> None:
    if kind not in KINDS or not rect or len(rect) != 4 or z not in LAYERS:
        raise ValueError("shape_bad_request")
    src, own = find(page, kind, rect)
    style = own["style"]
    for key in ("stroke_opacity", "fill_opacity"):
        if style.get(key) is not None and style[key] < 0.999:
            raise ValueError("shape_clipped")

    shapes = sorted((min(e["start"] for e in o["events"]), max(e["end"] for e in o["events"]))
                    for o in owners(page).values() if o["style"] is not None)
    mine = min(e["start"] for e in own["events"])
    at = [s for s, _ in shapes].index(mine)
    data = page.read_contents()
    if z == "top":
        anchor = len(data)
    elif z == "bottom":
        anchor = 0
    elif z == "up":
        if at + 1 == len(shapes):
            return
        anchor = shapes[at + 1][1]
    else:
        if at == 0:
            return
        anchor = shapes[at - 1][0]
    if _clip_at(data, anchor):
        raise ValueError("shape_clipped")

    ctm = _ctm_at(data, anchor)
    scale = _scale(ctm)
    axis = abs(ctm[1]) < 1e-9 and abs(ctm[2]) < 1e-9
    if kind == "ellipse" and not axis:
        raise ValueError("shape_clipped")
    pts = _geom(kind, _dest_of(kind, src), style["width"])
    body = _emit(kind, _to_user(ctm, pts, page.cropbox), style, scale, axis)

    edits = [(ev["start"], ev["end"], b"") for ev in own["events"]]
    edits.append((anchor, anchor, b"\n" + body + b"\n"))
    for start, end, piece in sorted(edits, reverse=True):
        data = data[:start] + piece + data[end:]
    _write(page, data)
