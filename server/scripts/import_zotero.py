"""
Zotero PDF Import Script
========================
Recursively scans a directory for PDF files, skips any already imported
(matched by SHA-256 hash via the server API), and uploads new ones.

Usage:
    ZOTERO_PDF_DIR=~/Zotero/storage uv run python scripts/import_zotero.py
    uv run python scripts/import_zotero.py --dir ~/Zotero/storage
    uv run python scripts/import_zotero.py --dir ~/Zotero/storage --api-url http://localhost:8000

Requires DEV_AUTO_LOGIN=true on the server (Phase 2).
"""

import argparse
import hashlib
import os
import sys
from pathlib import Path
from typing import Optional

import requests


# ---------------------------------------------------------------------------
# Pure utility functions (tested in isolation)
# ---------------------------------------------------------------------------

def compute_sha256(data: bytes) -> str:
    """Return the SHA-256 hex digest of the given bytes."""
    return hashlib.sha256(data).hexdigest()


def format_result(status: str, filename: str, reason: Optional[str] = None) -> str:
    """Format a per-file result line."""
    if reason:
        return f"[{status}] {filename} ({reason})"
    return f"[{status}] {filename}"


def format_summary(imported: int, skipped: int, failed: int) -> str:
    """Format the final summary line."""
    return f"Imported: {imported} | Skipped: {skipped} | Failed: {failed}"


def check_hash_exists(file_hash: str, api_url: str) -> bool:
    """Call the server check-hash endpoint. Returns True if already imported."""
    url = f"{api_url}/api/paper/upload/check-hash/{file_hash}"
    response = requests.get(url, timeout=10)
    response.raise_for_status()
    return bool(response.json().get("exists", False))


def decide_action(file_hash: str, api_url: str) -> str:
    """Return 'skip' if hash already in DB, otherwise 'upload'."""
    if check_hash_exists(file_hash, api_url):
        return "skip"
    return "upload"


def upload_pdf(file_path: Path, file_hash: str, api_url: str) -> str:
    """
    Upload a PDF to the server upload endpoint.
    Returns 'imported' on success, 'failed' on error.
    """
    url = f"{api_url}/api/paper/upload/?source_hash={file_hash}"
    with open(file_path, "rb") as f:
        response = requests.post(
            url,
            files={"file": (file_path.name, f, "application/pdf")},
            timeout=60,
        )
    if response.ok:
        return "imported"
    return f"HTTP {response.status_code}"


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def run(scan_dir: Path, api_url: str) -> None:
    pdf_files = sorted(scan_dir.rglob("*.pdf"))

    if not pdf_files:
        print(f"No PDF files found under {scan_dir}")
        return

    imported = skipped = failed = 0

    for pdf_path in pdf_files:
        name = pdf_path.name
        try:
            data = pdf_path.read_bytes()
            file_hash = compute_sha256(data)

            action = decide_action(file_hash, api_url)

            if action == "skip":
                print(format_result("SKIPPED", name, reason="already exists"))
                skipped += 1
            else:
                result = upload_pdf(pdf_path, file_hash, api_url)
                if result == "imported":
                    print(format_result("IMPORTED", name))
                    imported += 1
                else:
                    print(format_result("FAILED", name, reason=result))
                    failed += 1

        except Exception as exc:
            print(format_result("FAILED", name, reason=str(exc)))
            failed += 1

    print()
    print(format_summary(imported=imported, skipped=skipped, failed=failed))


def main() -> None:
    default_dir = os.environ.get(
        "ZOTERO_PDF_DIR", str(Path.home() / "Zotero" / "storage")
    )
    default_api = os.environ.get("API_URL", "http://localhost:8000")

    parser = argparse.ArgumentParser(description="Import Zotero PDFs into OpenPaper.")
    parser.add_argument(
        "--dir",
        default=default_dir,
        help=f"Directory to scan recursively (default: {default_dir})",
    )
    parser.add_argument(
        "--api-url",
        default=default_api,
        help=f"Server base URL (default: {default_api})",
    )
    args = parser.parse_args()

    scan_dir = Path(args.dir).expanduser().resolve()
    if not scan_dir.exists():
        print(f"Error: directory not found: {scan_dir}", file=sys.stderr)
        sys.exit(1)

    run(scan_dir=scan_dir, api_url=args.api_url)


if __name__ == "__main__":
    main()
