"""marker_memory keeps fewer page images in RAM without changing what the models see."""
from types import SimpleNamespace

import pytest
from PIL import Image

pytest.importorskip("marker")

import numpy as np  # noqa: E402  (installed with marker)

from marker.providers.pdf import PdfProvider  # noqa: E402
from marker.schema import BlockTypes  # noqa: E402
from marker.schema.polygon import PolygonBox  # noqa: E402
from surya.common.surya.processor import SuryaOCRProcessor  # noqa: E402

from pdf2epub import marker_memory  # noqa: E402


def _page_image(width=300, height=200, seed=0):
    pixels = np.random.default_rng(seed).integers(0, 256, (height, width, 3), dtype=np.uint8)
    return Image.fromarray(pixels, "RGB")


def test_cache_renders_each_page_once_and_drops_the_oldest():
    rendered = []

    def render(page_id):
        rendered.append(page_id)
        return _page_image(seed=page_id)

    cache = marker_memory.PageImageCache(render, capacity=2)
    first = cache.get(0)
    assert cache.get(0) is first
    cache.get(1)
    cache.get(0)          # 0 becomes the most recent
    cache.get(2)          # drops 1
    cache.get(0)
    cache.get(1)
    assert rendered == [0, 1, 2, 1]


def test_uint8_arrays_scale_to_the_same_float32_pixels():
    marker_memory.install_float32_conversion()
    image = _page_image(width=2400, height=1800)       # large enough to be resized
    float32_array = np.asarray(image, dtype=np.float32)  # surya's own image_processor
    uint8_array = marker_memory._uint8_image(image)
    max_size = (1024, 1024)

    assert uint8_array.dtype == np.uint8
    expected = marker_memory._original_scale_to_fit(float32_array, max_size)
    actual = SuryaOCRProcessor.scale_to_fit(uint8_array, max_size)
    assert actual.dtype == np.float32
    assert np.array_equal(actual, expected)


def test_uint8_page_arrays_restores_the_processor_method():
    processor = SuryaOCRProcessor.__new__(SuryaOCRProcessor)
    image = _page_image()
    with marker_memory.uint8_page_arrays(processor):
        assert processor.image_processor(image).dtype == np.uint8
    assert processor.image_processor(image).dtype == np.float32


def _lazy_page(render):
    page = marker_memory.LazyHighresPageGroup(
        page_id=3, lowres_image=_page_image(150, 100), highres_image=None,
        polygon=PolygonBox.from_bbox([0, 0, 300, 200]), children=[])
    page._highres_images = marker_memory.PageImageCache(render)
    return page


def test_lazy_page_renders_highres_without_keeping_it():
    highres = _page_image()
    page = _lazy_page(lambda page_id: highres if page_id == 3 else None)

    assert page.get_image(highres=True) is highres
    assert page.highres_image is None
    assert page.get_image(highres=False).size == (150, 100)


def test_lazy_page_removes_blocks_from_a_copy():
    highres = _page_image()
    page = _lazy_page(lambda page_id: highres)

    cleaned = page.get_image(highres=True, remove_blocks=[BlockTypes.Table])
    assert cleaned is not highres
    assert np.array_equal(np.asarray(cleaned), np.asarray(highres))


def test_renderer_matches_the_eager_provider(tmp_path):
    pdf_path = tmp_path / "pages.pdf"
    first, *rest = [_page_image(seed=seed) for seed in range(3)]
    first.save(pdf_path, save_all=True, append_images=rest)
    provider = PdfProvider(str(pdf_path), {"pdftext_workers": 1})
    render = marker_memory.pdf_page_renderer(str(pdf_path), 192, provider.flatten_pdf)

    for page_id, eager in enumerate(provider.get_images([0, 1, 2], 192)):
        assert np.array_equal(np.asarray(render(page_id)), np.asarray(eager))


class _FakePage:
    def __init__(self, page_id, equations):
        self.page_id = page_id
        self.equations = equations
        self.polygon = PolygonBox.from_bbox([0, 0, 100, 100])
        self.renders = 0

    def contained_blocks(self, document, block_types):
        return self.equations

    def get_image(self, highres=False):
        self.renders += 1
        return _page_image(200, 200, seed=self.page_id)


def test_equations_render_only_pages_with_equation_blocks():
    block = SimpleNamespace(id="eq", polygon=PolygonBox.from_bbox([10, 10, 50, 20]), html=None)
    pages = [_FakePage(0, []), _FakePage(1, [block]), _FakePage(2, [])]
    document = SimpleNamespace(pages=pages, get_block=lambda block_id: block)
    processor = marker_memory.EquationPagesProcessor.__new__(marker_memory.EquationPagesProcessor)
    processor.block_types = marker_memory.EquationProcessor.block_types
    sent = []

    def get_latex_batched(images, boxes):
        sent.append(boxes)
        return [["<math>x</math>"]]

    processor.get_latex_batched = get_latex_batched
    processor(document)

    assert [page.renders for page in pages] == [0, 1, 0]
    assert sent == [[[[20.0, 20.0, 100.0, 40.0]]]]   # one page, one box
    assert block.html == '<math display="block">x</math>'


def test_no_equations_render_nothing():
    pages = [_FakePage(0, []), _FakePage(1, [])]
    processor = marker_memory.EquationPagesProcessor.__new__(marker_memory.EquationPagesProcessor)
    processor.block_types = marker_memory.EquationProcessor.block_types
    processor.get_latex_batched = None   # must not be called
    processor(SimpleNamespace(pages=pages))
    assert [page.renders for page in pages] == [0, 0]
