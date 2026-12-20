"""Burned-in image marks for the paged engine (utils/reports/stamp.py)."""
from __future__ import annotations

import io

import pytest
from PIL import Image

from utils.reports import stamp as ST

BLUE = (20, 40, 200)


def _img(w=800, h=600, fmt="PNG", mode="RGB", colour=BLUE, **save):
    im = Image.new(mode, (w, h), colour if mode != "RGBA" else colour + (128,))
    buf = io.BytesIO()
    im.save(buf, fmt, **save)
    return buf.getvalue()


def _open(data):
    im = Image.open(io.BytesIO(data))
    im.load()
    return im


def _is_white(px):
    return px[:3] == (255, 255, 255)


def _reddish(px):
    r, g, b = px[:3]
    return r > 120 and g < 90 and b < 90


# ── Anchor semantics (MarkedImage and its callers) ────────────────────

@pytest.mark.parametrize("anchors,expected", [
    (None, ["TOP_LEFT"]),
    ([], ["TOP_LEFT"]),
    (["CAPTION"], ["TOP_LEFT"]),
    (["CAPTION", "BOTTOM_RIGHT"], ["BOTTOM_RIGHT"]),
    (["TOP_RIGHT", "TOP_RIGHT", "BOGUS", "BOTTOM_LEFT"], ["TOP_RIGHT", "BOTTOM_LEFT"]),
])
def test_stamp_anchors(anchors, expected):
    assert ST.stamp_anchors(anchors) == expected


def test_marks_for():
    assert ST.marks_for("", ["TOP_LEFT"]) == {}
    assert ST.marks_for("(S)", ["CAPTION"]) == {"TOP_LEFT": "(S)"}
    assert ST.marks_for("(S)", ["TOP_LEFT", "BOTTOM_CENTER"]) == {"TOP_LEFT": "(S)", "BOTTOM_CENTER": "(S)"}


def test_caption_only_marks_fall_back_to_top_left_inside_stamp_image():
    _, _, plan = ST.plan_stamps(800, 600, {"CAPTION": "(S)"})
    assert [p.anchor for p in plan] == ["TOP_LEFT"]
    _, _, plan = ST.plan_stamps(800, 600, {"CAPTION": "(S)", "BOTTOM_RIGHT": "(S)"})
    assert [p.anchor for p in plan] == ["BOTTOM_RIGHT"]


@pytest.mark.parametrize("anchor", ST.OVERLAY_ANCHORS)
def test_each_anchor_lands_in_its_region(anchor):
    w, h = 800, 600
    out = _open(ST.stamp_image(_img(w, h), {anchor: "(S//NF)"}))
    assert out.size == (w, h) and out.format == "PNG"
    (_, _), _, [p] = ST.plan_stamps(w, h, {anchor: "(S//NF)"})
    x0, y0, x1, y1 = p.box
    vert, horiz = anchor.split("_")
    assert (y0 < h / 4) if vert == "TOP" else (y1 > 3 * h / 4)
    cx = (x0 + x1) / 2
    assert {"LEFT": cx < w / 3, "CENTER": abs(cx - w / 2) < 2, "RIGHT": cx > 2 * w / 3}[horiz]
    assert x0 > 0 and y0 > 0 and x1 < w and y1 < h         # inset from the edge
    # The pad is white, the mark is red ink on it, and the opposite corner is untouched.
    assert _is_white(out.getpixel((x0 + 1, y0 + 1)))
    region = out.crop(p.box)
    assert any(_reddish(px) for px in region.getdata())
    far = (w - 5 if horiz == "LEFT" else 5, h - 5 if vert == "TOP" else 5)
    assert out.getpixel(far)[:3] == BLUE


def test_label_scales_with_image_width():
    sizes = [ST.plan_stamps(w, w, {"TOP_LEFT": "(S)"})[2][0].size for w in (300, 1000, 2000, 8000)]
    assert sizes == sorted(sizes) and sizes[0] == ST.MIN_SIZE and sizes[-1] == ST.MAX_SIZE
    assert sizes[2] == 30


def test_long_labels_shrink_to_fit_and_are_never_cut():
    label = "TOP SECRET//SI-G/TK//ORCON/NOFORN//REL TO USA, FVEY" * 3     # ~150 characters
    (cw, ch), off, plan = ST.plan_stamps(1000, 400, {"TOP_LEFT": label, "BOTTOM_RIGHT": label})
    assert (cw, ch) == (1000, 400) and off == (0, 0)
    for p in plan:
        assert p.text == label
        assert ST.MIN_SIZE <= p.size < round(1000 * ST.WIDTH_RATIO)
        assert 0 <= p.box[0] and p.box[2] <= 1000 and 0 <= p.box[1] and p.box[3] <= 400


def test_a_label_wider_than_the_image_at_the_minimum_gets_white_bands():
    label = "TOP SECRET//SI-G/TK//ORCON/NOFORN"
    (cw, ch), (ox, oy), plan = ST.plan_stamps(120, 300, {"TOP_CENTER": label})
    assert cw > 120 and ch > 300 and oy > 0
    assert plan[0].box[2] <= cw and plan[0].box[3] <= oy        # label in the top band, off the picture
    src = Image.new("RGB", (120, 300), BLUE)
    buf = io.BytesIO()
    src.save(buf, "PNG")
    out = _open(ST.stamp_image(buf.getvalue(), {"TOP_CENTER": label}))
    assert out.size == (cw, ch)
    assert out.crop((ox, oy, ox + 120, oy + 300)).getcolors() == [(120 * 300, BLUE)]   # picture intact


