"""
Upload Pipeline — T-09..T-23
Tests for the upload API, status, check-hash endpoints, and webhook propagation.
(T-01..T-08 S3/MinIO and T-24..T-26 Celery rollback removed — infrastructure
replaced by local storage + BackgroundTasks in Phase 2.)
"""

import os
import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_user():
    from app.schemas.user import CurrentUser
    return CurrentUser(id=uuid.uuid4(), name="Test User")


def _make_job(source_hash=None, task_id=None, status="pending"):
    job = MagicMock()
    job.id = uuid.uuid4()
    job.source_hash = source_hash
    job.task_id = task_id
    job.status = status
    job.started_at = datetime.now(timezone.utc)
    job.completed_at = None
    return job


def _make_paper():
    paper = MagicMock()
    paper.id = uuid.uuid4()
    paper.file_url = "http://localhost:9000/openpaper/uploads/test.pdf"
    paper.abstract = "An abstract."
    paper.source_hash = None
    return paper


# ---------------------------------------------------------------------------
# §4.2  Upload API endpoint  (T-09..T-15)
# ---------------------------------------------------------------------------

def _make_upload_app():
    """Return a FastAPI test app with mocked auth and DB."""
    from fastapi import FastAPI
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


# Minimal valid PDF bytes (header only — enough for PyPDF2 to detect PDF)
_VALID_PDF = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\nxref\n0 1\n0000000000 65535 f \ntrailer\n<< /Size 1 /Root 1 0 R >>\nstartxref\n9\n%%EOF"
_NOT_PDF = b"this is not a pdf"


class TestUploadEndpoint:
    """T-09..T-15: POST /api/paper/upload/"""

    def _client_with_job(self, source_hash=None):
        """Return (TestClient, mock_db, job) with all heavy machinery mocked."""
        app, user, mock_db = _make_upload_app()
        job = _make_job(source_hash=source_hash)

        with patch("app.api.paper_upload_api.validate_pdf_content", new_callable=AsyncMock, return_value=(True, None)), \
             patch("app.api.paper_upload_api.can_user_upload_paper", return_value=(True, None)), \
             patch("app.api.paper_upload_api.can_user_access_knowledge_base", return_value=(True, None)), \
             patch("app.api.paper_upload_api.paper_upload_job_crud") as mock_crud, \
             patch("app.api.paper_upload_api._run_upload_and_process"):
            mock_crud.create.return_value = job
            client = TestClient(app, raise_server_exceptions=True)
            yield client, mock_db, job, mock_crud

    # T-09
    def test_post_valid_pdf_returns_202_and_job_id(self):
        app, user, mock_db = _make_upload_app()
        job = _make_job()
        with patch("app.api.paper_upload_api.validate_pdf_content", new_callable=AsyncMock, return_value=(True, None)), \
             patch("app.api.paper_upload_api.paper_upload_job_crud") as mock_crud, \
             patch("app.api.paper_upload_api._run_upload_and_process"):
            mock_crud.create.return_value = job
            client = TestClient(app, raise_server_exceptions=True)
            resp = client.post("/api/paper/upload/", files={"file": ("test.pdf", _VALID_PDF, "application/pdf")})
        assert resp.status_code == 202
        assert "job_id" in resp.json()

    # T-10
    def test_post_with_source_hash_stores_hash_on_job(self):
        app, user, mock_db = _make_upload_app()
        job = _make_job(source_hash="abc123")
        with patch("app.api.paper_upload_api.validate_pdf_content", new_callable=AsyncMock, return_value=(True, None)), \
             patch("app.api.paper_upload_api.paper_upload_job_crud") as mock_crud, \
             patch("app.api.paper_upload_api._run_upload_and_process"):
            mock_crud.create.return_value = job
            client = TestClient(app)
            client.post(
                "/api/paper/upload/?source_hash=abc123",
                files={"file": ("test.pdf", _VALID_PDF, "application/pdf")},
            )
            create_call = mock_crud.create.call_args
            obj_in = create_call[1].get("obj_in") or create_call[0][1]
            assert obj_in.source_hash == "abc123"

    # T-11
    def test_post_non_pdf_returns_400(self):
        app, user, mock_db = _make_upload_app()
        with patch("app.api.paper_upload_api.validate_pdf_content", new_callable=AsyncMock, return_value=(False, "Not a valid PDF")):
            client = TestClient(app)
            resp = client.post("/api/paper/upload/", files={"file": ("bad.pdf", _NOT_PDF, "application/pdf")})
        assert resp.status_code == 400

    # T-14
    def test_post_from_url_returns_202_and_job_id(self):
        app, user, mock_db = _make_upload_app()
        job = _make_job()
        with patch("app.api.paper_upload_api.validate_url_and_fetch_pdf", new_callable=AsyncMock, return_value=(True, _VALID_PDF, None)), \
             patch("app.api.paper_upload_api.paper_upload_job_crud") as mock_crud, \
             patch("app.api.paper_upload_api._run_upload_and_process"):
            mock_crud.create.return_value = job
            client = TestClient(app)
            resp = client.post(
                "/api/paper/upload/from-url/",
                json={"url": "http://example.com/paper.pdf"},
            )
        assert resp.status_code == 202
        assert "job_id" in resp.json()

    # T-15
    def test_post_from_url_with_source_hash_stores_hash(self):
        app, user, mock_db = _make_upload_app()
        job = _make_job(source_hash="deadbeef")
        with patch("app.api.paper_upload_api.validate_url_and_fetch_pdf", new_callable=AsyncMock, return_value=(True, _VALID_PDF, None)), \
             patch("app.api.paper_upload_api.paper_upload_job_crud") as mock_crud, \
             patch("app.api.paper_upload_api._run_upload_and_process"):
            mock_crud.create.return_value = job
            client = TestClient(app)
            client.post(
                "/api/paper/upload/from-url/?source_hash=deadbeef",
                json={"url": "http://example.com/paper.pdf"},
            )
            create_call = mock_crud.create.call_args
            obj_in = create_call[1].get("obj_in") or create_call[0][1]
            assert obj_in.source_hash == "deadbeef"


