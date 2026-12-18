# Usage

[← Back to README](../README.md)

- [Basic usage](#basic-usage)
- [Options](#options)
- [Metadata and description.json](#metadata-and-descriptionjson)
- [Editing before packaging](#editing-before-packaging)
- [Output layout](#output-layout)
- [Examples](#examples)

## Basic usage

```bash
uv run pdf2epub [input_path] [output_path] [options]
```

- `input_path`: a PDF file or a directory of PDFs. If omitted, every PDF in
  `./input/` is processed.
- `output_path`: where to write the results. Each PDF gets its own folder,
  `output_path/<pdf name>/`. If omitted, that folder is created next to the PDF.

The conversion never prompts for input.

## Options

| Option | Description |
|---|---|
| `--max-pages N` | Process at most N pages |
| `--start-page N` | First page to process, 0-based (alone: until the last page) |
| `--skip-epub` | Only create the markdown, skip the EPUB |
| `--skip-md` | Skip extraction and build the EPUB from the existing markdown |
| `--split-level LEVEL` | Split the EPUB into chapters at headings: `auto`, `1`–`6` or `none` (default: `auto`) |
| `--force-ocr` | OCR every page, even pages with usable embedded text |
| `--no-images` | Do not extract images |
| `--device cpu\|cuda\|mps` | Torch device for the models (default: best available) |
| `--language CODE` | EPUB language, e.g. `pt-BR` (overrides `description.json` and detection) |
| `--no-cover` | Do not use the PDF's first page as the cover |
| `--no-clean` | Keep paragraphs split at page breaks as marker produced them |

Comic mode options (`--comic`, `--profile`, `--direction`, `--no-crop`,
`--no-split-spreads`, `--color`, `--enhance`) are described in
[COMIC.md](COMIC.md).

## Metadata and description.json

EPUB metadata is filled in automatically:

- **Title, author, date**: from the PDF's document information. A missing
  or placeholder title falls back to the PDF file name.
- **Identifier**: a `urn:uuid` derived from the PDF's content, so converting
  the same PDF again keeps reading progress in e-readers.
- **Language**: detected from the extracted text (Portuguese, English,
  Spanish, French, German, Italian, Dutch; `en` when unsure) unless
  `--language` is given.
- **Cover**: the PDF's first page, saved as `images/cover.jpg`, unless
  `--no-cover` is given.

These values are saved to `description.json` in the output folder.

## Editing before packaging

The markdown and `description.json` are plain files. To fix a title, change
the language or correct the extracted text:

1. Run the conversion once (add `--skip-epub` if you only want the markdown).
2. Edit `<name>.md` or `description.json`.
3. Rebuild only the EPUB:
   ```bash
   uv run pdf2epub book.pdf --skip-md
   ```

Values saved in `description.json` take precedence over the PDF's own.
Paragraph repair (`--no-clean` to disable) changes only the EPUB; the
markdown files stay as marker wrote them.

## Output layout

A new conversion reserves a folder based on the PDF name. If `book/` already
exists, it uses `book-2/`, `book-3/`, and so on, preserving previous results.
`--skip-md` reuses the latest completed extraction for the same PDF path.
Chapter and CSS paths in `description.json` must stay within the workspace
and its `css/` directory, respectively.

```
book/
├── book.md                 # extracted markdown
├── book_metadata.json      # raw marker metadata (table of contents, page stats)
├── description.json        # EPUB metadata, editable
├── book.epub
└── images/
    ├── cover.jpg
    └── ...                 # images extracted from the PDF
```

## Examples

Process a page range:
```bash
uv run pdf2epub book.pdf --start-page 10 --max-pages 50
```

Markdown only:
```bash
uv run pdf2epub thesis.pdf --skip-epub
```

A scanned book, forcing OCR and the Portuguese language:
```bash
uv run pdf2epub scan.pdf --force-ocr --language pt-BR
```

A whole folder into a separate output directory, on the CPU:
```bash
uv run pdf2epub ~/pdfs/ ~/epubs/ --device cpu
```

One EPUB file without chapter splits:
```bash
uv run pdf2epub paper.pdf --split-level none
```
