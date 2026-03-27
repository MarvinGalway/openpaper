"""
Background PDF processor — runs in-process via FastAPI BackgroundTasks.

Replaces the Celery jobs service. Processes PDFs locally and calls the
paper-processing result handler directly (no HTTP round-trip).
"""

import asyncio
import json
import logging
import os
import re
import tempfile
import uuid
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from typing import Callable, List, Optional, Type, TypeVar

from pydantic import BaseModel

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# LLM imports
# ---------------------------------------------------------------------------
try:
    import httpx
    from google import genai
    from google.genai import types
    from google.genai.errors import APIError, ClientError, ServerError
    _GENAI_AVAILABLE = True
except ImportError:
    _GENAI_AVAILABLE = False
    logger.warning("google-genai not installed; PDF metadata extraction disabled")

# ---------------------------------------------------------------------------
# PDF parsing imports
# ---------------------------------------------------------------------------
try:
    import pymupdf  # type: ignore
    import pymupdf4llm  # type: ignore
    _PYMUPDF_AVAILABLE = True
except ImportError:
    _PYMUPDF_AVAILABLE = False
    logger.warning("pymupdf/pymupdf4llm not installed; PDF text extraction disabled")

try:
    from markitdown import MarkItDown  # type: ignore
    _md = MarkItDown()
    _MARKITDOWN_AVAILABLE = True
except ImportError:
    _MARKITDOWN_AVAILABLE = False
    _md = None

try:
    from PIL import Image  # type: ignore
    _PIL_AVAILABLE = True
except ImportError:
    _PIL_AVAILABLE = False


# ---------------------------------------------------------------------------
# Schemas (local — mirrors jobs/src/schemas.py and server/app/schemas/responses.py)
# ---------------------------------------------------------------------------
from app.schemas.responses import (
    PaperMetadataExtraction,
    PDFProcessingResult,
    ResponseCitation,
)

T = TypeVar("T", bound=BaseModel)

# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------
_SYSTEM_INSTRUCTIONS_CACHE = (
    "You are a metadata extraction assistant. Your task is to extract specific "
    "information from the provided academic paper content. Pay special attention "
    "to the details and ensure accuracy in the extracted metadata.\n\n"
    "Always think deeply and step-by-step when making a determination with respect "
    "to the contents of the paper. If you are unsure about a specific field, "
    "provide a best guess based on the content available."
)

_EXTRACT_METADATA_PROMPT = (
    "You are a metadata extraction assistant. Your task is to extract specific "
    "information from the provided academic paper content. You must be thorough in "
    "your approach and ensure that all relevant metadata is captured accurately.\n\n"
    "Please extract the following fields and structure them in a JSON format "
    "according to the provided schema."
)


# ---------------------------------------------------------------------------
# Inner schemas for parallel extraction
# ---------------------------------------------------------------------------
class TitleAuthorsAbstract(BaseModel):
    title: str
    authors: List[str] = []
    abstract: str = ""
    publish_date: Optional[str] = None


class InstitutionsKeywords(BaseModel):
    institutions: List[str] = []
    keywords: List[str] = []


class SummaryAndCitations(BaseModel):
    summary: str = ""
    summary_citations: List[ResponseCitation] = []


class AIHighlightLocal(BaseModel):
    text: str
    annotation: str
    type: str


class Highlights(BaseModel):
    highlights: List[AIHighlightLocal] = []


# ---------------------------------------------------------------------------
# Text extraction
# ---------------------------------------------------------------------------

def _sanitize(text: str) -> str:
    return text.replace("\x00", "") if text else ""


def _extract_text_from_pdf(file_path: str) -> str:
    """Extract markdown text from a PDF file."""
    def _is_valid(text: str) -> bool:
        return bool(text and text.strip())

    if _MARKITDOWN_AVAILABLE and _md:
        try:
            md_text = _sanitize(_md.convert(file_path).markdown)
            if _is_valid(md_text):
                return md_text
        except Exception:
            pass

    if _PYMUPDF_AVAILABLE:
        try:
            md_text = _sanitize(pymupdf4llm.to_markdown(file_path))
            if _is_valid(md_text):
                return md_text
        except Exception as e:
            raise ValueError(f"Failed to extract text from PDF: {e}")

    raise ValueError("No PDF text extraction library available (pymupdf4llm / markitdown)")


