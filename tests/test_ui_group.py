# Copyright (C) 2026 hidefbi
from __future__ import annotations

import pymupdf

from support import call, doc_id_of, saved_pdf


def make_pdf(path, text=False):
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=300)
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 8, 8), False)
    pix.set_rect(pix.irect, (0, 0, 255))
    page.insert_image(pymupdf.Rect(40, 40, 100, 100), pixmap=pix)
    page.draw_rect(pymupdf.Rect(160, 140, 220, 190), color=None, fill=(1, 0, 0))
    if text:
        page.insert_text((200, 120), "Hello world", fontsize=14)
    doc.save(path)
    doc.close()
    return path


def open_doc(page, doc):
    page.evaluate(f"() => window.pdfStudio.openDoc('{doc}')")
    page.wait_for_selector("#stage:not([hidden])")
    page.wait_for_timeout(900)


def red_fills(base, doc):
    found = saved_pdf(base, doc)[0].get_drawings()
    return [d for d in found if d["fill"] is not None and tuple(d["fill"]) == (1, 0, 0)]


def test_align_left_picture_and_shape_in_browser(ui_small, server, tmp_path):
    page = ui_small.page
    doc = doc_id_of(server.base, make_pdf(tmp_path / "group.pdf"))
    open_doc(page, doc)
    page.locator(".img-box").first.click()
    page.wait_for_timeout(200)
    page.locator(".shape-box").first.click(modifiers=["Shift"])
    page.wait_for_timeout(300)
    page.locator(".obj-align button[data-objalign=left]").click()
    page.wait_for_timeout(1300)
    fills = red_fills(server.base, doc)
    assert fills and abs(fills[0]["rect"][0] - 40) < 1


def test_delete_mixed_pick_in_browser(ui_small, server, tmp_path):
    page = ui_small.page
    doc = doc_id_of(server.base, make_pdf(tmp_path / "group.pdf"))
    open_doc(page, doc)
    page.locator(".img-box").first.click()
    page.wait_for_timeout(200)
    page.locator(".shape-box").first.click(modifiers=["Shift"])
    page.wait_for_timeout(300)
    page.keyboard.press("Delete")
    page.wait_for_timeout(1300)
    assert call(server.base, "GET", f"/api/docs/{doc}/pages/0/images")[1]["images"] == []
    assert not red_fills(server.base, doc)


def test_align_top_text_and_shape_in_browser(ui_small, server, tmp_path):
    page = ui_small.page
    doc = doc_id_of(server.base, make_pdf(tmp_path / "group.pdf", text=True))
    open_doc(page, doc)
    page.locator(".tl-box").first.click()
    page.wait_for_timeout(200)
    page.locator(".shape-box").first.click(modifiers=["Shift"])
    page.wait_for_timeout(300)
    page.locator(".obj-align button[data-objalign=top]").click()
    page.wait_for_timeout(1300)
    saved = saved_pdf(server.base, doc)[0]
    word_top = min(w[1] for w in saved.get_text("words"))
    fills = red_fills(server.base, doc)
    assert fills and abs(fills[0]["rect"][1] - word_top) < 4


def test_drag_mixed_pick_in_browser(ui_small, server, tmp_path):
    page = ui_small.page
    doc = doc_id_of(server.base, make_pdf(tmp_path / "group.pdf", text=True))
    open_doc(page, doc)
    page.locator(".img-box").first.click()
    page.wait_for_timeout(200)
    page.locator(".shape-box").first.click(modifiers=["Shift"])
    page.wait_for_timeout(200)
    page.locator(".tl-box").first.click(modifiers=["Shift"])
    page.wait_for_timeout(300)
    box = page.locator(".img-box").first.bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 30, y, steps=5)
    page.mouse.move(x + 60, y + 20, steps=5)
    page.mouse.up()
    page.wait_for_timeout(1300)
    pic = call(server.base, "GET", f"/api/docs/{doc}/pages/0/images")[1]["images"][0]
    fills = red_fills(server.base, doc)
    saved = saved_pdf(server.base, doc)[0]
    word_x = min(w[0] for w in saved.get_text("words"))
    pic_dx = pic["bbox"][0] - 40
    assert pic_dx > 10
    assert fills and abs(fills[0]["rect"][0] - (160 + pic_dx)) < 1.5
    assert abs(word_x - (200 + pic_dx)) < 1.5


