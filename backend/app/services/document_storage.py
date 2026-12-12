"""Private server-side file storage abstraction for uploaded client documents."""

from __future__ import annotations

import asyncio
import os
import re
import tempfile
from pathlib import Path
from uuid import UUID

from app.core.config import settings
from app.core.exceptions import DocumentValidationError

_SAFE_KEY_PATTERN = re.compile(r"^[A-Za-z0-9/_.-]+$")


class PrivateDocumentStorage:
    """Stores raw uploaded binaries in a non-public local directory safely."""

    def __init__(self, root_dir: str | Path | None = None) -> None:
        configured = root_dir if root_dir is not None else settings.document_storage_dir
        base = (
            Path(configured)
            if configured
            else Path(tempfile.gettempdir()) / "briefready_private_documents"
        )
        self._root_dir = base.resolve()

    @property
    def root_dir(self) -> Path:
        return self._root_dir

    @staticmethod
    def build_storage_key(project_id: UUID, document_id: UUID, file_format: str) -> str:
        """Generate a safe opaque server-side storage key using UUIDs only."""
        ext = "pdf" if file_format.upper() == "PDF" else "docx"
        return f"projects/{project_id}/{document_id}.{ext}"

    def resolve_safe_path(self, storage_key: str) -> Path:
        """Resolve storage_key inside root_dir while strictly preventing path traversal."""
        if (
            not storage_key
            or len(storage_key) > 255
            or storage_key.startswith("/")
            or "\\" in storage_key
            or ".." in storage_key
            or not _SAFE_KEY_PATTERN.fullmatch(storage_key)
        ):
            raise DocumentValidationError(message="Invalid internal document storage key.")

        candidate = (self._root_dir / storage_key).resolve()
        if not candidate.is_relative_to(self._root_dir):
            raise DocumentValidationError(message="Invalid internal document storage path.")
        return candidate

    def _write_sync(self, path: Path, content: bytes) -> None:
        self._root_dir.mkdir(parents=True, exist_ok=True)
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self._root_dir, 0o700)
            os.chmod(path.parent, 0o700)
        except OSError:
            pass
        path.write_bytes(content)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass

    def _read_sync(self, path: Path) -> bytes:
        if not path.is_file():
            raise FileNotFoundError("Stored document file could not be located.")
        return path.read_bytes()

    def _delete_sync(self, path: Path) -> None:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
        # Clean up empty parent project folder silently when applicable
        try:
            if path.parent != self._root_dir and path.parent.is_dir():
                next(path.parent.iterdir(), None) is None and path.parent.rmdir()
        except OSError:
            pass

    async def save_bytes(self, storage_key: str, content: bytes) -> None:
        """Persist document binary safely outside any static/public directory."""
        target = self.resolve_safe_path(storage_key)
        await asyncio.to_thread(self._write_sync, target, content)

    async def read_bytes(self, storage_key: str) -> bytes:
        """Load stored private document bytes off the event loop."""
        target = self.resolve_safe_path(storage_key)
        return await asyncio.to_thread(self._read_sync, target)

    async def delete_object(self, storage_key: str | None) -> None:
        """Delete a private stored document cleanly when present."""
        if not storage_key:
            return
        try:
            target = self.resolve_safe_path(storage_key)
        except DocumentValidationError:
            return
        await asyncio.to_thread(self._delete_sync, target)
