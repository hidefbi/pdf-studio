# Copyright (C) 2026 hidefbi
from __future__ import annotations

import pymupdf

from support import call, doc_id_of, saved_pdf, word_text


def make_pdf(path, nearby=False, clip=False):
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=300)
    page.insert_text((60, 220), "Keep me", fontsize=14)
    page.draw_line((50, 100), (250, 100), color=(1, 0, 0), width=2)
    page.draw_rect(pymupdf.Rect(50, 130, 150, 170), color=None, fill=(0, 1, 0))
    if nearby:
        page.draw_rect(pymupdf.Rect(60, 140, 70, 150), color=None, fill=(0, 0, 0))
    if clip:
        page.clean_contents()
        xref = page.get_contents()[0]
        data = doc.xref_stream(xref)
        doc.update_stream(xref, b"q 0 0 300 300 re W n\n" + data + b"\nQ")
    doc.save(path)
    doc.close()
    return path


def shapes_of(base, doc):
    return call(base, "GET", f"/api/docs/{doc}/pages/0/shapes")[1]


def reshape(base, doc, body):
    return call(base, "POST", f"/api/docs/{doc}/ops", {"ops": [{"type": "reshape_shape", "page": 0, **body}]})


def drawings(base, doc):
    return saved_pdf(base, doc)[0].get_drawings()


def close(a, b):
    return all(abs(x - y) < 0.6 for x, y in zip(a, b))


def test_lists_lines_and_rects(server, tmp_path):
    doc = doc_id_of(server.base, make_pdf(tmp_path / "shapes.pdf"))
    body = shapes_of(server.base, doc)
    assert body["clipped"] is False
    kinds = sorted(s["kind"] for s in body["shapes"])
    assert "line" in kinds and "rect" in kinds
    line = next(s for s in body["shapes"] if s["kind"] == "line")
    assert line["points"] == [[50.0, 100.0], [250.0, 100.0]]


def test_stretch_line_keeps_color_width_and_text(server, tmp_path):
    doc = doc_id_of(server.base, make_pdf(tmp_path / "shapes.pdf"))
    line = next(s for s in shapes_of(server.base, doc)["shapes"] if s["kind"] == "line")
    status, _ = reshape(server.base, doc, {
        "kind": "line", "rect": line["rect"], "points": [[[50, 100], [300, 140]]],
    })
    assert status == 200
    found = [d for d in drawings(server.base, doc) if d["type"] == "s" and d["items"][0][0] == "l"]
    assert len(found) == 1 and len(found[0]["items"]) == 1
    assert close(found[0]["rect"], (50, 100, 300, 140))
    assert close(found[0]["color"], (1, 0, 0)) and abs(found[0]["width"] - 2) < 0.01
    assert "Keep" in word_text(saved_pdf(server.base, doc)) and "me" in word_text(saved_pdf(server.base, doc))


def test_stretch_rect_keeps_fill(server, tmp_path):
    doc = doc_id_of(server.base, make_pdf(tmp_path / "shapes.pdf"))
    rect = next(s for s in shapes_of(server.base, doc)["shapes"] if s["kind"] == "rect")
    status, _ = reshape(server.base, doc, {"kind": "rect", "rect": rect["rect"], "dest": [50, 130, 220, 190]})
    assert status == 200
    found = [d for d in drawings(server.base, doc) if d["fill"] is not None and close(d["fill"], (0, 1, 0))]
    assert len(found) == 1
    assert close(found[0]["rect"], (50, 130, 220, 190))


def test_stretch_leaves_nearby_drawings_alone(server, tmp_path):
    doc = doc_id_of(server.base, make_pdf(tmp_path / "shapes.pdf", nearby=True))
    rect = next(s for s in shapes_of(server.base, doc)["shapes"]
                if s["kind"] == "rect" and close(s["rect"], (50, 130, 150, 170)))
    status, _ = reshape(server.base, doc, {"kind": "rect", "rect": rect["rect"], "dest": [50, 130, 220, 190]})
    assert status == 200
    assert any(close(d["rect"], (60, 140, 70, 150)) for d in drawings(server.base, doc))
    assert any(close(d["rect"], (50, 130, 220, 190)) for d in drawings(server.base, doc))
    assert "Keep" in word_text(saved_pdf(server.base, doc))


