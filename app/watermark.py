# Copyright (C) 2026 hidefbi
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from datetime import date
from pathlib import Path
from typing import Optional

import pymupdf
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .config import DATA_DIR
from .store import _doc_dir, _doc_lock, _read_meta, _write_meta
from .text import _cjk_key


router = APIRouter()


WM_MAX_RULES = 5

WM_MAX_GRID = 10  # rows and columns per rule

WM_MAX_COPIES = 300  # rows x columns, summed over the enabled rules

WM_PAGES_PATTERN = r"^(all|\d+(-\d+)?(,\d+(-\d+)?)*)$"


class WatermarkRule(BaseModel):
    text: str = Field(min_length=1, max_length=200)
    rows: int = Field(2, ge=1, le=WM_MAX_GRID)
    cols: int = Field(2, ge=1, le=WM_MAX_GRID)
    size: float = Field(36, ge=4, le=200)
    color: str = Field("#888888", pattern=r"^#[0-9a-fA-F]{6}$")
    opacity: float = Field(0.3, ge=0.05, le=1)
    angle: float = Field(30, ge=-90, le=90)
    pages: str = Field("all", max_length=200, pattern=WM_PAGES_PATTERN)
    layer: str = Field("above", pattern="^(above|below)$")
    enabled: bool = True


class WatermarkList(BaseModel):
    rules: list[WatermarkRule] = Field(default_factory=list, max_length=WM_MAX_RULES)


def _enabled_watermarks(meta: dict) -> list[dict]:
    return [rule for rule in meta.get("watermarks", []) if rule.get("enabled", True)]


def _watermark_pages(spec: str, count: int) -> list[int]:
    if spec == "all":
        return list(range(count))
    picked = set()
    for part in spec.split(","):
        first, _, last = part.partition("-")
        low, high = int(first), int(last or first)
        picked.update(i - 1 for i in range(max(low, 1), min(high, count) + 1))
    return sorted(picked)


def _watermark_text(text: str, index: int, total: int, name: str) -> str:
    return (text.replace("{page}", str(index + 1))
            .replace("{total}", str(total))
            .replace("{name}", name)
            .replace("{date}", date.today().isoformat()))


def _watermark_rev(meta: dict) -> str:
    rules = _enabled_watermarks(meta)
    if not rules:
        return "none"
    raw = json.dumps([meta["name"], date.today().isoformat(), rules], sort_keys=True)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def _draw_watermarks(doc: pymupdf.Document, rules: list[dict], name: str, only: Optional[int] = None) -> None:
    for rule in rules:
        rgb = tuple(int(rule["color"][i:i + 2], 16) / 255 for i in (1, 3, 5))
        size = rule["size"]
        for index in _watermark_pages(rule["pages"], doc.page_count):
            if only is not None and index != only:
                continue
            page = doc[index]
            text = _watermark_text(rule["text"], index, doc.page_count, name)
            fontname = _cjk_key(text) if any(ord(ch) > 127 for ch in text) else "helv"
            width = pymupdf.get_text_length(text, fontname=fontname, fontsize=size)
            rect = page.rect
            shape = page.new_shape()
            for row in range(rule["rows"]):
                for col in range(rule["cols"]):
                    cx = rect.width * (col + 0.5) / rule["cols"]
                    cy = rect.height * (row + 0.5) / rule["rows"]
                    shape.insert_text(
                        pymupdf.Point(cx - width / 2, cy + size / 3), text,
                        fontsize=size, fontname=fontname, color=rgb, fill_opacity=rule["opacity"],
                        morph=(pymupdf.Point(cx, cy), pymupdf.Matrix(rule["angle"])),
                    )
            shape.commit(overlay=rule["layer"] == "above")


def _watermarked_copy(pdf_path: Path, rules: list[dict], name: str) -> Path:
    fd, out = tempfile.mkstemp(prefix="pdfstudio-", dir=DATA_DIR, suffix=".pdf")
    os.close(fd)
    doc = pymupdf.open(pdf_path)
    try:
        _draw_watermarks(doc, rules, name)
        doc.save(out, garbage=3, deflate=True)
    except BaseException:
        os.unlink(out)
        raise
    finally:
        doc.close()
    return Path(out)


@router.get("/api/docs/{doc_id}/watermarks")
def watermarks_read(doc_id: str):
    return {"rules": _read_meta(_doc_dir(doc_id)).get("watermarks", [])}


@router.put("/api/docs/{doc_id}/watermarks")
def watermarks_save(doc_id: str, body: WatermarkList):
    path = _doc_dir(doc_id)
    copies = sum(rule.rows * rule.cols for rule in body.rules if rule.enabled)
    if copies > WM_MAX_COPIES:
        raise HTTPException(400, "too many watermark copies, 300 at most across enabled rules")
    with _doc_lock(doc_id):
        meta = _read_meta(path)
        meta["watermarks"] = [rule.model_dump() for rule in body.rules]
        _write_meta(path, meta)
    return {"rules": meta["watermarks"]}
