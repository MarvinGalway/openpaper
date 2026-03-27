from app.helpers.local_storage import s3_service as local_storage
from app.llm.operations import Operations
from dotenv import load_dotenv
from fastapi import APIRouter
from fastapi.responses import FileResponse, JSONResponse

load_dotenv()

# Create API router with prefix
router = APIRouter()

llm_operations = Operations()


@router.get("/health")
async def health_check():
    """
    Health check endpoint to verify the API is running
    """
    return JSONResponse(
        status_code=200, content={"status": "healthy", "message": "Service is running"}
    )


@router.get("/files/{object_key:path}")
async def serve_local_file(object_key: str):
    """
    Serve a file stored in local storage (~/.openpaper/files/).
    This endpoint replaces presigned S3 URLs for the desktop app.
    """
    file_path = local_storage.get_file_path(object_key)
    if not file_path.exists():
        return JSONResponse(status_code=404, content={"message": "File not found"})
    return FileResponse(str(file_path))
