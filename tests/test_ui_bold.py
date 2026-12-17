# Copyright (C) 2026 hidefbi
from __future__ import annotations

from support import fonts_with, open_file, saved_pdf
from test_runs import make_line


def test_ctrl_b_bolds_only_the_selected_text(ui, server, tmp_path):
    page = ui.page
    doc = open_file(page, make_line(tmp_path / "line.pdf"))
    page.locator(".tl-box").first.dblclick()
    page.wait_for_timeout(500)
    page.locator(".tl-edit").click()
    page.keyboard.press("Control+Home")
    for _ in range(4):
        page.keyboard.press("Shift+ArrowRight")
    page.keyboard.press("Control+b")
    assert page.locator(".tl-edit b").inner_text() == "Beta"
    page.keyboard.press("Enter")
    page.wait_for_timeout(1300)

    saved = saved_pdf(server.base, doc)
    beta = fonts_with(saved, "Beta")
    line = fonts_with(saved, "line")
    assert beta and all("Bold" in f for f in beta)
    assert line and not any("Bold" in f for f in line)
    assert not ui.errors, ui.errors
