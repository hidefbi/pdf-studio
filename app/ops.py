# Copyright (C) 2026 hidefbi
from __future__ import annotations

import base64
import re
from typing import Optional

import pymupdf
from pydantic import BaseModel, Field

from .config import MARKUP_TYPES
from .linetext import remove_line, remove_lines
from .shapes import add_shape, delete_shape, layer_shape, reshape
from .text import (
    CJK,
    _base_key,
    _bg_color,
    _choose_font,
    _cjk_key,
    _leading_value,
    _measure,
    _overlap_area,
    _page_at,
    _place_text,
    _style_variant,
    place_runs,
    _tracking_value,
)


# Only the picture's own draw command is touched, so nearby text stays exact.
_TOKEN = re.compile(rb"\((?:\\.|[^\\()])*\)|<[^<>]*>|/[^\s/\[\]()<>{}%]*|[-+]?(?:\d+\.?\d*|\.\d+)|[A-Za-z'\"*]+|[\[\]{}]|%[^\r\n]*")

_NUMBER = re.compile(rb"[-+]?(?:\d|\.\d)")

_IDENTITY = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def _mat_mul(m, n):
    a1, b1, c1, d1, e1, f1 = m
    a2, b2, c2, d2, e2, f2 = n
    return (a1 * a2 + b1 * c2, a1 * b2 + b1 * d2, c1 * a2 + d1 * c2, c1 * b2 + d1 * d2,
            e1 * a2 + f1 * c2 + e2, e1 * b2 + f1 * d2 + f2)


def _mat_inv(m):
    a, b, c, d, e, f = m
    det = a * d - b * c
    if abs(det) < 1e-9:
        raise ValueError("picture transform cannot be inverted")
    return (d / det, -b / det, -c / det, a / det, (c * f - d * e) / det, (b * e - a * f) / det)


def _ctm_before(data: bytes, stop: int):
    ctm, stack, nums = _IDENTITY, [], []
    for m in _TOKEN.finditer(data, 0, stop):
        tok = m.group(0)
        if tok in (b"[", b"]", b"{", b"}") or tok[:1] == b"%":
            continue
        if _NUMBER.match(tok):
            nums.append(float(tok))
        elif tok[:1] in (b"/", b"(", b"<"):
            nums.append(None)
        else:
            if tok == b"cm" and len(nums) >= 6 and None not in nums[-6:]:
                ctm = _mat_mul(tuple(nums[-6:]), ctm)
            elif tok == b"q":
                stack.append(ctm)
            elif tok == b"Q" and stack:
                ctm = stack.pop()
            nums = []
    return ctm


def _first_text_pos(data: bytes) -> int:
    for m in _TOKEN.finditer(data):
        if m.group(0) == b"BT":
            return m.start()
    return len(data)


def _page_image_name(page: pymupdf.Page, xref: int) -> str:
    for entry in page.get_images(full=True):
        if entry[0] == xref:
            return entry[7]
    raise ValueError("this picture cannot be moved")


def _draw_spot(data: bytes, name: str):
    spots = list(re.finditer(rb"/" + re.escape(name.encode()) + rb"\s+Do\b", data))
    if len(spots) != 1:
        raise ValueError("this picture cannot be moved")
    return spots[0]


def _draw_snippet(name: str, total, ctm_at) -> bytes:
    m = _mat_mul(total, _mat_inv(ctm_at))
    return ("q %.6f %.6f %.6f %.6f %.6f %.6f cm /%s Do Q" % (*m, name)).encode()


def _write_page_content(doc: pymupdf.Document, page: pymupdf.Page, data: bytes) -> None:
    xrefs = page.get_contents()
    doc.update_stream(xrefs[0], data)
    for xref in xrefs[1:]:
        doc.update_stream(xref, b"")


def _move_picture(doc: pymupdf.Document, page: pymupdf.Page, op: "Op") -> None:
    if not op.xref or not op.rect or not op.dest or len(op.dest) != 2:
        raise ValueError("move_image needs a picture and a destination")
    name = _page_image_name(page, op.xref)
    data = page.read_contents()
    spot = _draw_spot(data, name)
    total = _ctm_before(data, spot.start())
    rect = pymupdf.Rect(op.rect)
    # Page space is y-up, client coordinates are y-down.
    dx = op.dest[0] - rect.x0
    dy = -(op.dest[1] - rect.y0)
    new_total = _mat_mul(total, (1.0, 0.0, 0.0, 1.0, dx, dy))
    snippet = _draw_snippet(name, new_total, total)
    data = data[:spot.start()] + snippet + data[spot.end():]
    _write_page_content(doc, page, data)


