"""
Paper Upload API

Upload flow (Phase 2 — local, no microservice):

1. Client uploads PDF → endpoint validates and creates PaperUploadJob (PENDING)
2. Endpoint adds process_pdf_background() to FastAPI BackgroundTasks and returns 202
3. Background task: saves PDF to local storage, creates Paper record, then runs
   PDF text/metadata extraction in-process and calls process_paper_result() directly.
"""

import hashlib
import json
import logging
import os
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from typing import AsyncGenerator, Optional
from uuid import UUID

from app.api.webhook_api import handle_failed_upload
from app.auth.dependencies import get_required_user
from app.background.pdf_processor import process_pdf_background
from app.database.crud.paper_crud import PaperCreate, paper_crud
from app.database.crud.paper_upload_crud import (
    PaperUploadJobCreate,
    PaperUploadJobUpdate,
    paper_upload_job_crud,
)
from app.database.crud.projects.project_paper_crud import (
    ProjectPaperCreate,
    project_paper_crud,
)
from app.database.database import get_db
from app.database.models import JobStatus, Paper, PaperUploadJob
from app.database.telemetry import track_event
from app.helpers.local_storage import s3_service as local_storage
from app.helpers.parser import validate_pdf_content, validate_url_and_fetch_pdf
from app.schemas.user import CurrentUser
from dotenv import load_dotenv
from fastapi import APIRouter, BackgroundTasks, Depends, File, Request, UploadFile
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, HttpUrl
from sqlalchemy.orm import Session

load_dotenv()

logger = logging.getLogger(__name__)

LOCAL_MODE = os.getenv("LOCAL_MODE", "true").lower() == "true"

paper_upload_router = APIRouter()


class UploadFromUrlSchema(BaseModel):
    url: HttpUrl


@paper_upload_router.get("/check-hash/{file_hash}")
async def check_paper_hash(
    file_hash: str,
    current_user: CurrentUser = Depends(get_required_user),
    db: Session = Depends(get_db),
):
    """Check whether a paper with the given SHA-256 source_hash already exists."""
    paper: Optional[Paper] = paper_crud.get_by_source_hash(db, file_hash, user=current_user)
    return {"exists": paper is not None}


@paper_upload_router.get("/status/{job_id}")
async def get_upload_status(
    job_id: str,
    current_user: CurrentUser = Depends(get_required_user),
    db: Session = Depends(get_db),
):
    """Get the status of a paper upload job."""
    paper_upload_job = paper_upload_job_crud.get(db=db, id=job_id, user=current_user)

    if not paper_upload_job:
        return JSONResponse(status_code=404, content={"message": "Job not found"})

    paper = paper_crud.get_by_upload_job_id(
        db=db, upload_job_id=str(paper_upload_job.id), user=current_user
    )

    if paper_upload_job.status == JobStatus.COMPLETED and not paper:
        return JSONResponse(status_code=404, content={"message": "Paper not found"})

    response_content = {
        "job_id": str(paper_upload_job.id),
        "status": paper_upload_job.status,
        "task_id": paper_upload_job.task_id,
        "started_at": paper_upload_job.started_at.isoformat() if paper_upload_job.started_at else None,
        "completed_at": (
            paper_upload_job.completed_at.isoformat()
            if paper_upload_job.completed_at
            else None
        ),
        "has_file_url": bool(paper.file_url) if paper else False,
        "has_metadata": bool(paper.abstract) if paper else False,
        "paper_id": str(paper.id) if paper else None,
        "celery_status": None,
        "celery_progress_message": None,
        "celery_error": None,
    }
    return JSONResponse(status_code=200, content=response_content)


