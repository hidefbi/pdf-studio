# Copyright (C) 2026 hidefbi
from __future__ import annotations

import pymupdf

from support import call, doc_id_of, saved_pdf


def make_pdf(path):
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=300)
    page.insert_text((60, 220), "Keep me", fontsize=14)
    page.draw_line((50, 100), (250, 100), color=(1, 0, 0), width=2)
    page.draw_rect(pymupdf.Rect(50, 130, 150, 170), color=None, fill=(0, 1, 0))
    doc.save(path)
    doc.close()
    return path


def shape_drawings(base, doc):
    found = saved_pdf(base, doc)[0].get_drawings()
    lines = [d for d in found if d["type"] == "s" and d["items"][0][0] == "l"]
    fills = [d for d in found if d["fill"] is not None]
    return lines, fills


def close(a, b):
    return all(abs(x - y) < 0.6 for x, y in zip(a, b))


def drag(page, x, y, dx, dy):
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + dx, y + dy, steps=6)
    page.mouse.up()
    page.wait_for_timeout(1300)


def test_stretch_line_and_rect_in_browser(ui_small, server, tmp_path):
    ui = ui_small
    page = ui.page
    doc = doc_id_of(server.base, make_pdf(tmp_path / "shapes.pdf"))
    page.evaluate(f"() => window.pdfStudio.openDoc('{doc}')")
    page.wait_for_selector("#stage:not([hidden])")
    page.wait_for_timeout(900)

    line = page.locator(".shape-box").nth(0)
    line.scroll_into_view_if_needed()
    page.wait_for_timeout(300)
    bb = line.bounding_box()
    page.mouse.click(bb["x"] + bb["width"] / 2, bb["y"] + bb["height"] / 2)
    page.wait_for_timeout(300)
    handle = page.locator(".shape-handle.h-p2")
    hb = handle.bounding_box()
    drag(page, hb["x"] + hb["width"] / 2, hb["y"] + hb["height"] / 2, 60, 30)

    lines, _ = shape_drawings(server.base, doc)
    assert len(lines) == 1
    x0, y0, x1, y1 = lines[0]["rect"]
    assert x1 > 260 and y1 > 105 and abs(x0 - 50) < 1

    rect = page.locator(".shape-box").nth(1)
    rect.scroll_into_view_if_needed()
    page.wait_for_timeout(300)
    bb = rect.bounding_box()
    page.mouse.click(bb["x"] + bb["width"] / 2, bb["y"] + bb["height"] / 2)
    page.wait_for_timeout(300)
    handle = page.locator(".shape-handle.h-e")
    hb = handle.bounding_box()
    drag(page, hb["x"] + hb["width"] / 2, hb["y"] + hb["height"] / 2, 40, 0)

    _, fills = shape_drawings(server.base, doc)
    assert len(fills) == 1
    assert fills[0]["rect"].x1 > 170
    assert tuple(round(v, 1) for v in fills[0]["fill"]) == (0.0, 1.0, 0.0)
    assert not ui.errors


def test_stretch_keeps_nearby_drawing_without_asking_in_browser(ui_small, server, tmp_path):
    ui = ui_small
    page = ui.page
    path = tmp_path / "nearby.pdf"
    doc_ = pymupdf.open()
    pg = doc_.new_page(width=400, height=300)
    pg.draw_rect(pymupdf.Rect(50, 130, 150, 170), color=None, fill=(0, 1, 0))
    pg.draw_rect(pymupdf.Rect(60, 140, 70, 150), color=None, fill=(0, 0, 0))
    doc_.save(path)
    doc_.close()
    doc = doc_id_of(server.base, path)
    page.evaluate(f"() => window.pdfStudio.openDoc('{doc}')")
    page.wait_for_selector("#stage:not([hidden])")
    page.wait_for_timeout(900)
    page.evaluate("() => { window.__confirms = 0; window.confirm = () => { window.__confirms += 1; return false; }; }")

    big = page.locator(".shape-box").nth(0)
    big.scroll_into_view_if_needed()
    page.wait_for_timeout(300)
    bb = big.bounding_box()
    page.mouse.click(bb["x"] + bb["width"] / 2, bb["y"] + bb["height"] / 2)
    page.wait_for_timeout(300)
    hb = page.locator(".shape-handle.h-e").bounding_box()
    drag(page, hb["x"] + hb["width"] / 2, hb["y"] + hb["height"] / 2, 40, 0)

    assert page.evaluate("() => window.__confirms") == 0
    _, fills = shape_drawings(server.base, doc)
    assert len(fills) == 2
    assert any(f["rect"].x0 < 51 and f["rect"].x1 > 170 for f in fills)
    assert any(close(f["rect"], (60, 140, 70, 150)) for f in fills)
    assert not ui.errors