@pytest.mark.parametrize("size", [(1, 1), (24, 24), (10, 400), (400, 10)])
def test_tiny_images_get_a_whole_mark(size):
    out = _open(ST.stamp_image(_img(*size), {"TOP_LEFT": "(S//NF)", "BOTTOM_RIGHT": "(S//NF)"}))
    assert out.width >= size[0] and out.height >= size[1]
    (cw, ch), _, plan = ST.plan_stamps(*size, {"TOP_LEFT": "(S//NF)", "BOTTOM_RIGHT": "(S//NF)"})
    assert out.size == (cw, ch) and len(plan) == 2
    for p in plan:
        assert p.box[0] >= 0 and p.box[1] >= 0 and p.box[2] <= cw and p.box[3] <= ch


# ── Formats and safety ────────────────────────────────────────────────

def test_jpeg_stays_jpeg_png_stays_png_and_alpha_survives():
    out = _open(ST.stamp_image(_img(fmt="JPEG", quality=95), {"TOP_LEFT": "(S)"}))
    assert out.format == "JPEG" and out.mode == "RGB"
    out = _open(ST.stamp_image(_img(mode="RGBA"), {"TOP_LEFT": "(S)"}))
    assert out.format == "PNG" and out.mode == "RGBA"
    assert out.getpixel((700, 500)) == BLUE + (128,)


def test_gif_and_bmp_become_png_and_webp_stays_webp():
    assert _open(ST.stamp_image(_img(fmt="GIF"), {"TOP_LEFT": "(S)"})).format == "PNG"
    assert _open(ST.stamp_image(_img(fmt="BMP"), {"TOP_LEFT": "(S)"})).format == "PNG"
    assert _open(ST.stamp_image(_img(fmt="WEBP"), {"TOP_LEFT": "(S)"})).format == "WEBP"


def test_palette_and_greyscale_images_get_a_coloured_mark():
    for mode in ("P", "L"):
        im = Image.new(mode, (400, 300), 30)
        buf = io.BytesIO()
        im.save(buf, "PNG")
        out = _open(ST.stamp_image(buf.getvalue(), {"TOP_LEFT": "(S)"}))
        _, _, [p] = ST.plan_stamps(400, 300, {"TOP_LEFT": "(S)"})
        assert any(_reddish(px) for px in out.convert("RGB").crop(p.box).getdata()), mode


def test_exif_rotation_is_applied_so_the_mark_is_where_the_reader_sees_it():
    im = Image.new("RGB", (600, 300), BLUE)
    exif = Image.Exif()
    exif[0x0112] = 6                                   # rotate 90 CW on display
    buf = io.BytesIO()
    im.save(buf, "JPEG", exif=exif.tobytes())
    out = _open(ST.stamp_image(buf.getvalue(), {"TOP_LEFT": "(S)"}))
    assert out.size == (300, 600)
    assert out.getexif().get(0x0112) in (None, 1)


def test_colour_is_used_and_invalid_colours_fall_back():
    data = _img()
    green = _open(ST.stamp_image(data, {"TOP_LEFT": "(S)"}, color="#00ff00"))
    _, _, [p] = ST.plan_stamps(800, 600, {"TOP_LEFT": "(S)"})
    assert any(px[1] > 200 and px[0] < 60 for px in green.crop(p.box).getdata())
    bad = _open(ST.stamp_image(data, {"TOP_LEFT": "(S)"}, color="red; x"))
    assert any(_reddish(px) for px in bad.crop(p.box).getdata())


def test_no_marks_returns_the_input_unchanged():
    data = _img()
    assert ST.stamp_image(data, {}) == data
    assert ST.stamp_image(data, None) == data
    assert ST.stamp_image(data, {"TOP_LEFT": "  "}) == data


def test_multiline_marks_are_flattened():
    _, _, [p] = ST.plan_stamps(800, 600, {"TOP_LEFT": "(S)\n//NF\r"})
    assert p.text == "(S) //NF"


def test_huge_images_are_refused_before_decoding():
    big = Image.new("1", (8000, 5001))                 # 40.008 MP, compresses to a few KB
    buf = io.BytesIO()
    big.save(buf, "PNG")
    with pytest.raises(ST.StampError, match="40 MP"):
        ST.stamp_image(buf.getvalue(), {"TOP_LEFT": "(S)"})
    with pytest.raises(ST.StampError):
        ST.stamp_image(_img(400, 300), {"TOP_LEFT": "(S)"}, max_pixels=100_000)


@pytest.mark.parametrize("data", [b"", b"not an image", b"<svg xmlns='http://www.w3.org/2000/svg'/>",
                                  b"\x89PNG\r\n\x1a\n" + b"\x00" * 20, None])
def test_unreadable_input_raises_stamp_error(data):
    with pytest.raises(ST.StampError):
        ST.stamp_image(data, {"TOP_LEFT": "(S)"})


def test_unsupported_formats_are_refused():
    buf = io.BytesIO()
    Image.new("RGB", (50, 50)).save(buf, "TIFF")
    with pytest.raises(ST.StampError, match="unsupported"):
        ST.stamp_image(buf.getvalue(), {"TOP_LEFT": "(S)"})


def test_output_is_deterministic():
    data = _img()
    marks = {"TOP_LEFT": "(S//NF)", "BOTTOM_RIGHT": "(S//NF)"}
    assert ST.stamp_image(data, marks) == ST.stamp_image(data, dict(reversed(list(marks.items()))))
