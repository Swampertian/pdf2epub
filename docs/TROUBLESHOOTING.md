# Troubleshooting

[← Back to README](../README.md)

## Install fails with `RequiredDependencyException: ... jpeg`

Pillow is being built from source (Python 3.14) and the image library
headers are missing. Use Python 3.13 (`uv sync` does this automatically
through `.python-version`), or on Debian/Ubuntu install the headers:

```bash
sudo apt install libjpeg-dev zlib1g-dev libtiff-dev libfreetype6-dev libwebp-dev
```

## `uv sync --locked` fails after a dependency update

`uv.lock` no longer matches `pyproject.toml`. Run `uv lock`, then regenerate
`requirements.txt` (see the README's Contributing section).

## Conversion runs on the CPU despite a GPU

Run the [GPU check](INSTALL.md#checking-gpu-support). The usual causes:
syncing without `--extra cu132`, or a pip install that pulled the CPU-only
PyTorch wheel. You can force the device with `--device cuda`.

## The first run is slow or stays at "downloading"

marker downloads about 3.3 GB of models on the first text conversion (see
[Models](INSTALL.md#models)). Later runs reuse them. In Docker, mount a
volume at `/models` so the download is not repeated.

## CUDA out of memory

- Text conversion: close other GPU programs, or run on `--device cpu`.
- `--enhance`: it needs about 2.3 GB of VRAM. Close other GPU programs, or
  run without `--enhance`.

## Wrong title, author or language in the EPUB

Edit `description.json` in the output folder and rebuild with `--skip-md`
(see [Editing before packaging](USAGE.md#editing-before-packaging)). For the
language alone, `--language` is enough.

## Scanned PDF produces empty or garbled text

Use `--force-ocr`, so every page is OCRed instead of trusting the embedded
text layer.

## Comic pages: lettering looks distorted with `--enhance`

Real-ESRGAN can distort very small text. Convert without `--enhance`, or
compare a few pages first with `--max-pages`.
