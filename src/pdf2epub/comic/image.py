"""
Page image processing for comics: pure Pillow transforms, no file I/O.

Pipeline per rendered page: split double-page spreads, crop the blank margins,
stretch the contrast, fit the page to the e-reader screen and encode it.
"""
import io
from dataclasses import dataclass
from typing import Optional, Protocol

from PIL import Image, ImageChops, ImageOps, ImageStat

from .devices import DEFAULT_DEVICE, Device, get_device

SPREAD_RATIO = 1.2          # width / height above this is a double page
ANALYSIS_SIZE = 512         # longest side of the thumbnail used to find margins
CROP_TOLERANCE = 24         # gray levels a pixel must differ from the background
MIN_CONTENT_RUN = 3         # thumbnail pixels a row/column needs to count (dust is ignored)
CROP_PADDING = 0.01         # safety margin kept around the content, of the page size
MIN_CONTENT_AREA = 0.10     # crops that keep less than this of the page are ignored
LINE_ART_SHARE = 0.97       # share of near-black/white pixels to store as PNG
JPEG_QUALITY = 85


@dataclass(frozen=True)
class ComicOptions:
    device: Device = get_device(DEFAULT_DEVICE)
    rtl: bool = True
    split_spreads: bool = True
    crop: bool = True
    color: bool = False


class PageEnhancer(Protocol):
    """Clean-up step that returns the image fitted inside max_size (see comic.enhance)."""

    def enhance(self, img: Image.Image, max_size: tuple[int, int]) -> Image.Image: ...


@dataclass(frozen=True)
class PageImage:
    extension: str      # "jpg" or "png"
    data: bytes
    width: int
    height: int


def is_spread(size: tuple[int, int]) -> bool:
    width, height = size
    return width > height * SPREAD_RATIO


def split_spread(img: Image.Image, rtl: bool) -> list[Image.Image]:
    """The two halves of a double page in reading order (right half first when rtl)."""
    middle = img.width // 2
    left = img.crop((0, 0, middle, img.height))
    right = img.crop((middle, 0, img.width, img.height))
    return [right, left] if rtl else [left, right]


def _thumbnail(img: Image.Image) -> tuple[Image.Image, float]:
    """Small copy for analysis and the factor to scale its coordinates back."""
    factor = max(1.0, max(img.size) / ANALYSIS_SIZE)
    size = (max(1, round(img.width / factor)), max(1, round(img.height / factor)))
    return img.resize(size, Image.Resampling.BOX), factor


def detect_background(gray: Image.Image) -> int:
    """255 for pages with a light border, 0 for pages with a dark one."""
    small, _ = _thumbnail(gray)
    width, height = small.size
    edge = max(1, min(width, height) // 20)
    strips = (
        small.crop((0, 0, width, edge)), small.crop((0, height - edge, width, height)),
        small.crop((0, 0, edge, height)), small.crop((width - edge, 0, width, height)),
    )
    mean = sum(ImageStat.Stat(strip).mean[0] for strip in strips) / len(strips)
    return 255 if mean >= 128 else 0


def _occupied_span(mask: Image.Image, axis: int) -> tuple[int, int] | None:
    """First and last row (axis 1) or column (axis 0) holding at least MIN_CONTENT_RUN marked pixels."""
    width, height = mask.size
    length = height if axis == 0 else width
    profile = mask.resize((width, 1) if axis == 0 else (1, height), Image.Resampling.BOX)
    threshold = 255 * (MIN_CONTENT_RUN - 0.5) / length
    box = profile.point(lambda value: 255 if value > threshold else 0).getbbox()
    if box is None:
        return None
    return (box[0], box[2]) if axis == 0 else (box[1], box[3])


def content_box(gray: Image.Image, background: int) -> tuple[int, int, int, int] | None:
    """Bounding box of everything that differs from the background, or None for a blank page."""
    small, factor = _thumbnail(gray)
    diff = ImageChops.difference(small, Image.new("L", small.size, background))
    mask = diff.point(lambda value: 255 if value > CROP_TOLERANCE else 0)
    columns, rows = _occupied_span(mask, 0), _occupied_span(mask, 1)
    if columns is None or rows is None:
        return None
    pad = CROP_PADDING * max(gray.size)
    return (
        max(0, int(columns[0] * factor - pad)), max(0, int(rows[0] * factor - pad)),
        min(gray.width, int(columns[1] * factor + pad) + 1), min(gray.height, int(rows[1] * factor + pad) + 1),
    )


def crop_margins(img: Image.Image, gray: Image.Image, background: int) -> Image.Image:
    """Crop the blank margins; blank pages and implausibly small crops are left alone."""
    box = content_box(gray, background)
    if box is None:
        return img
    area = (box[2] - box[0]) * (box[3] - box[1])
    if area < MIN_CONTENT_AREA * img.width * img.height:
        return img
    return img.crop(box)


def fit_to_screen(img: Image.Image, device: Device, background: int) -> Image.Image:
    """Scale to fit the screen, keeping the aspect ratio, centred on a background-coloured canvas."""
    scale = min(device.width / img.width, device.height / img.height)
    size = (max(1, round(img.width * scale)), max(1, round(img.height * scale)))
    resized = img.resize(size, Image.Resampling.LANCZOS)
    fill = background if img.mode == "L" else (background,) * 3
    canvas = Image.new(img.mode, (device.width, device.height), fill)
    canvas.paste(resized, ((device.width - size[0]) // 2, (device.height - size[1]) // 2))
    return canvas


def is_line_art(gray: Image.Image) -> bool:
    """True for (nearly) bilevel pages, which compress far better as PNG than JPEG."""
    histogram = gray.histogram()
    extremes = sum(histogram[:32]) + sum(histogram[224:])
    return extremes >= LINE_ART_SHARE * sum(histogram)


def encode_page(img: Image.Image) -> PageImage:
    out = io.BytesIO()
    if img.mode == "L" and is_line_art(img):
        img.save(out, "PNG", optimize=True)
        extension = "png"
    else:
        img.save(out, "JPEG", quality=JPEG_QUALITY, optimize=True)
        extension = "jpg"
    return PageImage(extension, out.getvalue(), *img.size)


def process_page(page: Image.Image, options: ComicOptions,
                 enhancer: Optional[PageEnhancer] = None) -> list[PageImage]:
    """One rendered PDF page -> one screen-sized image, or two for a double page."""
    parts = split_spread(page, options.rtl) if options.split_spreads and is_spread(page.size) else [page]
    return [_process_part(part, options, enhancer) for part in parts]


def _process_part(part: Image.Image, options: ComicOptions, enhancer: Optional[PageEnhancer]) -> PageImage:
    gray = part.convert("L")
    background = detect_background(gray)
    img = part.convert("RGB") if options.color else gray
    if options.crop:
        img = crop_margins(img, gray, background)
    if enhancer is not None:
        img = enhancer.enhance(img, (options.device.width, options.device.height))
    if not options.color:
        img = ImageOps.autocontrast(img, cutoff=0.5)
    return encode_page(fit_to_screen(img, options.device, background))
