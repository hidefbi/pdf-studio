# Copyright (C) 2026 hidefbi
from __future__ import annotations

import json
import os
import re
import shutil
import struct
import tempfile
import threading
import uuid
from collections import OrderedDict
from pathlib import Path
from typing import Any, Callable, Optional

import pymupdf
from fastapi import HTTPException, UploadFile

from .config import (
    ACTIVE_MARKERS,
    DATA_DIR,
    DOCS_DIR,
    FONTS_DIR,
    FONT_MAGIC,
    HISTORY_LIMIT,
    HISTORY_MAX_BYTES,
    LINES_CACHE_ITEMS,
    MAX_FONT_TABLES,
    MAX_PAGES,
    MAX_PIXELS,
    RENDER_CACHE_BYTES,
    UPLOAD_CHUNK,
)


def _tighten_permissions(root: Path) -> None:
    # Files from older versions kept the default mode (usually 0644). Fix them once at start.
    for dirpath, dirnames, filenames in os.walk(root):
        for name in dirnames + filenames:
            item = os.path.join(dirpath, name)
            if not os.path.islink(item):
                os.chmod(item, 0o700 if os.path.isdir(item) else 0o600)


def _remove_leftovers() -> None:
    # A crash can leave unlocked copies or half-saved files behind.
    # Our temp files all start with pdfstudio-, so other files in the folder are left alone.
    for item in DATA_DIR.glob("pdfstudio-*"):
        if item.is_file():
            item.unlink(missing_ok=True)
    for item in DOCS_DIR.glob("*/current.tmp"):
        item.unlink(missing_ok=True)


DOCS_DIR.mkdir(parents=True, exist_ok=True)

FONTS_DIR.mkdir(parents=True, exist_ok=True)

_remove_leftovers()

_tighten_permissions(DOCS_DIR)

_tighten_permissions(FONTS_DIR)

_fonts_lock = threading.RLock()

_doc_locks: dict[str, threading.RLock] = {}

_doc_locks_guard = threading.Lock()

_cache_lock = threading.Lock()

_render_cache: OrderedDict = OrderedDict()

_render_bytes = 0

_lines_cache: OrderedDict = OrderedDict()


def _doc_dir(doc_id: str) -> Path:
    try:
        uuid.UUID(doc_id)
    except ValueError:
        raise HTTPException(404, "document not found")
    path = DOCS_DIR / doc_id
    if not (path / "current.pdf").exists():
        raise HTTPException(404, "document not found")
    return path


def _read_meta(path: Path) -> dict:
    return json.loads((path / "meta.json").read_text(encoding="utf-8"))


def _write_meta(path: Path, meta: dict) -> None:
    (path / "meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")


def _safe_name(name: str) -> str:
    name = Path(name).name.strip() or "document.pdf"
    return name if name.lower().endswith(".pdf") else f"{name}.pdf"


def _new_meta(name: str) -> dict:
    return {"name": _safe_name(name), "history": 0, "floor": 0, "redo": 0, "version": 0}


def _store_pdf(src, dest: Path) -> None:
    doc = pymupdf.open(stream=src, filetype="pdf") if isinstance(src, bytes) else pymupdf.open(src)
    try:
        doc.save(dest, garbage=3, deflate=True)
    finally:
        doc.close()


def _create_doc(pdf_bytes: bytes, name: str) -> str:
    doc_id = uuid.uuid4().hex
    path = DOCS_DIR / doc_id
    (path / "history").mkdir(parents=True)
    (path / "redo").mkdir()
    _store_pdf(pdf_bytes, path / "current.pdf")
    _write_meta(path, _new_meta(name))
    return doc_id


def _create_doc_from_file(src: Path, name: str) -> str:
    doc_id = uuid.uuid4().hex
    path = DOCS_DIR / doc_id
    (path / "history").mkdir(parents=True)
    (path / "redo").mkdir()
    _store_pdf(src, path / "current.pdf")
    src.unlink(missing_ok=True)
    _write_meta(path, _new_meta(name))
    return doc_id


