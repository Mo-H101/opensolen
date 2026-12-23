from pathlib import Path

from app.core.config import settings
from app.services.files.exceptions import UnsafeFilenameError


class StorageCategory:
    KNOWLEDGE = "knowledge"
    CONVERSATIONS = "conversations"
    GENERATED = "generated"

    ALL = frozenset({KNOWLEDGE, CONVERSATIONS, GENERATED})


class StorageManager:
    def __init__(self) -> None:
        self._initialized_root: Path | None = None

    @property
    def root(self) -> Path:
        return settings.uploads_path.resolve()

    def _ensure_directories(self) -> None:
        root = self.root
        if self._initialized_root == root and root.exists():
            return
        root.mkdir(parents=True, exist_ok=True)
        for category in StorageCategory.ALL:
            (root / category).mkdir(parents=True, exist_ok=True)
        self._initialized_root = root

    def _assert_within_root(self, candidate: Path) -> Path:
        root = self.root
        resolved = candidate.resolve()
        try:
            resolved.relative_to(root)
        except ValueError as exc:
            raise UnsafeFilenameError(
                "Resolved storage path escapes uploads directory."
            ) from exc
        return resolved

    def save(self, category: str, filename: str, data: bytes) -> Path:
        if category not in StorageCategory.ALL:
            raise UnsafeFilenameError(f"Invalid storage category '{category}'.")
        if (
            not filename
            or "\x00" in filename
            or "/" in filename
            or "\\" in filename
            or ":" in filename
            or filename in {".", ".."}
            or ".." in filename
        ):
            raise UnsafeFilenameError("Invalid storage filename.")

        self._ensure_directories()
        target_dir = self._assert_within_root(self.root / category)
        target_dir.mkdir(parents=True, exist_ok=True)
        path = self._assert_within_root(target_dir / filename)
        path.write_bytes(data)
        return path

    def delete(self, path: Path) -> bool:
        try:
            resolved = self._assert_within_root(Path(path))
        except UnsafeFilenameError:
            return False
        if resolved.exists() and resolved.is_file():
            resolved.unlink()
            return True
        return False

    def exists(self, path: Path) -> bool:
        try:
            resolved = self._assert_within_root(Path(path))
        except UnsafeFilenameError:
            return False
        return resolved.exists()


storage = StorageManager()
