from __future__ import annotations

import pymupdf

from support import open_file
from test_ui_selection import lines_of

WORDS = ("Alpha", "Beta", "Gamma", "Delta", "Omega")


def picked(base, doc):
    return [l for l in lines_of(base, doc) if l["text"] in WORDS]


def make_row(path):
    doc = pymupdf.open()
    page = doc.new_page(width=612, height=792)
    for text, x, y, size in [("Alpha", 60, 120, 14), ("Beta", 150, 132, 20), ("Gamma", 300, 110, 12),
                             ("Delta", 380, 126, 16), ("Omega", 480, 118, 18)]:
        page.insert_text((x, y), text, fontsize=size, fontname="helv")
    doc.save(path)
    return path


def test_baseline_and_spread_arrange_the_selection(ui_small, server, tmp_path):
    ui = ui_small
    page = ui.page
    doc = open_file(page, make_row(tmp_path / "row.pdf"))
    boxes = page.locator(".tl-box")

    boxes.nth(0).click()
    page.wait_for_timeout(300)
    assert page.locator("#style-bar [data-act='row-baseline']").is_disabled()
    assert page.locator("#style-bar [data-act='row-spread']").is_disabled()
    boxes.nth(4).click(modifiers=["Shift"])
    page.wait_for_timeout(400)
    page.locator("#style-bar [data-act='row-baseline']").click()
    page.wait_for_timeout(1300)
    origins = [l["origin"][1] for l in picked(server.base, doc)]
    assert len(origins) == 5 and max(origins) - min(origins) < 1.5

    page.keyboard.press("Escape")
    page.wait_for_timeout(300)
    boxes.nth(0).click()
    boxes.nth(4).click(modifiers=["Shift"])
    page.wait_for_timeout(400)
    page.locator("#style-bar [data-act='row-spread']").click()
    page.wait_for_timeout(1300)
    rows = sorted(picked(server.base, doc), key=lambda l: l["bbox"][0])
    gaps = [b["bbox"][0] - a["bbox"][2] for a, b in zip(rows, rows[1:])]
    assert len(gaps) == 4 and max(gaps) - min(gaps) < 1.5
    page.keyboard.press("Escape")
    page.wait_for_timeout(300)
    assert not ui.errors, ui.errors
