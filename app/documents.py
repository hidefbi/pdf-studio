# Copyright (C) 2026 hidefbi
from __future__ import annotations

import shutil
from pathlib import Path
from typing import Optional

import pymupdf
from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

from .config import MAX_PAGES, MAX_UPLOAD_BYTES
from .store import (
    _create_doc,
    _create_doc_from_file,
    _doc_dir,
    _doc_lock,
    _forget_doc,
    _open_pdf_file,
    _read_meta,
    _save_upload,
    _strip_active_content,
)
from .store import _history_state
from .watermark import _watermark_rev


router = APIRouter()


@router.post("/api/docs")
async def upload_doc(file: UploadFile = File(...), password: str = Form("")):
    tmp = await _save_upload(file, MAX_UPLOAD_BYTES, "PDF is larger than 500 MB")
    plain = None
    try:
        doc, locked = _open_pdf_file(tmp, password)
        source = tmp
        try:
            try:
                changed = _strip_active_content(doc)
            except Exception:
                raise HTTPException(400, "not a readable PDF")
            if locked or changed:
                plain = tmp.with_name(tmp.name + ".plain")
                doc.save(plain, encryption=pymupdf.PDF_ENCRYPT_NONE, garbage=3, deflate=True)
                source = plain
        finally:
            doc.close()
        doc_id = _create_doc_from_file(source, file.filename or "document.pdf")
        return {"id": doc_id, "unlocked": locked}
    finally:
        tmp.unlink(missing_ok=True)
        if plain is not None:
            plain.unlink(missing_ok=True)


@router.get("/api/docs/{doc_id}")
def doc_info(doc_id: str):
    path = _doc_dir(doc_id)
    meta = _read_meta(path)
    doc = pymupdf.open(path / "current.pdf")
    try:
        pages = [
            {"width": p.rect.width, "height": p.rect.height, "rotation": p.rotation}
            for p in doc
        ]
    finally:
        doc.close()
    return {"id": doc_id, "name": meta["name"], "pages": pages, "watermark_rev": _watermark_rev(meta),
            **_history_state(meta)}


@router.delete("/api/docs/{doc_id}")
def delete_doc(doc_id: str):
    path = _doc_dir(doc_id)
    with _doc_lock(doc_id):
        shutil.rmtree(path)
    _forget_doc(doc_id)
    return {"ok": True}


def _parse_pages(spec: str, count: int) -> list[int]:
    result: list[int] = []
    try:
        for part in spec.replace(" ", "").split(","):
            if not part:
                continue
            if "-" in part:
                start, end = part.split("-", 1)
                result.extend(range(int(start), int(end) + 1))
            else:
                result.append(int(part))
    except ValueError:
        raise HTTPException(400, "invalid page range")
    pages = [p - 1 for p in result]
    if not pages or any(not 0 <= p < count for p in pages):
        raise HTTPException(400, "invalid page range")
    return pages


class ExtractRequest(BaseModel):
    pages: str
    name: Optional[str] = None


@router.post("/api/docs/{doc_id}/extract")
def extract(doc_id: str, body: ExtractRequest):
    path = _doc_dir(doc_id)
    doc = pymupdf.open(path / "current.pdf")
    try:
        doc.select(_parse_pages(body.pages, doc.page_count))
        data = doc.tobytes(garbage=3, deflate=True)
    finally:
        doc.close()
    stem = Path(_read_meta(path)["name"]).stem
    return {"id": _create_doc(data, body.name or f"{stem}-extract.pdf")}


class MergeRequest(BaseModel):
    ids: list[str] = Field(min_length=2, max_length=50)
    name: str = "merged.pdf"


@router.post("/api/merge")
def merge(body: MergeRequest):
    out = pymupdf.open()
    try:
        for doc_id in body.ids:
            src = pymupdf.open(_doc_dir(doc_id) / "current.pdf")
            try:
                out.insert_pdf(src)
                if out.page_count > MAX_PAGES:
                    raise HTTPException(413, "merged PDF has too many pages")
            finally:
                src.close()
        data = out.tobytes(garbage=3, deflate=True)
    finally:
        out.close()
    return {"id": _create_doc(data, body.name)}
