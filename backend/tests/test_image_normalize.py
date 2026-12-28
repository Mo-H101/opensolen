"""Unit tests for MIT Pillow vision image normalization (Pass 1 / sharp removal)."""

from __future__ import annotations

import io

from PIL import Image

from app.services.files.image_normalize import normalize_image_bytes


def _encode_image(img: Image.Image, fmt: str, **kwargs) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format=fmt, **kwargs)
    return buf.getvalue()


def test_small_standard_image_passes_through_untouched():
    img = Image.new("RGB", (640, 480), color=(20, 120, 220))
    raw = _encode_image(img, "JPEG", quality=85)
    out_bytes, out_mime = normalize_image_bytes(raw, "image/jpeg")
    assert out_bytes == raw
    assert out_mime == "image/jpeg"


def test_oversized_opaque_png_resizes_to_2048_and_converts_to_jpeg():
    img = Image.new("RGBA", (3200, 1800), color=(40, 160, 90, 255))
    raw = _encode_image(img, "PNG")
    out_bytes, out_mime = normalize_image_bytes(raw, "image/png")
    assert out_mime == "image/jpeg"
    with Image.open(io.BytesIO(out_bytes)) as result:
        assert result.format == "JPEG"
        assert max(result.size) == 2048
        assert result.size[0] == 2048
        assert result.size[1] == 1152


def test_transparent_rgba_png_preserves_alpha_channel_and_resizes():
    img = Image.new("RGBA", (2500, 1250), color=(10, 20, 30, 255))
    img.putpixel((10, 10), (10, 20, 30, 0))
    raw = _encode_image(img, "PNG")
    out_bytes, out_mime = normalize_image_bytes(raw, "image/png")
    assert out_mime == "image/png"
    with Image.open(io.BytesIO(out_bytes)) as result:
        assert result.format == "PNG"
        assert result.mode in ("RGBA", "LA")
        assert max(result.size) == 2048


def test_non_standard_bmp_format_is_normalized_to_jpeg():
    img = Image.new("RGB", (300, 200), color=(200, 80, 40))
    raw = _encode_image(img, "BMP")
    out_bytes, out_mime = normalize_image_bytes(raw, "image/bmp")
    assert out_mime == "image/jpeg"
    with Image.open(io.BytesIO(out_bytes)) as result:
        assert result.format == "JPEG"
        assert result.size == (300, 200)


def test_corrupt_image_bytes_fall_back_safely_without_raising():
    corrupt = b"not-a-valid-image-payload-12345"
    out_bytes, out_mime = normalize_image_bytes(corrupt, "image/png")
    assert out_bytes == corrupt
    assert out_mime == "image/png"
