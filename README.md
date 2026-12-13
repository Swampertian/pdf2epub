# PDF2EPUB 📚

Convert PDF files to nicely structured Markdown and EPUB format with intelligent layout detection.

## ✨ Features

- 📖 Smart layout detection for books and academic papers
- 🔍 Advanced text extraction and OCR capabilities
- 📊 Table detection and formatting
- 🖼️ Image extraction and optimization
- 📝 Clean markdown output with preserved structure
- 📱 EPUB generation with customizable styling
- 🌍 Multi-language support
- 🚀 GPU acceleration support (NVIDIA & AMD)
- 🍎 Apple Silicon support

## 🛠️ Dependencies

- Python 3.11–3.14 (3.13 recommended, see below; torch 2.15 has no 3.10 wheels)
- PyTorch (with CUDA/ROCm support for GPU acceleration)
- marker-pdf==1.10.2
- transformers==4.57.6
- markdown==3.10.2
- latex2mathml==3.81.0

### ⚠️ Python version

Python 3.13 is recommended.

`marker-pdf` constrains `Pillow<11.0.0`, and Pillow only ships Python 3.14
wheels from 11.3.0 onward. On Python 3.11–3.13 every dependency installs as a
prebuilt wheel. On 3.14, pip has to build Pillow from source instead: this
works, but it is slower and requires a working C toolchain plus the image
library headers Pillow links against. On Debian/Ubuntu install them first:

```bash
sudo apt install libjpeg-dev zlib1g-dev libtiff-dev libfreetype6-dev libwebp-dev
```

Without these headers the install fails with
`RequiredDependencyException: The headers or library files could not be found for jpeg`.

## 💻 Installation

### With uv (recommended)

