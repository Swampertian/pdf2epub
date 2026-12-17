# Comic / manga mode

[← Back to README](../README.md)

- [Basic mode: --comic](#basic-mode---comic)
- [Device profiles](#device-profiles)
- [GPU enhancement: --enhance](#gpu-enhancement---enhance)

## Basic mode: `--comic`

`--comic` skips marker entirely (no models, no GPU, no OCR) and builds a
fixed-layout EPUB with one full-screen image per page:

1. Each PDF page is rendered with pypdfium2.
2. Blank margins are cropped (`--no-crop` keeps them).
3. Contrast is stretched, and pages are converted to grayscale for e-ink
   (`--color` keeps colors).
4. Double-page spreads are split in two, in reading order
   (`--no-split-spreads` keeps them whole).
5. Each page is fitted to the screen of the chosen `--profile` and saved as
   JPEG (shaded pages) or PNG (line art).

The EPUB reads right to left by default, as manga does; use
`--direction ltr` for western comics. `--max-pages`, `--start-page` and
`--language` also apply. The language defaults to `ja` (rtl) or `en` (ltr).

```bash
uv run pdf2epub manga.pdf --comic --profile kindle-oasis
uv run pdf2epub comic.pdf --comic --direction ltr --color --profile kindle-colorsoft
uv run pdf2epub manga_volumes/ --comic          # every PDF in the folder
```

| Option | Description |
|---|---|
| `--comic` | Enable comic mode |
| `--profile NAME` | Target screen (default: `kindle-paperwhite`) |
| `--direction rtl\|ltr` | Reading direction (default: `rtl`) |
| `--no-crop` | Keep blank margins |
| `--no-split-spreads` | Keep double pages as one image |
| `--color` | Keep colors (default: grayscale) |
| `--enhance` | GPU clean-up and upscaling, see below |

## Device profiles

| Profile | Resolution (px) |
|---|---|
| `kindle-basic` | 1072 × 1448 |
| `kindle-paperwhite` | 1236 × 1648 |
| `kindle-oasis` | 1264 × 1680 |
| `kindle-colorsoft` | 1264 × 1680 |
| `kindle-scribe` | 1860 × 2480 |
| `kobo-clara` | 1072 × 1448 |
| `kobo-libra` | 1264 × 1680 |
| `kobo-elipsa` | 1404 × 1872 |
| `kobo-sage` | 1440 × 1920 |

## GPU enhancement: `--enhance`

`--enhance` adds a pass with the Real-ESRGAN anime model (x4,
BSD-3-Clause). It removes scan noise, JPEG artifacts and halftone grain, and
sharpens low-resolution scans before they are fitted to the screen. Scanned
pages are rendered at their own resolution, never above it.

```bash
uv run pdf2epub manga.pdf --comic --enhance
uv run pdf2epub manga.pdf --comic --enhance --device cpu   # works, very slow
```

- The model (17 MB) is downloaded once into `~/.cache/pdf2epub` and checked
  against a pinned SHA-256. Set `PDF2EPUB_CACHE_DIR` to move it.
- It needs PyTorch: sync with `--extra cu132` (or `--extra cpu`).
- On an RTX 3060 it takes about 0.6 s and 2.3 GB of VRAM per page.

> [!WARNING]
> Very small lettering (a few pixels tall in the scan) can come out
> distorted. Compare a few pages with and without `--enhance` before
> converting a whole series.