def test_shape_bar_changes_color_width_and_fill(ui_small, server, tmp_path):
    ui = ui_small
    page = ui.page
    doc = doc_id_of(server.base, make_pdf(tmp_path / "shapes.pdf"))
    page.evaluate(f"() => window.pdfStudio.openDoc('{doc}')")
    page.wait_for_selector("#stage:not([hidden])")
    page.wait_for_timeout(900)

    def select(index):
        box = page.locator(".shape-box").nth(index)
        box.scroll_into_view_if_needed()
        page.wait_for_timeout(300)
        bb = box.bounding_box()
        page.mouse.click(bb["x"] + bb["width"] / 2, bb["y"] + bb["height"] / 2)
        page.wait_for_selector("#shape-bar:not([hidden])")
        page.wait_for_timeout(300)

    select(0)
    assert page.locator("#shape-fill-field").is_hidden()
    page.locator("#shape-width").fill("3")
    page.locator("#shape-width").dispatch_event("change")
    page.wait_for_timeout(1300)
    page.locator("#shape-stroke").evaluate("(el) => { el.value = '#0000ff'; el.dispatchEvent(new Event('change')); }")
    page.wait_for_timeout(1300)
    lines, _ = shape_drawings(server.base, doc)
    assert len(lines) == 1
    assert close(lines[0]["color"], (0, 0, 1)) and abs(lines[0]["width"] - 3) < 0.01
    assert close(lines[0]["rect"], (50, 100, 250, 100))

    select(1)
    assert page.locator("#shape-fill-field").is_visible()
    page.locator("#shape-stroke-on").click()
    page.wait_for_timeout(1300)
    page.locator("#shape-fill-on").click()
    page.wait_for_timeout(1300)
    _, fills = shape_drawings(server.base, doc)
    assert len(fills) == 0
    strokes = [d for d in saved_pdf(server.base, doc)[0].get_drawings() if d["type"] == "s" and d["items"][0][0] == "re"]
    assert len(strokes) == 1 and strokes[0]["color"] is not None
    assert not ui.errors


def test_arrow_keys_nudge_rect_in_browser(ui_small, server, tmp_path):
    ui = ui_small
    page = ui.page
    doc = doc_id_of(server.base, make_pdf(tmp_path / "shapes.pdf"))
    page.evaluate(f"() => window.pdfStudio.openDoc('{doc}')")
    page.wait_for_selector("#stage:not([hidden])")
    page.wait_for_timeout(900)

    box = page.locator(".shape-box").nth(1)
    box.scroll_into_view_if_needed()
    page.wait_for_timeout(300)
    bb = box.bounding_box()
    page.mouse.click(bb["x"] + bb["width"] / 2, bb["y"] + bb["height"] / 2)
    page.wait_for_timeout(300)
    page.keyboard.press("ArrowRight")
    page.keyboard.press("ArrowRight")
    page.keyboard.press("Shift+ArrowDown")
    page.wait_for_timeout(1300)

    _, fills = shape_drawings(server.base, doc)
    assert len(fills) == 1
    x0, y0, x1, y1 = fills[0]["rect"]
    assert abs(x0 - 52) < 0.1 and abs(y0 - 140) < 0.1 and abs(x1 - 152) < 0.1
    assert not ui.errors


def test_delete_key_and_menu_remove_rect_in_browser(ui_small, server, tmp_path):
    ui = ui_small
    page = ui.page
    doc = doc_id_of(server.base, make_pdf(tmp_path / "shapes.pdf"))
    page.evaluate(f"() => window.pdfStudio.openDoc('{doc}')")
    page.wait_for_selector("#stage:not([hidden])")
    page.wait_for_timeout(900)

    box = page.locator(".shape-box").nth(1)
    box.scroll_into_view_if_needed()
    page.wait_for_timeout(300)
    bb = box.bounding_box()
    page.mouse.click(bb["x"] + bb["width"] / 2, bb["y"] + bb["height"] / 2)
    page.wait_for_timeout(300)
    page.keyboard.press("Delete")
    page.wait_for_timeout(1000)

    lines, fills = shape_drawings(server.base, doc)
    assert fills == [] and len(lines) == 1

    page.locator(".shape-box").nth(0).click(button="right")
    page.wait_for_timeout(300)
    assert page.locator("#ctx-menu [data-group=shape]").is_visible()
    page.locator("#ctx-menu button[data-shape=delete]").click()
    page.wait_for_timeout(1000)

    lines, fills = shape_drawings(server.base, doc)
    assert lines == [] and fills == []
    assert not ui.errors


