# S3 storage has been replaced by local filesystem storage for the desktop app.
# This shim re-exports the local storage service under the original name so all
# existing callers continue to work without changes.
from app.helpers.local_storage import LocalStorageService, s3_service

__all__ = ["LocalStorageService", "s3_service"]
