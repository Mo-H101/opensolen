from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from pydantic import BaseModel

from app.services.files.hashing import calculate_hash
from app.services.files.repository import (
    count_files,
    count_files_with_path,
    create_file,
    delete_file as delete_file_record,
    get_file,
    get_file_by_hash,
    list_files,
)
from app.services.files.storage import StorageCategory, storage
from app.services.files.validation import (
    IMAGE_MIME_TO_EXT,
    validate_file,
    validate_image_file,
)


class StoredFile(BaseModel):
    id: str
    filename: str
    stored_path: str
    mime_type: str
    size: int
    file_hash: str | None = None
    created_at: str


def save_file(
    filename: str | None,
    data: bytes,
    mime_type: str | None = None,
    category: str = StorageCategory.KNOWLEDGE,
) -> StoredFile:
    """Validate, SHA-256 deduplicate, and store a file in OpenSolen's File Vault."""
    clean_name = validate_file(filename, data)
    file_hash = calculate_hash(data)

    existing = get_file_by_hash(file_hash)
    if existing is not None:
        existing_path = Path(existing["stored_path"])
        if not existing_path.exists():
            existing_path.parent.mkdir(parents=True, exist_ok=True)
            existing_path.write_bytes(data)
        return StoredFile(**existing)

    file_id = str(uuid4())
    extension = Path(clean_name).suffix.lower()
    stored_filename = f"{file_id}{extension}"
    stored_path = storage.save(
        category=category,
        filename=stored_filename,
        data=data,
    )

    resolved_mime = mime_type or (
        "application/pdf" if extension == ".pdf" else "text/plain"
    )
    created_at = datetime.now(timezone.utc).isoformat()

    create_file(
        file_id=file_id,
        filename=clean_name,
        stored_path=str(stored_path),
        mime_type=resolved_mime,
        size=len(data),
        file_hash=file_hash,
        created_at=created_at,
    )

    record = get_file(file_id)
    assert record is not None
    return StoredFile(**record)


def save_image_file(
    filename: str | None,
    data: bytes,
    mime_type: str | None = None,
    category: str = StorageCategory.CONVERSATIONS,
) -> StoredFile:
    """Validate magic bytes, SHA-256 deduplicate, and store an image in OpenSolen's File Vault."""
    clean_name, verified_mime = validate_image_file(filename, data, declared_mime=mime_type)
    file_hash = calculate_hash(data)

    existing = get_file_by_hash(file_hash)
    if existing is not None:
        existing_path = Path(existing["stored_path"])
        if not existing_path.exists():
            existing_path.parent.mkdir(parents=True, exist_ok=True)
            existing_path.write_bytes(data)
        return StoredFile(**existing)

    file_id = str(uuid4())
    extension = IMAGE_MIME_TO_EXT[verified_mime]
    stored_filename = f"{file_id}{extension}"
    stored_path = storage.save(
        category=category,
        filename=stored_filename,
        data=data,
    )

    created_at = datetime.now(timezone.utc).isoformat()
    create_file(
        file_id=file_id,
        filename=clean_name,
        stored_path=str(stored_path),
        mime_type=verified_mime,
        size=len(data),
        file_hash=file_hash,
        created_at=created_at,
    )

    record = get_file(file_id)
    assert record is not None
    return StoredFile(**record)


def get_files() -> list[dict[str, Any]]:
    return list_files()


def get_file_by_id(file_id: str) -> dict[str, Any] | None:
    return get_file(file_id)


def get_statistics() -> dict[str, int]:
    return {"total_files": count_files()}


def delete_file_by_id(file_id: str) -> bool:
    """
    Remove a stored file record, cascade-clean any linked knowledge sources
    and ChromaDB vectors, and delete the physical file if unreferenced.
    """
    record = get_file(file_id)
    if record is None:
        return False

    # Cascade cleanup for any linked knowledge sources + ChromaDB vectors
    from app.services.knowledge.ingestion import delete_sources_for_file

    delete_sources_for_file(file_id)

    delete_file_record(file_id)

    stored_path = record.get("stored_path")
    if stored_path and count_files_with_path(stored_path) == 0:
        storage.delete(Path(stored_path))

    return True
