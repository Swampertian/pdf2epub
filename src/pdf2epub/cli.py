"""Command-line interface: argument parsing and the PDF queue."""
import argparse
import logging
import sys
from pathlib import Path
from typing import Optional

from . import epub, extraction, sections, workspace
from .comic import convert as comic_convert
from .comic.devices import DEFAULT_DEVICE, DEVICES
from .comic.image import ComicOptions
from .language import detect_language
from .metadata import BookDescription, identifier_for_pdf, metadata_from_pdf_info

log = logging.getLogger("pdf2epub")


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


def work_dir_for(pdf_path: Path, output_path: Optional[Path]) -> Path:
    return output_path / pdf_path.stem if output_path else workspace.default_output_dir(pdf_path)


def convert_to_markdown(pdf_path: Path, work_dir: Path, models: dict, args: argparse.Namespace) -> None:
    page_count = extraction.pdf_page_count(pdf_path) if args.start_page else None
    pages = extraction.page_range(args.start_page, args.max_pages, page_count)
    if pages == []:
        raise ValueError(f"--start-page {args.start_page} is past the last page ({page_count} pages)")
    config = extraction.marker_config(pages, force_ocr=args.force_ocr, extract_images=not args.no_images)
    print("Converting PDF to Markdown...")
    result = extraction.extract_pdf(pdf_path, models, config)
    md_path = workspace.save_extraction(result, work_dir, pdf_path.stem)
    workspace.close_images(result.images)
    print(f"Markdown saved to: {md_path}")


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
                    language: Optional[str] = None, cover: bool = True, clean: bool = True) -> Path:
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
    print(f"Converting Markdown to EPUB: {description.title} ({description.authors})")
    output = epub.build_epub(work_dir, epub.default_epub_path(work_dir), description,
                             split_level=split_level, join_paragraphs=clean)
    print(f"EPUB creation complete: {output}")
    print(f"To change metadata, edit {work_dir / 'description.json'} and rerun with --skip-md.")
    return output


def comic_options(args: argparse.Namespace) -> ComicOptions:
    return ComicOptions(device=DEVICES[args.profile], rtl=args.direction == "rtl",
                        split_spreads=not args.no_split_spreads, crop=not args.no_crop, color=args.color)


def convert_comic(pdf_path: Path, work_dir: Path, args: argparse.Namespace, enhancer=None) -> None:
    page_count = extraction.pdf_page_count(pdf_path) if args.start_page else None
    pages = extraction.page_range(args.start_page, args.max_pages, page_count)
    if pages == []:
        raise ValueError(f"--start-page {args.start_page} is past the last page ({page_count} pages)")
    comic_convert.convert_comic(pdf_path, work_dir, comic_options(args), pages=pages,
                                language=args.language, enhancer=enhancer)


def process_pdf(pdf_path: Path, args: argparse.Namespace, models: Optional[dict], enhancer=None) -> None:
    work_dir = work_dir_for(pdf_path, args.output_path)
    if args.comic:
        convert_comic(pdf_path, work_dir, args, enhancer)
        return
    if args.skip_md:
        if not work_dir.exists():
            raise FileNotFoundError(f"Markdown directory not found: {work_dir}")
        print(f"Using existing markdown files from: {work_dir}")
    else:
        convert_to_markdown(pdf_path, work_dir, models, args)
    if not args.skip_epub:
        convert_to_epub(pdf_path, work_dir, args.split_level,
                        language=args.language, cover=not args.no_cover, clean=not args.no_clean)


def main(argv: Optional[list[str]] = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s", stream=sys.stderr)

    try:
        queue = workspace.find_pdfs(args.input_path or default_input_dir())
    except workspace.InputError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    print(f"Found {len(queue)} PDF files to process")

    models = None
    if not args.skip_md and not args.comic:
        extraction.use_device(args.device)
        print(f"Using {extraction.describe_device()} for processing.")
        print("Loading marker models...")
        models = extraction.load_models()

    enhancer = None
    if args.comic and args.enhance:
        from .comic.enhance import load_enhancer

        print("Loading enhancement model...")
        enhancer = load_enhancer(args.device)
        print(f"Enhancing on {enhancer.device}.")

    failed = []
    for pdf_path in queue:
        print(f"\nProcessing: {pdf_path.name}")
        try:
            process_pdf(pdf_path, args, models, enhancer)
        except Exception as e:
            print(f"Error processing {pdf_path.name}: {e}", file=sys.stderr)
            failed.append(pdf_path.name)

    if failed:
        print(f"\nFailed to process {len(failed)} of {len(queue)} PDF file(s):", file=sys.stderr)
        for name in failed:
            print(f"  - {name}", file=sys.stderr)
        return 1
    return 0