def make_lines(path):
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=300)
    page.draw_line((50, 200), (150, 200), color=(0, 0, 0), width=2)
    page.draw_line((200, 230), (300, 230), color=(0, 0, 0), width=2)
    doc.save(path)
    doc.close()
    return path


def marquee(page, a, b):
    box = page.locator("#page-img").bounding_box()
    k = box["width"] / 400
    page.mouse.move(box["x"] + a[0] * k, box["y"] + a[1] * k)
    page.mouse.down()
    page.mouse.move(box["x"] + b[0] * k, box["y"] + b[1] * k, steps=8)
    page.mouse.up()
    page.wait_for_timeout(900)


def line_rects(base, doc):
    shapes = call(base, "GET", f"/api/docs/{doc}/pages/0/shapes")[1]["shapes"]
    return sorted([s["rect"] for s in shapes if s["kind"] == "line"])


def test_marquee_lines_align_left_in_browser(ui_small, server, tmp_path):
    page = ui_small.page
    doc = doc_id_of(server.base, make_lines(tmp_path / "lines.pdf"))
    open_doc(page, doc)
    marquee(page, (30, 180), (330, 250))
    assert page.locator(".obj-align button[data-objalign=left]").is_visible()
    page.locator(".obj-align button[data-objalign=left]").click()
    page.wait_for_timeout(1000)
    assert line_rects(server.base, doc) == [[50.0, 200.0, 150.0, 200.0], [50.0, 230.0, 150.0, 230.0]]


def test_click_lines_align_right_and_baseline_in_browser(ui_small, server, tmp_path):
    page = ui_small.page
    doc = doc_id_of(server.base, make_lines(tmp_path / "lines.pdf"))
    open_doc(page, doc)
    page.locator(".shape-box").nth(0).click()
    page.wait_for_timeout(200)
    page.locator(".shape-box").nth(1).click(modifiers=["Shift"])
    page.wait_for_timeout(300)
    page.locator(".obj-align button[data-objalign=right]").click()
    page.wait_for_timeout(1000)
    assert line_rects(server.base, doc) == [[200.0, 200.0, 300.0, 200.0], [200.0, 230.0, 300.0, 230.0]]
    page.locator(".obj-align button[data-objalign=baseline]").click()
    page.wait_for_timeout(1000)
    assert line_rects(server.base, doc)[0][1] == line_rects(server.base, doc)[1][1]


def test_align_mixed_shape_kinds_keep_kinds_in_browser(ui_small, server, tmp_path):
    page = ui_small.page
    doc = doc_id_of(server.base, make_pdf(tmp_path / "kinds.pdf", text=True))
    call(server.base, "POST", f"/api/docs/{doc}/ops", {"ops": [
        {"type": "add_shape", "page": 0, "kind": "ellipse", "dest": [250, 180, 300, 220], "stroke": [0, 0, 0], "fill": None, "width": 1.5},
        {"type": "add_shape", "page": 0, "kind": "triangle", "dest": [250, 240, 320, 280], "stroke": [0, 0, 0], "fill": None, "width": 1.5},
        {"type": "add_shape", "page": 0, "kind": "arrow", "points": [[[60, 260], [160, 260]]], "stroke": [0, 0, 0], "fill": None, "width": 1.5},
    ]})
    open_doc(page, doc)
    marquee(page, (5, 5), (395, 295))
    page.locator(".obj-align button[data-objalign=left]").click()
    page.wait_for_timeout(1200)
    shapes = call(server.base, "GET", f"/api/docs/{doc}/pages/0/shapes")[1]["shapes"]
    assert sorted(s["kind"] for s in shapes) == ["arrow", "ellipse", "rect", "triangle"]
    assert all(abs(s["rect"][0] - 40) < 0.6 for s in shapes)
