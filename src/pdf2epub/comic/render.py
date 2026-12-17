"""Render PDF pages to PIL images with pypdfium2 (no marker, no GPU)."""
from collections.abc import Iterator
from pathlib import Path
from typing import Optional

from PIL import Image

from .devices import Device
from .image import is_spread

OVERSAMPLE = 1.3    # render above screen size so cropping margins does not blur the content
FULL_PAGE_IMAGE = 0.9   # an image covering this share of the page is a scan


def render_scale(page_width: float, page_height: float, device: Device, *,
                 split_spreads: bool, oversample: float = OVERSAMPLE) -> float:
    """pypdfium2 scale at which the page (or each half of a spread) covers the screen."""
    width = page_width / 2 if split_spreads and is_spread((page_width, page_height)) else page_width
    return min(device.width / width, device.height / page_height) * oversample


def scan_scale(page_width: float, page_height: float,
               images: list[tuple[tuple[float, float, float, float], tuple[int, int]]]) -> Optional[float]:
    """
    Render scale matching the pixels of a scanned page, or None if the page is not a scan.

    images holds (bounds in points, pixel size) of the page's image objects.
    Rendering a scan above its own resolution only interpolates, which hides
    detail from the enhancer and wastes memory.
    """
    for (left, bottom, right, top), (px_width, _) in images:
        width, height = right - left, top - bottom
        if width > 0 and width * height >= FULL_PAGE_IMAGE * page_width * page_height:
            return px_width / width
    return None


def _page_images(page) -> list[tuple[tuple[float, float, float, float], tuple[int, int]]]:
    import pypdfium2.raw as pdfium_c

    return [_image_geometry(obj) for obj in page.get_objects(filter=(pdfium_c.FPDF_PAGEOBJ_IMAGE,))]


def _image_geometry(image) -> tuple[tuple[float, float, float, float], tuple[int, int]]:
    """(bounds in points, pixel size) of a PdfImage.

    pypdfium2 4.x (pinned by marker-pdf 1.10) names these get_pos/get_size;
    5.x renamed them get_bounds/get_px_size.
    """
    if hasattr(image, "get_bounds"):
        return image.get_bounds(), image.get_px_size()
    return image.get_pos(), image.get_size()


def render_pages(pdf_path: Path, pages: Optional[list[int]], device: Device, *,
                 split_spreads: bool) -> Iterator[Image.Image]:
    """Yield each requested page (0-based indices; None for all) as an RGB image."""
    import pypdfium2

    pdf = pypdfium2.PdfDocument(str(pdf_path))
    try:
        for index in pages if pages is not None else range(len(pdf)):
            page = pdf[index]
            try:
                width, height = page.get_size()
                scale = render_scale(width, height, device, split_spreads=split_spreads)
                native = scan_scale(width, height, _page_images(page))
                if native is not None:
                    scale = min(scale, native)
                yield page.render(scale=scale).to_pil().convert("RGB")
            finally:
                page.close()
    finally:
        pdf.close()
