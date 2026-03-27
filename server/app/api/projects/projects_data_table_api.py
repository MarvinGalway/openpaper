import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import List

from app.auth.dependencies import get_required_user
from app.background.data_table_processor import process_data_table_background
from app.database.crud.projects.project_data_table_crud import (
    DataTableJobCreate,
    data_table_job_crud,
    data_table_result_crud,
)
from app.database.crud.projects.project_paper_crud import project_paper_crud
from app.database.database import get_db
from app.database.models import JobStatus
from app.schemas.responses import DataTableSchema, DocumentMapping
from app.schemas.user import CurrentUser
from fastapi import APIRouter, BackgroundTasks, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

MAX_DATA_TABLES_JOB_RUNTIME = timedelta(hours=1)

projects_data_table_router = APIRouter()


class CreateDataTableRequest(BaseModel):
    project_id: str
    columns: List[str]


@projects_data_table_router.post("")
async def create_data_table(
    request: CreateDataTableRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_required_user),
) -> JSONResponse:
    """Create a data table extraction job for a project."""
    try:
        papers: List[DocumentMapping] = []
        project_papers = project_paper_crud.get_all_papers_by_project_id(
            db, project_id=uuid.UUID(request.project_id), user=current_user
        )
        for pp in project_papers:
            papers.append(
                DocumentMapping(
                    id=str(pp.id),
                    title=str(pp.title),
                    s3_object_key=str(pp.s3_object_key),
                )
            )

        job = data_table_job_crud.create(
            db=db,
            obj_in=DataTableJobCreate(
                project_id=uuid.UUID(request.project_id),
                columns=request.columns,
            ),
            user=current_user,
        )

        if not job:
            return JSONResponse(
                status_code=403,
                content={"message": "Failed to create data table job - permission denied"},
            )

        job_id = str(job.id)
        data_table = DataTableSchema(columns=request.columns, papers=papers)

        # Mark running and queue the background task
        data_table_job_crud.update_status(
            db=db, job_id=uuid.UUID(job_id), status=JobStatus.RUNNING
        )
        data_table_job_crud.update_task_id(
            db=db, job_id=uuid.UUID(job_id), task_id=job_id
        )

        background_tasks.add_task(process_data_table_background, data_table, job_id)

        return JSONResponse(
            status_code=202,
            content={
                "message": "Data table processing job submitted",
                "id": job_id,
                "task_id": job_id,
            },
        )
    except Exception as e:
        logger.error(f"Error creating data table job: {e}")
        return JSONResponse(
            status_code=400,
            content={"message": f"Failed to create data table job: {str(e)}"},
        )


@projects_data_table_router.get("/jobs/{project_id}")
async def list_data_table_jobs(
    project_id: str,
    all: bool = False,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_required_user),
) -> JSONResponse:
    """List all data table extraction jobs for a given project."""
    try:
        jobs = data_table_job_crud.get_by_project(
            db=db, project_id=uuid.UUID(project_id), user=current_user
        )

        if not all:
            one_hour_ago = datetime.now(timezone.utc) - timedelta(hours=1)
            jobs = [
                job
                for job in jobs
                if not (
                    job.status == JobStatus.FAILED
                    and job.started_at
                    and job.started_at < one_hour_ago
                )
            ]

        job_list = [data_table_job_crud.job_to_dict(job) for job in jobs]
        return JSONResponse(status_code=200, content={"jobs": job_list})
    except Exception as e:
        logger.error(f"Error listing data table jobs: {e}")
        return JSONResponse(
            status_code=400,
            content={"message": f"Failed to list data table jobs: {str(e)}"},
        )


@projects_data_table_router.get("/{job_id}")
async def get_data_table_job_status(
    job_id: str,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_required_user),
) -> JSONResponse:
    """Get the status of a data table extraction job."""
    try:
        job = data_table_job_crud.get(db=db, id=uuid.UUID(job_id), user=current_user)
        if not job:
            return JSONResponse(status_code=404, content={"message": "Data table job not found"})

        response_content = {
            "job_id": str(job.id),
            "status": job.status,
            "columns": job.columns,
            "task_id": job.task_id,
            "created_at": job.created_at.isoformat() if job.created_at else None,
            "completed_at": job.completed_at.isoformat() if job.completed_at else None,
            "error_message": job.error_message,
        }
        return JSONResponse(status_code=200, content=response_content)
    except Exception as e:
        logger.error(f"Error fetching data table job status: {e}")
        return JSONResponse(
            status_code=400,
            content={"message": f"Failed to fetch data table job status: {str(e)}"},
        )


@projects_data_table_router.get("/results/{result_id}")
async def get_data_table_job_results(
    result_id: str,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_required_user),
) -> JSONResponse:
    """Get the results of a completed data table extraction job."""
    try:
        result = data_table_result_crud.get(
            db=db, id=uuid.UUID(result_id), user=current_user
        )
        if not result:
            return JSONResponse(status_code=404, content={"message": "Data table results not found"})

        data = data_table_result_crud.result_to_dict(result)
        return JSONResponse(status_code=200, content={"data": data})
    except Exception as e:
        logger.error(f"Error fetching data table job results: {e}")
        return JSONResponse(
            status_code=400,
            content={"message": f"Failed to fetch data table job results: {str(e)}"},
        )
