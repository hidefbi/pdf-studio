# Copyright (C) 2026 hidefbi
from __future__ import annotations

import re
import threading

import pymupdf
from fastapi import APIRouter, HTTPException

from .config import MAX_PIXELS
from .store import _check_index, _doc_dir
from .text import CJK


router = APIRouter()


OCR_SCALE = 3.0

OCR_BOLD_RATIO = 0.125


def _gray_from_pixmap(pix):
    import numpy as np
    arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
    return arr[:, :, :3].mean(axis=2)


def _ocr_is_bold(gray, x0, y0, x1, y1, size, scale):
    import numpy as np
    crop = gray[int(y0 * scale):int(y1 * scale), int(x0 * scale):int(x1 * scale)]
    if crop.size == 0:
        return False
    ink = crop < (np.median(crop) - 70)
    runs = []
    for row in ink:
        count = 0
        for value in row:
            if value:
                count += 1
            elif count:
                runs.append(count)
                count = 0
        if count:
            runs.append(count)
    if not runs:
        return False
    ratio = float(np.median(runs)) / (size * scale)
    return ratio > OCR_BOLD_RATIO


OCR_MIN_SCORE = 0.5

_ocr_engine = None

_ocr_lock = threading.Lock()


def _get_ocr_engine():
    global _ocr_engine
    if _ocr_engine is None:
        with _ocr_lock:
            if _ocr_engine is None:
                try:
                    from rapidocr_onnxruntime import RapidOCR
                except ImportError:
                    raise HTTPException(501, "ocr_not_installed")
                _ocr_engine = RapidOCR()
    return _ocr_engine


@router.post("/api/docs/{doc_id}/pages/{index}/ocr")
def ocr_page(doc_id: str, index: int):
    path = _doc_dir(doc_id)
    doc = pymupdf.open(path / "current.pdf")
    try:
        _check_index(doc, index)
        page = doc[index]
        scale = _ocr_scale(page)
        pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
        png = pix.tobytes("png")
        gray = _gray_from_pixmap(pix)
    finally:
        doc.close()
    engine = _get_ocr_engine()
    try:
        # Bytes in, so the page image never touches the disk. The bytes input
        # needs the 1.4 line of rapidocr-onnxruntime, which requirements-ocr.txt pins.
        result, _ = engine(png)
    except Exception:
        raise HTTPException(500, "text recognition failed")
    lines = []
    for box, text, score in result or []:
        text = str(text).strip()
        if not text or float(score) < OCR_MIN_SCORE:
            continue
        xs = [pt[0] / scale for pt in box]
        ys = [pt[1] / scale for pt in box]
        x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
        height_size = (y1 - y0) / 0.93
        if re.search(rf"[{CJK}]", text):
            size = height_size
        else:
            unit = pymupdf.Font(fontname="helv").text_length(text, fontsize=1)
            width_size = (x1 - x0) / unit if unit > 0 else height_size
            size = width_size if abs(width_size - height_size) <= 0.3 * height_size else height_size
        size = max(4.0, min(144.0, round(size, 1)))
        bold = False if re.search(rf"[{CJK}]", text) else _ocr_is_bold(gray, x0, y0, x1, y1, size, scale)
        lines.append({
            "bold": bold,
            "text": text,
            "bbox": [round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2)],
            "origin": [round(x0, 2), round(y1 - size * 0.22, 2)],
            "size": size,
        })
    return {"lines": lines}


def _ocr_scale(page: pymupdf.Page) -> float:
    rect = page.rect
    scale = min(OCR_SCALE, (MAX_PIXELS / max(rect.width * rect.height, 1.0)) ** 0.5)
    if scale < 1.0:
        raise HTTPException(413, "page is too large for OCR")
    return scale