def test_fill_and_stroke_pair_stretches_as_one(server, tmp_path):
    path = tmp_path / "pair.pdf"
    doc_ = pymupdf.open()
    page = doc_.new_page(width=300, height=200)
    page.clean_contents()
    xref = page.get_contents()[0]
    doc_.update_stream(xref, b"0 0 1 rg 50 130 100 40 re f\n0 1 0 RG 2 w 50 130 100 40 re S\n")
    doc_.save(path)
    doc_.close()
    doc = doc_id_of(server.base, path)
    rect = next(s for s in shapes_of(server.base, doc)["shapes"] if s["kind"] == "rect")
    assert close(rect["rect"], (50, 30, 150, 70))
    status, _ = reshape(server.base, doc, {"kind": "rect", "rect": rect["rect"], "dest": [50, 30, 200, 70]})
    assert status == 200
    found = [d for d in drawings(server.base, doc) if close(d["rect"], (50, 30, 200, 70))]
    assert len(found) == 1 and close(found[0]["fill"], (0, 0, 1)) and close(found[0]["color"], (0, 1, 0))
    assert abs(found[0]["width"] - 2) < 0.01
    assert not any(close(d["rect"], (50, 30, 150, 70)) for d in drawings(server.base, doc))


def test_ambiguous_duplicate_rects_are_refused(server, tmp_path):
    path = tmp_path / "dup.pdf"
    doc_ = pymupdf.open()
    page = doc_.new_page(width=300, height=200)
    page.draw_rect(pymupdf.Rect(50, 130, 150, 170), color=None, fill=(0, 1, 0))
    page.draw_rect(pymupdf.Rect(50, 130, 150, 170), color=None, fill=(0, 1, 0))
    doc_.save(path)
    doc_.close()
    doc = doc_id_of(server.base, path)
    body = shapes_of(server.base, doc)
    assert body["clipped"] is True and all(s["kind"] == "other" for s in body["shapes"])
    status, body = reshape(server.base, doc, {"kind": "rect", "rect": [50, 130, 150, 170], "dest": [50, 130, 220, 190]})
    assert status >= 400 and "shape_" in str(body)


def test_clipped_page_shapes_are_locked(server, tmp_path):
    doc = doc_id_of(server.base, make_pdf(tmp_path / "clipped.pdf", clip=True))
    body = shapes_of(server.base, doc)
    assert body["clipped"] is True and all(s["kind"] == "other" for s in body["shapes"])
    line_rect = [50, 100, 250, 100]
    status, body = reshape(server.base, doc, {"kind": "line", "rect": line_rect, "points": [[[50, 100], [300, 140]]]})
    assert status >= 400 and "shape_clipped" in str(body)


def test_restyle_line_and_rect_keeps_geometry(server, tmp_path):
    doc = doc_id_of(server.base, make_pdf(tmp_path / "shapes.pdf"))
    body = shapes_of(server.base, doc)
    line = next(s for s in body["shapes"] if s["kind"] == "line")
    assert close(line["color"], (1, 0, 0)) and line["fill"] is None
    status, _ = reshape(server.base, doc, {
        "kind": "line", "rect": line["rect"], "points": [[[50, 100], [250, 100]]],
        "paint": True, "stroke": [0, 0, 1], "width": 4,
    })
    assert status == 200
    found = [d for d in drawings(server.base, doc) if d["type"] == "s" and d["items"][0][0] == "l"]
    assert len(found) == 1 and close(found[0]["rect"], (50, 100, 250, 100))
    assert close(found[0]["color"], (0, 0, 1)) and abs(found[0]["width"] - 4) < 0.01

    rect = next(s for s in shapes_of(server.base, doc)["shapes"] if s["kind"] == "rect")
    status, _ = reshape(server.base, doc, {
        "kind": "rect", "rect": rect["rect"], "dest": rect["rect"],
        "paint": True, "stroke": [1, 0, 0], "fill": None, "width": 2,
    })
    assert status == 200
    found = [d for d in drawings(server.base, doc) if close(d["rect"], (50, 130, 150, 170))]
    assert len(found) == 1 and found[0]["fill"] is None and close(found[0]["color"], (1, 0, 0))


