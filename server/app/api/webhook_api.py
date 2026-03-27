"""
Webhook handlers for PDF processing service integration.
Also exposes process_paper_result() for direct use by background tasks.
"""

import logging
import uuid
from datetime import datetime, timezone
from typing import Optional

from app.database.crud.conversation_crud import ConversationCreate, conversation_crud
from app.database.crud.message_crud import MessageCreate, message_crud
from app.database.crud.paper_crud import PaperUpdate, paper_crud
from app.database.crud.paper_upload_crud import paper_upload_job_crud
from app.database.crud.projects.project_data_table_crud import (
    DataTableResultCreate,
    DataTableRowCreate,
    data_table_job_crud,
    data_table_result_crud,
    data_table_row_crud,
)
from app.database.crud.projects.project_paper_crud import project_paper_crud
from app.database.database import get_db
from app.database.models import ConversableType, Conversation, JobStatus
from app.database.telemetry import track_event
from app.helpers.paper_search import get_doi
from app.helpers.s3 import s3_service
from app.llm.citation_handler import CitationHandler
from app.llm.operations import operations
from app.schemas.responses import DataTableResult, PDFProcessingResult, PaperMetadataExtraction
from app.schemas.user import CurrentUser
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

webhook_router = APIRouter()


def handle_failed_upload(
    db: Session, job_id: str, job_user: CurrentUser, reason: str = "Unknown error"
) -> None:
    """
    Handle cleanup for a failed paper upload job.
    """
    logger.error(f"PDF processing failed for job {job_id}: {reason}")

    existing_paper = paper_crud.get_by_upload_job_id(
        db=db, upload_job_id=job_id, user=job_user
    )
    if existing_paper:
        projects = project_paper_crud.get_projects_by_paper_id(
            db=db, paper_id=uuid.UUID(str(existing_paper.id)), user=job_user
        )
        for project in projects:
            project_paper_crud.remove_by_paper_and_project(
                db=db,
                paper_id=uuid.UUID(str(existing_paper.id)),
                project_id=uuid.UUID(str(project.id)),
                user=job_user,
            )

        logger.info(f"Removing failed paper {existing_paper.id} for job {job_id}")
        paper_crud.remove(db=db, id=str(existing_paper.id), user=job_user)

    paper_upload_job_crud.mark_as_failed(db=db, job_id=job_id, user=job_user)


class PDFImage(BaseModel):
    page_number: int
    image_index: int
    s3_object_key: str
    image_url: str
    width: int
    height: int
    format: str
    size_bytes: int
    placeholder_id: str
    caption: Optional[str] = None


class PdfProcessingWebhookData(BaseModel):
    """Schema for webhook data from PDF processing service (kept for API compat)"""

    task_id: str
    status: str
    result: PDFProcessingResult


def process_paper_result(
    db: Session,
    job_id: str,
    result: PDFProcessingResult,
) -> None:
    """
    Core logic for handling a completed (or failed) PDF processing result.

    Called by:
    - handle_paper_processing_webhook() for HTTP webhook path
    - process_pdf_background() for direct in-process path
    """
    job = paper_upload_job_crud.get_by(db=db, id=job_id)
    if not job:
        logger.error(f"Job {job_id} not found in process_paper_result")
        return

    if job.status == JobStatus.COMPLETED:
        logger.warning(f"Job {job_id} already completed, ignoring duplicate result")
        return

    user = job.user
    if not user:
        logger.error(f"No user found for job {job_id}")
        return

    job_user = CurrentUser(id=user.id, name=user.name)

    try:
        if result.success:
            metadata = result.metadata
            file_url = result.file_url
            preview_url = result.preview_url

            if not file_url:
                handle_failed_upload(db=db, job_id=job_id, job_user=job_user, reason="Missing file_url")
                return

            if not metadata or not metadata.title:
                handle_failed_upload(db=db, job_id=job_id, job_user=job_user, reason="Missing metadata")
                return

            if not result.raw_content:
                handle_failed_upload(db=db, job_id=job_id, job_user=job_user, reason="Missing raw_content")
                return

            size_in_kb = (
                s3_service.get_file_size_in_kb(result.s3_object_key)
                if result.s3_object_key
                else None
            )

            publish_date = metadata.publish_date if metadata.publish_date else None

            existing_paper = paper_crud.get_by_upload_job_id(
                db=db, upload_job_id=job_id, user=job_user
            )

            paper = paper_crud.update(
                db=db,
                obj_in=PaperUpdate(
                    upload_job_id=job_id,
                    preview_url=preview_url,
                    title=metadata.title,
                    authors=metadata.authors,
                    abstract=metadata.abstract,
                    summary="",
                    summary_citations=[],
                    keywords=metadata.keywords,
                    institutions=metadata.institutions,
                    publish_date=publish_date,
                    raw_content=result.raw_content,
                    page_offset_map=result.page_offset_map,
                    size_in_kb=size_in_kb,
                    source_hash=job.source_hash if job.source_hash else None,
                ),
                db_obj=existing_paper,
                user=job_user,
            )

            if result.raw_content and paper:
                try:
                    paper_crud.index_paper_passages(
                        db,
                        paper_id=uuid.UUID(str(paper.id)),
                        raw_content=result.raw_content,
                    )
                except Exception as e:
                    logger.error(f"Error indexing passages for job {job_id}: {e}", exc_info=True)

            if metadata.highlights and paper:
                try:
                    paper_crud.create_ai_annotations(
                        db=db,
                        paper_id=str(paper.id),
                        extract_metadata=metadata,
                        current_user=job_user,
                    )
                except Exception as e:
                    logger.error(f"Error creating annotations for job {job_id}: {e}", exc_info=True)

            if metadata.summary and paper:
                try:
                    conversation_data = ConversationCreate(
                        conversable_type=ConversableType.PAPER,
                        conversable_id=uuid.UUID(str(paper.id)),
                    )
                    conversation: Conversation | None = conversation_crud.create(
                        db, obj_in=conversation_data, user=job_user
                    )
                    if conversation:
                        citations_dict = (
                            CitationHandler.convert_response_citation_to_paper_citation(
                                metadata.summary_citations
                            )
                        )
                        message_crud.create(
                            db,
                            obj_in=MessageCreate(
                                conversation_id=uuid.UUID(str(conversation.id)),
                                role="assistant",
                                content=metadata.summary,
                                references=citations_dict,
                            ),
                            user=job_user,
                        )
                except Exception as e:
                    logger.error(f"Error creating conversation for job {job_id}: {e}", exc_info=True)

            doi = get_doi(metadata.title, metadata.authors)
            if doi and paper:
                paper_crud.update(
                    db=db,
                    obj_in=PaperUpdate(doi=doi),
                    db_obj=paper,
                    user=job_user,
                )

            track_event(
                "extracted_metadata",
                properties={
                    "has_title": bool(metadata.title),
                    "has_authors": bool(metadata.authors),
                    "has_abstract": bool(metadata.abstract),
                    "has_summary": bool(metadata.summary),
                    "has_ai_highlights": bool(metadata.highlights),
                    "has_doi": bool(doi),
                },
                user_id=str(user.id),
            )

            paper_upload_job_crud.mark_as_completed(db=db, job_id=job_id, user=job_user)

        else:
            error_message = result.error if result.error else "Unknown error"
            handle_failed_upload(db=db, job_id=job_id, job_user=job_user, reason=error_message)

    except Exception as e:
        logger.error(f"Error processing result for job {job_id}: {e}", exc_info=True)
        try:
            handle_failed_upload(db=db, job_id=job_id, job_user=job_user, reason=str(e))
        except Exception as cleanup_error:
            logger.error(f"Cleanup also failed for job {job_id}: {cleanup_error}")
            paper_upload_job_crud.mark_as_failed(db=db, job_id=job_id, user=job_user)


