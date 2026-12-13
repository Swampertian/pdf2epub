"""Fixed-layout EPUB 3 for comics: one full-screen image per page."""
from datetime import datetime
from typing import Optional
from xml.dom import minidom
from xml.sax.saxutils import escape

from .. import epub_xml
from ..metadata import BookDescription
from .devices import Device
from .image import PageImage

TITLE_PAGE_LABEL = "Start"


def page_name(index: int) -> str:
    return f"page-{index:05d}"


def page_xhtml(image_href: str, title: str, device: Device, lang: str) -> str:
    """One page: the image fills the viewport, which has the size of the screen."""
    lang = epub_xml.attr(lang)
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="{lang}" lang="{lang}">
<head>
<meta http-equiv="default-style" content="text/html; charset=utf-8"/>
<meta name="viewport" content="width={device.width}, height={device.height}"/>
<title>{escape(title)}</title>
<style type="text/css">
html, body {{ margin: 0; padding: 0; width: 100%; height: 100%; }}
img {{ display: block; width: 100%; height: 100%; }}
</style>
</head>
<body>
<img src="{epub_xml.attr(image_href)}" alt=""/>
</body>
</html>"""


def comic_opf(description: BookDescription, pages: list[PageImage], device: Device, rtl: bool,
              modified: Optional[datetime] = None) -> str:
    """package.opf with pre-paginated rendition metadata and the reading direction."""
    doc = minidom.Document()
    package = epub_xml.element(doc, "package", {
        "xmlns": "http://www.idpf.org/2007/opf", "version": "3.0",
        "xml:lang": description.language, "unique-identifier": "pub-id",
    })
    metadata = epub_xml.opf_metadata(doc, description, modified)
    for property_name, value in (("rendition:layout", "pre-paginated"), ("rendition:orientation", "portrait"),
                                 ("rendition:spread", "none")):
        metadata.appendChild(epub_xml.element(doc, "meta", {"property": property_name}, value))
    for name, content in (("fixed-layout", "true"), ("book-type", "comic"),
                          ("original-resolution", f"{device.width}x{device.height}"),
                          ("primary-writing-mode", "horizontal-rl" if rtl else "horizontal-lr"),
                          ("cover", "image-00000")):
        metadata.appendChild(epub_xml.element(doc, "meta", {"name": name, "content": content}))

    manifest = doc.createElement("manifest")
    manifest.appendChild(epub_xml.element(doc, "item", {
        "id": "toc", "properties": "nav", "href": "TOC.xhtml", "media-type": "application/xhtml+xml"}))
    manifest.appendChild(epub_xml.element(doc, "item", {
        "id": "ncx", "href": "toc.ncx", "media-type": "application/x-dtbncx+xml"}))
    spine = epub_xml.element(doc, "spine", {
        "toc": "ncx", "page-progression-direction": "rtl" if rtl else "ltr"})
    for index, page in enumerate(pages):
        name = page_name(index)
        manifest.appendChild(epub_xml.element(doc, "item", {
            "id": name, "href": f"{name}.xhtml", "media-type": "application/xhtml+xml"}))
        image = {"id": f"image-{index:05d}", "href": f"images/{name}.{page.extension}",
                 "media-type": epub_xml.MEDIA_TYPES[f".{page.extension}"]}
        if index == 0:
            image["properties"] = "cover-image"
        manifest.appendChild(epub_xml.element(doc, "item", image))
        spine.appendChild(epub_xml.element(doc, "itemref", {"idref": name}))

    for part in (metadata, manifest, spine):
        package.appendChild(part)
    doc.appendChild(package)
    return doc.toprettyxml()


def assemble_comic_epub(description: BookDescription, pages: list[PageImage], device: Device, *,
                        rtl: bool = True, modified: Optional[datetime] = None) -> list[tuple[str, bytes]]:
    """The (path, content) entries of the comic EPUB, mimetype first."""
    if not pages:
        raise ValueError("A comic EPUB needs at least one page")
    lang = description.language
    toc = [epub_xml.TocEntry(TITLE_PAGE_LABEL, f"{page_name(0)}.xhtml")]
    entries: list[tuple[str, bytes]] = [
        ("mimetype", b"application/epub+zip"),
        ("META-INF/container.xml", epub_xml.container_xml().encode()),
        ("OPS/package.opf", comic_opf(description, pages, device, rtl, modified).encode()),
        ("OPS/TOC.xhtml", epub_xml.nav_xhtml([], toc, lang).encode()),
        ("OPS/toc.ncx", epub_xml.ncx(toc, description.identifier, description.title, lang).encode()),
    ]
    for index, page in enumerate(pages):
        name = page_name(index)
        image_href = f"images/{name}.{page.extension}"
        entries.append((f"OPS/{name}.xhtml", page_xhtml(image_href, f"{index + 1}", device, lang).encode()))
        entries.append((f"OPS/{image_href}", page.data))
    return entries