def test_restyle_refuses_bad_values_without_touching_page(server, tmp_path):
    doc = doc_id_of(server.base, make_pdf(tmp_path / "shapes.pdf"))
    line = next(s for s in shapes_of(server.base, doc)["shapes"] if s["kind"] == "line")
    status, body = reshape(server.base, doc, {
        "kind": "line", "rect": line["rect"], "points": [[[50, 100], [250, 100]]],
        "paint": True, "stroke": [0, 0, 1], "width": 0,
    })
    assert status >= 400 and "shape_bad_request" in str(body)
    status, body = reshape(server.base, doc, {
        "kind": "line", "rect": line["rect"], "points": [[[50, 100], [250, 100]]],
        "paint": True, "stroke": None, "width": 2,
    })
    assert status >= 400 and "shape_bad_request" in str(body)
    found = [d for d in drawings(server.base, doc) if d["type"] == "s"]
    assert len(found) == 1 and close(found[0]["color"], (1, 0, 0)) and close(found[0]["rect"], (50, 100, 250, 100))


def test_full_page_clip_does_not_lock(server, tmp_path):
    src = make_pdf(tmp_path / "shapes.pdf")
    doc = pymupdf.open(src)
    page = doc[0]
    page.clean_contents()
    xref = page.get_contents()[0]
    data = doc.xref_stream(xref)
    doc.update_stream(xref, b"q 0 0 400 300 re W n\n" + data + b"\nQ")
    full = tmp_path / "full.pdf"
    doc.save(full)
    doc.close()
    doc_id = doc_id_of(server.base, full)
    body = shapes_of(server.base, doc_id)
    assert body["clipped"] is False
    assert any(s["kind"] == "line" for s in body["shapes"])


def test_axis_aligned_quad_fill_is_a_rect(server, tmp_path):
    path = tmp_path / "quad.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=300, height=200)
    shape = page.new_shape()
    shape.draw_polyline([(10, 10), (60, 10), (60, 40), (10, 40), (10, 10)])
    shape.finish(fill=(0, 0, 1), color=None)
    shape.commit()
    doc.save(path)
    doc.close()
    doc_id = doc_id_of(server.base, path)
    rect = next(s for s in shapes_of(server.base, doc_id)["shapes"] if s["kind"] == "rect")
    assert close(rect["rect"], (10, 10, 60, 40))
    status, _ = reshape(server.base, doc_id, {"kind": "rect", "rect": rect["rect"], "dest": [10, 10, 90, 40]})
    assert status == 200
    found = [d for d in drawings(server.base, doc_id) if d["fill"] is not None and close(d["fill"], (0, 0, 1))]
    assert len(found) == 1 and close(found[0]["rect"], (10, 10, 90, 40))


def test_form_clip_locks_only_clipped_drawings(server, tmp_path):
    src = pymupdf.open()
    sp = src.new_page(width=400, height=300)
    sp.draw_line((50, 100), (250, 100), color=(1, 0, 0), width=2)
    dst = pymupdf.open()
    dp = dst.new_page(width=400, height=300)
    dp.show_pdf_page(pymupdf.Rect(0, 0, 400, 300), src, 0, clip=pymupdf.Rect(0, 0, 160, 300))
    dp.draw_line((300, 50), (380, 50), color=(0, 0, 1), width=2)
    path = tmp_path / "form.pdf"
    dst.save(path)
    dst.close()
    doc = doc_id_of(server.base, path)
    body = shapes_of(server.base, doc)
    assert body["clipped"] is True
    assert [s["kind"] for s in body["shapes"]].count("line") == 1
    status, _ = reshape(server.base, doc, {"kind": "line", "rect": [170, 100, 370, 100], "points": [[[170, 100], [300, 120]]]})
    assert status >= 400


def test_rotated_page_locks_everything(server, tmp_path):
    doc_ = pymupdf.open()
    page = doc_.new_page(width=300, height=200)
    page.draw_line((50, 50), (200, 50), color=(1, 0, 0), width=2)
    page.set_rotation(90)
    path = tmp_path / "rotated.pdf"
    doc_.save(path)
    doc_.close()
    doc = doc_id_of(server.base, path)
    body = shapes_of(server.base, doc)
    assert body["clipped"] is True and all(s["kind"] == "other" for s in body["shapes"])
    status, _ = reshape(server.base, doc, {"kind": "line", "rect": [50, 50, 200, 50], "points": [[[50, 50], [200, 70]]]})
    assert status >= 400


