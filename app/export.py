# Copyright (C) 2026 hidefbi
from __future__ import annotations

import os
import tempfile
import uuid
import zipfile
from pathlib import Path
from typing import Optional
from urllib.parse import quote

import pymupdf
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

from .config import DATA_DIR, DOCX_MEDIA
from .store import _check_index, _check_pixels, _doc_dir, _read_meta
from .watermark import _draw_watermarks, _enabled_watermarks, _watermarked_copy


router = APIRouter()


def _to_docx(pdf_path: Path, stem: str) -> tuple[bytes, str]:
    try:
        from pdf2docx import Converter
    except ImportError:
        raise HTTPException(501, "Word export needs the pdf2docx package")
    out = DATA_DIR / f"{uuid.uuid4().hex}.docx"
    cv = Converter(str(pdf_path))
    try:
        cv.convert(str(out))
    finally:
        cv.close()
    data = out.read_bytes()
    out.unlink(missing_ok=True)
    return data, f"{stem}.docx"


@router.get("/api/docs/{doc_id}/export/{fmt}")
def export_doc(doc_id: str, fmt: str,
           page: int = Query(0, ge=0), zoom: float = Query(2.0, ge=0.5, le=4),
           watermark: bool = Query(True)):
    path = _doc_dir(doc_id)
    meta = _read_meta(path)
    stem = Path(meta["name"]).stem or "document"
    pdf_path = path / "current.pdf"
    rules = _enabled_watermarks(meta) if watermark else []

    if fmt == "pdf":
        if not rules:
            return _file_download(pdf_path, "application/pdf", f"{stem}.pdf")
        out = _watermarked_copy(pdf_path, rules, stem)
        return _file_download(out, "application/pdf", f"{stem}.pdf", remove=True)
    if fmt == "docx":
        src = _watermarked_copy(pdf_path, rules, stem) if rules else pdf_path
        try:
            data, name = _to_docx(src, stem)
        finally:
            if rules:
                src.unlink(missing_ok=True)
        return _download(data, DOCX_MEDIA, name)

    doc = pymupdf.open(pdf_path)
    try:
        if fmt == "txt":
            text = "\n\f".join(p.get_text() for p in doc)
            return _download(text.encode("utf-8"), "text/plain; charset=utf-8", f"{stem}.txt")
        if fmt == "png":
            _check_index(doc, page)
            _check_pixels(doc[page], zoom)
            if rules:
                _draw_watermarks(doc, rules, stem)
            data = doc[page].get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False).tobytes("png")
            return _download(data, "image/png", f"{stem}-p{page + 1}.png")
        if fmt == "images":
            if rules:
                _draw_watermarks(doc, rules, stem)
            filename = f"{stem}-images.zip"
            fd, name = tempfile.mkstemp(prefix="pdfstudio-", dir=DATA_DIR, suffix=".zip")
            os.close(fd)
            try:
                with zipfile.ZipFile(name, "w", zipfile.ZIP_DEFLATED) as zf:
                    for i, p in enumerate(doc):
                        _check_pixels(p, zoom)
                        png = p.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False).tobytes("png")
                        zf.writestr(f"{stem}-{i + 1:03d}.png", png)
            except BaseException:
                os.unlink(name)
                raise
            return FileResponse(
                name,
                media_type="application/zip",
                headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
                background=BackgroundTask(os.unlink, name),
            )
    finally:
        doc.close()
    raise HTTPException(400, "unknown export format")


def _download(data: bytes, media: str, filename: str) -> Response:
    return Response(
        data,
        media_type=media,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
    )


def _file_download(path: Path, media: str, filename: str, remove: bool = False) -> FileResponse:
    return FileResponse(
        path,
        media_type=media,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
        background=BackgroundTask(os.unlink, path) if remove else None,
    )


# MuPDF refuses longer passwords with a ValueError, which used to surface as a 500.
PDF_PASSWORD_CHARS = 40


class ReadonlyRequest(BaseModel):
    owner_password: str = Field(min_length=6)
    open_password: Optional[str] = None
    printing: str = Field(default="high", pattern="^(none|low|high)$")
    changes: str = Field(default="none", pattern="^(none|forms|all)$")
    allow_copy: bool = True
    watermarks: bool = True


@router.post("/api/docs/{doc_id}/export/readonly")
def export_readonly(doc_id: str, body: ReadonlyRequest):
    if any(len(pw or "") > PDF_PASSWORD_CHARS for pw in (body.owner_password, body.open_password)):
        raise HTTPException(400, "password must be 40 characters or less")
    path = _doc_dir(doc_id)
    meta = _read_meta(path)
    stem = Path(meta["name"]).stem or "document"
    rules = _enabled_watermarks(meta) if body.watermarks else []
    perm = int(pymupdf.PDF_PERM_ACCESSIBILITY)
    if body.printing in ("low", "high"):
        perm |= pymupdf.PDF_PERM_PRINT
    if body.printing == "high":
        perm |= pymupdf.PDF_PERM_PRINT_HQ
    if body.changes == "forms":
        perm |= pymupdf.PDF_PERM_ANNOTATE | pymupdf.PDF_PERM_FORM
    if body.changes == "all":
        perm |= pymupdf.PDF_PERM_MODIFY | pymupdf.PDF_PERM_ANNOTATE | pymupdf.PDF_PERM_FORM | pymupdf.PDF_PERM_ASSEMBLE
    if body.allow_copy:
        perm |= pymupdf.PDF_PERM_COPY
    doc = pymupdf.open(path / "current.pdf")
    try:
        if rules:
            _draw_watermarks(doc, rules, stem)
        data = doc.tobytes(
            garbage=3,
            deflate=True,
            encryption=pymupdf.PDF_ENCRYPT_AES_256,
            owner_pw=body.owner_password,
            user_pw=body.open_password or "",
            permissions=perm,
        )
    finally:
        doc.close()
    return _download(data, "application/pdf", f"{stem}-readonly.pdf")