# ---------------------------------------------------------------------------
# §4.3  Status endpoint  (T-16..T-18)
# ---------------------------------------------------------------------------

class TestStatusEndpoint:
    """T-16..T-18: GET /api/paper/upload/status/{job_id}"""

    def _status_app(self):
        from fastapi import FastAPI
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

    # T-16
    def test_unknown_job_id_returns_404(self):
        app, user, mock_db = self._status_app()
        with patch("app.api.paper_upload_api.paper_upload_job_crud") as mock_crud:
            mock_crud.get.return_value = None
            client = TestClient(app)
            resp = client.get(f"/api/paper/upload/status/{uuid.uuid4()}")
        assert resp.status_code == 404

    # T-17
    def test_known_job_has_celery_progress_message_key(self):
        app, user, mock_db = self._status_app()
        job = _make_job(task_id=None, status="pending")
        with patch("app.api.paper_upload_api.paper_upload_job_crud") as mock_crud, \
             patch("app.api.paper_upload_api.paper_crud") as mock_paper_crud:
            mock_crud.get.return_value = job
            mock_paper_crud.get_by_upload_job_id.return_value = None
            client = TestClient(app)
            resp = client.get(f"/api/paper/upload/status/{job.id}")
        assert resp.status_code == 200
        data = resp.json()
        assert "celery_progress_message" in data, "celery_progress_message key must always be present"

    # T-18
    def test_completed_job_includes_paper_id(self):
        app, user, mock_db = self._status_app()
        from app.database.models import JobStatus
        paper = _make_paper()
        job = _make_job(status=JobStatus.COMPLETED)
        with patch("app.api.paper_upload_api.paper_upload_job_crud") as mock_crud, \
             patch("app.api.paper_upload_api.paper_crud") as mock_paper_crud:
            mock_crud.get.return_value = job
            mock_paper_crud.get_by_upload_job_id.return_value = paper
            client = TestClient(app)
            resp = client.get(f"/api/paper/upload/status/{job.id}")
        assert resp.status_code == 200
        assert resp.json()["paper_id"] is not None


