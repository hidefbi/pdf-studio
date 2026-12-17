# Copyright (C) 2026 hidefbi
from __future__ import annotations

import pymupdf

from support import call, doc_id_of, fonts_with, saved_pdf
from test_ui_selection import lines_of


def make_line(path):
    doc = pymupdf.open()
    page = doc.new_page(width=612, height=792)
    page.insert_text((60, 120), "Beta line", fontsize=16, fontname="helv")
    doc.save(path)
    return path


def test_bold_runs_write_only_the_marked_part(server, tmp_path):
    path = make_line(tmp_path / "line.pdf")
    span = pymupdf.open(path)[0].get_text("dict")["blocks"][0]["lines"][0]["spans"][0]
    doc = doc_id_of(server.base, path)
    op = {
        "type": "replace_span", "page": 0, "rect": list(span["bbox"]), "origin": list(span["origin"]),
        "text": "Beta line", "base_font": "Helvetica", "font": "auto", "font_xref": 0,
        "size": 16, "color": [0, 0, 0], "align": None, "block": None, "tracking": 0, "leading": None,
        "runs": [{"text": "Beta", "bold": True}, {"text": " line", "bold": False}],
    }
    status, _ = call(server.base, "POST", f"/api/docs/{doc}/ops", {"ops": [op]})
    assert status == 200
    saved = saved_pdf(server.base, doc)
    beta = fonts_with(saved, "Beta")
    line = fonts_with(saved, "line")
    assert beta and all("Bold" in f for f in beta)
    assert line and not any("Bold" in f for f in line)


def make_mixed(path):
    doc = pymupdf.open()
    page = doc.new_page(width=612, height=792)
    page.insert_text((60, 120), "Plain ", fontsize=16, fontname="helv")
    width = pymupdf.Font("helv").text_length("Plain ", fontsize=16)
    page.insert_text((60 + width, 120), "Bold", fontsize=16, fontname="hebo")
    doc.save(path)
    return path


def test_aligning_a_mixed_line_keeps_its_bold_part(server, tmp_path):
    path = make_mixed(tmp_path / "mixed.pdf")
    doc = doc_id_of(server.base, path)
    line = lines_of(server.base, doc)[0]
    assert line["runs"] == [{"text": "Plain ", "bold": False}, {"text": "Bold", "bold": True}]
    op = {
        "type": "replace_span", "page": 0, "rect": line["bbox"], "origin": line["origin"],
        "text": line["text"], "font": "auto", "base_font": line["base_font"], "font_xref": line["font_xref"],
        "size": line["size"], "color": [0, 0, 0], "align": "left", "block": line["bbox"],
        "tracking": 0, "leading": None, "runs": line["runs"],
    }
    status, _ = call(server.base, "POST", f"/api/docs/{doc}/ops", {"ops": [op]})
    assert status == 200
    saved = saved_pdf(server.base, doc)
    assert fonts_with(saved, "Plain") and not any("Bold" in f for f in fonts_with(saved, "Plain"))
    assert fonts_with(saved, "Bold") and all("Bold" in f for f in fonts_with(saved, "Bold"))
