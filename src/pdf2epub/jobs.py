"""
One conversion job: PDF -> EPUB, in text (marker) or comic mode.

run_conversion() is the single entry point that both the CLI and the worker
use. It takes an immutable ConversionRequest, borrows models from a
ModelProvider, reports through a ProgressCallback and stops at the next safe
point once its CancelToken is set.
"""
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from . import epub, extraction, marker_progress, workspace
from .comic import convert as comic_convert
from .comic.image import ComicOptions, PageEnhancer
from .language import detect_language
from .metadata import BookDescription, identifier_for_pdf, metadata_from_pdf_info
from .progress import CancelToken, ProgressCallback, ProgressEvent, Stage, ignore_progress

log = logging.getLogger(__name__)


class ModelProvider(Protocol):
    """Source of loaded models; see model_registry.ModelRegistry."""

    def marker_models(self) -> dict[str, Any]: ...

    def enhancer(self) -> PageEnhancer: ...


@dataclass(frozen=True)
class PageSelection:
    """Which pages to convert: 0-based start page and page count; None means unbounded."""
    start_page: int | None = None
    max_pages: int | None = None


@dataclass(frozen=True)
class TextSettings:
    """Reflowable EPUB built from marker's markdown."""
    split_level: str = "auto"
    force_ocr: bool = False
    extract_images: bool = True
    cover: bool = True
    clean: bool = True
    skip_markdown: bool = False     # reuse the markdown already in the work directory
    skip_epub: bool = False


@dataclass(frozen=True)
class ComicSettings:
    """Fixed-layout EPUB with one screen-sized image per page."""
    layout: ComicOptions = field(default_factory=ComicOptions)
    enhance: bool = False


ConversionSettings = TextSettings | ComicSettings


@dataclass(frozen=True)
class ConversionRequest:
    pdf_path: Path
    settings: ConversionSettings
    output_root: Path | None = None   # None: a directory next to the PDF
    pages: PageSelection = field(default_factory=PageSelection)
    language: str | None = None       # dc:language override

    @property
    def work_dir(self) -> Path:
        """Preferred directory inside output_root or next to the PDF."""
        if self.pdf_path.stem in {".", ".."}:
            raise ValueError(f"Invalid PDF filename: {self.pdf_path.name}")
        if self.output_root is not None:
            return self.output_root / self.pdf_path.stem
        return workspace.default_output_dir(self.pdf_path)


@dataclass(frozen=True)
class ConversionResult:
    work_dir: Path
    epub_path: Path | None           # None when the EPUB stage was skipped


def select_pages(pdf_path: Path, selection: PageSelection) -> list[int] | None:
    """0-based page indices to convert, or None for every page."""
    page_count = (extraction.pdf_page_count(pdf_path)
                  if selection.start_page or selection.max_pages is not None else None)
    pages = extraction.page_range(selection.start_page, selection.max_pages, page_count)
    if pages == []:
        raise ValueError(f"start page {selection.start_page} is past the last page ({page_count} pages)")
    return pages


def run_conversion(request: ConversionRequest, models: ModelProvider, *,
                   on_progress: ProgressCallback = ignore_progress,
                   cancel: CancelToken | None = None) -> ConversionResult:
    """Convert one PDF as described by request. Raises JobCancelled when cancelled."""
    cancel = cancel if cancel is not None else CancelToken()
    cancel.check()
    if isinstance(request.settings, ComicSettings):
        return _run_comic(request, request.settings, models, on_progress, cancel)
    return _run_text(request, request.settings, models, on_progress, cancel)


def _run_comic(request: ConversionRequest, settings: ComicSettings, models: ModelProvider,
               on_progress: ProgressCallback, cancel: CancelToken) -> ConversionResult:
    pages = select_pages(request.pdf_path, request.pages)
    enhancer = None
    if settings.enhance:
        on_progress(ProgressEvent(Stage.LOADING_MODELS))
        enhancer = models.enhancer()
        cancel.check()
    work_dir = workspace.reserve_directory(request.work_dir, request.pdf_path)
    epub_path = comic_convert.convert_comic(
        request.pdf_path, work_dir, settings.layout, pages=pages, language=request.language,
        enhancer=enhancer, on_progress=on_progress, cancel=cancel)
    return ConversionResult(work_dir, epub_path)