def _set_picture_layer(doc: pymupdf.Document, page: pymupdf.Page, op: "Op") -> None:
    if not op.xref or not op.rect or op.z not in ("top", "under", "bottom"):
        raise ValueError("layer needs a picture and one of top, under, bottom")
    name = _page_image_name(page, op.xref)
    data = page.read_contents()
    spot = _draw_spot(data, name)
    total = _ctm_before(data, spot.start())
    data = data[:spot.start()] + data[spot.end():]
    if op.z == "top":
        pos = len(data)
    elif op.z == "bottom":
        pos = 0
    else:
        pos = _first_text_pos(data)
    snippet = _draw_snippet(name, total, _ctm_before(data, pos))
    data = data[:pos] + b"\n" + snippet + b"\n" + data[pos:]
    _write_page_content(doc, page, data)


def _resize_picture(doc: pymupdf.Document, page: pymupdf.Page, op: "Op") -> None:
    if not op.xref or not op.rect or not op.dest or len(op.dest) != 4:
        raise ValueError("resize_image needs a picture and a new rectangle")
    ox0, oy0, ox1, oy1 = op.rect
    nx0, ny0, nx1, ny1 = op.dest
    ow, oh, nw, nh = ox1 - ox0, oy1 - oy0, nx1 - nx0, ny1 - ny0
    if ow <= 0 or oh <= 0 or nw < 1 or nh < 1:
        raise ValueError("picture size is too small")
    name = _page_image_name(page, op.xref)
    data = page.read_contents()
    spot = _draw_spot(data, name)
    total = _ctm_before(data, spot.start())
    mb = page.mediabox
    sx, sy = nw / ow, nh / oh
    xo, yo = ox0 + mb.x0, mb.y1 - oy1
    xn, yn = nx0 + mb.x0, mb.y1 - ny1
    scale = (sx, 0.0, 0.0, sy, xn - xo * sx, yn - yo * sy)
    snippet = _draw_snippet(name, _mat_mul(total, scale), total)
    data = data[:spot.start()] + snippet + data[spot.end():]
    _write_page_content(doc, page, data)


def _delete_picture(doc: pymupdf.Document, page: pymupdf.Page, op: "Op") -> None:
    if not op.xref:
        raise ValueError("delete_image needs a picture")
    name = _page_image_name(page, op.xref)
    data = page.read_contents()
    spot = _draw_spot(data, name)
    _write_page_content(doc, page, data[:spot.start()] + data[spot.end():])


class StyleRun(BaseModel):
    text: str
    bold: bool


class Op(BaseModel):
    type: str
    page: int = 0
    rect: Optional[list[float]] = None
    text: Optional[str] = None
    font: str = "auto"
    size: float = Field(12, gt=0, le=1000)
    origin: Optional[list[float]] = None
    font_xref: int = 0
    base_font: Optional[str] = None
    color: list[float] = [0, 0, 0]
    fill: Optional[list[float]] = None
    width: float = 1.0
    opacity: float = 1.0
    points: Optional[list[list[list[float]]]] = None
    angle: Optional[int] = None
    to: Optional[int] = None
    dest: Optional[list[float]] = None
    bold: Optional[bool] = None
    enabled: Optional[bool] = None
    image: Optional[str] = None
    align: Optional[str] = None
    xref: int = 0
    kind: Optional[str] = None
    paint: bool = False
    stroke: Optional[list[float]] = None
    z: Optional[str] = None
    block: Optional[list[float]] = None
    italic: Optional[bool] = None
    tracking: Optional[float] = None
    leading: Optional[float] = None
    runs: Optional[list[StyleRun]] = None


class OpsRequest(BaseModel):
    ops: list[Op] = Field(min_length=1, max_length=500)


REDACT_PAD = 0.5  # points; a drawing is removed only when the cover fully contains it