@paper_upload_router.post("/from-url/")
async def upload_pdf_from_url(
    request: UploadFromUrlSchema,
    background_tasks: BackgroundTasks,
    current_user: CurrentUser = Depends(get_required_user),
    db: Session = Depends(get_db),
    project_id: Optional[str] = None,
    source_hash: Optional[str] = None,
):
    """Upload a document from a URL."""
    url = str(request.url)
    is_valid, pdf_bytes, error_message = await validate_url_and_fetch_pdf(url)
    if not is_valid:
        return JSONResponse(status_code=400, content={"message": error_message})

    paper_upload_job_obj = PaperUploadJobCreate(
        started_at=datetime.now(timezone.utc),
        source_hash=source_hash,
    )
    paper_upload_job: PaperUploadJob = paper_upload_job_crud.create(
        db=db, obj_in=paper_upload_job_obj, user=current_user
    )
    if not paper_upload_job:
        return JSONResponse(status_code=500, content={"message": "Failed to create paper upload job"})

    filename = url.split("/")[-1] or "paper.pdf"
    casted_project_id = UUID(str(project_id)) if project_id else None

    background_tasks.add_task(
        _run_upload_and_process,
        file_contents=pdf_bytes,
        filename=filename,
        paper_upload_job=paper_upload_job,
        current_user=current_user,
        project_id=casted_project_id,
    )

    return JSONResponse(
        status_code=202,
        content={"message": "File upload started", "job_id": str(paper_upload_job.id)},
    )


@paper_upload_router.post("/")
async def upload_pdf(
    request: Request,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    current_user: CurrentUser = Depends(get_required_user),
    db: Session = Depends(get_db),
    project_id: Optional[str] = None,
    source_hash: Optional[str] = None,
):
    """Upload a PDF file."""
    try:
        file_contents = await file.read()
        filename = file.filename or "paper.pdf"
    except Exception as e:
        logger.error(f"Error reading uploaded file: {e}", exc_info=True)
        return JSONResponse(status_code=400, content={"message": "Error reading uploaded file"})

    is_valid, error_message = await validate_pdf_content(file_contents, source="upload")
    if not is_valid:
        return JSONResponse(status_code=400, content={"message": error_message})

    paper_upload_job_obj = PaperUploadJobCreate(
        started_at=datetime.now(timezone.utc),
        source_hash=source_hash,
    )
    paper_upload_job: PaperUploadJob = paper_upload_job_crud.create(
        db=db, obj_in=paper_upload_job_obj, user=current_user
    )
    if not paper_upload_job:
        return JSONResponse(status_code=500, content={"message": "Failed to create paper upload job"})

    casted_project_id = UUID(str(project_id)) if project_id else None

    background_tasks.add_task(
        _run_upload_and_process,
        file_contents=file_contents,
        filename=str(filename),
        paper_upload_job=paper_upload_job,
        current_user=current_user,
        project_id=casted_project_id,
    )

    return JSONResponse(
        status_code=202,
        content={"message": "File upload started", "job_id": str(paper_upload_job.id)},
    )


async def _run_upload_and_process(
    file_contents: bytes,
    filename: str,
    paper_upload_job: PaperUploadJob,
    current_user: CurrentUser,
    project_id: Optional[UUID] = None,
) -> None:
    """
    Background task:
    1. Save PDF to local storage
    2. Create Paper record in DB
    3. Kick off PDF processing (text extraction + LLM metadata)
    """
    from app.database.database import SessionLocal

    db = SessionLocal()
    job_id = str(paper_upload_job.id)

    try:
        paper_upload_job_crud.mark_as_running(db=db, job_id=job_id, user=current_user)

        # Save PDF to local storage
        file_obj = BytesIO(file_contents)
        object_key, file_url = await local_storage.upload_file(file_obj, filename)

        # Create Paper record (placeholder until processing completes)
        new_paper = PaperCreate(
            file_url=file_url,
            s3_object_key=object_key,
            upload_job_id=job_id,
        )
        created_paper = paper_crud.create(
            db=db, obj_in=new_paper, user=current_user, auto_commit=False
        )
        if not created_paper:
            raise RuntimeError("Failed to create paper record")

        if project_id and created_paper.id:
            pp = project_paper_crud.create(
                db=db,
                obj_in=ProjectPaperCreate(paper_id=UUID(str(created_paper.id))),
                user=current_user,
                project_id=project_id,
                auto_commit=False,
            )
            if not pp:
                raise RuntimeError("Failed to associate paper with project")

        db.commit()

        # Update job with a synthetic task_id
        paper_upload_job_crud.update(
            db=db,
            db_obj=paper_upload_job,
            obj_in=PaperUploadJobUpdate(task_id=job_id),
            user=current_user,
        )

    except Exception as e:
        logger.error(f"Upload failed for job {job_id}: {e}", exc_info=True)
        try:
            db.rollback()
        except Exception:
            pass
        paper_upload_job_crud.mark_as_failed(db=db, job_id=job_id, user=current_user)
        db.close()
        return

    db.close()

    # Now run the heavy processing (text extraction + LLM) — this is also async
    await process_pdf_background(
        pdf_bytes=file_contents,
        job_id=job_id,
        object_key=object_key,
        file_url=file_url,
    )


