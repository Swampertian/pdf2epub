import io
import zipfile
from xml.etree import ElementTree as ET

import pytest
from PIL import Image, ImageDraw

from pdf2epub import cli
from pdf2epub.comic import convert, devices, image, package, render
from pdf2epub.metadata import BookDescription

TINY = devices.Device("tiny", 200, 300)
OPTIONS = image.ComicOptions(device=TINY)


def page_with_margins(size=(600, 900), box=(150, 200, 450, 700), background=255, ink=0):
    img = Image.new("L", size, background)
    ImageDraw.Draw(img).rectangle(box, fill=ink)
    return img


def write_pdf(path, pages):
    first, *rest = pages
    first.convert("RGB").save(path, "PDF", save_all=True, append_images=[p.convert("RGB") for p in rest])


def decode(page):
    return Image.open(io.BytesIO(page.data))


def test_get_device_rejects_unknown_profile():
    assert devices.get_device("kindle-oasis").width == 1264
    with pytest.raises(ValueError, match="Unknown device profile"):
        devices.get_device("nope")


def test_split_spread_follows_reading_direction():
    spread = Image.new("L", (400, 200), 255)
    ImageDraw.Draw(spread).rectangle((0, 0, 99, 199), fill=0)  # dark left half
    right_first = image.split_spread(spread, rtl=True)
    left_first = image.split_spread(spread, rtl=False)
    assert [half.size for half in right_first] == [(200, 200), (200, 200)]
    assert right_first[0].getpixel((50, 50)) == 255 and right_first[1].getpixel((50, 50)) == 0
    assert left_first[0].getpixel((50, 50)) == 0


def test_is_spread_needs_clearly_landscape_page():
    assert image.is_spread((1000, 700))
    assert not image.is_spread((700, 1000))
    assert not image.is_spread((1100, 1000))


def test_crop_margins_keeps_content_with_padding():
    page = page_with_margins()
    cropped = image.crop_margins(page, page, 255)
    assert 300 <= cropped.width < 340 and 500 <= cropped.height < 540


def test_crop_margins_handles_dark_background_and_blank_pages():
    dark = page_with_margins(background=0, ink=255)
    assert image.detect_background(dark) == 0
    assert image.crop_margins(dark, dark, 0).width < 340
    blank = Image.new("L", (600, 900), 255)
    assert image.crop_margins(blank, blank, 255).size == blank.size


def test_crop_ignores_dust_specks():
    page = page_with_margins()
    page.putpixel((5, 5), 0)
    page.putpixel((590, 890), 0)
    assert image.crop_margins(page, page, 255).width < 340


def test_fit_to_screen_pads_to_exact_device_size():
    fitted = image.fit_to_screen(Image.new("L", (100, 100), 0), TINY, 255)
    assert fitted.size == (200, 300)
    assert fitted.getpixel((100, 5)) == 255 and fitted.getpixel((100, 150)) == 0


def test_process_page_splits_spread_and_sizes_every_page_to_the_screen():
    spread = Image.new("L", (1200, 600), 255)
    ImageDraw.Draw(spread).rectangle((100, 100, 500, 500), fill=0)
    pages = image.process_page(spread.convert("RGB"), OPTIONS)
    assert len(pages) == 2
    assert all((p.width, p.height) == (200, 300) for p in pages)
    assert len(image.process_page(spread.convert("RGB"), image.ComicOptions(device=TINY, split_spreads=False))) == 1


def test_line_art_is_stored_as_png_and_photos_as_jpeg():
    line_art = image.encode_page(page_with_margins())
    assert line_art.extension == "png"
    gradient = Image.linear_gradient("L").resize((200, 300))
    assert image.encode_page(gradient).extension == "jpg"


def test_color_option_keeps_color():
    page = Image.new("RGB", (600, 900), (255, 255, 255))
    ImageDraw.Draw(page).rectangle((150, 200, 450, 700), fill=(200, 30, 30))
    gray, color = (decode(image.process_page(page, image.ComicOptions(device=TINY, color=c))[0]) for c in (False, True))
    assert gray.mode == "L" and color.mode == "RGB"