def test_blend_mode_locks_drawing(server, tmp_path):
    doc_ = pymupdf.open()
    page = doc_.new_page(width=300, height=200)
    page.draw_line((50, 50), (200, 50), color=(1, 0, 0), width=2)
    gs = doc_.get_new_xref()
    doc_.update_object(gs, "<< /Type /ExtGState /BM /Multiply >>")
    doc_.xref_set_key(page.xref, "Resources", f"<< /ExtGState << /GS1 {gs} 0 R >> >>")
    content = page.get_contents()[0]
    doc_.update_stream(content, b"q /GS1 gs\n" + doc_.xref_stream(content) + b"\nQ")
    path = tmp_path / "blend.pdf"
    doc_.save(path)
    doc_.close()
    doc = doc_id_of(server.base, path)
    body = shapes_of(server.base, doc)
    assert body["clipped"] is True and all(s["kind"] == "other" for s in body["shapes"])


def white_pixels(page, clip):
    pix = page.get_pixmap(clip=clip)
    return sum(1 for i in range(0, len(pix.samples), pix.n) if pix.samples[i:i + 3] == b"\xff\xff\xff")


def test_stretch_keeps_text_on_top_of_bar(server, tmp_path):
    path = tmp_path / "bar.pdf"
    doc_ = pymupdf.open()
    page = doc_.new_page(width=300, height=200)
    page.draw_rect(pymupdf.Rect(50, 30, 150, 70), color=None, fill=(0, 0, 1))
    page.insert_text((60, 55), "HELLO", fontsize=14, color=(1, 1, 1))
    doc_.save(path)
    doc_.close()
    doc = doc_id_of(server.base, path)
    rect = next(s for s in shapes_of(server.base, doc)["shapes"] if s["kind"] == "rect")
    status, _ = reshape(server.base, doc, {"kind": "rect", "rect": rect["rect"], "dest": [50, 30, 200, 70]})
    assert status == 200
    out = saved_pdf(server.base, doc)[0]
    assert "HELLO" in out.get_text()
    assert white_pixels(out, pymupdf.Rect(55, 40, 110, 60)) > 0


def test_tiny_stretch_registers(server, tmp_path):
    doc = doc_id_of(server.base, make_pdf(tmp_path / "shapes.pdf"))
    line = next(s for s in shapes_of(server.base, doc)["shapes"] if s["kind"] == "line")
    status, _ = reshape(server.base, doc, {
        "kind": "line", "rect": line["rect"], "points": [[[50, 100], [250, 100.2]]],
    })
    assert status == 200
    found = [d for d in drawings(server.base, doc) if d["type"] == "s" and d["items"][0][0] == "l"]
    assert len(found) == 1 and abs((found[0]["rect"][3] - found[0]["rect"][1]) - 0.2) < 0.05


def test_scaled_dashed_line_keeps_width_and_dashes(server, tmp_path):
    path = tmp_path / "scaled.pdf"
    doc_ = pymupdf.open()
    page = doc_.new_page(width=300, height=200)
    page.clean_contents()
    xref = page.get_contents()[0]
    doc_.update_stream(xref, b"q 0.5 0 0 0.5 0 0 cm 4 w [6 3] 0 d 0 0 1 RG 20 40 m 200 40 l S Q\n")
    doc_.save(path)
    doc_.close()
    doc = doc_id_of(server.base, path)
    line = next(s for s in shapes_of(server.base, doc)["shapes"] if s["kind"] == "line")
    status, _ = reshape(server.base, doc, {
        "kind": "line", "rect": line["rect"], "points": [[line["points"][0], [150.0, 180.0]]],
    })
    assert status == 200
    found = [d for d in drawings(server.base, doc) if d["type"] == "s" and d["items"][0][0] == "l"]
    assert len(found) == 1
    assert abs(found[0]["width"] - 2) < 0.01 and found[0]["dashes"].startswith("[ 3 1.5 ]")
    assert close(found[0]["rect"], (10, 180, 150, 180))


