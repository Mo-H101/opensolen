from pathlib import Path

from app.core.config import settings
from app.services.files.exceptions import (
    FileTooLargeError,
    FileValidationError,
    InvalidExtensionError,
    InvalidMimeTypeError,
    UnsafeFilenameError,
)

ALLOWED_IMAGE_MIMES: frozenset[str] = frozenset(
    {
        "image/png",
        "image/jpeg",
        "image/webp",
        "image/gif",
    }
)

IMAGE_MIME_TO_EXT: dict[str, str] = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
    "image/gif": ".gif",
}

IMAGE_EXT_TO_MIMES: dict[str, frozenset[str]] = {
    ".png": frozenset({"image/png"}),
    ".jpg": frozenset({"image/jpeg"}),
    ".jpeg": frozenset({"image/jpeg"}),
    ".webp": frozenset({"image/webp"}),
    ".gif": frozenset({"image/gif"}),
}

_WINDOWS_RESERVED_NAMES: frozenset[str] = frozenset(
    {
        "con",
        "prn",
        "aux",
        "nul",
        *(f"com{i}" for i in range(1, 10)),
        *(f"lpt{i}" for i in range(1, 10)),
    }
)


def sanitize_filename(filename: str | None) -> str:
    if not filename or not filename.strip():
        raise UnsafeFilenameError("Filename is missing.")

    raw = filename.strip()
    if "\x00" in raw or any(ord(ch) < 32 for ch in raw):
        raise UnsafeFilenameError("Filename contains invalid control characters.")

    if "/" in raw or "\\" in raw or ":" in raw or ".." in raw:
        raise UnsafeFilenameError(
            "Filename must not contain path separators, traversal sequences, or drive/stream prefixes."
        )

    cleaned = Path(raw).name
    if not cleaned or cleaned in {".", ".."} or cleaned != raw:
        raise UnsafeFilenameError("Invalid filename.")

    if len(cleaned) > 255:
        raise UnsafeFilenameError("Filename is too long.")

    stem = Path(cleaned).stem.strip().lower()
    if stem in _WINDOWS_RESERVED_NAMES:
        raise UnsafeFilenameError("Filename uses a reserved system name.")

    return cleaned


def _validate_extension(filename: str) -> None:
    extension = Path(filename).suffix.lower()
    allowed = {ext.lower() for ext in settings.allowed_upload_extensions}
    if extension not in allowed:
        supported = ", ".join(sorted(allowed))
        raise InvalidExtensionError(
            f"Unsupported file type '{extension or '(none)'}'. Allowed: {supported}"
        )


def _validate_size(data: bytes) -> None:
    if not data:
        raise FileValidationError("Uploaded file is empty.")
    if len(data) > settings.max_upload_bytes:
        raise FileTooLargeError(
            f"File exceeds maximum upload size of {settings.max_upload_mb} MB."
        )


def validate_file(filename: str | None, data: bytes) -> str:
    """Validate a file before storage and return the sanitized filename."""
    clean_name = sanitize_filename(filename)
    _validate_extension(clean_name)
    _validate_size(data)
    return clean_name


def detect_image_mime(data: bytes) -> str | None:
    """Inspect magic bytes to detect an allowed image MIME type."""
    if not data or len(data) < 12:
        return None
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    return None


def validate_image_file(
    filename: str | None,
    data: bytes,
    declared_mime: str | None = None,
) -> tuple[str, str]:
    """
    Strictly validate an uploaded image by size, allowed MIME type, and
    file magic bytes. Rejects spoofed or non-image payloads.

    Returns `(sanitized_filename, verified_mime_type)`.
    """
    if not data:
        raise FileValidationError("Uploaded image is empty.")
    if len(data) > settings.max_image_upload_bytes:
        raise FileTooLargeError(
            f"Image exceeds maximum upload size of {settings.max_image_upload_mb} MB."
        )

    detected_mime = detect_image_mime(data)
    if detected_mime is None or detected_mime not in ALLOWED_IMAGE_MIMES:
        raise InvalidMimeTypeError(
            "Invalid or unsupported image content. Allowed formats: PNG, JPEG, WebP, GIF."
        )

    normalized_declared = (declared_mime or "").split(";")[0].strip().lower()
    if normalized_declared and normalized_declared != "application/octet-stream":
        if normalized_declared == "image/jpg":
            normalized_declared = "image/jpeg"
        if normalized_declared not in ALLOWED_IMAGE_MIMES:
            raise InvalidMimeTypeError(
                f"Unsupported image MIME type '{normalized_declared}'."
            )
        if normalized_declared != detected_mime:
            raise InvalidMimeTypeError(
                f"Image content ({detected_mime}) does not match declared MIME type ({normalized_declared})."
            )

    default_ext = IMAGE_MIME_TO_EXT[detected_mime]
    raw_name = (filename or "").strip() or f"pasted-image{default_ext}"
    clean_name = sanitize_filename(raw_name)
    ext = Path(clean_name).suffix.lower()

    if not ext:
        clean_name = f"{clean_name}{default_ext}"
    elif ext not in IMAGE_EXT_TO_MIMES:
        raise InvalidExtensionError(
            f"Unsupported image extension '{ext}'. Allowed: .png, .jpg, .jpeg, .webp, .gif"
        )
    elif detected_mime not in IMAGE_EXT_TO_MIMES[ext]:
        raise InvalidMimeTypeError(
            f"Image content ({detected_mime}) does not match file extension '{ext}'."
        )

    return clean_name, detected_mime