# ---------------------------------------------------------------------------
# Zotero import (SSE stream)
# ---------------------------------------------------------------------------

_END_DELIMITER = "END_OF_STREAM"


class ImportZoteroRequest(BaseModel):
    directory: str


async def _zotero_import_generator(
    directory: Path,
    current_user: CurrentUser,
) -> AsyncGenerator[str, None]:
    """Async generator that scans a directory and streams SSE events per PDF."""
    from app.database.database import SessionLocal

    imported = skipped = failed = 0
    pdf_files = sorted(directory.rglob("*.pdf"))

    for pdf_path in pdf_files:
        filename = pdf_path.name
        try:
            data = pdf_path.read_bytes()
            file_hash = hashlib.sha256(data).hexdigest()

            db = SessionLocal()
            try:
                existing = paper_crud.get_by_source_hash(db, file_hash, user=current_user)
                if existing:
                    skipped += 1
                    yield json.dumps({"status": "SKIPPED", "filename": filename, "reason": "already exists"}) + _END_DELIMITER
                    continue

                paper_upload_job = paper_upload_job_crud.create(
                    db=db,
                    obj_in=PaperUploadJobCreate(
                        started_at=datetime.now(timezone.utc),
                        source_hash=file_hash,
                    ),
                    user=current_user,
                )
                paper_upload_job_crud.mark_as_running(
                    db=db, job_id=str(paper_upload_job.id), user=current_user
                )
                job_snapshot_id = str(paper_upload_job.id)
            finally:
                db.close()

            try:
                await _run_upload_and_process(
                    file_contents=data,
                    filename=filename,
                    paper_upload_job=paper_upload_job,
                    current_user=current_user,
                    project_id=None,
                )
                imported += 1
                yield json.dumps({"status": "IMPORTED", "filename": filename}) + _END_DELIMITER
            except Exception as e:
                db2 = SessionLocal()
                try:
                    paper_upload_job_crud.mark_as_failed(
                        db=db2, job_id=job_snapshot_id, user=current_user
                    )
                finally:
                    db2.close()
                failed += 1
                yield json.dumps({"status": "FAILED", "filename": filename, "reason": str(e)}) + _END_DELIMITER

        except Exception as e:
            failed += 1
            yield json.dumps({"status": "FAILED", "filename": filename, "reason": str(e)}) + _END_DELIMITER

    yield json.dumps({"status": "DONE", "imported": imported, "skipped": skipped, "failed": failed}) + _END_DELIMITER


@paper_upload_router.post("/import-zotero")
async def import_zotero_sse(
    request: ImportZoteroRequest,
    current_user: CurrentUser = Depends(get_required_user),
):
    """Stream Zotero directory import results as SSE events. Only in LOCAL_MODE."""
    if not LOCAL_MODE:
        return JSONResponse(
            status_code=403,
            content={"message": "Zotero import is only available in LOCAL_MODE."},
        )

    directory = Path(request.directory).expanduser().resolve()
    if not directory.exists() or not directory.is_dir():
        return JSONResponse(
            status_code=400,
            content={"message": f"Directory not found: {directory}"},
        )

    return StreamingResponse(
        _zotero_import_generator(directory, current_user),
        media_type="text/event-stream",
    )
