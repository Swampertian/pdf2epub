"""PDF -> Markdown extraction with marker-pdf. No file output happens here."""
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from PIL import Image

from . import marker_progress

log = logging.getLogger(__name__)


@dataclass
class Extraction:
    """What marker produces for one PDF."""
    markdown: str
    images: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)


def use_device(device: Optional[str]) -> None:
    """
    Force marker/surya onto a torch device (cpu, cuda, mps).

    Their settings read TORCH_DEVICE when first imported, so call this before
    describe_device() or load_models().
    """
    if device:
        os.environ["TORCH_DEVICE"] = device


def describe_device() -> str:
    """Human-readable description of the torch device marker will use."""
    import torch

    forced = os.environ.get("TORCH_DEVICE")
    if forced:
        return f"{forced} (forced)"
    if torch.cuda.is_available():
        return f"CUDA ({torch.cuda.get_device_name(0)})"
    if torch.backends.mps.is_available():
        return "MPS (Apple Silicon)"
    return "CPU"


def load_models() -> dict:
    """
    Load marker-pdf's models.

    Loading takes several GB of (GPU) memory and noticeable time, so load once
    and pass the result to every extract_pdf() call of a batch.
    """
    from marker.models import create_model_dict

    marker_progress.install()
    return create_model_dict()


def page_range(start_page: Optional[int], max_pages: Optional[int],
               page_count: Optional[int] = None) -> Optional[list[int]]:
    """
    Build marker's page_range (explicit 0-based page indices).

    Returns None for "all pages". marker-pdf 1.x has no open-ended range, so a
    start page without max_pages needs page_count to run until the last page.
    With page_count the range is clipped to the document.
    """
    if not start_page and max_pages is None:
        return None
    start = start_page or 0
    if max_pages is None:
        if page_count is None:
            return None
        end = page_count
    else:
        end = start + max_pages if page_count is None else min(start + max_pages, page_count)
    return list(range(start, end))


def marker_config(pages: Optional[list[int]] = None, *, force_ocr: bool = False,
                  extract_images: bool = True) -> dict[str, Any]:
    """
    PdfConverter config with only the options that differ from marker's defaults.

    pdftext_workers=1 reads the text layer in this process. marker's default
    forks a pool of 4 on documents of 20 or more pages; forked from the
    worker's job thread those children deadlock, and each extra process
    holds hundreds of MB.
    """
    config: dict[str, Any] = {"pdftext_workers": 1}
    if pages is not None:
        config["page_range"] = pages
    if force_ocr:
        config["force_ocr"] = True
    if not extract_images:
        config["extract_images"] = False
    return config


def read_pdf_info(pdf_path: Path) -> dict[str, str]:
    """The PDF's document information dictionary (Title, Author, CreationDate...)."""
    import pypdfium2

    pdf = pypdfium2.PdfDocument(str(pdf_path))
    try:
        return pdf.get_metadata_dict(skip_empty=True)
    finally:
        pdf.close()


def pdf_page_count(pdf_path: Path) -> int:
    import pypdfium2

    pdf = pypdfium2.PdfDocument(str(pdf_path))
    try:
        return len(pdf)
    finally:
        pdf.close()


def render_cover(pdf_path: Path, height: int = 1600) -> Image.Image:
    """First page of the PDF rendered as an RGB image about `height` pixels tall."""
    import pypdfium2

    pdf = pypdfium2.PdfDocument(str(pdf_path))
    try:
        page = pdf[0]
        try:
            return page.render(scale=height / page.get_height()).to_pil().convert("RGB")
        finally:
            page.close()
    finally:
        pdf.close()


def extract_pdf(pdf_path: Path, models: dict, config: Optional[dict[str, Any]] = None) -> Extraction:
    """
    Run marker on one PDF (config from marker_config()) and return its output.

    Uses marker_memory.LeanPdfConverter, whose RAM does not grow with every
    page image of the book, when the installed marker is the one it patches.
    """
    from marker.converters.pdf import PdfConverter

    from . import marker_memory

    config = dict(config or {})
    converter_class = PdfConverter
    if marker_memory.versions_supported():
        converter_class = marker_memory.LeanPdfConverter
    else:
        log.warning("marker or surya is not the release marker_memory patches; "
                    "page images stay in RAM for the whole conversion")
    converter = converter_class(config=config, artifact_dict=models)
    marker_progress.install()  # after PdfConverter loaded its builders and processors
    rendered = converter(str(pdf_path))
    return Extraction(
        markdown=rendered.markdown,
        images=dict(rendered.images or {}),
        metadata=rendered.metadata,
    )