[uv](https://docs.astral.sh/uv/) installs the exact versions pinned in
`uv.lock` (and the Python version in `.python-version`):

```bash
uv sync --extra cu132   # NVIDIA GPU (CUDA 13.2 PyTorch build)
uv sync --extra cpu     # CPU only, no CUDA libraries
uv run pdf2epub --help
```

`uv sync --only-group dev` installs just the test and lint tools.

### With pip

`requirements.txt` is exported from `uv.lock`, so pip gets the same versions.

1. Create and activate a virtual environment.

On Linux/Mac:
```bash
python3.13 -m venv .venv
source .venv/bin/activate
```

On Windows:
```powershell
py -3.13 -m venv .venv
.venv\Scripts\activate
```

2. Install Python dependencies (this installs PyTorch as well):
```bash
pip install -r requirements.txt
```

3. GPU acceleration (optional):

PyTorch is installed as a dependency in step 2. On Apple Silicon that wheel
already supports MPS, so no further action is needed. For a specific CUDA or
ROCm build, reinstall PyTorch using the selector at
[pytorch.org/get-started/locally](https://pytorch.org/get-started/locally/).
For example, for AMD GPUs with ROCm:
```bash
pip uninstall torch torchvision torchaudio
pip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/rocm6.2
```

4. Verify GPU support:
```python
import torch
print(torch.__version__)  # PyTorch version
print(torch.cuda.is_available())  # Should return True for NVIDIA
print(torch.backends.mps.is_available())  # Should return True for Apple Silicon
print(torch.version.hip)  # Should print ROCm version for AMD
```

### 🐳 Docker

A CPU-only image (PyTorch CPU build, no CUDA libraries) can be built from `docker/Dockerfile`, from the repository root:

```bash
docker build -f docker/Dockerfile -t pdf2epub .
```

Run it with your PDFs mounted at `/data` and a model cache volume (marker-pdf
downloads its models on first run):

```bash
docker run --rm \
  -v "$(pwd)":/data \
  -v pdf2epub-models:/models \
  pdf2epub input.pdf
```

The conversion asks nothing, so it runs without a terminal.

Tagged releases are also published to
`ghcr.io/overcuriousity/pdf2epub` by the Docker workflow.

## 🚀 Usage

### Basic Usage

Convert a single PDF file:
```bash
uv run pdf2epub input.pdf
```

Convert all PDFs in a directory:
```bash
uv run pdf2epub input_directory/
```

The conversion is non-interactive. EPUB metadata is filled from the PDF's own
document information (title, author, creation date); a missing or placeholder
title falls back to the PDF file name. The identifier is a `urn:uuid` derived
from the PDF's content, so converting the same PDF again keeps reading
progress in e-readers. The language is detected from the extracted text
(Portuguese, English, Spanish, French, German, Italian, Dutch; `en` when
unsure) unless `--language` is given. The PDF's first page becomes the cover
(`images/cover.jpg`) unless `--no-cover` is given. Paragraphs that a PDF
page break split mid-sentence are rejoined in the EPUB (the markdown files
are left as marker wrote them) unless `--no-clean` is given. The values are saved to
`description.json` in the output directory. To change them, or to fix the
markdown before packaging, edit those files and rerun with `--skip-md`:
saved values take precedence over the PDF's.

### Advanced Options

```bash
uv run pdf2epub [input_path] [output_path] [options]

Options:
  --max-pages INT          Maximum number of pages to process
  --start-page INT         First page to process, 0-based (alone: until the last page)
  --skip-epub              Skip EPUB generation, only create markdown
  --skip-md                Skip markdown generation, use existing markdown files
  --split-level LEVEL      Split at headings: auto, 1-6 or none (default: auto)
  --force-ocr              OCR every page, even those with usable embedded text
  --no-images              Do not extract images from the PDF
  --device cpu|cuda|mps    Torch device for the models (default: best available)
  --language CODE          dc:language, e.g. pt-BR (overrides description.json)
  --no-cover               Do not use the PDF's first page as the cover
  --no-clean               Keep paragraphs split at PDF page breaks unrepaired
  --comic                  Comic/manga mode (see below)
  --profile NAME           Comic: target screen, e.g. kindle-paperwhite, kobo-libra
  --direction rtl|ltr      Comic: reading direction (default: rtl)
  --no-crop                Comic: keep the blank margins
  --no-split-spreads       Comic: keep double pages as one image
  --color                  Comic: keep colors (default: grayscale)
  --enhance                Comic: denoise and upscale pages on the GPU (Real-ESRGAN)
```

If `input_path` is omitted, all PDFs in `./input/` are processed.

### Comic / manga mode

`--comic` skips marker entirely (no models, no GPU, no OCR) and builds a
fixed-layout EPUB: every PDF page is rendered with pypdfium2, its blank margins
are cropped, its contrast is stretched, and it is fitted to the screen of the
chosen `--profile` as one full-screen image (JPEG for shaded pages, PNG for
line art). Double-page spreads are split in two, in reading order. The EPUB is
read right to left by default; use `--direction ltr` for western comics.
`--max-pages`, `--start-page` and `--language` also apply; the language
defaults to `ja` (rtl) or `en` (ltr).

```bash
uv run pdf2epub manga.pdf --comic --profile kindle-oasis
```

`--enhance` adds a GPU pass with the Real-ESRGAN anime model (x4, BSD-3-Clause,
downloaded once, 17 MB, into `~/.cache/pdf2epub`; set `PDF2EPUB_CACHE_DIR` to
move it). It removes scan noise, JPEG artefacts and halftone grain and sharpens
low-resolution scans before they are fitted to the screen. Scanned pages are
rendered at their own resolution, never above it. On an RTX 3060 it takes about
0.6 s and 2.3 GB of VRAM per page; it needs the `cu132` (or `cpu`, very slow)
extra. Very small lettering (a few pixels tall in the scan) can come out
distorted, so compare a few pages with and without it.

### Examples

Process a specific range of pages:
```bash
uv run pdf2epub book.pdf --start-page 10 --max-pages 50
```

Convert to markdown only:
```bash
uv run pdf2epub thesis.pdf --skip-epub
```

### Output Structure

```
output_directory/
├── document_name/
│   ├── document_name.md
│   ├── document_name.epub
│   ├── document_name_metadata.json
│   └── images/
│       ├── image1.png
│       ├── image2.jpg
│       └── ...
```

## 🤝 Contributing

Contributions are welcome! Here's how you can help:

1. Fork the repository
2. Create a new branch for your feature
3. Commit your changes
4. Push to your branch
5. Create a Pull Request

Please ensure your code follows the existing style and includes appropriate tests.

### Development Setup

1. Clone the repository:
```bash
git clone https://github.com/overcuriousity/pdf2epub.git
cd pdf2epub
```

2. Create a virtual environment:
```bash
python -m venv venv
source venv/bin/activate  # Linux/Mac
venv\Scripts\activate     # Windows
```

3. Install development dependencies:
```bash
pip install -r requirements.txt
```

## 📄 License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

## 🐛 Known Issues

- Some image embedding might need manual adjustment
- Some complex mathematical equations might not be perfectly converted
- Certain PDF layouts with multiple columns may require manual adjustment
- Font detection might be imperfect in some cases

## 🙏 Acknowledgments

This project builds upon several excellent open-source libraries:
- [marker-pdf](https://github.com/VikParuchuri/marker) for PDF processing
- [mark2epub](https://github.com/AlexPof/mark2epub) for markdown conversion
- [PyTorch](https://pytorch.org/) for GPU acceleration
- [Transformers](https://huggingface.co/transformers) for advanced text processing