async def _save_upload(file: UploadFile, limit: int, too_large: str) -> Path:
    fd, name = tempfile.mkstemp(prefix="pdfstudio-", dir=DATA_DIR, suffix=".upload")
    tmp = Path(name)
    total = 0
    try:
        with os.fdopen(fd, "wb") as out:
            while chunk := await file.read(UPLOAD_CHUNK):
                total += len(chunk)
                if total > limit:
                    raise HTTPException(413, too_large)
                out.write(chunk)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return tmp


def _open_pdf_file(path: Path, password: str = "") -> tuple[pymupdf.Document, bool]:
    try:
        doc = pymupdf.open(path)
    except Exception:
        raise HTTPException(400, "not a readable PDF")
    locked = bool(doc.needs_pass)
    if locked:
        if not password:
            doc.close()
            raise HTTPException(401, "password required")
        if not doc.authenticate(password):
            doc.close()
            raise HTTPException(401, "wrong password")
    if doc.page_count == 0:
        doc.close()
        raise HTTPException(400, "PDF has no pages")
    if doc.page_count > MAX_PAGES:
        doc.close()
        raise HTTPException(413, "PDF has too many pages")
    return doc, locked


def _mentions_active(doc: pymupdf.Document, text: str, depth: int = 0) -> bool:
    if any(marker in text for marker in ACTIVE_MARKERS):
        return True
    if depth < 2:
        for num in re.findall(r"(\d+) 0 R", text):
            if _mentions_active(doc, doc.xref_object(int(num), compressed=False), depth + 1):
                return True
    return False


def _drop_key(doc: pymupdf.Document, xref: int, key: str) -> None:
    kept = [f"/{name} {doc.xref_get_key(xref, name)[1]}" for name in doc.xref_get_keys(xref) if name != key]
    doc.update_object(xref, "<< " + " ".join(kept) + " >>")


def _strip_active_content(doc: pymupdf.Document) -> bool:
    # We never run these, but a saved copy or an export would carry them to other viewers.
    changed = False

    def drop(xref: int, key: str) -> None:
        nonlocal changed
        typ, val = doc.xref_get_key(xref, key)
        if typ != "null" and _mentions_active(doc, val):
            _drop_key(doc, xref, key)
            changed = True

    cat = doc.pdf_catalog()
    drop(cat, "OpenAction")
    drop(cat, "AA")
    typ, val = doc.xref_get_key(cat, "Names")
    if typ == "xref":
        names = int(val.split()[0])
        if doc.xref_get_key(names, "JavaScript")[0] != "null":
            _drop_key(doc, names, "JavaScript")
            changed = True
    for page in doc:
        drop(page.xref, "AA")
        for annot in list(page.annots() or []) + list(page.widgets() or []):
            drop(annot.xref, "A")
            drop(annot.xref, "AA")
    return changed


def _check_font_structure(data: bytes) -> None:
    if len(data) < 12 or data[:4] not in FONT_MAGIC:
        raise HTTPException(400, "invalid font file")
    num_tables = struct.unpack(">H", data[4:6])[0]
    if not 1 <= num_tables <= MAX_FONT_TABLES or 12 + 16 * num_tables > len(data):
        raise HTTPException(400, "invalid font file")
    for i in range(num_tables):
        pos = 12 + 16 * i
        offset, length = struct.unpack(">II", data[pos + 8:pos + 16])
        if offset + length > len(data):
            raise HTTPException(400, "invalid font file")


def _check_index(doc: pymupdf.Document, index: int) -> None:
    if not 0 <= index < doc.page_count:
        raise HTTPException(404, "page not found")


def _check_pixels(page: pymupdf.Page, scale: float) -> None:
    rect = page.rect
    if rect.width * rect.height * scale * scale > MAX_PIXELS:
        raise HTTPException(413, "page is too large at this zoom")


def _doc_lock(doc_id: str) -> threading.RLock:
    # Locks are kept after a delete on purpose: dropping one could let two
    # requests work on the same folder at once. Each one is a few bytes.
    with _doc_locks_guard:
        lock = _doc_locks.get(doc_id)
        if lock is None:
            lock = _doc_locks[doc_id] = threading.RLock()
        return lock


