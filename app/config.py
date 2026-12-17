# Copyright (C) 2026 hidefbi
from __future__ import annotations

import os
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent.parent

# Folders and files made here are private to the user who runs the app.
os.umask(0o077)

DATA_DIR = Path(os.environ.get("PDF_STUDIO_DATA") or BASE_DIR / "data")

DOCS_DIR = DATA_DIR / "docs"

FONTS_DIR = DATA_DIR / "fonts"

STATIC_DIR = BASE_DIR / "static"

FONT_INDEX = FONTS_DIR / "index.json"

MAX_FONT_BYTES = 30 * 1024 * 1024

MAX_FONT_TABLES = 128

FONT_MAGIC = (b"\x00\x01\x00\x00", b"true", b"OTTO")

ACTIVE_MARKERS = ("/JavaScript", "/Launch")

MAX_UPLOAD_BYTES = 500 * 1024 * 1024

HISTORY_LIMIT = 30

HISTORY_MAX_BYTES = int(os.environ.get("PDF_STUDIO_HISTORY_BYTES") or 512 * 1024 * 1024)

UPLOAD_CHUNK = 1024 * 1024

MAX_RENDER_SCALE = 4.0

RENDER_CACHE_BYTES = 256 * 1024 * 1024

MAX_PAGES = 2000

MAX_PIXELS = 50_000_000  # one pixmap: a page render, a PNG export or an OCR pass

LINES_CACHE_ITEMS = 64

BUILTIN_FONTS = {
    "helv": "Helvetica",
    "tiro": "Times Roman",
    "cour": "Courier",
    "china-s": "Simplified Chinese (built-in CJK)",
    "japan": "Japanese (built-in CJK)",
    "korea": "Korean (built-in CJK)",
}

STANDARD_FONTS = {"helv", "hebo", "heit", "hebi", "tiro", "tibo", "tiit", "tibi", "cour", "cobo", "coit", "cobi"}

MARKUP_TYPES = {"highlight", "underline", "strikeout", "squiggly"}

DOCX_MEDIA = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
