from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from pdf2epub import extraction, jobs
from pdf2epub.comic import devices, image
from pdf2epub.model_registry import ModelRegistry
from pdf2epub.progress import CancelToken, JobCancelled, ProgressEvent, Stage

TINY = devices.Device("tiny", 200, 300)


def write_comic_pdf(path: Path, count: int) -> Path:
    pages = []
    for _ in range(count):
        page = Image.new("RGB", (600, 900), "white")
        ImageDraw.Draw(page).rectangle((150, 200, 450, 700), fill="black")
        pages.append(page)
    pages[0].save(path, "PDF", save_all=True, append_images=pages[1:])
    return path


class FakeModels:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def marker_models(self) -> dict:
        self.calls.append("marker")
        return {"fake": True}

    def enhancer(self):
        self.calls.append("enhancer")
        return PassThroughEnhancer()


class PassThroughEnhancer:
    def enhance(self, img, max_size):
        return img


def comic_request(pdf: Path, out: Path, **kwargs) -> jobs.ConversionRequest:
    settings = jobs.ComicSettings(layout=image.ComicOptions(device=TINY), enhance=kwargs.pop("enhance", False))
    return jobs.ConversionRequest(pdf_path=pdf, settings=settings, output_root=out, **kwargs)


def test_work_dir_is_inside_output_root_or_next_to_the_pdf(tmp_path):
    pdf = tmp_path / "in" / "book.pdf"
    assert jobs.ConversionRequest(pdf, jobs.TextSettings(), output_root=tmp_path / "out").work_dir == (
        tmp_path / "out" / "book")
    assert jobs.ConversionRequest(pdf, jobs.TextSettings()).work_dir == tmp_path / "in" / "book"


def test_select_pages_rejects_a_start_past_the_end(tmp_path, monkeypatch):
    monkeypatch.setattr(extraction, "pdf_page_count", lambda path: 3)
    pdf = tmp_path / "x.pdf"
    assert jobs.select_pages(pdf, jobs.PageSelection()) is None
    assert jobs.select_pages(pdf, jobs.PageSelection(start_page=1)) == [1, 2]
    with pytest.raises(ValueError):
        jobs.select_pages(pdf, jobs.PageSelection(start_page=5))


def test_select_pages_clips_maximum_to_pdf_length_without_start_page(tmp_path, monkeypatch):
    monkeypatch.setattr(extraction, "pdf_page_count", lambda path: 3)
    pdf = tmp_path / "x.pdf"
    assert jobs.select_pages(pdf, jobs.PageSelection(max_pages=1000)) == [0, 1, 2]


def test_comic_conversion_reports_every_page_then_packaging(tmp_path):
    pdf = write_comic_pdf(tmp_path / "manga.pdf", 3)
    events: list[ProgressEvent] = []
    result = jobs.run_conversion(comic_request(pdf, tmp_path / "out"), FakeModels(), on_progress=events.append)
    assert result.epub_path is not None and result.epub_path.exists()
    assert result.work_dir == tmp_path / "out" / "manga"
    pages = [(e.current, e.total) for e in events if e.stage is Stage.PAGES]
    assert pages == [(0, 3), (1, 3), (2, 3), (3, 3)]
    assert events[-1].stage is Stage.PACKAGING


def test_comic_conversions_preserve_existing_epubs_with_the_same_name(tmp_path):
    out = tmp_path / "out"
    first_source = tmp_path / "a"
    second_source = tmp_path / "b"
    first_source.mkdir()
    second_source.mkdir()
    first_pdf = write_comic_pdf(first_source / "Volume.pdf", 1)
    second_pdf = write_comic_pdf(second_source / "Volume.pdf", 2)

    first = jobs.run_conversion(comic_request(first_pdf, out), FakeModels())
    assert first.epub_path is not None
    original = first.epub_path.read_bytes()
    second = jobs.run_conversion(comic_request(second_pdf, out), FakeModels())

    assert first.work_dir == out / "Volume"
    assert second.work_dir == out / "Volume-2"
    assert second.epub_path is not None and second.epub_path.is_file()
    assert first.epub_path.read_bytes() == original


def test_comic_enhance_borrows_the_enhancer_from_the_provider(tmp_path):
    pdf = write_comic_pdf(tmp_path / "manga.pdf", 1)
    models = FakeModels()
    events: list[ProgressEvent] = []
    jobs.run_conversion(comic_request(pdf, tmp_path / "out", enhance=True), models, on_progress=events.append)
    assert models.calls == ["enhancer"] and events[0].stage is Stage.LOADING_MODELS