def test_delete_rect_and_line_keeps_text(server, tmp_path):
    doc = doc_id_of(server.base, make_pdf(tmp_path / "shapes.pdf"))
    shapes = shapes_of(server.base, doc)["shapes"]
    rect = next(s for s in shapes if s["kind"] == "rect")
    status, _ = call(server.base, "POST", f"/api/docs/{doc}/ops", {
        "ops": [{"type": "delete_shape", "page": 0, "kind": "rect", "rect": rect["rect"]}],
    })
    assert status == 200
    assert not any(close(d["rect"], (50, 130, 150, 170)) for d in drawings(server.base, doc))
    line = next(s for s in shapes_of(server.base, doc)["shapes"] if s["kind"] == "line")
    status, _ = call(server.base, "POST", f"/api/docs/{doc}/ops", {
        "ops": [{"type": "delete_shape", "page": 0, "kind": "line", "rect": line["rect"]}],
    })
    assert status == 200
    assert not any(d["type"] == "s" and d["items"][0][0] == "l" for d in drawings(server.base, doc))
    assert "Keep" in word_text(saved_pdf(server.base, doc))


def test_add_shape_draws_rect_and_line(server, tmp_path):
    doc = doc_id_of(server.base, make_pdf(tmp_path / "shapes.pdf"))
    status, body = call(server.base, "POST", f"/api/docs/{doc}/ops", {"ops": [
        {"type": "add_shape", "page": 0, "kind": "rect", "dest": [60, 200, 160, 240],
         "stroke": [0, 0, 1], "fill": [1, 1, 0], "width": 1},
        {"type": "add_shape", "page": 0, "kind": "line", "points": [[[50, 260], [200, 260]]],
         "stroke": [0, 0, 0], "fill": None, "width": 3},
    ]})
    assert status == 200, body
    found = drawings(server.base, doc)
    assert any(d["fill"] is not None and close(d["fill"], (1, 1, 0)) and close(d["rect"], (60, 200, 160, 240))
               for d in found)
    line = [d for d in found if d["type"] == "s" and close(d["rect"], (50, 260, 200, 260))]
    assert line and abs(line[0]["width"] - 3) < 0.01


def test_crop_returns_png(server, tmp_path):
    doc = doc_id_of(server.base, make_pdf(tmp_path / "shapes.pdf"))
    status, png = call(server.base, "GET", f"/api/docs/{doc}/pages/0/crop?x0=40&y0=120&x1=160&y1=180")
    assert status == 200
    assert isinstance(png, bytes) and png[:4] == b"\x89PNG"
    status, _ = call(server.base, "GET", f"/api/docs/{doc}/pages/0/crop?x0=900&y0=900&x1=950&y1=950")
    assert status == 400


def test_paste_picture_adds_image_again(server, tmp_path):
    src = pymupdf.open()
    page = src.new_page(width=300, height=300)
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 8, 8), False)
    pix.set_rect(pix.irect, (255, 0, 0))
    page.insert_image(pymupdf.Rect(20, 20, 120, 120), pixmap=pix)
    path = tmp_path / "pic.pdf"
    src.save(path)
    src.close()
    doc = doc_id_of(server.base, path)
    xref = saved_pdf(server.base, doc)[0].get_images()[0][0]
    status, _ = call(server.base, "POST", f"/api/docs/{doc}/ops", {"ops": [
        {"type": "paste_picture", "page": 0, "xref": xref, "rect": [150, 150, 250, 250]},
    ]})
    assert status == 200
    assert len(saved_pdf(server.base, doc)[0].get_images()) == 2


GREEN, BLUE, YELLOW = (0, 1, 0), (0, 0, 1), (1, 1, 0)
NAMES = {GREEN: "green", BLUE: "blue", YELLOW: "yellow"}
STACK = {"green": (50, 130, 150, 170), "blue": (60, 140, 160, 180), "yellow": (70, 150, 170, 190)}


def make_stack(path):
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=300)
    page.insert_text((60, 220), "Keep me", fontsize=14)
    for color, box in ((GREEN, STACK["green"]), (BLUE, STACK["blue"]), (YELLOW, STACK["yellow"])):
        page.draw_rect(pymupdf.Rect(*box), color=None, fill=color)
    doc.save(path)
    doc.close()
    return path


def fill_order(base, doc):
    found = saved_pdf(base, doc)[0].get_drawings()
    return [NAMES[tuple(d["fill"])] for d in found if d["fill"] is not None and tuple(d["fill"]) in NAMES]


