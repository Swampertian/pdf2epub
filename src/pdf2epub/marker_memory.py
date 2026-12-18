"""
A PdfConverter whose RAM no longer grows with all of a book's page images.

marker 1.10 keeps two RGB renders of every page (96 and 192 DPI) for the whole
conversion, and surya's layout model converts every low-resolution page to
float32 before its first batch. On a Letter page that is about 23 MB, so a
700-page book needs more than 12 GB. LeanPdfConverter changes only where the
pixels live, never which pixels the models see, so its output is the same:

- 192 DPI pages are rendered from the PDF when a step asks for them, with a
  small cache, instead of all of them up front;
- equation recognition only gets the pages that have equation blocks (marker
  rendered every page at 192 DPI for it, then gave the empty ones no boxes);
- the layout model keeps each page as uint8 until the batch that uses it,
  where it becomes the same float32 array as before.

Import this module only where marker is installed.
"""
from __future__ import annotations

import logging
from collections import OrderedDict
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from importlib.metadata import version
from typing import Any

import numpy as np
from marker.builders.document import DocumentBuilder
from marker.builders.layout import LayoutBuilder
from marker.builders.line import LineBuilder
from marker.builders.ocr import OcrBuilder
from marker.builders.structure import StructureBuilder
from marker.converters.pdf import PdfConverter
from marker.processors.equation import EquationProcessor
from marker.providers.pdf import PdfProvider
from marker.providers.registry import provider_from_filepath
from marker.schema import BlockTypes
from marker.schema.document import Document
from marker.schema.groups.page import PageGroup
from marker.schema.registry import get_block_class
from PIL import Image
from pydantic import PrivateAttr
from surya.common.surya.processor import SuryaOCRProcessor

log = logging.getLogger(__name__)

# The patches below copy or wrap code of these releases.
SUPPORTED_VERSIONS = {"marker-pdf": "1.10.", "surya-ocr": "0.17."}

# 192 DPI pages kept per document. Steps ask for the same page several times
# in a row (a table: up to four times), rarely for a page from far back.
HIGHRES_CACHE_PAGES = 8

PageRenderer = Callable[[int], Image.Image]


def versions_supported() -> bool:
    """True when the installed marker and surya are the releases this module patches."""
    return all(version(package).startswith(prefix)
               for package, prefix in SUPPORTED_VERSIONS.items())


class PageImageCache:
    """The last `capacity` images made by `render`, most recently used last."""

    def __init__(self, render: PageRenderer, capacity: int = HIGHRES_CACHE_PAGES) -> None:
        self._render = render
        self._capacity = capacity
        self._images: OrderedDict[int, Image.Image] = OrderedDict()

    def get(self, page_id: int) -> Image.Image:
        image = self._images.get(page_id)
        if image is None:
            image = self._render(page_id)
            self._images[page_id] = image
            if len(self._images) > self._capacity:
                self._images.popitem(last=False)
        else:
            self._images.move_to_end(page_id)
        return image


def pdf_page_renderer(filepath: str, dpi: int, flatten: bool) -> PageRenderer:
    """
    Render one page as PdfProvider.get_images() does.

    Each call opens the PDF on its own, as get_images() did for each DPI, so
    the page is flattened in a fresh document and its pixels are the same.
    """
    def render(page_id: int) -> Image.Image:
        import pypdfium2

        doc = pypdfium2.PdfDocument(filepath)
        try:
            if flatten:
                doc.init_forms()
            return PdfProvider._render_image(doc, page_id, dpi, flatten)
        finally:
            doc.close()

    return render


class LazyHighresPageGroup(PageGroup):
    """A page whose 192 DPI image comes from a PageImageCache, not from a field."""

    _highres_images: PageImageCache | None = PrivateAttr(default=None)

    def get_image(self, *args: Any, highres: bool = False, **kwargs: Any) -> Image.Image:
        if not highres or self.highres_image is not None or self._highres_images is None:
            return super().get_image(*args, highres=highres, **kwargs)
        # PageGroup.get_image reads the field; set it only for this call so the
        # page never holds the image.
        self.highres_image = self._highres_images.get(self.page_id)
        try:
            return super().get_image(*args, highres=True, **kwargs)
        finally:
            self.highres_image = None