def test_cancel_stops_between_pages_and_writes_no_epub(tmp_path):
    pdf = write_comic_pdf(tmp_path / "manga.pdf", 4)
    token = CancelToken()

    def cancel_after_first_page(event: ProgressEvent) -> None:
        if event.stage is Stage.PAGES and event.current == 1:
            token.cancel()

    with pytest.raises(JobCancelled):
        jobs.run_conversion(comic_request(pdf, tmp_path / "out"), FakeModels(),
                            on_progress=cancel_after_first_page, cancel=token)
    assert not (tmp_path / "out" / "manga" / "manga.epub").exists()


def test_a_cancelled_token_stops_before_any_work(tmp_path):
    token = CancelToken()
    token.cancel()
    models = FakeModels()
    with pytest.raises(JobCancelled):
        jobs.run_conversion(jobs.ConversionRequest(tmp_path / "x.pdf", jobs.TextSettings()), models, cancel=token)
    assert models.calls == []


def test_text_conversion_runs_marker_then_skips_epub_when_asked(tmp_path, monkeypatch):
    seen = {}

    def fake_extract(pdf_path, models, config):
        seen["models"], seen["config"] = models, config
        return extraction.Extraction(markdown="# Title\n\nText.")

    monkeypatch.setattr(extraction, "extract_pdf", fake_extract)
    monkeypatch.setattr(extraction, "pdf_page_count", lambda path: 3)
    request = jobs.ConversionRequest(tmp_path / "book.pdf", jobs.TextSettings(force_ocr=True, skip_epub=True),
                                     output_root=tmp_path / "out", pages=jobs.PageSelection(max_pages=2))
    events: list[ProgressEvent] = []
    result = jobs.run_conversion(request, FakeModels(), on_progress=events.append)
    assert result.epub_path is None
    assert (result.work_dir / "book.md").read_text(encoding="utf-8").startswith("# Title")
    assert seen == {"models": {"fake": True}, "config": {"pdftext_workers": 1, "page_range": [0, 1], "force_ocr": True}}
    assert [e.stage for e in events] == [Stage.LOADING_MODELS, Stage.EXTRACTING, Stage.SAVING]


def test_skip_markdown_needs_an_existing_work_dir(tmp_path):
    request = jobs.ConversionRequest(tmp_path / "book.pdf", jobs.TextSettings(skip_markdown=True))
    with pytest.raises(FileNotFoundError):
        jobs.run_conversion(request, FakeModels())


def test_skip_markdown_reuses_the_workspace_for_its_pdf(tmp_path, monkeypatch):
    out = tmp_path / "out"
    first_pdf = tmp_path / "a" / "book.pdf"
    second_pdf = tmp_path / "b" / "book.pdf"
    monkeypatch.setattr(
        extraction, "extract_pdf", lambda path, models, config: extraction.Extraction(markdown=path.parent.name)
    )
    extract = jobs.TextSettings(skip_epub=True)
    reuse = jobs.TextSettings(skip_epub=True, skip_markdown=True)
    first = jobs.run_conversion(jobs.ConversionRequest(first_pdf, extract, out), FakeModels())
    second = jobs.run_conversion(jobs.ConversionRequest(second_pdf, extract, out), FakeModels())

    assert first.work_dir != second.work_dir
    for pdf, original in [(first_pdf, first), (second_pdf, second)]:
        result = jobs.run_conversion(jobs.ConversionRequest(pdf, reuse, out), FakeModels())
        assert result.work_dir == original.work_dir
        assert (result.work_dir / "book.md").read_text(encoding="utf-8") == pdf.parent.name


def test_skip_markdown_can_reuse_a_legacy_workspace(tmp_path):
    request = jobs.ConversionRequest(tmp_path / "book.pdf", jobs.TextSettings(skip_markdown=True, skip_epub=True))
    request.work_dir.mkdir()
    (request.work_dir / "book.md").write_text("Existing Markdown", encoding="utf-8")
    assert jobs.run_conversion(request, FakeModels()).work_dir == request.work_dir


def test_registry_keeps_one_kind_of_model_resident():
    loads: list[str] = []
    registry = ModelRegistry("cpu", marker_loader=lambda: loads.append("marker") or {"m": 1},
                             enhancer_loader=lambda device: loads.append(f"enhancer:{device}") or object())
    first = registry.marker_models()
    assert registry.marker_models() is first and loads == ["marker"]
    registry.enhancer()
    assert loads == ["marker", "enhancer:cpu"]
    assert registry.has_enhancer and not registry.has_marker_models
    registry.marker_models()
    assert not registry.has_enhancer and loads[-1] == "marker"
    registry.release()
    assert not registry.has_enhancer and not registry.has_marker_models