def test_copy_rect_and_paste_from_empty_area_in_browser(ui_small, server, tmp_path):
    ui = ui_small
    page = ui.page
    doc = doc_id_of(server.base, make_pdf(tmp_path / "shapes.pdf"))
    page.evaluate(f"() => window.pdfStudio.openDoc('{doc}')")
    page.wait_for_selector("#stage:not([hidden])")
    page.wait_for_timeout(900)

    rect = page.locator(".shape-box").nth(1)
    rect.scroll_into_view_if_needed()
    page.wait_for_timeout(300)
    bb = rect.bounding_box()
    page.mouse.click(bb["x"] + bb["width"] / 2, bb["y"] + bb["height"] / 2)
    page.wait_for_timeout(300)
    page.keyboard.press("Control+c")
    page.wait_for_timeout(300)

    stage = page.locator("#stage").bounding_box()
    page.mouse.click(stage["x"] + 4, stage["y"] + 4, button="right")
    page.wait_for_timeout(300)
    page.locator("#ctx-menu [data-group=paste]").wait_for(state="visible")
    page.locator("#ctx-menu button[data-paste]").click()
    page.wait_for_timeout(1300)

    _, fills = shape_drawings(server.base, doc)
    assert len(fills) == 2


def test_layer_menu_brings_rect_to_front_in_browser(ui_small, server, tmp_path):
    ui = ui_small
    page = ui.page
    path = tmp_path / "stack.pdf"
    stack = pymupdf.open()
    sheet = stack.new_page(width=400, height=300)
    for color, box in (((0, 1, 0), (50, 130, 150, 170)), ((0, 0, 1), (60, 140, 160, 180)), ((1, 1, 0), (70, 150, 170, 190))):
        sheet.draw_rect(pymupdf.Rect(*box), color=None, fill=color)
    stack.save(path)
    stack.close()
    doc = doc_id_of(server.base, path)
    page.evaluate(f"() => window.pdfStudio.openDoc('{doc}')")
    page.wait_for_selector("#stage:not([hidden])")
    page.wait_for_timeout(900)

    green = page.locator(".shape-box").nth(0)
    green.scroll_into_view_if_needed()
    page.wait_for_timeout(300)
    bb = green.bounding_box()
    page.mouse.click(bb["x"] + 4, bb["y"] + 4, button="right")
    page.wait_for_timeout(300)
    page.locator("#ctx-menu [data-group=shape]").wait_for(state="visible")
    page.locator("#ctx-menu button[data-shape=top]").click()
    page.wait_for_timeout(1300)

    found = saved_pdf(server.base, doc)[0].get_drawings()
    fills = [tuple(d["fill"]) for d in found if d["fill"] is not None]
    assert fills[-1] == (0, 1, 0)


def test_draw_ellipse_from_shapes_menu_in_browser(ui_small, server, tmp_path):
    ui = ui_small
    page = ui.page
    doc = doc_id_of(server.base, make_pdf(tmp_path / "shapes.pdf"))
    page.evaluate(f"() => window.pdfStudio.openDoc('{doc}')")
    page.wait_for_selector("#stage:not([hidden])")
    page.wait_for_timeout(900)

    page.locator(".tool[data-tool=shape]").click()
    page.locator("#shape-pop button[data-kind=ellipse]").click()
    page.wait_for_timeout(300)
    ov = page.locator("#overlay").bounding_box()
    drag(page, ov["x"] + ov["width"] * 0.7, ov["y"] + ov["height"] * 0.2,
         ov["width"] * 0.15, ov["height"] * 0.2)

    found = saved_pdf(server.base, doc)[0].get_drawings()
    assert any(len(d["items"]) == 4 and all(it[0] == "c" for it in d["items"]) for d in found)


def test_draw_each_shape_kind_in_browser(ui_small, server, tmp_path):
    ui = ui_small
    page = ui.page
    doc = doc_id_of(server.base, make_pdf(tmp_path / "shapes.pdf"))
    page.evaluate(f"() => window.pdfStudio.openDoc('{doc}')")
    page.wait_for_selector("#stage:not([hidden])")
    page.wait_for_timeout(900)

    kinds = ["line", "arrow", "rect", "ellipse", "triangle"]
    ov = page.locator("#overlay").bounding_box()
    for i, kind in enumerate(kinds):
        page.locator(".tool[data-tool=shape]").click()
        page.locator(f"#shape-pop button[data-kind={kind}]").click()
        page.wait_for_timeout(200)
        drag(page, ov["x"] + ov["width"] * 0.55, ov["y"] + ov["height"] * (0.05 + i * 0.17),
             ov["width"] * 0.3, ov["height"] * 0.1)

    status, body = call(server.base, "GET", f"/api/docs/{doc}/pages/0/shapes")
    assert status == 200
    assert {s["kind"] for s in body["shapes"]} >= set(kinds)
