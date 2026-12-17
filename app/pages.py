# Copyright (C) 2026 hidefbi
from __future__ import annotations

import re
from pathlib import Path

import pymupdf
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from .config import MAX_PAGES, MAX_RENDER_SCALE
from .linetext import spacing_map
from .shapes import shapes_of
from .store import (
    _check_index,
    _check_pixels,
    _doc_dir,
    _doc_version,
    _lines_get,
    _lines_put,
    _mutate,
    _read_meta,
    _render_get,
    _render_put,
)
from .text import LEADING_MAX, LEADING_MIN, TRACKING_MAX, TRACKING_MIN, _overlap_area
from .watermark import _draw_watermarks, _enabled_watermarks, _watermark_rev


router = APIRouter()


@router.get("/api/docs/{doc_id}/pages/{index}.png")
def render_page(doc_id: str, index: int, zoom: float = Query(2.0, ge=0.2, le=MAX_RENDER_SCALE),
                watermark: bool = Query(True)):
    path = _doc_dir(doc_id)
    meta = _read_meta(path)
    rules = _enabled_watermarks(meta) if watermark else []
    key = (doc_id, meta.get("version", 0), index, round(zoom, 2), _watermark_rev(meta) if rules else "none")
    data = _render_get(key)
    if data is None:
        doc = pymupdf.open(path / "current.pdf")
        try:
            _check_index(doc, index)
            _check_pixels(doc[index], zoom)
            if rules:
                _draw_watermarks(doc, rules, Path(meta["name"]).stem or "document", only=index)
            data = doc[index].get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False).tobytes("png")
        finally:
            doc.close()
        _render_put(key, data)
    # Page images can show private text, so the browser must not keep them.
    return Response(data, media_type="image/png", headers={"Cache-Control": "no-store"})


@router.get("/api/docs/{doc_id}/pages/{index}/text")
def text_in_rect(doc_id: str, index: int,
                 x0: float, y0: float, x1: float, y1: float):
    path = _doc_dir(doc_id)
    doc = pymupdf.open(path / "current.pdf")
    try:
        _check_index(doc, index)
        clip = pymupdf.Rect(x0, y0, x1, y1)
        words = doc[index].get_text("words", clip=clip)
    finally:
        doc.close()
    if not words:
        return {"text": "", "rect": None}
    text = " ".join(w[4] for w in words)
    rect = [min(w[0] for w in words), min(w[1] for w in words),
            max(w[2] for w in words), max(w[3] for w in words)]
    return {"text": text, "rect": rect}


@router.get("/api/docs/{doc_id}/pages/{index}/images")
def page_images(doc_id: str, index: int):
    path = _doc_dir(doc_id)
    doc = pymupdf.open(path / "current.pdf")
    try:
        _check_index(doc, index)
        page = doc[index]
        page_area = page.rect.width * page.rect.height
        images, seen = [], set()
        names = {entry[0]: entry[7] for entry in page.get_images(full=True)}
        content = page.read_contents()
        for info in page.get_image_info(xrefs=True):
            xref = info.get("xref", 0)
            bbox = pymupdf.Rect(info["bbox"])
            if xref <= 0 or bbox.is_empty or bbox.width * bbox.height > 0.9 * page_area:
                continue
            name = names.get(xref)
            if not name or len(list(re.finditer(rb"/" + re.escape(name.encode()) + rb"\s+Do\b", content))) != 1:
                continue
            key = (xref, tuple(round(v, 1) for v in bbox))
            if key in seen:
                continue
            seen.add(key)
            images.append({"xref": xref, "bbox": [round(v, 2) for v in bbox]})
    finally:
        doc.close()
    return {"images": images}


@router.get("/api/docs/{doc_id}/pages/{index}/crop")
def crop_page(doc_id: str, index: int, x0: float, y0: float, x1: float, y1: float,
              scale: float = Query(2.0, ge=0.5, le=MAX_RENDER_SCALE)):
    path = _doc_dir(doc_id)
    doc = pymupdf.open(path / "current.pdf")
    try:
        _check_index(doc, index)
        page = doc[index]
        clip = pymupdf.Rect(x0, y0, x1, y1) & page.rect
        if clip.is_empty:
            raise HTTPException(status_code=400, detail="nothing to copy")
        _check_pixels(page, scale)
        data = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=clip, alpha=True).tobytes("png")
    finally:
        doc.close()
    return Response(data, media_type="image/png", headers={"Cache-Control": "no-store"})


@router.get("/api/docs/{doc_id}/pages/{index}/shapes")
def page_shapes(doc_id: str, index: int):
    path = _doc_dir(doc_id)
    doc = pymupdf.open(path / "current.pdf")
    try:
        _check_index(doc, index)
        shapes, clipped = shapes_of(doc[index])
    finally:
        doc.close()
    return {"shapes": shapes, "clipped": clipped}


def _font_key(name: str) -> str:
    base = (name or "").split("+", 1)[-1]
    return re.sub(r"[^a-z0-9]", "", base.lower())


def _bold_name(name: str) -> bool:
    return any(w in name.lower() for w in ("bold", "black", "heavy", "semibold", "demi"))