def layer(base, doc, name, z):
    return call(base, "POST", f"/api/docs/{doc}/ops", {"ops": [
        {"type": "set_shape_layer", "page": 0, "kind": "rect", "rect": list(STACK[name]), "z": z},
    ]})


def test_layer_top_and_bottom(server, tmp_path):
    doc = doc_id_of(server.base, make_stack(tmp_path / "stack.pdf"))
    assert fill_order(server.base, doc) == ["green", "blue", "yellow"]
    assert layer(server.base, doc, "green", "top")[0] == 200
    assert fill_order(server.base, doc) == ["blue", "yellow", "green"]
    assert layer(server.base, doc, "yellow", "bottom")[0] == 200
    assert fill_order(server.base, doc) == ["yellow", "blue", "green"]
    assert "Keep" in word_text(saved_pdf(server.base, doc))


def test_layer_up_and_down_one_step(server, tmp_path):
    doc = doc_id_of(server.base, make_stack(tmp_path / "stack.pdf"))
    assert layer(server.base, doc, "green", "up")[0] == 200
    assert fill_order(server.base, doc) == ["blue", "green", "yellow"]
    assert layer(server.base, doc, "yellow", "down")[0] == 200
    assert fill_order(server.base, doc) == ["blue", "yellow", "green"]
    assert layer(server.base, doc, "green", "up")[0] == 200
    assert fill_order(server.base, doc) == ["blue", "yellow", "green"]


def test_layer_keeps_text_and_color(server, tmp_path):
    doc = doc_id_of(server.base, make_stack(tmp_path / "stack.pdf"))
    assert layer(server.base, doc, "blue", "top")[0] == 200
    found = [d for d in saved_pdf(server.base, doc)[0].get_drawings() if d["fill"] is not None]
    blue = next(d for d in found if tuple(d["fill"]) == BLUE)
    assert close(blue["rect"], STACK["blue"]) and len(found) == 3
    assert "Keep" in word_text(saved_pdf(server.base, doc))


def add(base, doc, body):
    return call(base, "POST", f"/api/docs/{doc}/ops", {"ops": [{"type": "add_shape", "page": 0, **body}]})


def kind_rect(base, doc, kind):
    return next((s for s in shapes_of(base, doc)["shapes"] if s["kind"] == kind), None)


def test_add_arrow_ellipse_triangle_and_list_them(server, tmp_path):
    doc = doc_id_of(server.base, make_pdf(tmp_path / "shapes.pdf"))
    assert add(server.base, doc, {"kind": "ellipse", "dest": [200, 150, 260, 190], "stroke": [0, 0, 1], "fill": None, "width": 1})[0] == 200
    assert add(server.base, doc, {"kind": "triangle", "dest": [280, 150, 340, 190], "stroke": [0, 0, 0], "fill": [1, 1, 0], "width": 1})[0] == 200
    assert add(server.base, doc, {"kind": "arrow", "points": [[[60, 270], [200, 270]]], "stroke": [1, 0, 0], "fill": None, "width": 2})[0] == 200
    ell = kind_rect(server.base, doc, "ellipse")
    tri = kind_rect(server.base, doc, "triangle")
    arr = kind_rect(server.base, doc, "arrow")
    assert ell and close(ell["rect"], (200, 150, 260, 190))
    assert tri and close(tri["rect"], (280, 150, 340, 190))
    assert arr and arr["points"] == [[60.0, 270.0], [200.0, 270.0]]
    assert "Keep" in word_text(saved_pdf(server.base, doc))


def test_add_shape_rejects_bad_geometry(server, tmp_path):
    doc = doc_id_of(server.base, make_pdf(tmp_path / "shapes.pdf"))
    assert add(server.base, doc, {"kind": "arrow", "points": [[[60, 270], [60, 270]]], "stroke": [1, 0, 0], "width": 2})[0] == 400
    assert add(server.base, doc, {"kind": "ellipse", "dest": [200, 150, 260, 190], "stroke": None, "fill": None, "width": 1})[0] == 400
    assert add(server.base, doc, {"kind": "star", "dest": [200, 150, 260, 190], "stroke": [0, 0, 0], "width": 1})[0] == 400