def _map_pages_to_text_offsets(pdf_file_path: str) -> dict:
    """Map PDF pages to their text character offsets."""
    if not _PYMUPDF_AVAILABLE:
        return {}
    doc = pymupdf.open(pdf_file_path)
    offsets: dict = {}
    current = 0
    for i in range(len(doc)):
        page_text = doc[i].get_text("text")  # type: ignore
        length = len(page_text)
        if length > 0:
            offsets[i + 1] = [current, current + length]
            current += length
    return offsets


def _generate_preview(
    file_path: str,
) -> tuple[Optional[str], Optional[str]]:
    """
    Generate a PNG preview from the first PDF page and store it in local storage.
    Returns (object_key, file_url) or (None, None) on failure.
    """
    if not (_PYMUPDF_AVAILABLE and _PIL_AVAILABLE):
        return None, None
    try:
        from app.helpers.local_storage import s3_service

        doc = pymupdf.open(file_path)
        if len(doc) == 0:
            return None, None

        page = doc[0]
        mat = pymupdf.Matrix(2.0, 2.0)
        pix = page.get_pixmap(matrix=mat)  # type: ignore
        img = Image.open(BytesIO(pix.tobytes("png")))

        max_width = 800
        if img.width > max_width:
            ratio = max_width / img.width
            img = img.resize((max_width, int(img.height * ratio)), Image.Resampling.LANCZOS)  # type: ignore

        buf = BytesIO()
        img.save(buf, format="PNG", optimize=True)

        preview_filename = f"preview-{uuid.uuid4()}.png"
        return s3_service.upload_any_file_from_bytes(
            buf.getvalue(), preview_filename, "image/png"
        )
    except Exception as e:
        logger.warning(f"Preview generation failed: {e}")
        return None, None


# ---------------------------------------------------------------------------
# LLM metadata extraction
# ---------------------------------------------------------------------------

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


async def _llm_generate(
    client: "genai.Client",
    prompt: str,
    schema: Type[T],
    cache_key: Optional[str] = None,
    model: str = "gemini-2.0-flash",
) -> T:
    """Call the Gemini API and parse the structured response."""
    config = types.GenerateContentConfig(
        cached_content=cache_key,
        response_mime_type="application/json",
        response_schema=schema.model_json_schema(),
    )
    for attempt in range(3):
        try:
            response = await client.aio.models.generate_content(
                model=model,
                contents=types.Content(
                    role="user",
                    parts=[types.Part.from_text(text=prompt)],
                ),
                config=config,
            )
            if response and response.text:
                return schema.model_validate(_JSONParser.extract(response.text))
        except Exception as e:
            if attempt == 2:
                raise
            await asyncio.sleep(2 ** attempt)
    raise RuntimeError("LLM extraction failed after retries")


async def _extract_metadata(
    paper_content: str,
    job_id: str,
    api_key: str,
    model: str = "gemini-2.0-flash",
) -> PaperMetadataExtraction:
    """Extract all paper metadata via concurrent Gemini calls."""
    client = genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(timeout=60_000),
    )

    # Try to create a context cache for the paper content
    cache_key: Optional[str] = None
    try:
        cached = await client.aio.caches.create(
            model=model,
            config=types.CreateCachedContentConfig(
                contents=types.Content(
                    role="user",
                    parts=[
                        types.Part.from_text(text=paper_content),
                        types.Part.from_text(text=_SYSTEM_INSTRUCTIONS_CACHE),
                    ],
                ),
                display_name="Paper Metadata Cache",
                ttl="3600s",
            ),
        )
        cache_key = cached.name if cached else None
    except Exception as e:
        logger.warning(f"Cache creation failed for job {job_id}: {e}")

    def _prompt(paper_content: str, cache_key: Optional[str]) -> str:
        if cache_key:
            return _EXTRACT_METADATA_PROMPT
        return f"Paper Content:\n\n{paper_content}\n\n{_EXTRACT_METADATA_PROMPT}"

    prompt = _prompt(paper_content, cache_key)

    tasks = await asyncio.gather(
        _llm_generate(client, prompt, TitleAuthorsAbstract, cache_key, model),
        _llm_generate(client, prompt, InstitutionsKeywords, cache_key, model),
        _llm_generate(client, prompt, SummaryAndCitations, cache_key, model),
        _llm_generate(client, prompt, Highlights, cache_key, model),
        return_exceptions=True,
    )

    title_res, inst_res, summary_res, highlights_res = tasks

    # Merge into PaperMetadataExtraction
    return PaperMetadataExtraction(
        title=getattr(title_res, "title", "") if not isinstance(title_res, Exception) else "",
        authors=getattr(title_res, "authors", []) if not isinstance(title_res, Exception) else [],
        abstract=getattr(title_res, "abstract", "") if not isinstance(title_res, Exception) else "",
        publish_date=getattr(title_res, "publish_date", None) if not isinstance(title_res, Exception) else None,
        institutions=getattr(inst_res, "institutions", []) if not isinstance(inst_res, Exception) else [],
        keywords=getattr(inst_res, "keywords", []) if not isinstance(inst_res, Exception) else [],
        summary=getattr(summary_res, "summary", "") if not isinstance(summary_res, Exception) else "",
        summary_citations=getattr(summary_res, "summary_citations", []) if not isinstance(summary_res, Exception) else [],
        highlights=[
            type("H", (), {"text": h.text, "annotation": h.annotation, "type": h.type})()
            for h in (getattr(highlights_res, "highlights", []) if not isinstance(highlights_res, Exception) else [])
        ],
    )


