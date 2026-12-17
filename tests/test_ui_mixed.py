# Copyright (C) 2026 hidefbi
from __future__ import annotations

import pymupdf

from support import fonts_with, open_file, saved_pdf
from test_runs import make_mixed


def make_pair(path):
    path = make_mixed(path)
    doc = pymupdf.open(path)
    doc[0].insert_text((60, 150), "Plain line", fontsize=16, fontname="helv")
    doc.saveIncr()
    return path


def test_align_keeps_the_bold_part_of_a_mixed_line(ui, server, tmp_path):
    page = ui.page
    doc = open_file(page, make_pair(tmp_path / "pair.pdf"))
    boxes = page.locator(".tl-box")
    boxes.nth(0).click()
    boxes.nth(1).click(modifiers=["Shift"])
    page.wait_for_timeout(400)
    page.locator("#style-bar [data-act='align-left']").click()
    page.wait_for_timeout(1300)

    saved = saved_pdf(server.base, doc)
    assert fonts_with(saved, "Plain") and not any("Bold" in f for f in fonts_with(saved, "Plain"))
    assert fonts_with(saved, "Bold") and all("Bold" in f for f in fonts_with(saved, "Bold"))
    assert not page.locator(".toast.error").count()
