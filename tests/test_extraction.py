from types import ModuleType

import pytest
from PIL import Image

from pdf2epub import extraction, marker_progress
from pdf2epub.images import flatten_on_white, optimize_image
from pdf2epub.metadata import identifier_for_pdf
from pdf2epub.progress import CancelToken, JobCancelled, Stage

import io


def test_page_range():
    assert extraction.page_range(None, None) is None
    assert extraction.page_range(0, None, 10) is None
    assert extraction.page_range(None, 2) == [0, 1]
    assert extraction.page_range(3, 2) == [3, 4]
    assert extraction.page_range(3, None, 6) == [3, 4, 5]   # start alone: until the end
    assert extraction.page_range(3, None) is None            # page count unknown
    assert extraction.page_range(4, 10, 6) == [4, 5]         # clipped to the document
    assert extraction.page_range(7, None, 6) == []


def test_marker_config_only_non_defaults():
    assert extraction.marker_config() == {"pdftext_workers": 1}
    assert extraction.marker_config([1], force_ocr=True, extract_images=False) == {
        "pdftext_workers": 1, "page_range": [1], "force_ocr": True, "extract_images": False}


def test_identifier_stable_per_content():
    a = identifier_for_pdf("ab" * 32)
    assert a == identifier_for_pdf("AB" * 32)
    assert a.startswith("urn:uuid:") and len(a) == len("urn:uuid:") + 36
    assert a != identifier_for_pdf("cd" * 32)


def _encode(img, fmt):
    out = io.BytesIO()
    img.save(out, fmt)
    return out.getvalue()


def test_png_keeps_transparency():
    img = Image.new("RGBA", (4, 4), (0, 0, 0, 0))
    with Image.open(io.BytesIO(optimize_image(_encode(img, "PNG"), "a.png"))) as result:
        assert result.mode == "RGBA" and result.getpixel((0, 0))[3] == 0


def test_flatten_on_white():
    img = Image.new("RGBA", (2, 2), (0, 0, 0, 0))
    assert flatten_on_white(img).getpixel((0, 0)) == (255, 255, 255)
    paletted = Image.new("P", (2, 2))
    assert flatten_on_white(paletted).mode == "RGB"


class FakeBar:
    """Stand-in for tqdm: iterates its iterable and counts update() calls."""

    def __init__(self, iterable=None, total=None, desc=None, **_):
        self.iterable, self.total, self.desc, self.n = iterable, total, desc, 0

    def __iter__(self):
        yield from self.iterable

    def update(self, n=1):
        self.n += n


def test_install_swaps_tqdm_only_in_marker_and_surya_modules():
    modules = {name: ModuleType(name) for name in ("marker.builders.ocr", "surya.layout", "rich")}
    for module in modules.values():
        module.tqdm = FakeBar
    marker_progress.install(modules, base=FakeBar)
    observed = marker_progress.observed_class(FakeBar)
    assert modules["marker.builders.ocr"].tqdm is observed
    assert modules["surya.layout"].tqdm is observed
    assert modules["rich"].tqdm is FakeBar


def test_observed_bars_report_steps_while_observing():
    bar = marker_progress.observed_class(FakeBar)
    events = []
    list(bar(range(2), total=2, desc="Recognizing Text"))   # not observed: no events
    with marker_progress.observe(Stage.EXTRACTING, events.append, CancelToken()):
        assert list(bar(range(2), total=2, desc="Recognizing Text")) == [0, 1]
        manual = bar(total=4, desc="Detecting bboxes")
        manual.update(3)
    assert [(e.stage, e.detail, e.current, e.total) for e in events] == [
        (Stage.EXTRACTING, "Recognizing Text", 0, 2),
        (Stage.EXTRACTING, "Recognizing Text", 1, 2),
        (Stage.EXTRACTING, "Recognizing Text", 2, 2),
        (Stage.EXTRACTING, "Detecting bboxes", 3, 4),
    ]


def test_cancelling_stops_marker_at_its_next_batch():
    bar = marker_progress.observed_class(FakeBar)
    token = CancelToken()
    processed = []
    with pytest.raises(JobCancelled), marker_progress.observe(Stage.EXTRACTING, lambda e: None, token):
        for batch in bar(range(5), total=5):
            processed.append(batch)
            if batch == 1:
                token.cancel()
    assert processed == [0, 1]
