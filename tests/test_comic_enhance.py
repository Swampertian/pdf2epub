import hashlib

import pytest
from PIL import Image, ImageDraw

from pdf2epub.comic import devices, enhance, image, render


def test_fit_size_keeps_aspect_ratio():
    assert enhance.fit_size((100, 200), (300, 300)) == (150, 300)
    assert enhance.fit_size((4000, 2000), (1000, 1000)) == (1000, 500)


def test_tile_boxes_cover_image_without_overlap():
    boxes = list(enhance.tile_boxes(1000, 600, 512))
    assert boxes == [(0, 0, 512, 512), (512, 0, 1000, 512), (0, 512, 512, 600), (512, 512, 1000, 600)]


def test_cache_dir_honours_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("PDF2EPUB_CACHE_DIR", str(tmp_path))
    assert enhance.cache_dir() == tmp_path
    monkeypatch.delenv("PDF2EPUB_CACHE_DIR")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg"))
    assert enhance.cache_dir() == tmp_path / "xdg" / "pdf2epub"


def test_ensure_weights_verifies_checksum(tmp_path):
    source = tmp_path / "source.pth"
    source.write_bytes(b"weights")
    good = hashlib.sha256(b"weights").hexdigest()
    path = enhance.ensure_weights(tmp_path / "cache", source.as_uri(), good)
    assert path.read_bytes() == b"weights"
    assert enhance.ensure_weights(tmp_path / "cache", "file:///missing", good) == path  # cached, no download
    with pytest.raises(RuntimeError, match="Checksum mismatch"):
        enhance.ensure_weights(tmp_path / "other", source.as_uri(), "0" * 64)
    assert not list((tmp_path / "other").iterdir())


def test_scan_scale_uses_full_page_image_only():
    full = ((0.0, 0.0, 576.0, 864.0), (800, 1200))
    small = ((100.0, 100.0, 200.0, 200.0), (50, 50))
    assert render.scan_scale(576, 864, [small, full]) == pytest.approx(800 / 576)
    assert render.scan_scale(576, 864, [small]) is None
    assert render.scan_scale(576, 864, []) is None


def test_render_pages_caps_scan_at_native_resolution(tmp_path):
    pdf = tmp_path / "scan.pdf"
    Image.new("L", (400, 600), 128).save(pdf, resolution=50)
    pages = list(render.render_pages(pdf, None, devices.get_device("kindle-scribe"), split_spreads=True))
    assert pages[0].size == (400, 600)


class HalfSize:
    """Stand-in enhancer: fits the image like the real one, without a model."""

    def __init__(self):
        self.calls = []

    def enhance(self, img, max_size):
        self.calls.append(img.size)
        return img.resize(enhance.fit_size(img.size, max_size))


def test_process_page_runs_enhancer_after_crop():
    page = Image.new("RGB", (600, 900), (255, 255, 255))
    ImageDraw.Draw(page).rectangle((150, 200, 450, 700), fill=(0, 0, 0))
    stub = HalfSize()
    result = image.process_page(page, image.ComicOptions(device=devices.Device("t", 200, 300)), stub)
    assert len(stub.calls) == 1 and stub.calls[0][0] < 400  # margins already gone
    assert (result[0].width, result[0].height) == (200, 300)


torch = pytest.importorskip("torch")


def tiny_enhancer(tile):
    from pdf2epub.comic.rrdbnet import RRDBNet

    torch.manual_seed(0)
    # 17 low-resolution 3x3 convolutions: a pad of 20 covers the receptive field exactly.
    return enhance.Enhancer(RRDBNet(num_feat=8, num_block=1, num_grow_ch=4), "cpu", half=False, tile=tile, tile_pad=20)


def test_rrdbnet_upscales_four_times_and_loads_release_layout():
    from pdf2epub.comic.rrdbnet import RRDBNet

    model = RRDBNet(num_block=6)
    assert model(torch.zeros(1, 3, 8, 10)).shape == (1, 3, 32, 40)
    keys = set(model.state_dict())
    assert {"conv_first.weight", "body.5.rdb3.conv5.bias", "conv_up2.weight", "conv_last.bias"} <= keys
    assert len(keys) == 192  # same parameter count as RealESRGAN_x4plus_anime_6B.pth


def test_tiled_inference_matches_whole_image():
    x = torch.rand(1, 3, 20, 28)
    whole, tiled = tiny_enhancer(tile=64), tiny_enhancer(tile=8)
    with torch.inference_mode():
        assert torch.allclose(whole._upscale(x), tiled._upscale(x), atol=1e-5)


def test_enhance_fits_output_and_keeps_mode():
    enhancer = tiny_enhancer(tile=16)
    gray = enhancer.enhance(Image.new("L", (30, 40), 200), (60, 60))
    assert gray.mode == "L" and gray.size == (45, 60)
    big = enhancer.enhance(Image.new("RGB", (300, 100), (10, 20, 30)), (60, 60))
    assert big.mode == "RGB" and big.size == (60, 20)