# ---------------------------------------------------------------------------
# Main background task
# ---------------------------------------------------------------------------

async def process_pdf_background(
    pdf_bytes: bytes,
    job_id: str,
    object_key: str,
    file_url: str,
) -> None:
    """
    Background task: process a PDF and update the paper record.

    Called via BackgroundTasks.add_task() after the upload endpoint returns.
    Creates its own DB session so it doesn't depend on the request lifecycle.
    """
    from app.database.database import SessionLocal
    from app.api.webhook_api import process_paper_result

    start = datetime.now(timezone.utc)
    temp_path: Optional[str] = None
    result: Optional[PDFProcessingResult] = None

    try:
        # Write bytes to a temp file for PDF libraries
        with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as f:
            f.write(pdf_bytes)
            temp_path = f.name

        # Extract text
        logger.info(f"[pdf_bg:{job_id}] Extracting text")
        pdf_text = _extract_text_from_pdf(temp_path)

        # Map page offsets
        page_offsets = _map_pages_to_text_offsets(temp_path)

        # Generate preview
        logger.info(f"[pdf_bg:{job_id}] Generating preview")
        preview_key, preview_url = await asyncio.to_thread(_generate_preview, temp_path)

        # Extract metadata via LLM
        api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY", "")
        if not api_key or not _GENAI_AVAILABLE:
            raise RuntimeError("GEMINI_API_KEY not set or google-genai not installed")

        logger.info(f"[pdf_bg:{job_id}] Extracting metadata via LLM")
        metadata = await _extract_metadata(pdf_text, job_id, api_key)

        # Parse publish date
        if metadata.publish_date:
            try:
                parsed = datetime.fromisoformat(
                    metadata.publish_date.replace("Z", "+00:00")
                )
                metadata.publish_date = parsed.strftime("%Y-%m-%d")
            except (ValueError, TypeError):
                metadata.publish_date = None

        if not metadata.title:
            raise RuntimeError("LLM failed to extract paper title")

        duration = (datetime.now(timezone.utc) - start).total_seconds()

        result = PDFProcessingResult(
            success=True,
            job_id=job_id,
            raw_content=pdf_text,
            page_offset_map=page_offsets,
            metadata=metadata,
            s3_object_key=object_key,
            file_url=file_url,
            preview_url=preview_url,
            preview_object_key=preview_key,
            duration=duration,
        )

    except Exception as e:
        logger.error(f"[pdf_bg:{job_id}] Processing failed: {e}", exc_info=True)
        result = PDFProcessingResult(
            success=False,
            job_id=job_id,
            error=str(e),
        )

    finally:
        if temp_path and Path(temp_path).exists():
            try:
                Path(temp_path).unlink()
            except Exception:
                pass

    # Deliver result using a fresh DB session
    if result is not None:
        db = SessionLocal()
        try:
            process_paper_result(db, job_id, result)
        except Exception as e:
            logger.error(f"[pdf_bg:{job_id}] Failed to process result: {e}", exc_info=True)
        finally:
            db.close()