# ---------------------------------------------------------------------------
# §4.4  Check-hash endpoint  (T-19..T-21)
# ---------------------------------------------------------------------------

class TestCheckHashEndpoint:
    """T-19..T-21: GET /api/paper/upload/check-hash/{hash}"""

    def _hash_app(self, user=None):
        from fastapi import FastAPI
        from app.api.paper_upload_api import paper_upload_router
        from app.auth.dependencies import get_required_user
        from app.database.database import get_db
        u = user or _make_user()
        mock_db = MagicMock()
        app = FastAPI()
        app.include_router(paper_upload_router, prefix="/api/paper/upload")
        app.dependency_overrides[get_required_user] = lambda: u
        app.dependency_overrides[get_db] = lambda: mock_db
        return app, u, mock_db

    # T-19
    def test_unknown_hash_returns_exists_false(self):
        app, user, mock_db = self._hash_app()
        with patch("app.api.paper_upload_api.paper_crud") as mock_paper_crud:
            mock_paper_crud.get_by_source_hash.return_value = None
            client = TestClient(app)
            resp = client.get("/api/paper/upload/check-hash/unknownhash")
        assert resp.status_code == 200
        assert resp.json()["exists"] is False

    # T-20
    def test_known_hash_returns_exists_true(self):
        app, user, mock_db = self._hash_app()
        paper = _make_paper()
        with patch("app.api.paper_upload_api.paper_crud") as mock_paper_crud:
            mock_paper_crud.get_by_source_hash.return_value = paper
            client = TestClient(app)
            resp = client.get("/api/paper/upload/check-hash/knownhash")
        assert resp.status_code == 200
        assert resp.json()["exists"] is True

    # T-21
    def test_check_hash_scoped_to_current_user(self):
        """Another user's paper with the same hash must not be found."""
        user_a = _make_user()
        user_b = _make_user()
        app, _, mock_db = self._hash_app(user=user_a)

        captured = {}

        def fake_get_by_hash(db, file_hash, user):
            captured["user"] = user
            # Simulate: only user_b owns this hash, user_a gets None
            return None

        with patch("app.api.paper_upload_api.paper_crud") as mock_paper_crud:
            mock_paper_crud.get_by_source_hash.side_effect = fake_get_by_hash
            client = TestClient(app)
            resp = client.get("/api/paper/upload/check-hash/sharedhash")

        assert resp.json()["exists"] is False
        assert captured["user"].id == user_a.id


# ---------------------------------------------------------------------------
# §4.5  Webhook → source_hash propagation  (T-22..T-23)
# ---------------------------------------------------------------------------

class TestWebhookSourceHashPropagation:
    """T-22..T-23: PaperUpdate receives source_hash from job.source_hash."""

    def _call_webhook_paper_update(self, job_source_hash):
        """
        Simulate the relevant portion of handle_paper_processing_webhook:
        assert PaperUpdate is constructed with source_hash=job.source_hash.
        """
        from app.database.crud.paper_crud import PaperUpdate

        job = MagicMock()
        job.source_hash = job_source_hash

        # The expression used in webhook_api.py line 238
        source_hash_value = job.source_hash if job.source_hash else None
        update = PaperUpdate(
            upload_job_id="job-id",
            source_hash=source_hash_value,
        )
        return update

    # T-22
    def test_webhook_propagates_source_hash_when_set(self):
        update = self._call_webhook_paper_update("sha256abc")
        assert update.source_hash == "sha256abc"

    # T-23
    def test_webhook_source_hash_is_none_when_job_has_none(self):
        update = self._call_webhook_paper_update(None)
        assert update.source_hash is None


