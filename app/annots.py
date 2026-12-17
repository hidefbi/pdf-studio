# Copyright (C) 2026 hidefbi
from __future__ import annotations

import pymupdf
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .store import _doc_dir, _mutate


router = APIRouter()


class TocItem(BaseModel):
    level: int = Field(ge=1, le=10)
    title: str = Field(min_length=1, max_length=300)
    page: int = Field(ge=1)


class TocRequest(BaseModel):
    items: list[TocItem] = Field(default_factory=list, max_length=2000)


class AnnotPatch(BaseModel):
    content: str = Field(default="", max_length=5000)


@router.get("/api/docs/{doc_id}/toc")
def toc_read(doc_id: str):
    path = _doc_dir(doc_id)
    doc = pymupdf.open(path / "current.pdf")
    try:
        rows = doc.get_toc(simple=True)
    finally:
        doc.close()
    return {"items": [{"level": lvl, "title": title, "page": page}
                      for lvl, title, page in rows if page > 0]}


@router.put("/api/docs/{doc_id}/toc")
def toc_write(doc_id: str, body: TocRequest):
    rows: list = []
    previous = 0
    for item in body.items:
        if item.level > previous + 1:
            raise HTTPException(400, "a bookmark cannot skip a level")
        previous = item.level
        rows.append([item.level, item.title, item.page])

    def action(doc: pymupdf.Document) -> int:
        if any(page > doc.page_count for _, _, page in rows):
            raise HTTPException(400, "bookmark page is out of range")
        doc.set_toc(rows)
        return len(rows)

    return {"count": _mutate(doc_id, action)}


def _find_annot(doc: pymupdf.Document, xref: int):
    for page in doc:
        for annot in page.annots() or []:
            if annot.xref == xref:
                return page, annot
    raise HTTPException(404, "annotation not found")


@router.get("/api/docs/{doc_id}/annotations")
def annots_list(doc_id: str):
    path = _doc_dir(doc_id)
    doc = pymupdf.open(path / "current.pdf")
    items = []
    try:
        for page in doc:
            for annot in page.annots() or []:
                items.append({
                    "xref": annot.xref,
                    "page": page.number,
                    "type": annot.type[1],
                    "content": annot.info.get("content", "") or "",
                    "rect": [round(v, 2) for v in annot.rect],
                })
    finally:
        doc.close()
    return {"items": items}


@router.patch("/api/docs/{doc_id}/annotations/{xref}")
def annot_edit(doc_id: str, xref: int, body: AnnotPatch):
    def action(doc: pymupdf.Document) -> None:
        _, annot = _find_annot(doc, xref)
        annot.set_info(content=body.content)
        annot.update()

    _mutate(doc_id, action)
    return {"ok": True}


@router.delete("/api/docs/{doc_id}/annotations/{xref}")
def annot_remove(doc_id: str, xref: int):
    def action(doc: pymupdf.Document) -> None:
        page, annot = _find_annot(doc, xref)
        page.delete_annot(annot)

    _mutate(doc_id, action)
    return {"ok": True}
