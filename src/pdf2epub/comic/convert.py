"""Orchestration of the comic mode: PDF -> page images -> fixed-layout EPUB."""
import logging
from pathlib import Path
from typing import Optional

from .. import epub, extraction, workspace
from ..metadata import BookDescription, identifier_for_pdf, metadata_from_pdf_info
from ..progress import CancelToken, ProgressCallback, ProgressEvent, Stage, ignore_progress
from . import package
from .image import ComicOptions, PageEnhancer, PageImage, process_page
from .render import render_pages

log = logging.getLogger(__name__)


def process_pdf_pages(pdf_path: Path, pages: Optional[list[int]], options: ComicOptions,
                      enhancer: Optional[PageEnhancer] = None, *,
                      on_progress: ProgressCallback = ignore_progress,
                      cancel: Optional[CancelToken] = None) -> list[PageImage]:
    """
    Render and process the requested pages; only the encoded images are kept in memory.

    Reports one Stage.PAGES event per PDF page and stops between pages once
    cancel is set.
    """
    total = len(pages) if pages is not None else extraction.pdf_page_count(pdf_path)
    on_progress(ProgressEvent(Stage.PAGES, 0, total))
    results: list[PageImage] = []
    rendered = render_pages(pdf_path, pages, options.device, split_spreads=options.split_spreads)
    for done, page in enumerate(rendered, 1):
        if cancel is not None:
            cancel.check()
        results.extend(process_page(page, options, enhancer))
        on_progress(ProgressEvent(Stage.PAGES, done, total))
    return results


def comic_description(pdf_path: Path, work_dir: Path, language: Optional[str], rtl: bool) -> BookDescription:
    """Metadata from description.json, then the PDF itself; a comic has no text to detect a language from."""
    pdf_metadata = metadata_from_pdf_info(extraction.read_pdf_info(pdf_path))
    # Different from the text EPUB of the same PDF, so readers do not mix their reading positions.
    pdf_metadata["dc:identifier"] = identifier_for_pdf(f"{workspace.file_sha256(pdf_path)}:comic")
    pdf_metadata["dc:language"] = language or ("ja" if rtl else "en")
    description = BookDescription.for_workspace(work_dir, pdf_metadata=pdf_metadata, fallback_title=pdf_path.stem)
    if language:
        description.metadata["dc:language"] = language
    return description


def convert_comic(pdf_path: Path, work_dir: Path, options: ComicOptions, *,
                  pages: Optional[list[int]] = None, language: Optional[str] = None,
                  enhancer: Optional[PageEnhancer] = None,
                  on_progress: ProgressCallback = ignore_progress,
                  cancel: Optional[CancelToken] = None) -> Path:
    """Build <work_dir>/<name>.epub with one screen-sized image per page."""
    work_dir.mkdir(parents=True, exist_ok=True)
    log.info("Rendering pages for %s (%dx%d)", options.device.name, options.device.width, options.device.height)
    page_images = process_pdf_pages(pdf_path, pages, options, enhancer, on_progress=on_progress, cancel=cancel)
    if cancel is not None:
        cancel.check()
    on_progress(ProgressEvent(Stage.PACKAGING))
    description = comic_description(pdf_path, work_dir, language, options.rtl)
    description.save(work_dir)
    entries = package.assemble_comic_epub(description, page_images, options.device, rtl=options.rtl)
    output = epub.default_epub_path(work_dir)
    epub.write_epub(entries, output)
    log.info("EPUB creation complete: %s (%d pages)", output, len(page_images))
    return output
