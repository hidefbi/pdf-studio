# Copyright (C) 2026 hidefbi
from __future__ import annotations

import uuid
from pathlib import Path

import pymupdf
from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import Response

from .config import BUILTIN_FONTS, FONTS_DIR, MAX_FONT_BYTES
from .store import _check_font_structure, _fonts_lock, _save_upload
from .text import _load_fonts, _save_fonts


router = APIRouter()


def _font_details(entry: dict) -> dict:
    path = FONTS_DIR / entry["file"]
    try:
        cjk = pymupdf.Font(fontfile=str(path)).has_glyph(0x4E2D) > 0
    except Exception:
        cjk = False
    return {
        "id": entry["id"],
        "name": entry["name"],
        "size": path.stat().st_size if path.exists() else 0,
        "cjk": cjk,
    }


@router.get("/api/fonts")
def list_fonts():
    return {
        "builtin": [{"id": k, "name": v} for k, v in BUILTIN_FONTS.items()],
        "custom": [_font_details(f) for f in _load_fonts()],
    }


@router.get("/api/fonts/{font_id}/file")
def font_file(font_id: str):
    entry = next((f for f in _load_fonts() if f["id"] == font_id), None)
    if entry is None:
        raise HTTPException(404, "font not found")
    data = (FONTS_DIR / entry["file"]).read_bytes()
    return Response(data, media_type="font/ttf", headers={"Cache-Control": "no-store"})


@router.post("/api/fonts")
async def upload_font(file: UploadFile = File(...)):
    filename = file.filename or "font.ttf"
    ext = Path(filename).suffix.lower()
    if ext != ".ttf":
        raise HTTPException(400, "only standard .ttf fonts are supported")
    tmp = await _save_upload(file, MAX_FONT_BYTES, "font file is larger than 30 MB")
    try:
        data = tmp.read_bytes()
        _check_font_structure(data)
        try:
            font = pymupdf.Font(fontbuffer=data)
        except Exception:
            raise HTTPException(400, "invalid font file")

        font_id = uuid.uuid4().hex[:12]
        display = font.name or Path(filename).stem
        with _fonts_lock:
            (FONTS_DIR / f"{font_id}{ext}").write_bytes(data)
            items = _load_fonts()
            items.append({"id": font_id, "name": display, "file": f"{font_id}{ext}"})
            _save_fonts(items)
        return {"id": font_id, "name": display}
    finally:
        tmp.unlink(missing_ok=True)


@router.delete("/api/fonts/{font_id}")
def delete_font(font_id: str):
    with _fonts_lock:
        items = _load_fonts()
        entry = next((f for f in items if f["id"] == font_id), None)
        if entry is None:
            raise HTTPException(404, "font not found")
        (FONTS_DIR / entry["file"]).unlink(missing_ok=True)
        _save_fonts([f for f in items if f["id"] != font_id])
    return {"ok": True}
