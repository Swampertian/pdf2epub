from PIL import Image

from pdf2epub import extraction
from pdf2epub.images import flatten_on_white, optimize_image
from pdf2epub.metadata import identifier_for_pdf

import io


def test_page_range():
    assert extraction.page_range(None, None) is None
    assert extraction.page_range(0, None, 10) is None
    assert extraction.page_range(None, 2) == [0, 1]
    assert extraction.page_range(3, 2) == [3, 4]
    assert extraction.page_range(3, None, 6) == [3, 4, 5]   # start alone: until the end
    assert extraction.page_range(3, None) is None            # page count unknown
    assert extraction.page_range(4, 10, 6) == [4, 5]         # clipped to the document
    assert extraction.page_range(7, None, 6) == []


def test_marker_config_only_non_defaults():
    assert extraction.marker_config() == {}
    assert extraction.marker_config([1], force_ocr=True, extract_images=False) == {
        "page_range": [1], "force_ocr": True, "extract_images": False}


def test_identifier_stable_per_content():
    a = identifier_for_pdf("ab" * 32)
    assert a == identifier_for_pdf("AB" * 32)
    assert a.startswith("urn:uuid:") and len(a) == len("urn:uuid:") + 36
    assert a != identifier_for_pdf("cd" * 32)


def _encode(img, fmt):
    out = io.BytesIO()
    img.save(out, fmt)
    return out.getvalue()


def test_png_keeps_transparency():
    img = Image.new("RGBA", (4, 4), (0, 0, 0, 0))
    with Image.open(io.BytesIO(optimize_image(_encode(img, "PNG"), "a.png"))) as result:
        assert result.mode == "RGBA" and result.getpixel((0, 0))[3] == 0


def test_flatten_on_white():
    img = Image.new("RGBA", (2, 2), (0, 0, 0, 0))
    assert flatten_on_white(img).getpixel((0, 0)) == (255, 255, 255)
    paletted = Image.new("P", (2, 2))
    assert flatten_on_white(paletted).mode == "RGB"
