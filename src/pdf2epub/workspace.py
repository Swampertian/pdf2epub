"""
File I/O for the intermediate workspace: one directory per book holding the
markdown, marker metadata, images/, optional css/ and description.json.
"""
import hashlib
import io
import json
import logging
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from itertools import count
from pathlib import Path, PureWindowsPath
from typing import Any, BinaryIO

from PIL import Image

from .extraction import Extraction

log = logging.getLogger(__name__)

IMAGES_DIR = "images"
CSS_DIR = "css"
DESCRIPTION_FILE = "description.json"
SOURCE_FILE = ".source-pdf"
IMAGE_EXTENSIONS = ("gif", "jpg", "jpeg", "png")
COVER_IMAGE = "cover.jpg"
COVER_JPEG_QUALITY = 90


class InputError(Exception):
    """Raised for invalid user-supplied input paths."""


def default_output_dir(pdf_path: Path) -> Path:
    """Directory named after the PDF, next to it."""
    return pdf_path.parent / pdf_path.stem


def reserve_directory(preferred: Path, pdf_path: Path) -> Path:
    """Reserve a new directory without modifying any existing conversion."""
    preferred.parent.mkdir(parents=True, exist_ok=True)
    for number in count(1):
        candidate = preferred if number == 1 else preferred.with_name(f"{preferred.name}-{number}")
        try:
            candidate.mkdir()
        except FileExistsError:
            continue
        (candidate / SOURCE_FILE).write_text(str(pdf_path.resolve()), encoding="utf-8")
        return candidate


def existing_markdown_directory(preferred: Path, pdf_path: Path) -> Path:
    """Find the latest extracted workspace for this PDF, including legacy layouts."""
    source = str(pdf_path.resolve())
    prefix = f"{preferred.name}-"
    matches: list[tuple[int, Path]] = []
    legacy = None
    if preferred.parent.is_dir():
        root = preferred.parent.resolve()
        for candidate in preferred.parent.iterdir():
            suffix = candidate.name.removeprefix(prefix)
            if candidate.name == preferred.name:
                number = 1
            elif candidate.name.startswith(prefix) and suffix.isascii() and suffix.isdecimal():
                number = int(suffix)
            else:
                continue
            if not candidate.is_dir() or candidate.resolve() != root / candidate.name:
                continue
            marker = member_path(candidate, SOURCE_FILE)
            if marker.is_file():
                if marker.read_text(encoding="utf-8") == source and markdown_files(candidate):
                    matches.append((number, candidate))
            elif candidate.name == preferred.name and markdown_files(candidate):
                legacy = candidate
    if matches:
        return max(matches)[1]
    if legacy is not None:
        return legacy
    raise FileNotFoundError(f"Markdown directory not found for {pdf_path} in {preferred.parent}")


def member_path(directory: Path, name: str) -> Path:
    """Resolve a workspace-relative reference without allowing it to escape."""
    relative = Path(name)
    windows = PureWindowsPath(name)
    if (not relative.parts or relative.is_absolute() or windows.anchor
            or ".." in relative.parts or "\\" in name or ":" in name):
        raise ValueError(f"Invalid workspace path: {name!r}")
    path = directory / relative
    if not path.resolve().is_relative_to(directory.resolve()):
        raise ValueError(f"Workspace path points outside its directory: {name!r}")
    return path


@contextmanager
def atomic_output(path: Path) -> Iterator[BinaryIO]:
    """Publish a complete file in one operation, keeping the old file on error."""
    stream = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    temporary_path = Path(stream.name)
    try:
        with stream:
            yield stream
        temporary_path.replace(path)
    finally:
        temporary_path.unlink(missing_ok=True)


def find_pdfs(input_path: Path) -> list[Path]:
    """All PDFs in a directory, or the single given PDF file."""
    if input_path.is_dir():
        pdfs = sorted(input_path.glob("*.pdf"))
        if not pdfs:
            raise InputError(f"No PDF files found in directory: {input_path}")
        return pdfs
    if not input_path.is_file():
        raise InputError(f"Input file does not exist: {input_path}")
    if input_path.suffix.lower() != ".pdf":
        raise InputError(f"Input file must be a PDF: {input_path}")
    return [input_path]