def _run_text(request: ConversionRequest, settings: TextSettings, models: ModelProvider,
              on_progress: ProgressCallback, cancel: CancelToken) -> ConversionResult:
    if settings.skip_markdown:
        work_dir = workspace.existing_markdown_directory(request.work_dir, request.pdf_path)
        log.info("Using existing markdown files from: %s", work_dir)
    else:
        pages = select_pages(request.pdf_path, request.pages)
        on_progress(ProgressEvent(Stage.LOADING_MODELS))
        with marker_progress.observe(Stage.LOADING_MODELS, on_progress, cancel):
            marker_models = models.marker_models()
        cancel.check()
        work_dir = workspace.reserve_directory(request.work_dir, request.pdf_path)
        convert_to_markdown(request.pdf_path, work_dir, marker_models, pages, settings, on_progress, cancel)
    if settings.skip_epub:
        return ConversionResult(work_dir, None)
    cancel.check()
    on_progress(ProgressEvent(Stage.PACKAGING))
    epub_path = convert_to_epub(request.pdf_path, work_dir, settings.split_level,
                                language=request.language, cover=settings.cover, clean=settings.clean)
    return ConversionResult(work_dir, epub_path)


def convert_to_markdown(pdf_path: Path, work_dir: Path, marker_models: dict[str, Any],
                        pages: list[int] | None, settings: TextSettings,
                        on_progress: ProgressCallback = ignore_progress,
                        cancel: CancelToken | None = None) -> Path:
    """
    Run marker and save its markdown, metadata and images. Returns the markdown path.

    marker's batches report as EXTRACTING progress and are where cancel stops it.
    """
    config = extraction.marker_config(pages, force_ocr=settings.force_ocr,
                                      extract_images=settings.extract_images)
    on_progress(ProgressEvent(Stage.EXTRACTING))
    with marker_progress.observe(Stage.EXTRACTING, on_progress, cancel or CancelToken()):
        result = extraction.extract_pdf(pdf_path, marker_models, config)
    on_progress(ProgressEvent(Stage.SAVING))
    try:
        return workspace.save_extraction(result, work_dir, pdf_path.stem)
    finally:
        workspace.close_images(result.images)


def metadata_from_pdf(pdf_path: Path, work_dir: Path) -> dict[str, str]:
    """Dublin Core fields found in the PDF: document info, content hash, text language."""
    metadata = metadata_from_pdf_info(extraction.read_pdf_info(pdf_path))
    metadata["dc:identifier"] = identifier_for_pdf(workspace.file_sha256(pdf_path))
    language = detect_language(workspace.read_markdown_text(work_dir))
    if language:
        metadata["dc:language"] = language
    return metadata


def ensure_cover(description: BookDescription, pdf_path: Path, work_dir: Path) -> None:
    """Use images/cover.jpg, rendered from the PDF's first page, unless a cover is set."""
    if description.cover_image:
        return
    if not workspace.cover_exists(work_dir):
        workspace.save_cover(work_dir, extraction.render_cover(pdf_path))
    description.cover_image = workspace.COVER_IMAGE


def convert_to_epub(pdf_path: Path, work_dir: Path, split_level: str = "auto", *,
                    language: str | None = None, cover: bool = True, clean: bool = True) -> Path:
    """Build the EPUB; metadata comes from description.json, then the PDF itself."""
    if not workspace.markdown_files(work_dir):
        raise ValueError(f"No markdown files found in: {work_dir}")
    description = BookDescription.for_workspace(
        work_dir,
        pdf_metadata=metadata_from_pdf(pdf_path, work_dir),
        fallback_title=pdf_path.stem,
    )
    if language:
        description.metadata["dc:language"] = language
    if cover:
        ensure_cover(description, pdf_path, work_dir)
    elif description.cover_image == workspace.COVER_IMAGE:
        description.cover_image = None
    description.save(work_dir)
    log.info("Converting Markdown to EPUB: %s (%s)", description.title, description.authors)
    return epub.build_epub(work_dir, epub.default_epub_path(work_dir), description,
                           split_level=split_level, join_paragraphs=clean)
