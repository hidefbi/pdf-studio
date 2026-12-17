# Copyright (C) 2026 hidefbi
from __future__ import annotations

import pymupdf

from support import open_file


def make_one_line(path):
    doc = pymupdf.open()
    page = doc.new_page(width=612, height=792)
    page.insert_text((60, 120), "Alpha", fontsize=14, fontname="helv")
    doc.save(path)
    return path


def test_pasted_lines_stay_lines_in_the_editor(ui, tmp_path):
    page = ui.page
    open_file(page, make_one_line(tmp_path / "one.pdf"))
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    page.locator(".tl-box").first.dblclick()
    page.wait_for_timeout(500)

    page.evaluate("""() => navigator.clipboard.write([new ClipboardItem({
        'text/html': new Blob(["<p><span>Line one</span></p><p><span>Line two</span></p>"], {type: 'text/html'}),
        'text/plain': new Blob(['Line one\\r\\nLine two'], {type: 'text/plain'}) })])""")
    page.wait_for_timeout(200)
    page.locator(".tl-edit").click()
    page.keyboard.press("Control+A")
    page.keyboard.press("Control+V")
    page.wait_for_timeout(400)

    assert page.locator(".tl-edit").evaluate("el => el.innerText") == "Line one\nLine two"
    page.keyboard.press("Escape")
    page.wait_for_timeout(300)
    assert not ui.errors, ui.errors