def _to_pil(image_data: Any) -> Image.Image:
    """Accept the image representations marker may return."""
    if isinstance(image_data, Image.Image):
        return image_data
    if isinstance(image_data, bytes):
        return Image.open(io.BytesIO(image_data))
    if isinstance(image_data, str) and Path(image_data).exists():
        return Image.open(image_data)
    raise TypeError(f"unsupported image data: {type(image_data).__name__}")


def save_images(images: dict[str, Any], image_dir: Path) -> int:
    """Save marker images under their original names. Returns the count saved."""
    if not images:
        return 0
    image_dir.mkdir(parents=True, exist_ok=True)
    saved = 0
    for filename, image_data in images.items():
        if not image_data:
            continue
        try:
            _to_pil(image_data).save(member_path(image_dir, filename))
            saved += 1
        except Exception as e:
            log.warning("Could not save image %s: %s", filename, e)
    return saved


def save_extraction(extraction: Extraction, work_dir: Path, stem: str) -> Path:
    """Write markdown, metadata JSON and images. Returns the markdown path."""
    work_dir.mkdir(parents=True, exist_ok=True)
    md_path = member_path(work_dir, f"{stem}.md")
    meta_path = member_path(work_dir, f"{stem}_metadata.json")
    meta_path.write_text(json.dumps(extraction.metadata, indent=2), encoding="utf-8")
    count = save_images(extraction.images, member_path(work_dir, IMAGES_DIR))
    with atomic_output(md_path) as stream:
        stream.write(extraction.markdown.encode("utf-8"))
    log.info("Saved %s, %s and %d images", md_path.name, meta_path.name, count)
    return md_path


def close_images(images: dict[str, Any]) -> None:
    """Release PIL images returned by marker."""
    for img in images.values():
        if isinstance(img, Image.Image):
            img.close()
    images.clear()


def markdown_files(work_dir: Path) -> list[str]:
    """Sorted markdown filenames in the workspace."""
    return sorted(p.name for p in work_dir.glob("*.md") if member_path(work_dir, p.name).is_file())


def image_files(work_dir: Path) -> list[str]:
    """Sorted image filenames in images/ with a supported extension."""
    image_dir = member_path(work_dir, IMAGES_DIR)
    if not image_dir.is_dir():
        return []
    return sorted(
        p.name for p in image_dir.iterdir()
        if p.name.split(".")[-1] in IMAGE_EXTENSIONS and member_path(image_dir, p.name).is_file()
    )


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def cover_exists(work_dir: Path) -> bool:
    return member_path(work_dir, f"{IMAGES_DIR}/{COVER_IMAGE}").is_file()


def save_cover(work_dir: Path, image: Image.Image) -> str:
    """Write the cover into images/ and return its filename there."""
    image_dir = member_path(work_dir, IMAGES_DIR)
    image_dir.mkdir(parents=True, exist_ok=True)
    image.save(member_path(image_dir, COVER_IMAGE), "JPEG", quality=COVER_JPEG_QUALITY, optimize=True)
    return COVER_IMAGE


def read_markdown_text(work_dir: Path) -> str:
    """All workspace markdown concatenated, in file order."""
    return "\n\n".join((work_dir / name).read_text(encoding="utf-8") for name in markdown_files(work_dir))


def read_bytes_if_exists(path: Path) -> bytes | None:
    return path.read_bytes() if path.is_file() else None


def load_description_json(work_dir: Path) -> dict:
    path = member_path(work_dir, DESCRIPTION_FILE)
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def save_description_json(work_dir: Path, data: dict) -> None:
    with atomic_output(member_path(work_dir, DESCRIPTION_FILE)) as stream:
        stream.write(json.dumps(data, indent=2).encode("utf-8"))
