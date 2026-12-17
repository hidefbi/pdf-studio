# Copyright (C) 2026 hidefbi
from __future__ import annotations

import json
import re
from typing import Optional

import pymupdf

from .config import BUILTIN_FONTS, FONTS_DIR, FONT_INDEX, STANDARD_FONTS


def _load_fonts() -> list[dict]:
    if FONT_INDEX.exists():
        return json.loads(FONT_INDEX.read_text(encoding="utf-8"))
    return []


def _save_fonts(items: list[dict]) -> None:
    FONT_INDEX.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")


CJK = r"⺀-鿿가-힯　-〿＀-￯"

TOKEN_RE = re.compile(rf"[{CJK}]|[^\s{CJK}]+\s*|\s+")

LINE_HEIGHT = 1.2


def _resolve_font(page: pymupdf.Page, key: str):
    if key in BUILTIN_FONTS or key in STANDARD_FONTS:
        return key, pymupdf.Font(fontname=key)
    entry = next((f for f in _load_fonts() if f["id"] == key), None)
    if entry is None:
        raise ValueError("unknown font")
    alias = f"U{key}"
    path = str(FONTS_DIR / entry["file"])
    page.insert_font(fontname=alias, fontfile=path)
    return alias, pymupdf.Font(fontfile=path)


def _base_key(base: Optional[str], force_bold: Optional[bool] = None,
              force_italic: Optional[bool] = None) -> str:
    name = (base or "").lower()
    bold = any(w in name for w in ("bold", "black", "heavy", "semibold", "demi"))
    if force_bold is not None:
        bold = force_bold
    italic = any(w in name for w in ("italic", "oblique"))
    if force_italic is not None:
        italic = force_italic
    if "courier" in name or "mono" in name:
        family = ("cour", "cobo", "coit", "cobi")
    elif "times" in name or ("serif" in name and "sans" not in name):
        family = ("tiro", "tibo", "tiit", "tibi")
    else:
        family = ("helv", "hebo", "heit", "hebi")
    regular, bold_name, italic_name, both = family
    if bold and italic:
        return both
    if bold:
        return bold_name
    if italic:
        return italic_name
    return regular


def _covers(font: pymupdf.Font, text: str) -> bool:
    return all(ch.isspace() or font.has_glyph(ord(ch)) for ch in text)


def _embedded(page: pymupdf.Page, doc: pymupdf.Document, xref: int, text: str):
    if not xref:
        return None
    try:
        _, ext, _, buf = doc.extract_font(xref)
        if not buf or ext in ("", "n/a"):
            return None
        font = pymupdf.Font(fontbuffer=buf)
        if not _covers(font, re.sub(rf"[{CJK}]", "", text)):
            return None
        alias = f"E{xref}"
        page.insert_font(fontname=alias, fontbuffer=buf)
        return alias, font
    except Exception:
        return None


STANDARD_FAMILIES = (("helv", "hebo", "heit", "hebi"), ("tiro", "tibo", "tiit", "tibi"), ("cour", "cobo", "coit", "cobi"))


def _style_variant(key: str, bold: Optional[bool], italic: Optional[bool]) -> str:
    for family in STANDARD_FAMILIES:
        if key in family:
            current = family.index(key)
            is_bold = bool(current & 1) if bold is None else bold
            is_italic = bool(current & 2) if italic is None else italic
            return family[(2 if is_italic else 0) + (1 if is_bold else 0)]
    return key


def _cjk_key(text: str) -> str:
    if re.search(r"[\u3040-\u30ff]", text):
        return "japan"
    if re.search(r"[\uac00-\ud7af]", text):
        return "korea"
    return "china-s"


def _choose_font(page: pymupdf.Page, doc: pymupdf.Document, text: str,
                 xref: int, key: Optional[str], base: Optional[str]):
    explicit = bool(key) and key != "auto"
    primary = None if explicit else _embedded(page, doc, xref, text)
    if primary is None:
        if not explicit:
            key = _base_key(base)
        primary = _resolve_font(page, key)
    fallback = _resolve_font(page, _cjk_key(text))
    return primary, fallback


def _pick(fonts, segment: str):
    primary, fallback = fonts
    return primary if _covers(primary[1], segment) else fallback


def _segments(text: str) -> list[str]:
    return [s for s in re.findall(rf"[{CJK}]+|[^{CJK}]+", text) if s]


def _measure(fonts, text: str, size: float, tracking: float = 0.0) -> float:
    return sum(_pick(fonts, seg)[1].text_length(seg, fontsize=size) for seg in _segments(text)) + tracking * len(text)


def _split_long(fonts, token: str, size: float, width: float, tracking: float = 0.0) -> list[str]:
    if len(token.rstrip()) <= 1 or _measure(fonts, token.rstrip(), size, tracking) <= width:
        return [token]
    pieces, cur = [], ""
    for ch in token:
        if cur and _measure(fonts, cur + ch, size, tracking) > width:
            pieces.append(cur)
            cur = ch
        else:
            cur += ch
    pieces.append(cur)
    return pieces


def _wrap(fonts, para: str, size: float, width: float, tracking: float = 0.0) -> list[str]:
    if not para.strip():
        return [""]
    lines, cur = [], ""
    for token in TOKEN_RE.findall(para):
        for piece in _split_long(fonts, token, size, width, tracking):
            candidate = cur + piece
            if cur.strip() and _measure(fonts, candidate.rstrip(), size, tracking) > width:
                lines.append(cur.rstrip())
                cur = piece.lstrip()
            else:
                cur = candidate
    if cur.strip() or not lines:
        lines.append(cur.rstrip())
    return lines