def test_stretch_ellipse_triangle_and_arrow(server, tmp_path):
    doc = doc_id_of(server.base, make_pdf(tmp_path / "shapes.pdf"))
    add(server.base, doc, {"kind": "ellipse", "dest": [200, 150, 260, 190], "stroke": [0, 0, 1], "fill": None, "width": 1})
    add(server.base, doc, {"kind": "triangle", "dest": [280, 150, 340, 190], "stroke": [0, 0, 0], "fill": [1, 1, 0], "width": 1})
    add(server.base, doc, {"kind": "arrow", "points": [[[60, 270], [200, 270]]], "stroke": [1, 0, 0], "fill": None, "width": 2})

    ell = kind_rect(server.base, doc, "ellipse")
    assert reshape(server.base, doc, {"kind": "ellipse", "rect": ell["rect"], "dest": [200, 150, 320, 200]})[0] == 200
    ell = kind_rect(server.base, doc, "ellipse")
    assert close(ell["rect"], (200, 150, 320, 200))

    tri = kind_rect(server.base, doc, "triangle")
    assert reshape(server.base, doc, {"kind": "triangle", "rect": tri["rect"], "dest": [280, 150, 380, 200]})[0] == 200
    tri = kind_rect(server.base, doc, "triangle")
    assert tri and close(tri["rect"], (280, 150, 380, 200))

    arr = kind_rect(server.base, doc, "arrow")
    status, _ = call(server.base, "POST", f"/api/docs/{doc}/ops", {"ops": [
        {"type": "reshape_shape", "page": 0, "kind": "arrow", "rect": arr["rect"], "points": [[[60, 270], [240, 300]]]},
    ]})
    assert status == 200
    arr = kind_rect(server.base, doc, "arrow")
    assert arr and arr["points"] == [[60.0, 270.0], [240.0, 300.0]]


def test_layer_ellipse_to_front(server, tmp_path):
    doc = doc_id_of(server.base, make_pdf(tmp_path / "shapes.pdf"))
    add(server.base, doc, {"kind": "ellipse", "dest": [200, 150, 260, 190], "stroke": [0, 0, 1], "fill": None, "width": 1})
    ell = kind_rect(server.base, doc, "ellipse")
    status, _ = call(server.base, "POST", f"/api/docs/{doc}/ops", {"ops": [
        {"type": "set_shape_layer", "page": 0, "kind": "ellipse", "rect": ell["rect"], "z": "top"},
    ]})
    assert status == 200
    assert kind_rect(server.base, doc, "ellipse") is not None


def test_reshape_onto_same_spot_keeps_lines(server, tmp_path):
    doc = doc_id_of(server.base, make_pdf(tmp_path / "shapes.pdf"))
    call(server.base, "POST", f"/api/docs/{doc}/ops", {"ops": [
        {"type": "add_shape", "page": 0, "kind": "line", "points": [[[50, 260], [150, 260]]], "stroke": [0, 0, 0], "fill": None, "width": 2},
        {"type": "add_shape", "page": 0, "kind": "line", "points": [[[50, 280], [150, 280]]], "stroke": [0, 0, 0], "fill": None, "width": 2},
    ]})
    status, body = call(server.base, "POST", f"/api/docs/{doc}/ops", {"ops": [
        {"type": "reshape_shape", "page": 0, "kind": "line", "rect": [50, 280, 150, 280], "points": [[[50, 260], [150, 260]]]}]})
    assert status == 200, body
    lines = [s for s in shapes_of(server.base, doc)["shapes"] if s["kind"] == "line" and s["rect"][1] > 200]
    assert [s["rect"] for s in lines] == [[50.0, 260.0, 150.0, 260.0], [50.0, 260.0, 150.0, 260.0]]


def test_add_shape_on_blank_page(server, tmp_path):
    path = tmp_path / "blank.pdf"
    doc_ = pymupdf.open()
    doc_.new_page(width=300, height=200)
    doc_.save(path)
    doc_.close()
    doc = doc_id_of(server.base, path)
    status, body = call(server.base, "POST", f"/api/docs/{doc}/ops", {"ops": [
        {"type": "add_shape", "page": 0, "kind": "rect", "dest": [10, 10, 60, 40], "stroke": [0, 0, 0], "fill": None, "width": 1.5}]})
    assert status == 200, body
    assert [s["kind"] for s in shapes_of(server.base, doc)["shapes"]] == ["rect"]