def _redact_area(page: pymupdf.Page, rect: pymupdf.Rect) -> None:
    area = rect & page.rect
    if area.is_empty or area.width < 1 or area.height < 1:
        raise ValueError("redaction area is too small")
    for annot in list(page.annots() or []):
        if area.intersects(annot.rect):
            page.delete_annot(annot)
    for widget in list(page.widgets() or []):
        if area.intersects(widget.rect):
            page.delete_widget(widget)
    cover = (area + (-REDACT_PAD, -REDACT_PAD, REDACT_PAD, REDACT_PAD)) & page.rect
    page.add_redact_annot(cover, fill=_bg_color(page, area))
    page.apply_redactions(
        images=pymupdf.PDF_REDACT_IMAGE_PIXELS,
        graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED,
        text=pymupdf.PDF_REDACT_TEXT_REMOVE,
    )


def _run_key(op: Op):
    explicit = op.font if op.font and op.font != "auto" else None
    return lambda bold: (_style_variant(explicit, bold, op.italic) if explicit
                         else _base_key(op.base_font, force_bold=bold, force_italic=op.italic))


def _erase_line(doc: pymupdf.Document, op: Op) -> None:
    remove_line(doc, op.page, op.rect, op.origin)


def _erase_run(doc: pymupdf.Document, ops: list) -> None:
    remove_lines(doc, ops[0].page, [(op.rect, op.origin) for op in ops])


def _runs(ops: list) -> list:
    runs: list = []
    for op in ops:
        last = runs[-1] if runs else None
        if (op.type == "erase_text" and last and last[0].type == "erase_text"
                and last[0].page == op.page):
            last.append(op)
        else:
            runs.append([op])
    return runs