def _bg_color(page: pymupdf.Page, rect: pymupdf.Rect):
    try:
        margin = 4.0
        clip = pymupdf.Rect(rect.x0 - margin, rect.y0 - margin, rect.x1 + margin, rect.y1 + margin) & page.rect
        pix = page.get_pixmap(clip=clip, colorspace=pymupdf.csRGB, alpha=False)
        w, h, n = pix.width, pix.height, pix.n
        data = pix.samples
        edge = []
        for x in range(w):
            for y in (0, h - 1):
                i = (y * w + x) * n
                edge.append(data[i:i + 3])
        for y in range(h):
            for x in (0, w - 1):
                i = (y * w + x) * n
                edge.append(data[i:i + 3])
        # Most common color, not a per-channel median, which can invent a tone no pixel has.
        counts: dict = {}
        for px in edge:
            key = (px[0], px[1], px[2])
            counts[key] = counts.get(key, 0) + 1
        best = max(counts.items(), key=lambda kv: kv[1])[0]
        return tuple(v / 255 for v in best)
    except Exception:
        return (1, 1, 1)


def _overlap_area(a: pymupdf.Rect, b: pymupdf.Rect) -> float:
    w = min(a.x1, b.x1) - max(a.x0, b.x0)
    h = min(a.y1, b.y1) - max(a.y0, b.y0)
    if w <= 0 or h <= 0:
        return 0.0
    return w * h


TC_BT_RE = re.compile(rb"(?<=\s)BT(?=\s)")

# Letter spacing uses Adobe's unit: thousandths of an em.
TRACKING_MIN = -200.0

TRACKING_MAX = 1000.0


def _tracking_value(value: Optional[float], size: float) -> float:
    if value is None:
        return 0.0
    if not TRACKING_MIN <= value <= TRACKING_MAX:
        raise ValueError("letter spacing is out of range")
    return float(value) / 1000.0 * size


def _insert_run(page: pymupdf.Page, point: pymupdf.Point, seg: str, alias: str,
                size: float, color, tracking: float) -> None:
    if not tracking:
        page.insert_text(point, seg, fontname=alias, fontsize=size, color=tuple(color))
        return
    doc = page.parent
    before = page.get_contents()
    page.insert_text(point, seg, fontname=alias, fontsize=size, color=tuple(color))
    new = [x for x in page.get_contents() if x not in before]
    if len(new) != 1:
        raise RuntimeError("letter spacing: could not find the new text run")
    data, n = TC_BT_RE.subn(b"BT\n%.4f Tc" % tracking, doc.xref_stream(new[0]), count=1)
    if n != 1:
        raise RuntimeError("letter spacing: text operator not found")
    doc.update_stream(new[0], data)


def _place_text(page: pymupdf.Page, doc: pymupdf.Document, rect: pymupdf.Rect, text: str,
                key: Optional[str], size: float, color, xref: int = 0,
                origin=None, base: Optional[str] = None, tracking: float = 0.0,
                leading: Optional[float] = None) -> str:
    fonts = _choose_font(page, doc, text, xref, key, base)
    x0 = origin[0] if origin else rect.x0
    baseline = origin[1] if origin else rect.y0 + size * 0.92
    avail = max(rect.width, page.rect.x1 - 18 - x0)
    lines = [ln for para in text.split("\n") for ln in _wrap(fonts, para, size, avail, tracking)]
    words = [pymupdf.Rect(w[:4]) for w in page.get_text("words")]
    collide = False
    for i, line in enumerate(lines):
        y = baseline + i * (leading if leading else size * LINE_HEIGHT)
        box = pymupdf.Rect(x0, y - size * 0.85, x0 + _measure(fonts, line, size, tracking), y + size * 0.25)
        if any(_overlap_area(w, box) > 2 for w in words):
            collide = True
        cx = x0
        for seg in _segments(line):
            alias, font = _pick(fonts, seg)
            _insert_run(page, pymupdf.Point(cx, y), seg, alias, size, color, tracking)
            cx += font.text_length(seg, fontsize=size) + tracking * len(seg)
    return "collide" if collide else "ok"


def place_runs(page: pymupdf.Page, doc: pymupdf.Document, origin, runs, size: float, color,
               tracking: float, key_for) -> str:
    x0, baseline = origin[0], origin[1]
    words = [pymupdf.Rect(w[:4]) for w in page.get_text("words")]
    cx = x0
    for run in runs:
        fonts = _choose_font(page, doc, run.text, 0, key_for(run.bold), None)
        for seg in _segments(run.text):
            alias, font = _pick(fonts, seg)
            _insert_run(page, pymupdf.Point(cx, baseline), seg, alias, size, color, tracking)
            cx += font.text_length(seg, fontsize=size) + tracking * len(seg)
    box = pymupdf.Rect(x0, baseline - size * 0.85, cx, baseline + size * 0.25)
    return "collide" if any(_overlap_area(w, box) > 2 for w in words) else "ok"


def _page_at(doc: pymupdf.Document, index: int) -> pymupdf.Page:
    if not 0 <= index < doc.page_count:
        raise ValueError("page does not exist")
    return doc[index]


LEADING_MIN = 1.0

LEADING_MAX = 200.0


def _leading_value(value: Optional[float]) -> Optional[float]:
    if value is None:
        return None
    if not LEADING_MIN <= value <= LEADING_MAX:
        raise ValueError("line spacing is out of range")
    return float(value)