def test_render_scale_fits_page_or_half_spread():
    portrait = render.render_scale(100, 200, TINY, split_spreads=True, oversample=1)
    assert portrait == pytest.approx(1.5)
    spread = render.render_scale(400, 200, TINY, split_spreads=True, oversample=1)
    unsplit = render.render_scale(400, 200, TINY, split_spreads=False, oversample=1)
    assert spread == pytest.approx(1.0) and unsplit == pytest.approx(0.5)


def comic_description():
    return BookDescription(metadata={"dc:title": "Vol 1", "dc:identifier": "urn:uuid:x", "dc:language": "ja"})


def test_comic_epub_is_pre_paginated_with_requested_direction():
    pages = image.process_page(page_with_margins().convert("RGB"), OPTIONS) * 3
    entries = dict(package.assemble_comic_epub(comic_description(), pages, TINY, rtl=True))
    assert list(entries)[0] == "mimetype"
    opf = ET.fromstring(entries["OPS/package.opf"])
    ns = {"o": "http://www.idpf.org/2007/opf"}
    assert opf.find("o:spine", ns).get("page-progression-direction") == "rtl"
    metas = {m.get("property"): m.text for m in opf.findall("o:metadata/o:meta", ns) if m.get("property")}
    assert metas["rendition:layout"] == "pre-paginated"
    assert len(opf.findall("o:spine/o:itemref", ns)) == 3
    cover = [i for i in opf.findall("o:manifest/o:item", ns) if i.get("properties") == "cover-image"]
    assert [c.get("href") for c in cover] == ["images/page-00000.png"]
    page = entries["OPS/page-00000.xhtml"].decode()
    assert 'content="width=200, height=300"' in page
    ET.fromstring(entries["OPS/page-00001.xhtml"])
    ET.fromstring(entries["OPS/TOC.xhtml"])
    ET.fromstring(entries["OPS/toc.ncx"])
    ltr = dict(package.assemble_comic_epub(comic_description(), pages, TINY, rtl=False))
    assert 'page-progression-direction="ltr"' in ltr["OPS/package.opf"].decode()


def test_comic_epub_requires_pages():
    with pytest.raises(ValueError):
        package.assemble_comic_epub(comic_description(), [], TINY)


def test_convert_comic_end_to_end(tmp_path):
    pdf = tmp_path / "manga.pdf"
    write_pdf(pdf, [page_with_margins(), Image.new("L", (900, 450), 255), page_with_margins()])
    out = convert.convert_comic(pdf, tmp_path / "out", OPTIONS)
    with zipfile.ZipFile(out) as archive:
        names = archive.namelist()
        assert names[0] == "mimetype" and archive.getinfo("mimetype").compress_type == zipfile.ZIP_STORED
        assert sum(n.startswith("OPS/images/") for n in names) == 4  # the spread became two pages
        opf = archive.read("OPS/package.opf").decode()
    assert 'page-progression-direction="rtl"' in opf and "<dc:language>ja</dc:language>" in opf
    assert (tmp_path / "out" / "description.json").exists()


def test_convert_comic_page_range_and_language(tmp_path):
    pdf = tmp_path / "book.pdf"
    write_pdf(pdf, [page_with_margins()] * 3)
    out = convert.convert_comic(pdf, tmp_path / "out", image.ComicOptions(device=TINY, rtl=False),
                                pages=[1], language="pt-BR")
    with zipfile.ZipFile(out) as archive:
        opf = archive.read("OPS/package.opf").decode()
    assert opf.count("<itemref") == 1 and "<dc:language>pt-BR</dc:language>" in opf


def test_comic_cli_flags_build_options():
    args = cli.parse_args(["--comic", "--profile", "kobo-libra", "--direction", "ltr",
                           "--no-crop", "--no-split-spreads", "--color", "in.pdf"])
    options = cli.comic_options(args)
    assert (options.device.name, options.rtl, options.crop, options.split_spreads, options.color) == (
        "kobo-libra", False, False, False, True)
    defaults = cli.comic_options(cli.parse_args(["--comic", "in.pdf"]))
    assert defaults.device.name == devices.DEFAULT_DEVICE and defaults.rtl and defaults.crop
