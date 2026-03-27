"""
Phase 5 — Zotero Import Button
Tests for AC-09, AC-11: SSE endpoint guard and streaming events.
"""
import json
import os
import sys
import uuid
import tempfile
from pathlib import Path
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_user():
    from app.schemas.user import CurrentUser
    return CurrentUser(id=uuid.uuid4(), email="test@example.com")


def _make_app(local_mode: str = "true"):
    """Return (TestClient, mock_db) with LOCAL_MODE patched at module level."""
    from app.api.paper_upload_api import paper_upload_router
    from app.auth.dependencies import get_required_user
    from app.database.database import get_db

    user = _make_user()
    mock_db = MagicMock()

    app = FastAPI()
    app.include_router(paper_upload_router, prefix="/api/paper/upload")
    app.dependency_overrides[get_required_user] = lambda: user
    app.dependency_overrides[get_db] = lambda: mock_db

    return app, user, mock_db


def _parse_events(response_text: str) -> list[dict]:
    """Split response by END_OF_STREAM delimiter and parse JSON events."""
    END_DELIMITER = "END_OF_STREAM"
    return [
        json.loads(part)
        for part in response_text.split(END_DELIMITER)
        if part.strip()
    ]


# Minimal valid PDF bytes
_VALID_PDF = (
    b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\n"
    b"xref\n0 1\n0000000000 65535 f \n"
    b"trailer\n<< /Size 1 /Root 1 0 R >>\nstartxref\n9\n%%EOF"
)


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestImportZoteroGuard:
    """AC-11: endpoint returns 403 when LOCAL_MODE is not set."""

    def test_returns_403_when_local_mode_false(self):
        app, user, mock_db = _make_app()
        with patch("app.api.paper_upload_api.LOCAL_MODE", False):
            client = TestClient(app, raise_server_exceptions=True)
            response = client.post(
                "/api/paper/upload/import-zotero",
                json={"directory": "/tmp"},
            )
        assert response.status_code == 403

    def test_returns_400_when_directory_not_found(self):
        app, user, mock_db = _make_app()
        with patch("app.api.paper_upload_api.LOCAL_MODE", True):
            client = TestClient(app, raise_server_exceptions=True)
            response = client.post(
                "/api/paper/upload/import-zotero",
                json={"directory": "/nonexistent/path/that/does/not/exist"},
            )
        assert response.status_code == 400


class TestImportZoteroStreaming:
    """AC-11: SSE stream contains correct events."""

    def test_skipped_event_when_hash_exists(self):
        """When paper_crud.get_by_source_hash returns a Paper, SKIPPED is streamed."""
        app, user, mock_db = _make_app()

        with tempfile.TemporaryDirectory() as tmp_dir:
            pdf_path = Path(tmp_dir) / "paper.pdf"
            pdf_path.write_bytes(_VALID_PDF)

            existing_paper = MagicMock()
            existing_paper.id = uuid.uuid4()

            with patch("app.api.paper_upload_api.LOCAL_MODE", True), \
                 patch("app.api.paper_upload_api.paper_crud") as mock_crud:
                mock_crud.get_by_source_hash.return_value = existing_paper

                client = TestClient(app, raise_server_exceptions=True)
                response = client.post(
                    "/api/paper/upload/import-zotero",
                    json={"directory": tmp_dir},
                )

        assert response.status_code == 200
        events = _parse_events(response.text)
        file_events = [e for e in events if e.get("status") != "DONE"]
        assert len(file_events) == 1
        assert file_events[0]["status"] == "SKIPPED"
        assert file_events[0]["filename"] == "paper.pdf"
        assert "already exists" in file_events[0].get("reason", "")

    def test_done_event_has_correct_counts(self):
        """DONE event has imported/skipped/failed counts matching actual results."""
        app, user, mock_db = _make_app()

        with tempfile.TemporaryDirectory() as tmp_dir:
            # Two PDFs: one already imported (skipped), one new (imported)
            (Path(tmp_dir) / "old.pdf").write_bytes(_VALID_PDF)
            (Path(tmp_dir) / "new.pdf").write_bytes(_VALID_PDF + b" extra")

            existing_paper = MagicMock()
            existing_paper.id = uuid.uuid4()
            mock_job = MagicMock()
            mock_job.id = uuid.uuid4()

            def hash_lookup(db, file_hash, user=None):
                # Return existing paper only for the first file's hash
                import hashlib
                old_hash = hashlib.sha256(_VALID_PDF).hexdigest()
                return existing_paper if file_hash == old_hash else None

            with patch("app.api.paper_upload_api.LOCAL_MODE", True), \
                 patch("app.api.paper_upload_api.paper_crud") as mock_crud, \
                 patch("app.api.paper_upload_api.paper_upload_job_crud") as mock_job_crud, \
                 patch("app.api.paper_upload_api.jobs_client") as mock_jobs:
                mock_crud.get_by_source_hash.side_effect = hash_lookup
                mock_job_crud.create.return_value = mock_job
                mock_jobs.submit_pdf_processing_job_with_upload = AsyncMock(return_value="task-123")

                client = TestClient(app, raise_server_exceptions=True)
                response = client.post(
                    "/api/paper/upload/import-zotero",
                    json={"directory": tmp_dir},
                )

        assert response.status_code == 200
        events = _parse_events(response.text)
        done = next(e for e in events if e.get("status") == "DONE")
        assert done["skipped"] == 1
        assert done["imported"] == 1
        assert done["failed"] == 0

    def test_failed_event_when_jobs_client_raises(self):
        """When jobs_client raises, a FAILED event is streamed and counts are correct."""
        app, user, mock_db = _make_app()

        with tempfile.TemporaryDirectory() as tmp_dir:
            (Path(tmp_dir) / "broken.pdf").write_bytes(_VALID_PDF)
            mock_job = MagicMock()
            mock_job.id = uuid.uuid4()

            with patch("app.api.paper_upload_api.LOCAL_MODE", True), \
                 patch("app.api.paper_upload_api.paper_crud") as mock_crud, \
                 patch("app.api.paper_upload_api.paper_upload_job_crud") as mock_job_crud, \
                 patch("app.api.paper_upload_api.jobs_client") as mock_jobs:
                mock_crud.get_by_source_hash.return_value = None
                mock_job_crud.create.return_value = mock_job
                mock_jobs.submit_pdf_processing_job_with_upload = AsyncMock(
                    side_effect=Exception("connection refused")
                )

                client = TestClient(app, raise_server_exceptions=True)
                response = client.post(
                    "/api/paper/upload/import-zotero",
                    json={"directory": tmp_dir},
                )

        assert response.status_code == 200
        events = _parse_events(response.text)
        failed_events = [e for e in events if e.get("status") == "FAILED"]
        assert len(failed_events) == 1
        assert failed_events[0]["filename"] == "broken.pdf"
        done = next(e for e in events if e.get("status") == "DONE")
        assert done["failed"] == 1
        assert done["imported"] == 0