@webhook_router.post("/paper-processing/{job_id}")
async def handle_paper_processing_webhook(
    job_id: str, webhook_data: PdfProcessingWebhookData, db: Session = Depends(get_db)
):
    """Handle webhook from paper processing jobs service (kept for backward compat)."""

    job = paper_upload_job_crud.get_by(db=db, task_id=webhook_data.task_id, id=job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    process_paper_result(db, str(job.id), webhook_data.result)
    return {"status": "webhook processed"}


class DataTableProcessingResultWebhookData(BaseModel):
    task_id: str
    status: str
    result: DataTableResult
    error: Optional[str] = None


@webhook_router.post("/data-table-processing/{job_id}")
async def handle_data_table_processing_webhook(
    job_id: str,
    webhook_data: DataTableProcessingResultWebhookData,
    db: Session = Depends(get_db),
):
    """Handle webhook from data table processing jobs service."""

    logger.info(
        f"Received data table processing webhook for job {job_id} with status {webhook_data.status}"
    )

    result = webhook_data.result
    task_id = webhook_data.task_id
    status = webhook_data.status
    error = webhook_data.error

    try:
        if status == "completed" and result.success:
            logger.info(
                f"Data table processing completed for job {job_id}, "
                f"extracted {len(result.rows)} rows with columns: {result.columns}"
            )

            data_table_job_crud.update_status(
                db=db,
                job_id=uuid.UUID(job_id),
                status=JobStatus.COMPLETED,
            )

            for col in result.columns:
                for row in result.rows:
                    cell_value = row.values.get(col)
                    if cell_value:
                        for citation in cell_value.citations:
                            citation.paper_id = row.paper_id

            paper_titles = []
            for row in result.rows:
                paper = paper_crud.get(db=db, id=uuid.UUID(row.paper_id))
                if paper and paper.title:
                    paper_titles.append(paper.title)
                else:
                    paper_titles.append("")

            title = (
                operations.name_data_table(
                    paper_titles=paper_titles,
                    column_labels=result.columns,
                )
                or f'Data Table ({", ".join(result.columns)})'
            )

            table_result = data_table_result_crud.create(
                db=db,
                obj_in=DataTableResultCreate(
                    job_id=uuid.UUID(job_id),
                    title=title,
                    success=result.success,
                    columns=result.columns,
                    row_failures=[uuid.UUID(pid) for pid in result.row_failures],
                ),
            )

            if table_result:
                row_creates = [
                    DataTableRowCreate(
                        data_table_id=uuid.UUID(str(table_result.id)),
                        paper_id=uuid.UUID(row.paper_id),
                        values={
                            col: cell.model_dump() for col, cell in row.values.items()
                        },
                    )
                    for row in result.rows
                ]
                if row_creates:
                    data_table_row_crud.create_many(db=db, rows=row_creates)

        else:
            error_message = error if error else "Unknown error"
            logger.error(f"Data table processing failed for job {job_id}: {error_message}")
            data_table_job_crud.update_status(
                db=db,
                job_id=uuid.UUID(job_id),
                status=JobStatus.FAILED,
                error_message=error_message,
            )

    except Exception as e:
        logger.error(f"Error processing data table webhook for job {job_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Error processing webhook")

    return {
        "status": "data table webhook processed",
        "job_id": job_id,
        "task_id": task_id,
        "success": result.success,
        "rows_count": len(result.rows),
    }
