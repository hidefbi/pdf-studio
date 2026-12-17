# Copyright (C) 2026 hidefbi
from __future__ import annotations

from support import open_file
from test_ui_arrange import make_row
from test_ui_selection import lines_of

WORDS = ("Alpha", "Beta", "Gamma", "Delta", "Omega")


def row_lines(base, doc):
    return [l for l in lines_of(base, doc) if l["text"] in WORDS]


def paste_text(page, text):
    page.evaluate("(text) => navigator.clipboard.writeText(text)", text)
    page.wait_for_timeout(200)
    page.locator(".tl-edit").click()
    page.keyboard.press("Control+A")
    page.keyboard.press("Control+V")
    page.wait_for_timeout(300)


def test_edit_selected_lines_keeps_each_line_in_place(ui, server, tmp_path):
    page = ui.page
    doc = open_file(page, make_row(tmp_path / "row.pdf"))
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    boxes = page.locator(".tl-box")
    boxes.nth(0).click()
    boxes.nth(4).click(modifiers=["Shift"])
    page.wait_for_timeout(400)
    page.locator("#style-bar [data-act='edit-selection']").click()
    page.wait_for_timeout(400)

    before = sorted(row_lines(server.base, doc), key=lambda l: (l["bbox"][1], l["bbox"][0]))
    paste_text(page, "One\nTwo\nThree\nFour")
    page.keyboard.press("Enter")
    page.wait_for_timeout(300)
    assert page.locator(".tl-edit").count() == 1
    assert len(row_lines(server.base, doc)) == 5

    paste_text(page, "One\nTwo\nThree\nFour\nFive")
    page.keyboard.press("Enter")
    page.wait_for_timeout(1300)
    after = {tuple(l["origin"]): l["text"] for l in lines_of(server.base, doc)}
    expected = ["One", "Two", "Three", "Four", "Five"]
    for ln, text in zip(before, expected):
        assert after[tuple(ln["origin"])] == text
    assert not ui.errors, ui.errors


def test_leading_restacks_only_the_selected_lines(ui, server, tmp_path):
    page = ui.page
    doc = open_file(page, make_row(tmp_path / "row.pdf"))
    boxes = page.locator(".tl-box")
    boxes.nth(0).click()
    boxes.nth(2).click(modifiers=["Shift"])
    page.wait_for_timeout(400)
    page.locator("#style-bar [data-act='edit-selection']").click()
    page.wait_for_timeout(400)

    rows = sorted(lines_of(server.base, doc), key=lambda l: (l["bbox"][1], l["bbox"][0]))
    chosen, rest = rows[:3], rows[3:]
    page.locator(".tl-spacing [data-field='leading'] input").fill("30")
    page.keyboard.press("Enter")
    page.wait_for_timeout(1300)

    after = {l["text"]: l for l in lines_of(server.base, doc)}
    for i, ln in enumerate(chosen):
        moved = after[ln["text"]]
        assert abs(moved["origin"][1] - (chosen[0]["origin"][1] + 30 * i)) < 1.5
        assert abs(moved["origin"][0] - ln["origin"][0]) < 1.5
    for ln in rest:
        assert after[ln["text"]]["origin"] == ln["origin"]
    assert not ui.errors, ui.errors


def test_kerning_syncs_across_the_selection(ui, server, tmp_path):
    page = ui.page
    doc = open_file(page, make_row(tmp_path / "row.pdf"))
    boxes = page.locator(".tl-box")
    boxes.nth(0).click()
    boxes.nth(1).click(modifiers=["Shift"])
    page.wait_for_timeout(400)
    page.locator("#style-bar [data-act='edit-selection']").click()
    page.wait_for_timeout(400)

    page.locator(".tl-spacing [data-field='kerning'] input").fill("20")
    page.keyboard.press("Enter")
    page.wait_for_timeout(1300)

    chosen = sorted(lines_of(server.base, doc), key=lambda l: (l["bbox"][1], l["bbox"][0]))[:2]
    after = {l["text"]: l for l in lines_of(server.base, doc)}
    assert all(after[ln["text"]]["tracking"] == 20 for ln in chosen)
    assert not ui.errors, ui.errors