class LazyHighresDocumentBuilder(DocumentBuilder):
    """DocumentBuilder that renders only the low-resolution page images up front."""

    def build_document(self, provider: PdfProvider) -> Document:
        if not isinstance(provider, PdfProvider) or get_block_class(BlockTypes.Page) is not PageGroup:
            return super().build_document(provider)
        highres_images = PageImageCache(
            pdf_page_renderer(provider.filepath, self.highres_image_dpi, provider.flatten_pdf))
        lowres_images = provider.get_images(provider.page_range, self.lowres_image_dpi)
        pages = []
        for page_id, lowres_image in zip(provider.page_range, lowres_images):
            page = LazyHighresPageGroup(
                page_id=page_id,
                lowres_image=lowres_image,
                highres_image=None,
                polygon=provider.get_page_bbox(page_id),
                refs=provider.get_page_refs(page_id),
            )
            page._highres_images = highres_images
            pages.append(page)
        DocumentClass: type[Document] = get_block_class(BlockTypes.Document)
        return DocumentClass(filepath=provider.filepath, pages=pages)


class EquationPagesProcessor(EquationProcessor):
    """EquationProcessor that renders and sends only the pages with equation blocks."""

    def __call__(self, document: Document) -> None:
        images, equation_boxes, equation_block_ids = [], [], []
        for page in document.pages:
            equation_blocks = page.contained_blocks(document, self.block_types)
            if not equation_blocks:
                continue
            page_image = page.get_image(highres=True)
            page_size = page.polygon.width, page.polygon.height
            image_size = page_image.size
            images.append(page_image)
            equation_boxes.append([block.polygon.rescale(page_size, image_size).bbox
                                   for block in equation_blocks])
            equation_block_ids.append([block.id for block in equation_blocks])

        if not images:
            return

        predictions = self.get_latex_batched(images, equation_boxes)
        for page_predictions, page_block_ids in zip(predictions, equation_block_ids):
            assert len(page_predictions) == len(page_block_ids), (
                "Every equation block should have a corresponding prediction"
            )
            for block_prediction, block_id in zip(page_predictions, page_block_ids):
                document.get_block(block_id).html = self.fix_latex(block_prediction)


def _uint8_image(image: Image.Image) -> np.ndarray:
    return np.asarray(image)


@contextmanager
def uint8_page_arrays(processor: SuryaOCRProcessor) -> Iterator[None]:
    """
    Let `processor` hold page arrays as uint8 while the block runs.

    surya's image_processor() is np.asarray(image, dtype=float32), four times
    the bytes of the RGB image, and the layout model converts every page with
    it before the first batch. Inside this block the arrays stay uint8;
    install_float32_conversion() converts each page when its batch is prepared.
    """
    processor.image_processor = _uint8_image
    try:
        yield
    finally:
        del processor.image_processor  # back to the class method


_original_scale_to_fit = SuryaOCRProcessor.scale_to_fit


def _scale_to_fit_as_float32(img: np.ndarray, *args: Any, **kwargs: Any) -> np.ndarray:
    # uint8 0-255 converts to float32 exactly, so this is the array
    # image_processor() would have made; float32 input is passed through.
    return _original_scale_to_fit(np.asarray(img, dtype=np.float32), *args, **kwargs)


def install_float32_conversion() -> None:
    """
    Make SuryaOCRProcessor.scale_to_fit convert uint8 page arrays to float32.

    scale_to_fit() is the first step that reads a page's pixels, once the
    page's batch is prepared (FoundationPredictor.prepare_input).
    """
    SuryaOCRProcessor.scale_to_fit = staticmethod(_scale_to_fit_as_float32)


class Uint8LayoutBuilder(LayoutBuilder):
    """LayoutBuilder whose surya pages stay uint8 until their batch."""

    def surya_layout(self, pages: list[PageGroup]) -> Any:
        with uint8_page_arrays(self.layout_model.processor):
            return super().surya_layout(pages)


class LeanPdfConverter(PdfConverter):
    """PdfConverter with the lean page images described in this module."""

    default_processors = tuple(
        EquationPagesProcessor if processor is EquationProcessor else processor
        for processor in PdfConverter.default_processors
    )

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        install_float32_conversion()
        self.layout_builder_class = Uint8LayoutBuilder

    def build_document(self, filepath: str) -> Document:
        # PdfConverter.build_document with LazyHighresDocumentBuilder.
        provider_cls = provider_from_filepath(filepath)
        layout_builder = self.resolve_dependencies(self.layout_builder_class)
        line_builder = self.resolve_dependencies(LineBuilder)
        ocr_builder = self.resolve_dependencies(OcrBuilder)
        provider = provider_cls(filepath, self.config)
        document = LazyHighresDocumentBuilder(self.config)(
            provider, layout_builder, line_builder, ocr_builder
        )
        structure_builder_cls = self.resolve_dependencies(StructureBuilder)
        structure_builder_cls(document)
        for processor in self.processor_list:
            processor(document)
        return document
