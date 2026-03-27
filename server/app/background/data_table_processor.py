"""
Background data table processor — runs in-process via FastAPI BackgroundTasks.

Replaces the Celery construct_data_table_task from the jobs service.
Reads PDFs from local storage instead of downloading from S3.
"""

import asyncio
import json
import logging
import os
import re
import uuid
from typing import Callable, Dict, List, Optional, Tuple, Type, TypeVar

from pydantic import BaseModel, Field, ConfigDict, create_model

from app.schemas.responses import (
    DataTableCellValue,
    DataTableResult,
    DataTableRow,
    DataTableSchema,
    DocumentMapping,
    ResponseCitation,
)

logger = logging.getLogger(__name__)

DEFAULT_BATCH_SIZE = 5

T = TypeVar("T", bound=BaseModel)

# ---------------------------------------------------------------------------
# LLM helpers (same pattern as pdf_processor.py)
# ---------------------------------------------------------------------------

try:
    import httpx
    from google import genai
    from google.genai import types
    from google.genai.errors import APIError, ClientError, ServerError
    _GENAI_AVAILABLE = True
except ImportError:
    _GENAI_AVAILABLE = False

_EXTRACT_COLS_INSTRUCTION = """You are a data extraction assistant specializing in academic papers. Your task is to extract structured tabular data from the provided research paper.

**Target Columns:**
{cols_str}

**Instructions:**
1. Carefully read through the entire paper to locate relevant data for EACH column
2. Extract the value for each column as it appears in the paper
3. For EACH extracted value, provide supporting citations from the paper
4. Be precise and extract exact values as they appear in the paper
5. If a column value is not explicitly stated, use "N/A" as the value with an empty citations list
6. For numerical data, include units if specified
7. Preserve formatting for citations, formulas, or special notation
"""


class _JSONParser:
    @staticmethod
    def extract(raw: str) -> dict:
        raw = raw.strip()
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            pass
        if "```" in raw:
            for block in re.findall(r"```(?:json)?\s*([\s\S]*?)```", raw):
                try:
                    return json.loads(block.strip())
                except json.JSONDecodeError:
                    continue
        raise ValueError("Could not extract JSON from LLM response")


async def _extract_data_table_for_paper(
    file_path: str,
    columns: List[str],
    paper_id: str,
    api_key: str,
    model: str = "gemini-2.0-flash",
) -> DataTableRow:
    """Use LLM to extract column values from a PDF file."""
    if not _GENAI_AVAILABLE:
        raise RuntimeError("google-genai not installed")

    client = genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(timeout=120_000),
    )

    cols_str = "\n".join(f"- {col}" for col in columns)
    prompt = _EXTRACT_COLS_INSTRUCTION.format(cols_str=cols_str, n_cols=len(columns))

    # Build a dynamic schema where each column is a required DataTableCellValue field
    field_defs: Dict = {
        col: (DataTableCellValue, Field(description=f"Value and citations for '{col}'"))
        for col in columns
    }
    ValuesModel = create_model("ValuesModel", __config__=ConfigDict(), **field_defs)

    with open(file_path, "rb") as f:
        file_data = f.read()

    for attempt in range(3):
        try:
            response = await client.aio.models.generate_content(
                model=model,
                contents=types.Content(
                    role="user",
                    parts=[
                        types.Part.from_bytes(data=file_data, mime_type="application/pdf"),
                        types.Part.from_text(text=prompt),
                    ],
                ),
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=ValuesModel.model_json_schema(),
                ),
            )
            if response and response.text:
                values_instance = ValuesModel.model_validate(
                    _JSONParser.extract(response.text)
                )
                values_dict: Dict[str, DataTableCellValue] = {
                    col: getattr(values_instance, col) for col in columns
                }
                return DataTableRow(paper_id=paper_id, values=values_dict)
        except Exception as e:
            if attempt == 2:
                raise
            await asyncio.sleep(2 ** attempt)

    raise RuntimeError("Data table extraction failed after retries")


# ---------------------------------------------------------------------------
# Paper processing with concurrency control
# ---------------------------------------------------------------------------

