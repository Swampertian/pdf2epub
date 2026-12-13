"""
GPU clean-up of comic pages with Real-ESRGAN (anime 6B, x4).

The model was trained on synthetic blur, noise and JPEG damage, so one pass
both removes scan noise / compression artefacts and adds resolution. Each page
is run at (at most) screen size, upscaled x4 and averaged back down to the
screen on the GPU, which leaves clean lines and flat tones for e-ink.

Weights (BSD-3-Clause, https://github.com/xinntao/Real-ESRGAN) are downloaded
once into the cache directory and checked against a pinned SHA-256.
Load the Enhancer once per batch; torch is imported only here.
"""
import hashlib
import logging
import os
import urllib.request
from collections.abc import Iterator
from pathlib import Path
from typing import Optional

from PIL import Image

log = logging.getLogger(__name__)

## Put it in a .env
MODEL_URL = "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.2.4/RealESRGAN_x4plus_anime_6B.pth"
MODEL_SHA256 = "f872d837d3c90ed2e05227bed711af5671a6fd1c9f7d7e91c911a61f155e99da"
MODEL_FILE = "RealESRGAN_x4plus_anime_6B.pth"
TILE = 512          # input pixels per tile side; bounds VRAM use (~1.5 GB in fp16)
TILE_PAD = 16       # context around each tile, discarded after inference


def cache_dir() -> Path:
    """$PDF2EPUB_CACHE_DIR, else $XDG_CACHE_HOME/pdf2epub, else ~/.cache/pdf2epub."""
    if os.environ.get("PDF2EPUB_CACHE_DIR"):
        return Path(os.environ["PDF2EPUB_CACHE_DIR"])
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "pdf2epub"


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def ensure_weights(directory: Optional[Path] = None, url: str = MODEL_URL, sha256: str = MODEL_SHA256) -> Path:
    """Path of the verified weights file, downloading it first if needed."""
    path = (directory or cache_dir()) / MODEL_FILE
    if path.exists() and file_sha256(path) == sha256:
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(".part")
    print(f"Downloading enhancement model to {path}...")
    urllib.request.urlretrieve(url, partial)
    if file_sha256(partial) != sha256:
        partial.unlink()
        raise RuntimeError(f"Checksum mismatch for {url}; download discarded")
    partial.replace(path)
    return path


def fit_size(size: tuple[int, int], max_size: tuple[int, int]) -> tuple[int, int]:
    """Size scaled to fit inside max_size, keeping the aspect ratio (may enlarge)."""
    scale = min(max_size[0] / size[0], max_size[1] / size[1])
    return max(1, round(size[0] * scale)), max(1, round(size[1] * scale))


def tile_boxes(width: int, height: int, tile: int) -> Iterator[tuple[int, int, int, int]]:
    """(left, top, right, bottom) boxes of at most tile x tile covering the image."""
    for top in range(0, height, tile):
        for left in range(0, width, tile):
            yield left, top, min(left + tile, width), min(top + tile, height)


class Enhancer:
    """A loaded super-resolution model bound to a torch device."""

    def __init__(self, model, device: str, *, half: bool, tile: int = TILE, tile_pad: int = TILE_PAD):
        import torch

        self.torch = torch
        self.device = torch.device(device)
        self.dtype = torch.float16 if half else torch.float32
        self.model = model.to(self.device, self.dtype).eval()
        self.scale = model.scale
        self.tile = tile
        self.tile_pad = tile_pad

    def _upscale(self, x):
        """Tiled x4 inference of a 1x3xHxW tensor; tiles overlap by tile_pad to hide seams."""
        _, _, height, width = x.shape
        s, pad = self.scale, self.tile_pad
        out = x.new_empty((1, 3, height * s, width * s))
        for left, top, right, bottom in tile_boxes(width, height, self.tile):
            pl, pt = max(left - pad, 0), max(top - pad, 0)
            pr, pb = min(right + pad, width), min(bottom + pad, height)
            result = self.model(x[:, :, pt:pb, pl:pr])
            out[:, :, top * s:bottom * s, left * s:right * s] = result[
                :, :, (top - pt) * s:(bottom - pt) * s, (left - pl) * s:(right - pl) * s]
        return out

    def enhance(self, img: Image.Image, max_size: tuple[int, int]) -> Image.Image:
        """
        Clean up img and return it fitted inside max_size, in the same mode (L or RGB).

        Larger inputs are first reduced to max_size, so the work per page is
        bounded by the screen size, not by the scan resolution.
        """
        torch = self.torch
        mode = img.mode
        if img.width > max_size[0] or img.height > max_size[1]:
            img = img.resize(fit_size(img.size, max_size), Image.Resampling.LANCZOS)
        rgb = img.convert("RGB")
        target = fit_size(rgb.size, max_size)
        with torch.inference_mode():
            x = torch.frombuffer(bytearray(rgb.tobytes()), dtype=torch.uint8)
            x = x.view(rgb.height, rgb.width, 3).permute(2, 0, 1).unsqueeze(0)
            x = x.to(self.device).to(self.dtype) / 255
            y = self._upscale(x).float()
            y = torch.nn.functional.interpolate(y, size=(target[1], target[0]), mode="area")
            y = (y.clamp(0, 1) * 255).round().to(torch.uint8)
            if mode == "L":
                pixels = y.float().mean(dim=1, keepdim=True).round().to(torch.uint8)[0, 0].cpu().numpy()
                return Image.fromarray(pixels, "L")
            pixels = y[0].permute(1, 2, 0).contiguous().cpu().numpy()
        return Image.fromarray(pixels, "RGB")


def best_device() -> str:
    import torch

    if torch.cuda.is_available():
        return "cuda"
    if torch.backends.mps.is_available():
        return "mps"
    return "cpu"


def load_enhancer(device: Optional[str] = None, weights: Optional[Path] = None) -> Enhancer:
    """Load the Real-ESRGAN anime model once; fp16 on CUDA, fp32 elsewhere."""
    try:
        import torch
    except ImportError:
        raise RuntimeError("--enhance needs PyTorch: uv sync --extra cu132 (or --extra cpu)") from None
    from .rrdbnet import RRDBNet

    device = device or best_device()
    if device == "cpu":
        log.warning("Enhancing on CPU is very slow; a CUDA GPU is recommended")
    state = torch.load(weights or ensure_weights(), map_location="cpu", weights_only=True)
    model = RRDBNet(num_block=6)
    model.load_state_dict(state.get("params_ema", state))
    return Enhancer(model, device, half=device == "cuda")
