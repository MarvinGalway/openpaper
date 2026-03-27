"""
Local filesystem storage adapter — replaces S3/MinIO for the desktop app.

Files are stored under ~/.openpaper/files/{object_key}.
The object_key format is "{uuid_prefix}/{filename}".
Files are served via GET /api/files/{object_key} (path parameter).
"""

import logging
import os
import shutil
import uuid
from io import BytesIO
from pathlib import Path
from typing import Dict, List, Optional

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

# Base directory for all uploaded files
_FILES_DIR = Path.home() / ".openpaper" / "files"

# Base URL prefix for serving files via the FastAPI endpoint
_FILE_URL_PREFIX = "/api/files"


def _ensure_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)


class LocalStorageService:
    """
    Drop-in replacement for S3Service using the local filesystem.

    Methods mirror the S3Service interface so all callers work unchanged.
    """

    def __init__(self) -> None:
        _ensure_dir(_FILES_DIR)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _object_path(self, object_key: str) -> Path:
        """Return the absolute filesystem path for an object_key."""
        return _FILES_DIR / object_key

    def _url_from_key(self, object_key: str) -> str:
        """Return the URL that the FastAPI file-serving endpoint exposes."""
        return f"{_FILE_URL_PREFIX}/{object_key}"

    # ------------------------------------------------------------------
    # Core upload / delete
    # ------------------------------------------------------------------

    async def upload_file(self, file: BytesIO, filename: str) -> tuple[str, str]:
        """
        Write a BytesIO object to local storage.

        Returns (object_key, file_url).
        """
        sanitized = filename.replace(" ", "_")
        prefix = str(uuid.uuid4())
        object_key = f"{prefix}/{sanitized}"
        dest = self._object_path(object_key)
        _ensure_dir(dest.parent)
        dest.write_bytes(file.read())
        return object_key, self._url_from_key(object_key)

    def upload_any_file(
        self, file_path: str, original_filename: str, content_type: str
    ) -> tuple[str, str]:
        """Upload from a disk path. Returns (object_key, file_url)."""
        sanitized = original_filename.replace(" ", "_")
        prefix = str(uuid.uuid4())
        object_key = f"{prefix}/{sanitized}"
        dest = self._object_path(object_key)
        _ensure_dir(dest.parent)
        shutil.copy2(file_path, dest)
        return object_key, self._url_from_key(object_key)

    def upload_any_file_from_bytes(
        self, data: bytes, filename: str, content_type: str
    ) -> tuple[str, str]:
        """Upload raw bytes. Returns (object_key, file_url)."""
        sanitized = filename.replace(" ", "_")
        prefix = str(uuid.uuid4())
        object_key = f"{prefix}/{sanitized}"
        dest = self._object_path(object_key)
        _ensure_dir(dest.parent)
        dest.write_bytes(data)
        return object_key, self._url_from_key(object_key)

    def delete_file(self, object_key: str) -> bool:
        """Delete a file from local storage."""
        try:
            path = self._object_path(object_key)
            if path.exists():
                path.unlink()
            return True
        except Exception as e:
            logger.error(f"Error deleting local file {object_key}: {e}")
            return False

    # ------------------------------------------------------------------
    # File metadata
    # ------------------------------------------------------------------

    def get_file_size_in_kb(self, object_key: str) -> Optional[int]:
        """Return file size in KB, or None if not found."""
        try:
            path = self._object_path(object_key)
            if path.exists():
                return path.stat().st_size // 1024
            return None
        except Exception as e:
            logger.error(f"Error getting file size for {object_key}: {e}")
            return None

    def get_file_bytes(self, object_key: str) -> Optional[bytes]:
        """Return the raw bytes of a stored file."""
        try:
            path = self._object_path(object_key)
            if path.exists():
                return path.read_bytes()
            return None
        except Exception as e:
            logger.error(f"Error reading local file {object_key}: {e}")
            return None

    def get_file_path(self, object_key: str) -> Path:
        """Return the absolute Path for an object_key (for direct file access)."""
        return self._object_path(object_key)

    # ------------------------------------------------------------------
    # URL methods (presigned URL compatibility shim)
    #
    # For local storage there is no expiry — the /api/files/ endpoint
    # always serves the file as long as it exists.
    # ------------------------------------------------------------------

    def generate_presigned_url(
        self, object_key: str, expiration: int = 86400
    ) -> Optional[str]:
        """Return the local serving URL (no actual signing)."""
        return self._url_from_key(object_key)

    def get_cached_presigned_url(
        self,
        db: Session,
        paper_id: str,
        object_key: str,
        expiration: int = 86400,
        current_user=None,
    ) -> Optional[str]:
        """Return the local serving URL directly (no caching needed)."""
        if not object_key:
            return None
        return self._url_from_key(object_key)

    def get_cached_presigned_url_by_owner(
        self,
        db: Session,
        paper_id: str,
        object_key: str,
        owner_id: str,
        expiration: int = 86400,
    ) -> Optional[str]:
        """Return the local serving URL directly."""
        if not object_key:
            return None
        return self._url_from_key(object_key)

    def get_cached_presigned_urls_bulk(
        self,
        db: Session,
        papers: list,
        expiration: int = 86400,
    ) -> Dict[str, Optional[str]]:
        """Return local serving URLs for all papers."""
        result: Dict[str, Optional[str]] = {}
        for paper in papers:
            paper_id = str(paper.id)
            if paper.s3_object_key:
                result[paper_id] = self._url_from_key(str(paper.s3_object_key))
            elif paper.file_url:
                result[paper_id] = str(paper.file_url)
            else:
                result[paper_id] = None
        return result

    def invalidate_cached_url(
        self, db: Session, paper_id: str, current_user=None
    ) -> bool:
        """No-op — local URLs never expire."""
        return True

    # ------------------------------------------------------------------
    # File duplication
    # ------------------------------------------------------------------

    def duplicate_file(
        self, source_object_key: str, new_filename: str
    ) -> tuple[str, str]:
        """Copy a stored file under a new key. Returns (new_key, new_url)."""
        source = self._object_path(source_object_key)
        if not source.exists():
            raise FileNotFoundError(f"Source file not found: {source_object_key}")
        sanitized = new_filename.replace(" ", "_")
        prefix = str(uuid.uuid4())
        new_key = f"{prefix}/{sanitized}"
        dest = self._object_path(new_key)
        _ensure_dir(dest.parent)
        shutil.copy2(source, dest)
        return new_key, self._url_from_key(new_key)

    def duplicate_file_from_url(self, url: str, new_filename: str) -> tuple[str, str]:
        """
        Duplicate a file referenced by its local serving URL.

        The URL is expected to be in the form /api/files/{object_key}.
        """
        prefix = f"{_FILE_URL_PREFIX}/"
        if not url.startswith(prefix):
            raise ValueError(f"URL is not a local file URL: {url}")
        source_key = url[len(prefix):]
        return self.duplicate_file(source_key, new_filename)


# Singleton — all callers import this just like the old `s3_service`
s3_service = LocalStorageService()