def _apply_op(doc: pymupdf.Document, op: Op) -> Optional[str]:
    if op.type == "delete_page":
        _page_at(doc, op.page)
        if doc.page_count == 1:
            raise ValueError("cannot delete the only page")
        doc.delete_page(op.page)
        return None
    if op.type == "move_page":
        _page_at(doc, op.page)
        if op.to is None or not 0 <= op.to < doc.page_count:
            raise ValueError("invalid target page")
        doc.move_page(op.page, op.to)
        return None

    page = _page_at(doc, op.page)
    if op.type == "rotate_page":
        page.set_rotation((page.rotation + (op.angle or 90)) % 360)
        return None

    if op.rect is None and op.type not in ("ink", "add_shape"):
        raise ValueError("operation needs a rect")

    if op.type == "ocr_text":
        if not op.origin or not op.text:
            return None
        has_cjk = bool(re.search(rf"[{CJK}]", op.text))
        if has_cjk:
            fontname = _cjk_key(op.text)
        else:
            fontname = "hebo" if op.bold else "helv"
        page.insert_text(pymupdf.Point(op.origin[0], op.origin[1]), op.text,
                         fontname=fontname,
                         fontsize=op.size, render_mode=3)
        return None

    if op.type == "erase_text":
        _erase_line(doc, op)
        return None

    if op.type in ("move_text", "write_text"):
        # write_text never erases, so a group move can clear all lines first.
        if not op.dest or len(op.dest) != 2:
            raise ValueError("move needs a destination")
        rect = pymupdf.Rect(op.rect)
        if op.type == "move_text":
            _erase_line(doc, op)
            page = doc[op.page]
        x, y = op.dest
        target = pymupdf.Rect(x, y - op.size, x + max(rect.width, 1), y + op.size * 0.3)
        if op.runs:
            status = place_runs(page, doc, (x, y), op.runs, op.size, op.color,
                                _tracking_value(op.tracking, op.size), _run_key(op))
        else:
            status = _place_text(page, doc, target, op.text, op.font, op.size, op.color,
                                 xref=op.font_xref, origin=(x, y), base=op.base_font,
                                 tracking=_tracking_value(op.tracking, op.size),
                                 leading=_leading_value(op.leading))
        return None if status == "ok" else f"page {op.page + 1}: moved text overlaps nearby content"

    if op.type == "redact":
        _redact_area(page, pymupdf.Rect(op.rect))
        return None

    if op.type in ("text", "replace_span"):
        tracking = _tracking_value(op.tracking, op.size)  # validate before anything is erased
        leading = _leading_value(op.leading)
        rect = pymupdf.Rect(op.rect)
        if op.type == "replace_span":
            _erase_line(doc, op)
            page = doc[op.page]
        if not op.text:
            return None
        origin = op.origin if op.type == "replace_span" else None
        if op.type == "replace_span" and op.runs:
            status = place_runs(page, doc, origin, op.runs, op.size, op.color, tracking, _run_key(op))
            return None if status == "ok" else f"page {op.page + 1}: text overlaps nearby content"
        font, xref = op.font, op.font_xref
        if op.type == "replace_span" and font and font != "auto":
            font, xref = _style_variant(font, op.bold, op.italic), 0
        elif op.type == "replace_span" and (op.bold is not None or op.italic is not None):
            font, xref = _base_key(op.base_font, force_bold=op.bold, force_italic=op.italic), 0
        if origin and op.align in ("left", "center", "right") and op.block and len(op.block) == 4:
            fonts = _choose_font(page, doc, op.text, xref, font, op.base_font)
            width = max(_measure(fonts, part, op.size) for part in op.text.split("\n"))
            bx0, bx1 = op.block[0], op.block[2]
            x = {"left": bx0, "center": (bx0 + bx1 - width) / 2}.get(op.align, bx1 - width)
            origin = [x, origin[1]]
        status = _place_text(page, doc, rect, op.text, font, op.size, op.color,
                             xref=xref, origin=origin, base=op.base_font, tracking=tracking,
                             leading=leading)
        if status == "ok":
            return None
        return f"page {op.page + 1}: text overlaps nearby content"

    if op.type == "set_underline":
        target = pymupdf.Rect(op.rect)
        area = max(1.0, target.width * target.height)
        found = None
        for annot in list(page.annots() or []):
            if annot.type[0] != pymupdf.PDF_ANNOT_UNDERLINE:
                continue
            if _overlap_area(annot.rect, target) > 0.5 * area:
                found = annot
                break
        if op.enabled and found is None:
            annot = page.add_underline_annot(target)
            annot.set_colors(stroke=(0, 0, 0))
            annot.update(opacity=1)
        elif not op.enabled and found is not None:
            page.delete_annot(found)
        return None

    if op.type in MARKUP_TYPES:
        maker = {
            "highlight": page.add_highlight_annot,
            "underline": page.add_underline_annot,
            "strikeout": page.add_strikeout_annot,
            "squiggly": page.add_squiggly_annot,
        }[op.type]
        annot = maker(pymupdf.Rect(op.rect))
        annot.set_colors(stroke=tuple(op.color))
        annot.update(opacity=op.opacity)
        return None

    if op.type == "rect":
        page.draw_rect(
            pymupdf.Rect(op.rect),
            color=tuple(op.color),
            fill=tuple(op.fill) if op.fill else None,
            width=op.width,
        )
        return None

    if op.type == "ink":
        strokes = [
            [(x, y) for x, y in stroke]
            for stroke in (op.points or []) if len(stroke) > 1
        ]
        if not strokes:
            raise ValueError("ink needs at least two points")
        annot = page.add_ink_annot(strokes)
        annot.set_colors(stroke=tuple(op.color))
        annot.set_border(width=op.width)
        annot.update(opacity=op.opacity)
        return None

    if op.type == "note":
        page.add_text_annot(pymupdf.Point(op.rect[0], op.rect[1]), op.text or "", icon="Note")
        return None

    if op.type == "move_image":
        _move_picture(doc, page, op)
        return None

    if op.type == "set_image_layer":
        _set_picture_layer(doc, page, op)
        return None

    if op.type == "delete_image":
        _delete_picture(doc, page, op)
        return None

    if op.type == "resize_image":
        _resize_picture(doc, page, op)
        return None

    if op.type == "reshape_shape":
        dest = op.points[0] if op.kind in ("line", "arrow") and op.points else op.dest
        paint = (op.stroke, op.fill, op.width) if op.paint else None
        reshape(page, op.kind, op.rect, dest, paint)
        return None

    if op.type == "delete_shape":
        delete_shape(page, op.kind, op.rect)
        return None

    if op.type == "add_shape":
        dest = op.points[0] if op.kind in ("line", "arrow") and op.points else op.dest
        add_shape(page, op.kind, dest, op.stroke, op.fill, op.width)
        return None

    if op.type == "set_shape_layer":
        layer_shape(page, op.kind, op.rect, op.z)
        return None

    if op.type == "paste_picture":
        if not op.xref or not op.rect or len(op.rect) != 4 or not doc.xref_is_image(op.xref):
            raise ValueError("picture is gone")
        page.insert_image(pymupdf.Rect(op.rect), xref=op.xref)
        return None

    if op.type == "image":
        if not op.image:
            raise ValueError("image data is required")
        data = base64.b64decode(op.image.split(",", 1)[-1])
        page.insert_image(pymupdf.Rect(op.rect), stream=data, keep_proportion=True, overlay=True)
        return None

    raise ValueError("unknown operation")
