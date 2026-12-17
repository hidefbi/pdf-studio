# Copyright (C) 2026 hidefbi
from __future__ import annotations

import os
import shutil

import pymupdf
from fastapi import APIRouter, HTTPException

from .documents import doc_info
from .ops import OpsRequest, _apply_op, _erase_run, _runs
from .store import _doc_dir, _doc_lock, _mutate, _read_meta, _write_meta
from .store import _history_state


router = APIRouter()


@router.post("/api/docs/{doc_id}/ops")
def apply_ops(doc_id: str, body: OpsRequest):
    def action(doc: pymupdf.Document):
        warnings = []
        for run in _runs(body.ops):
            if run[0].type == "erase_text":
                _erase_run(doc, run)
                continue
            warnings += [w for w in (_apply_op(doc, op) for op in run) if w]
        return {"ok": True, "warnings": warnings, "pages": doc.page_count}
    erases = any(op.type == "redact" for op in body.ops)
    result = _mutate(doc_id, action, keep_history=not erases)
    result["info"] = doc_info(doc_id)
    return result


@router.post("/api/docs/{doc_id}/undo")
def undo(doc_id: str):
    path = _doc_dir(doc_id)
    with _doc_lock(doc_id):
        meta = _read_meta(path)
        if meta["history"] <= meta.get("floor", 0):
            raise HTTPException(409, "nothing to undo")
        (path / "redo").mkdir(exist_ok=True)
        redo_n = meta.get("redo", 0) + 1
        shutil.copyfile(path / "current.pdf", path / "redo" / f"{redo_n:06d}.pdf")
        snap = path / "history" / f"{meta['history']:06d}.pdf"
        os.replace(snap, path / "current.pdf")
        meta["history"] -= 1
        meta["redo"] = redo_n
        meta["version"] = meta.get("version", 0) + 1
        _write_meta(path, meta)
    return _history_state(meta)


@router.post("/api/docs/{doc_id}/redo")
def redo(doc_id: str):
    path = _doc_dir(doc_id)
    with _doc_lock(doc_id):
        meta = _read_meta(path)
        (path / "redo").mkdir(exist_ok=True)
        redo_n = meta.get("redo", 0)
        if redo_n == 0:
            raise HTTPException(409, "nothing to redo")
        shutil.copyfile(path / "current.pdf", path / "history" / f"{meta['history'] + 1:06d}.pdf")
        os.replace(path / "redo" / f"{redo_n:06d}.pdf", path / "current.pdf")
        meta["history"] += 1
        meta["redo"] = redo_n - 1
        meta["version"] = meta.get("version", 0) + 1
        _write_meta(path, meta)
    return _history_state(meta)
