"""Command-line interface: argument parsing and the PDF queue."""
import argparse
import logging
import sys
from pathlib import Path
from typing import Optional

from . import extraction, jobs, sections, workspace
from .comic.devices import DEFAULT_DEVICE, DEVICES
from .comic.image import ComicOptions
from .model_registry import ModelRegistry
from .progress import ProgressEvent, Stage

log = logging.getLogger("pdf2epub")

PAGES_REPORT_EVERY = 25


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Convert PDF files to EPUB format via Markdown")
    parser.add_argument("input_path", nargs="?", type=Path,
                        help="Path to input PDF file or directory (default: ./input/*.pdf)")
    parser.add_argument("output_path", nargs="?", type=Path,
                        help="Path to output directory (default: directory named after PDF)")
    parser.add_argument("--max-pages", type=int, default=None, help="Maximum number of pages to process")
    parser.add_argument("--start-page", type=int, default=None,
                        help="First page to process, 0-based (alone: until the last page)")
    parser.add_argument("--skip-epub", action="store_true", help="Skip EPUB generation, only create markdown")
    parser.add_argument("--skip-md", action="store_true",
                        help="Skip markdown generation, use existing markdown files")
    parser.add_argument("--split-level", choices=sections.SPLIT_LEVELS, default="auto",
                        help="Split EPUB at detected headings, at the given heading rank and shallower, "
                             "or not at all (default: auto)")
    parser.add_argument("--force-ocr", action="store_true",
                        help="OCR every page, even those with usable embedded text")
    parser.add_argument("--no-images", action="store_true", help="Do not extract images from the PDF")
    parser.add_argument("--device", choices=("cpu", "cuda", "mps"), default=None,
                        help="Torch device for the models (default: best available)")
    parser.add_argument("--language", default=None,
                        help="dc:language of the EPUB, e.g. pt-BR (default: description.json, "
                             "then detected from the text, then en)")
    parser.add_argument("--no-clean", action="store_true",
                        help="Keep paragraphs split at PDF page breaks as marker produced them")
    parser.add_argument("--no-cover", action="store_true",
                        help="Do not use the PDF's first page as the cover image")
    comic = parser.add_argument_group(
        "comic mode", "Page images in a fixed-layout EPUB instead of reflowable text (no marker, no GPU)")
    comic.add_argument("--comic", action="store_true",
                       help="Convert a comic/manga PDF: each page becomes one image sized for the e-reader")
    comic.add_argument("--profile", choices=sorted(DEVICES), default=DEFAULT_DEVICE,
                       help=f"Target screen (default: {DEFAULT_DEVICE})")
    comic.add_argument("--direction", choices=("rtl", "ltr"), default="rtl",
                       help="Reading direction (default: rtl, as in manga)")
    comic.add_argument("--no-crop", action="store_true", help="Keep the blank margins of the pages")
    comic.add_argument("--no-split-spreads", action="store_true",
                       help="Keep double pages as one image instead of splitting them in two")
    comic.add_argument("--color", action="store_true", help="Keep colors (default: grayscale for e-ink)")
    comic.add_argument("--enhance", action="store_true",
                       help="Denoise and upscale pages with Real-ESRGAN on the GPU (--device to choose; "
                            "downloads a 17 MB model on first use)")
    return parser.parse_args(argv)


def default_input_dir() -> Path:
    """./input relative to the working directory, created if missing."""
    input_dir = Path.cwd() / "input"
    input_dir.mkdir(exist_ok=True)
    return input_dir


def comic_options(args: argparse.Namespace) -> ComicOptions:
    return ComicOptions(device=DEVICES[args.profile], rtl=args.direction == "rtl",
                        split_spreads=not args.no_split_spreads, crop=not args.no_crop, color=args.color)


def conversion_settings(args: argparse.Namespace) -> jobs.ConversionSettings:
    if args.comic:
        return jobs.ComicSettings(layout=comic_options(args), enhance=args.enhance)
    return jobs.TextSettings(
        split_level=args.split_level, force_ocr=args.force_ocr, extract_images=not args.no_images,
        cover=not args.no_cover, clean=not args.no_clean, skip_markdown=args.skip_md, skip_epub=args.skip_epub)


def conversion_request(pdf_path: Path, args: argparse.Namespace) -> jobs.ConversionRequest:
    return jobs.ConversionRequest(
        pdf_path=pdf_path,
        settings=conversion_settings(args),
        output_root=args.output_path,
        pages=jobs.PageSelection(args.start_page, args.max_pages),
        language=args.language,
    )


def print_progress(event: ProgressEvent) -> None:
    """Terminal progress: stage changes, and every PAGES_REPORT_EVERY comic pages."""
    if event.stage is Stage.EXTRACTING and event.detail is None:
        print("Converting PDF to Markdown...")
    elif event.stage is Stage.PACKAGING:
        print("Building EPUB...")
    elif event.stage is Stage.PAGES and event.current and (
            event.current % PAGES_REPORT_EVERY == 0 or event.is_last):
        print(f"  {event.current}/{event.total} pages processed")


def preload_models(args: argparse.Namespace, models: ModelRegistry) -> None:
    """Load the batch's models up front, so failures show before the first PDF."""
    if args.comic and args.enhance:
        print("Loading enhancement model...")
        print(f"Enhancing on {models.enhancer().device}.")
    elif not args.comic and not args.skip_md:
        extraction.use_device(args.device)
        print(f"Using {extraction.describe_device()} for processing.")
        print("Loading marker models...")
        models.marker_models()


def process_pdf(pdf_path: Path, args: argparse.Namespace, models: ModelRegistry) -> None:
    result = jobs.run_conversion(conversion_request(pdf_path, args), models, on_progress=print_progress)
    if result.epub_path is None:
        print(f"Markdown saved to: {result.work_dir}")
        return
    print(f"EPUB creation complete: {result.epub_path}")
    if not args.comic:
        print(f"To change metadata, edit {result.work_dir / 'description.json'} and rerun with --skip-md.")


def main(argv: Optional[list[str]] = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s", stream=sys.stderr)

    try:
        queue = workspace.find_pdfs(args.input_path or default_input_dir())
    except workspace.InputError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    print(f"Found {len(queue)} PDF files to process")

    models = ModelRegistry(args.device)
    preload_models(args, models)

    failed = []
    for pdf_path in queue:
        print(f"\nProcessing: {pdf_path.name}")
        try:
            process_pdf(pdf_path, args, models)
        except Exception as e:
            print(f"Error processing {pdf_path.name}: {e}", file=sys.stderr)
            failed.append(pdf_path.name)

    if failed:
        print(f"\nFailed to process {len(failed)} of {len(queue)} PDF file(s):", file=sys.stderr)
        for name in failed:
            print(f"  - {name}", file=sys.stderr)
        return 1
    return 0