async def _process_single_paper(
    paper: DocumentMapping,
    columns: List[str],
    api_key: str,
    semaphore: asyncio.Semaphore,
) -> Tuple[DataTableRow, Optional[str]]:
    """Process a single paper. Returns (row, failure_paper_id_or_None)."""
    async with semaphore:
        paper_id = paper.id
        try:
            from app.helpers.local_storage import s3_service as local_storage

            file_path = str(local_storage.get_file_path(paper.s3_object_key))
            row = await _extract_data_table_for_paper(
                file_path=file_path,
                columns=columns,
                paper_id=paper_id,
                api_key=api_key,
            )
            return row, None
        except Exception as e:
            logger.error(f"Error processing paper {paper_id}: {e}", exc_info=True)
            empty_row = DataTableRow(
                paper_id=paper_id,
                values={col: DataTableCellValue(value="", citations=[]) for col in columns},
            )
            return empty_row, paper_id


async def _construct_data_table(
    data_table_schema: DataTableSchema,
    api_key: str,
    batch_size: int = DEFAULT_BATCH_SIZE,
) -> Tuple[DataTableResult, str]:
    semaphore = asyncio.Semaphore(batch_size)
    tasks = [
        _process_single_paper(p, data_table_schema.columns, api_key, semaphore)
        for p in data_table_schema.papers
    ]
    results = await asyncio.gather(*tasks)

    rows: List[DataTableRow] = []
    row_failures: List[str] = []
    for row, failure_id in results:
        rows.append(row)
        if failure_id is not None:
            row_failures.append(failure_id)

    error_msg = f"Failed to process {len(row_failures)} paper(s)" if row_failures else ""
    return DataTableResult(
        success=True,
        columns=list(data_table_schema.columns),
        rows=rows,
        row_failures=row_failures,
    ), error_msg


# ---------------------------------------------------------------------------
# Background task entry point
# ---------------------------------------------------------------------------

async def process_data_table_background(
    data_table_schema: DataTableSchema,
    job_id: str,
) -> None:
    """
    Background task: extract a data table from a set of papers.

    Called via BackgroundTasks.add_task(). Creates its own DB session.
    Calls the webhook result handler directly on completion.
    """
    from app.database.database import SessionLocal
    from app.api.webhook_api import handle_data_table_processing_webhook
    from app.database.models import JobStatus
    from app.database.crud.projects.project_data_table_crud import (
        DataTableResultCreate,
        DataTableRowCreate,
        data_table_job_crud,
        data_table_result_crud,
        data_table_row_crud,
    )
    from app.database.crud.paper_crud import paper_crud
    from app.llm.operations import operations

    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY", "")
    if not api_key or not _GENAI_AVAILABLE:
        logger.error(f"[dt_bg:{job_id}] GEMINI_API_KEY not set")
        db = SessionLocal()
        try:
            data_table_job_crud.update_status(
                db=db, job_id=uuid.UUID(job_id), status=JobStatus.FAILED,
                error_message="GEMINI_API_KEY not set",
            )
        finally:
            db.close()
        return

    logger.info(f"[dt_bg:{job_id}] Starting data table construction")
    try:
        result, error_msg = await _construct_data_table(data_table_schema, api_key)
    except Exception as e:
        error_msg = str(e)
        result = DataTableResult(success=False, columns=data_table_schema.columns, rows=[], row_failures=[])

    db = SessionLocal()
    try:
        if result.success:
            data_table_job_crud.update_status(
                db=db, job_id=uuid.UUID(job_id), status=JobStatus.COMPLETED
            )

            for col in result.columns:
                for row in result.rows:
                    cell = row.values.get(col)
                    if cell:
                        for citation in cell.citations:
                            citation.paper_id = row.paper_id

            paper_titles = []
            for row in result.rows:
                paper = paper_crud.get(db=db, id=uuid.UUID(row.paper_id))
                paper_titles.append(paper.title if paper and paper.title else "")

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
                        values={col: cell.model_dump() for col, cell in row.values.items()},
                    )
                    for row in result.rows
                ]
                if row_creates:
                    data_table_row_crud.create_many(db=db, rows=row_creates)
        else:
            data_table_job_crud.update_status(
                db=db, job_id=uuid.UUID(job_id), status=JobStatus.FAILED,
                error_message=error_msg or "Unknown error",
            )
    except Exception as e:
        logger.error(f"[dt_bg:{job_id}] Failed to save result: {e}", exc_info=True)
        try:
            data_table_job_crud.update_status(
                db=db, job_id=uuid.UUID(job_id), status=JobStatus.FAILED,
                error_message=str(e),
            )
        except Exception:
            pass
    finally:
        db.close()
