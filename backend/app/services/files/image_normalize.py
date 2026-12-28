"""
Native Python (MIT-CMU Pillow) inbound vision image normalization.

Replaces LGPL-3.0-or-later `sharp` / `libvips` in the Node router while preserving
100% of vision/image quality and matching upstream `image-normalize.ts` behavior:
- Fast pass-through for JPEG/PNG/WebP images <= 1024 KB and <= 2048 px on the long edge.
- Decompression-bomb guard: skips decoding if width * height > 67,108,864 (64 Mi pixels).
- Applies EXIF orientation before resizing.
- Resizes long edge to <= 2048 px using Lanczos resampling.
- Preserves PNG only when the image genuinely contains non-opaque alpha pixels (< 255);
  otherwise encodes as JPEG quality 90 (`image/jpeg`).
- Never raises on corrupt or unsupported payloads: gracefully falls back to the original bytes.
"""

from __future__ import annotations

import io
import logging
from typing import Tuple

from PIL import Image, ImageOps

logger = logging.getLogger("opensolen.image_normalize")

DEFAULT_THRESHOLD_BYTES: int = 1024 * 1024  # 1024 KB
DEFAULT_MAX_DIMENSION: int = 2048
DEFAULT_JPEG_QUALITY: int = 90
DEFAULT_MAX_PIXELS: int = 67_108_864  # 64 Mi pixels

PASSTHROUGH_MIMES: frozenset[str] = frozenset({"image/jpeg", "image/png", "image/webp"})


def _has_real_transparency(img: Image.Image) -> bool:
    """Return True only when the image carries an alpha channel with at least one pixel < 255."""
    if img.mode in ("RGBA", "LA"):
        alpha = img.getchannel("A")
        extrema = alpha.getextrema()
        if isinstance(extrema, tuple) and len(extrema) == 2:
            return int(extrema[0]) < 255
        return False
    if img.mode == "P" and "transparency" in img.info:
        rgba = img.convert("RGBA")
        alpha = rgba.getchannel("A")
        extrema = alpha.getextrema()
        if isinstance(extrema, tuple) and len(extrema) == 2:
            return int(extrema[0]) < 255
    return False


def normalize_image_bytes(
    raw: bytes,
    mime_type: str,
    *,
    threshold_bytes: int = DEFAULT_THRESHOLD_BYTES,
    max_dimension: int = DEFAULT_MAX_DIMENSION,
    quality: int = DEFAULT_JPEG_QUALITY,
    max_pixels: int = DEFAULT_MAX_PIXELS,
) -> Tuple[bytes, str]:
    """Normalize large, oversized, or non-standard vision images cleanly via Pillow."""
    clean_mime = (mime_type or "image/png").strip().lower()
    if not raw:
        return raw, clean_mime

    orig_max_pixels = Image.MAX_IMAGE_PIXELS
    try:
        # Allow Pillow to read header up to max_pixels (avoid Pillow's default warning/exception)
        Image.MAX_IMAGE_PIXELS = None
        with Image.open(io.BytesIO(raw)) as img:
            width, height = img.size
            if width <= 0 or height <= 0:
                return raw, clean_mime
            if (width * height) > max_pixels:
                logger.warning(
                    "Skipping image normalization: %dx%d exceeds max_pixels=%d",
                    width,
                    height,
                    max_pixels,
                )
                return raw, clean_mime

            needs_resize = max(width, height) > max_dimension
            is_standard_mime = clean_mime in PASSTHROUGH_MIMES
            is_over_size = len(raw) > threshold_bytes

            if is_standard_mime and not needs_resize and not is_over_size:
                return raw, clean_mime

            img.load()
            normalized = ImageOps.exif_transpose(img)
            w, h = normalized.size
            if max(w, h) > max_dimension:
                normalized.thumbnail(
                    (max_dimension, max_dimension),
                    Image.Resampling.LANCZOS,
                )

            keep_png = _has_real_transparency(normalized)
            out_buf = io.BytesIO()
            if keep_png:
                if normalized.mode not in ("RGBA", "LA"):
                    normalized = normalized.convert("RGBA")
                normalized.save(out_buf, format="PNG", optimize=True)
                out_mime = "image/png"
            else:
                if normalized.mode in ("RGBA", "LA", "P"):
                    rgba = normalized.convert("RGBA")
                    bg = Image.new("RGB", rgba.size, (255, 255, 255))
                    bg.paste(rgba, mask=rgba.getchannel("A"))
                    rgb = bg
                elif normalized.mode != "RGB":
                    rgb = normalized.convert("RGB")
                else:
                    rgb = normalized
                rgb.save(
                    out_buf,
                    format="JPEG",
                    quality=max(1, min(100, int(quality))),
                    optimize=True,
                )
                out_mime = "image/jpeg"

            result_bytes = out_buf.getvalue()
            # If we only transcoded due to size (not resize or non-standard format) and the
            # output somehow grew larger than the original, keep the smaller original bytes.
            if is_standard_mime and not needs_resize and len(result_bytes) >= len(raw):
                return raw, clean_mime
            return result_bytes, out_mime
    except Exception as exc:
        logger.debug("Image normalization fallback to original bytes (%s): %s", clean_mime, exc)
        return raw, clean_mime
    finally:
        Image.MAX_IMAGE_PIXELS = orig_max_pixels