def _line_runs(spans: list, text: str):
    runs = []
    for span in spans:
        if not span["text"]:
            continue
        bold = _bold_name(span["font"])
        if runs and runs[-1]["bold"] == bold:
            runs[-1]["text"] += span["text"]
        else:
            runs.append({"text": span["text"], "bold": bold})
    runs[0]["text"] = runs[0]["text"].lstrip()
    runs[-1]["text"] = runs[-1]["text"].rstrip()
    runs = [run for run in runs if run["text"]]
    if len({run["bold"] for run in runs}) < 2 or "".join(run["text"] for run in runs) != text:
        return None
    return runs


def _match_font_xref(span_font: str, names: list) -> int:
    key = _font_key(span_font)
    if len(key) < 4:
        return 0
    for xref, name in names:
        if name and (key == name or key in name or name in key):
            return xref
    return 0


@router.get("/api/docs/{doc_id}/pages/{index}/lines")
def text_lines(doc_id: str, index: int):
    key = (doc_id, _doc_version(doc_id), index)
    value = _lines_get(key)
    if value is None:
        value = _text_lines_uncached(doc_id, index)
        _lines_put(key, value)
    return value


def _tracking_at(box, spacing) -> int:
    counts = {}
    for (x, y), value in spacing:
        if box[0] - 1 <= x <= box[2] + 1 and box[1] <= y <= box[3]:
            counts[value] = counts.get(value, 0) + 1
    if not counts:
        return 0
    best = max(counts, key=counts.get)
    return int(max(TRACKING_MIN, min(TRACKING_MAX, best)))


def _set_leading(lines: list) -> None:
    def stacked(a, b):
        return abs(a["size"] - b["size"]) < 0.5 and abs(a["origin"][0] - b["origin"][0]) < 1.5

    for a, b in zip(lines, lines[1:]):
        gap = b["origin"][1] - a["origin"][1]
        if stacked(a, b) and LEADING_MIN <= gap <= LEADING_MAX:
            a["leading"] = round(gap, 2)
    for a, b in zip(lines, lines[1:]):
        if a["leading"] is not None and b["leading"] is None and stacked(a, b):
            b["leading"] = a["leading"]


def _text_lines_uncached(doc_id: str, index: int) -> dict:
    path = _doc_dir(doc_id)
    doc = pymupdf.open(path / "current.pdf")
    try:
        _check_index(doc, index)
        page = doc[index]
        xrefs = {f[3]: f[0] for f in page.get_fonts()}
        names = [(f[0], _font_key(f[3])) for f in page.get_fonts()]
        underlines = [a.rect for a in (page.annots() or []) if a.type[0] == pymupdf.PDF_ANNOT_UNDERLINE]
        spacing = spacing_map(doc, index)
        lines = []
        for block in page.get_text("dict")["blocks"]:
            if block.get("type") != 0:
                continue
            for line in block["lines"]:
                spans = [s for s in line["spans"] if s["text"].strip()]
                if not spans:
                    continue
                main = max(spans, key=lambda s: len(s["text"]))
                box = pymupdf.Rect(line["bbox"])
                underlined = any(_overlap_area(r, box) > 0.5 * max(1.0, box.width * box.height) for r in underlines)
                item = {
                    "underlined": underlined,
                    "block": [round(v, 2) for v in block["bbox"]],
                    "text": "".join(s["text"] for s in line["spans"]).strip(),
                    "bbox": [round(v, 2) for v in line["bbox"]],
                    "origin": [round(v, 2) for v in spans[0]["origin"]],
                    "size": round(main["size"], 2),
                    "color": "#%06x" % main["color"],
                    "font_xref": xrefs.get(main["font"]) or _match_font_xref(main["font"], names),
                    "base_font": main["font"],
                    "tracking": _tracking_at(line["bbox"], spacing),
                    "leading": None,
                }
                runs = _line_runs(line["spans"], item["text"])
                if runs:
                    item["runs"] = runs
                lines.append(item)
    finally:
        doc.close()
    lines.sort(key=lambda ln: (ln["bbox"][1], ln["bbox"][0]))
    _set_leading(lines)
    return {"lines": lines}


@router.get("/api/docs/{doc_id}/search")
def search(doc_id: str, q: str = Query(..., min_length=1, max_length=200)):
    path = _doc_dir(doc_id)
    doc = pymupdf.open(path / "current.pdf")
    results = []
    try:
        for index, page in enumerate(doc):
            for r in page.search_for(q):
                results.append({"page": index, "rect": [r.x0, r.y0, r.x1, r.y1]})
                if len(results) >= 500:
                    return {"results": results}
    finally:
        doc.close()
    return {"results": results}


class BlankPageRequest(BaseModel):
    after: int = Field(ge=-1)


def _insert_blank(doc: pymupdf.Document, after: int) -> int:
    if doc.page_count >= MAX_PAGES:
        raise HTTPException(413, "document has too many pages")
    ref_index = max(after, 0)
    _check_index(doc, ref_index)
    ref = doc[ref_index]
    doc.new_page(pno=after + 1, width=ref.rect.width, height=ref.rect.height)
    return doc.page_count


@router.post("/api/docs/{doc_id}/pages/blank")
def page_blank(doc_id: str, body: BlankPageRequest):
    return {"pages": _mutate(doc_id, lambda doc: _insert_blank(doc, body.after))}
