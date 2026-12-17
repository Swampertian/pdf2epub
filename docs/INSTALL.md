# Installation

[← Back to README](../README.md)

- [Requirements](#requirements)
- [With uv (recommended)](#with-uv-recommended)
- [With pip](#with-pip)
- [Docker](#docker)
- [Checking GPU support](#checking-gpu-support)
- [Models](#models)

## Requirements

- **Python 3.13** is recommended; 3.11 and 3.12 are also tested in CI.
  `.python-version` pins 3.13 for uv.
- **GPU (optional)**: an NVIDIA GPU with a recent driver for the `cu132`
  build. AMD (ROCm) and Apple Silicon (MPS) should work through PyTorch but
  are not tested in this fork.
- **Disk**: about 3.3 GB for the marker models, plus the PyTorch install
  (several GB with CUDA).

On Python 3.14, Pillow is built from source, which needs a C toolchain and
the image library headers. On Debian/Ubuntu install them first:

```bash
sudo apt install libjpeg-dev zlib1g-dev libtiff-dev libfreetype6-dev libwebp-dev
```

Without these headers the install fails with
`RequiredDependencyException: The headers or library files could not be found for jpeg`.

## With uv (recommended)

[uv](https://docs.astral.sh/uv/) installs the exact versions pinned in
`uv.lock` and the Python version in `.python-version`:

```bash
git clone https://github.com/Swampertian/pdf2epub.git
cd pdf2epub
uv sync --extra cu132   # NVIDIA GPU (CUDA 13.2 PyTorch build)
uv sync --extra cpu     # CPU only, no CUDA libraries
uv run pdf2epub --help
```

Pick one extra. Without either, PyTorch comes from PyPI.
`uv sync --only-group dev` installs only the test and lint tools.

## With pip

`requirements.txt` is exported from `uv.lock`, so pip gets the same versions.

1. Create and activate a virtual environment.

   Linux/macOS:
   ```bash
   python3.13 -m venv .venv
   source .venv/bin/activate
   ```

   Windows:
   ```powershell
   py -3.13 -m venv .venv
   .venv\Scripts\activate
   ```

2. Install the dependencies (PyTorch included):
   ```bash
   pip install -r requirements.txt
   pip install -e . --no-deps
   ```

3. Optional: choose a GPU build of PyTorch. On Apple Silicon the default
   wheel already supports MPS. For a specific CUDA or ROCm build, reinstall
   PyTorch with the selector at
   [pytorch.org/get-started/locally](https://pytorch.org/get-started/locally/).
   For example, for AMD GPUs with ROCm:
   ```bash
   pip uninstall torch torchvision torchaudio
   pip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/rocm6.2
   ```

## Docker

A CPU-only image (PyTorch CPU build, no CUDA libraries) can be built from the
repository root:

```bash
docker build -f docker/Dockerfile -t pdf2epub .
```

Run it with your PDFs mounted at `/data` and a volume for the model cache, so
the models are downloaded only once:

```bash
docker run --rm \
  -v "$(pwd)":/data \
  -v pdf2epub-models:/models \
  pdf2epub input.pdf
```

The conversion never prompts, so it runs without a terminal. For GPU
acceleration, install natively with `uv sync --extra cu132`.

## Checking GPU support

```bash
uv run python -c "
import torch
print('torch', torch.__version__)
print('CUDA (NVIDIA):', torch.cuda.is_available())
print('MPS (Apple):', torch.backends.mps.is_available())
print('ROCm (AMD):', torch.version.hip)
"
```

If CUDA prints `False` on an NVIDIA machine, check that you synced with
`--extra cu132` and that `nvidia-smi` works. pdf2epub picks the best device
it finds; force one with `--device cpu|cuda|mps`.

## Models

Text conversion uses marker's Surya models. They are downloaded on the first
run into `~/.cache/datalab/models` (set `MODEL_CACHE_DIR` to change it):

| Model | Purpose | Size |
|---|---|---|
| `layout` | Page layout: text blocks, headings, figures, tables | ~1.4 GB |
| `text_recognition` | OCR | ~1.4 GB |
| `ocr_error_detection` | Decides which pages need OCR | ~260 MB |
| `table_recognition` | Table structure | ~200 MB |
| `text_detection` | Text line detection | ~75 MB |

Comic mode (`--comic`) does not use them. `--enhance` downloads only the
Real-ESRGAN anime model (17 MB) into `~/.cache/pdf2epub` (set
`PDF2EPUB_CACHE_DIR` to change it).