def _mutate(doc_id: str, action: Callable[[pymupdf.Document], Any], keep_history: bool = True) -> Any:
    path = _doc_dir(doc_id)
    with _doc_lock(doc_id):
        meta = _read_meta(path)
        snap = path / "history" / f"{meta['history'] + 1:06d}.pdf"
        if keep_history:
            shutil.copyfile(path / "current.pdf", snap)
        tmp = path / "current.tmp"
        doc = pymupdf.open(path / "current.pdf")
        try:
            result = action(doc)
            # No deflate here: recompressing the whole file took about two seconds on large documents.
            doc.save(tmp, garbage=3, deflate=False)
        except HTTPException:
            snap.unlink(missing_ok=True)
            raise
        except ValueError as exc:
            snap.unlink(missing_ok=True)
            raise HTTPException(400, str(exc))
        except Exception:
            # Anything else comes from the PDF engine, so keep its text out of the response.
            snap.unlink(missing_ok=True)
            raise HTTPException(400, "the change could not be applied")
        finally:
            doc.close()
        os.replace(tmp, path / "current.pdf")
        if not keep_history:
            _purge_history(path, meta)
            return result
        _clear_redo(path)
        meta["history"] += 1
        meta["redo"] = 0
        floor = meta.get("floor", 0)
        while meta["history"] - floor > HISTORY_LIMIT or (
            meta["history"] > floor and _history_bytes(path) > HISTORY_MAX_BYTES
        ):
            floor += 1
            (path / "history" / f"{floor:06d}.pdf").unlink(missing_ok=True)
        meta["floor"] = floor
        meta["version"] = meta.get("version", 0) + 1
        _write_meta(path, meta)
        return result


def _history_bytes(path: Path) -> int:
    return sum(item.stat().st_size for item in (path / "history").glob("*.pdf"))


def _clear_redo(path: Path) -> None:
    redo = path / "redo"
    redo.mkdir(exist_ok=True)
    for item in redo.glob("*.pdf"):
        item.unlink(missing_ok=True)


def _purge_history(path: Path, meta: dict) -> None:
    for folder in ("history", "redo"):
        for item in (path / folder).glob("*.pdf"):
            item.unlink(missing_ok=True)
    meta.update(history=0, floor=0, redo=0, version=meta.get("version", 0) + 1)
    _write_meta(path, meta)
    _forget_doc(path.name)


# Caches are keyed by document version, so an edit, undo or redo never serves stale pages.
def _doc_version(doc_id: str) -> int:
    return _read_meta(_doc_dir(doc_id)).get("version", 0)


def _render_get(key: tuple) -> Optional[bytes]:
    with _cache_lock:
        data = _render_cache.get(key)
        if data is not None:
            _render_cache.move_to_end(key)
        return data


def _render_put(key: tuple, data: bytes) -> None:
    global _render_bytes
    with _cache_lock:
        if key in _render_cache:
            return
        _render_cache[key] = data
        _render_bytes += len(data)
        while _render_bytes > RENDER_CACHE_BYTES and _render_cache:
            _, old = _render_cache.popitem(last=False)
            _render_bytes -= len(old)


def _lines_get(key: tuple) -> Optional[dict]:
    with _cache_lock:
        value = _lines_cache.get(key)
        if value is not None:
            _lines_cache.move_to_end(key)
        return value


def _lines_put(key: tuple, value: dict) -> None:
    with _cache_lock:
        _lines_cache[key] = value
        while len(_lines_cache) > LINES_CACHE_ITEMS:
            _lines_cache.popitem(last=False)


def _forget_doc(doc_id: str) -> None:
    global _render_bytes
    with _cache_lock:
        for key in [k for k in _render_cache if k[0] == doc_id]:
            _render_bytes -= len(_render_cache.pop(key))
        for key in [k for k in _lines_cache if k[0] == doc_id]:
            _lines_cache.pop(key)


def _history_state(meta: dict) -> dict:
    return {
        "undo_steps": meta["history"] - meta.get("floor", 0),
        "redo_steps": meta.get("redo", 0),
        "version": meta.get("version", 0),
    }
