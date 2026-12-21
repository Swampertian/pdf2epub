<h1 align="center">pdf2epub ENHANCED</h1>

<p align="center">
  <strong>Turn any PDF (born-digital, scanned, badly formatted or a manga volume) into a clean, well-structured EPUB that reads like it was made for your e-reader.</strong>
</p>

<p align="center">
  <a href="https://github.com/Swampertian/pdf2epub/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/Swampertian/pdf2epub/actions/workflows/ci.yml/badge.svg"></a>
  <img alt="Python 3.11–3.13" src="https://img.shields.io/badge/python-3.11%E2%80%933.13-blue">
  <a href="https://docs.astral.sh/uv/"><img alt="uv" src="https://img.shields.io/badge/managed%20with-uv-de5fe9"></a>
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-green"></a>
</p>

<p align="center">
  <a href="#-quick-start">Quick start</a> ·
  <a href="docs/INSTALL.md">Install</a> ·
  <a href="docs/USAGE.md">Usage</a> ·
  <a href="docs/COMIC.md">Comic mode</a> ·
  <a href="docs/TROUBLESHOOTING.md">Troubleshooting</a>
</p>

---

pdf2epub ENHANCED is a fork of
[overcuriousity/pdf2epub](https://github.com/overcuriousity/pdf2epub). It
uses [marker](https://github.com/VikParuchuri/marker) and its Surya models
for layout detection, OCR and table recognition, runs on the GPU when one is
available, and falls back to the CPU when it is not.

## ✨ What this fork adds

| | |
|---|---|
| 📦 **Reproducible installs** | Managed with [uv](https://docs.astral.sh/uv/): every package is pinned in `uv.lock`, and the `cu132` and `cpu` extras pick the PyTorch build. |
| 🤖 **Fully non-interactive** | No prompts. Batch whole folders, run it in Docker or call it from scripts. |
| 🏷️ **Metadata from the PDF** | Title, author and date come from the PDF itself and are saved to an editable `description.json`. |
| 🔖 **Stable book identity** | The EPUB identifier is derived from the PDF's content, so converting the same book again keeps your reading progress. |
| 🌍 **Language detection** | `dc:language` is detected from the text (pt, en, es, fr, de, it, nl) or set with `--language`. |
| 🖼️ **Automatic cover** | The PDF's first page becomes the EPUB cover. |
| 🧹 **Clean paragraphs** | Paragraphs that a page break split in the middle of a sentence are joined again. |
| 📚 **Comic / manga mode** | `--comic` builds a fixed-layout EPUB sized for Kindle and Kobo screens, with right-to-left reading and two-page spreads split into single pages. |
| ⚡ **GPU enhancement** | `--enhance` cleans and upscales scanned comic pages with Real-ESRGAN. |
| 🐳 **Docker image** | A CPU-only image for machines without Python or a GPU. |

## 🚀 Quick start

```bash
git clone https://github.com/Swampertian/pdf2epub.git
cd pdf2epub
uv sync --extra cu132   # NVIDIA GPU; use --extra cpu without one
```

Convert a book, a whole folder, or a manga volume:

```bash
uv run pdf2epub book.pdf
uv run pdf2epub my_library/
uv run pdf2epub manga.pdf --comic --profile kindle-paperwhite
```

The EPUB is written to a folder named after the PDF, next to it.

> [!NOTE]
> On the first text conversion, marker downloads its Surya models (about
> 3.3 GB: layout, text detection, OCR, OCR error detection and table
> recognition) into `~/.cache/datalab/models`. Later runs reuse them.
> Comic mode does not need these models. See [INSTALL.md](docs/INSTALL.md#models).

Not using uv? See [pip and Docker](docs/INSTALL.md).

### Desktop app

The desktop app is a [Thorium Reader](https://github.com/edrlab/thorium-reader) fork
in `ui/` that converts imported PDFs with this checkout's backend. It runs from
source: install [uv](https://docs.astral.sh/uv/), Node >= 22 and npm >= 12, then

```bash
scripts/run.sh
```

The first run syncs the Python environment, installs and builds the UI (a few
minutes), then opens it; later runs start right away. Its library is kept in
`~/.local/share/pdf2epub/ui` (`PDF2EPUB_UI_DATA` changes it). Details in
[ui/UPSTREAM.md](ui/UPSTREAM.md).

> [!WARNING]
> **COMPATIBILITY**
> 
> Work only in Linux.


## 📖 Documentation

| Guide | Contents |
|---|---|
| [INSTALL.md](docs/INSTALL.md) | uv, pip and Docker installs, PyTorch builds for NVIDIA, AMD and Apple Silicon, GPU check, downloaded models |
| [USAGE.md](docs/USAGE.md) | All options, metadata and `description.json`, editing and re-packaging, output layout, examples |
| [COMIC.md](docs/COMIC.md) | `--comic` mode, device profiles, and `--enhance` GPU upscaling |
| [TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) | Common install and conversion problems |

## 🤝 Contributing

Contributions are welcome. Fork the repository, create a branch, and open a
pull request.

```bash
git clone https://github.com/Swampertian/pdf2epub.git
cd pdf2epub
uv sync --only-group dev          # tests and lint only; no torch or marker
uv run pytest -q tests
uv run ruff check --select E9,F .
```

The unit tests do not need marker, PyTorch or any model download. To run
real conversions, sync an extra (`cu132` or `cpu`) instead. After changing
dependencies, run `uv lock` and regenerate `requirements.txt`; CI checks that
the two match:

```bash
uv export --frozen --no-dev --no-hashes --no-emit-project --format requirements-txt -o requirements.txt
```

## 📄 License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

## 🐛 Known Issues

- Some image embedding might need manual adjustment
- Some complex mathematical equations might not be perfectly converted
- Certain PDF layouts with multiple columns may require manual adjustment
- Font detection might be imperfect in some cases

## 🙏 Acknowledgments

This project builds upon several excellent open-source projects:
- [pdf2epub](https://github.com/overcuriousity/pdf2epub), the project this fork is based on
- [marker-pdf](https://github.com/VikParuchuri/marker) and [Surya](https://github.com/VikParuchuri/surya) for PDF extraction, layout detection and OCR
- [mark2epub](https://github.com/AlexPof/mark2epub) for markdown conversion
- [Real-ESRGAN](https://github.com/xinntao/Real-ESRGAN) (BSD-3-Clause) for comic page enhancement
- [pypdfium2](https://github.com/pypdfium2-team/pypdfium2) for page rendering
- [PyTorch](https://pytorch.org/) for GPU acceleration
