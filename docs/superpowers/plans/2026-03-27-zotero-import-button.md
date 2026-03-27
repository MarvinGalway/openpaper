# Zotero Import Button Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add an "Import from Zotero" button to the Library page that streams per-file import progress from a server-side directory scan via SSE.

**Architecture:** A new `POST /api/paper/upload/import-zotero` endpoint walks a local directory, deduplicates via SHA-256, and streams `IMPORTED`/`SKIPPED`/`FAILED`/`DONE` JSON events using the existing `END_OF_STREAM` delimiter pattern. A `ZoteroImportDialog` React component consumes the stream with `fetchStreamFromApi` and renders a live log.

**Tech Stack:** FastAPI `StreamingResponse` (async generator), Python `hashlib`/`pathlib`, React + Shadcn UI Dialog/ScrollArea, `fetchStreamFromApi` from `client/src/lib/api.ts`.

---

## File Map

| Action | Path | Responsibility |
|--------|------|----------------|
| Modify | `server/app/api/paper_upload_api.py` | Add `ImportZoteroRequest` schema, `_zotero_import_generator` async generator, `import_zotero_sse` endpoint |
| Create | `server/tests/test_zotero_import_endpoint.py` | Tests: 403 guard, SKIPPED event, IMPORTED event, DONE summary |
| Create | `client/src/components/ZoteroImportDialog.tsx` | Dialog component with idle/running/done states and live log |
| Modify | `client/src/app/(main)/papers/page.tsx` | Add "Import from Zotero" button (LOCAL_MODE-gated) + mount dialog |

---

## Task 1: Backend SSE endpoint (TDD)

**Files:**
- Modify: `server/app/api/paper_upload_api.py`
- Create: `server/tests/test_zotero_import_endpoint.py`

- [ ] **Step 1: Write the failing tests**

Create `server/tests/test_zotero_import_endpoint.py` with this full content:

```python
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
```

- [ ] **Step 2: Run to confirm all tests fail**

```bash
cd server && uv run pytest tests/test_zotero_import_endpoint.py -v 2>&1 | head -40
```

Expected: all tests fail with `ImportError` or `404` (endpoint not defined yet).

- [ ] **Step 3: Add the endpoint to `paper_upload_api.py`**

Add/extend imports at the top of `server/app/api/paper_upload_api.py`:

- Add to the stdlib block (alongside existing `import logging` etc.):
  ```python
  import hashlib
  import json
  from pathlib import Path
  ```
- Extend the existing `from typing import Optional, Union` line to:
  ```python
  from typing import AsyncGenerator, Optional, Union
  ```
- Extend the existing `from fastapi.responses import JSONResponse` line to:
  ```python
  from fastapi.responses import JSONResponse, StreamingResponse
  ```
- Add to the `from app.helpers.subscription_limits import ...` block:
  ```python
  from app.helpers.subscription_limits import (
      LOCAL_MODE,
      can_user_access_knowledge_base,
      can_user_upload_paper,
  )
  ```
- `jobs_client` is **already imported** via `from app.helpers.pdf_jobs import jobs_client` — do not add it again.

Then add the following at the bottom of `server/app/api/paper_upload_api.py` (before the final `upload_raw_file_microservice` function — keep that function untouched):

```python
_END_DELIMITER = "END_OF_STREAM"


class ImportZoteroRequest(BaseModel):
    directory: str


async def _zotero_import_generator(
    directory: Path,
    current_user: CurrentUser,
    db: Session,
) -> AsyncGenerator[str, None]:
    """Async generator that scans a directory and streams SSE events per PDF."""
    imported = skipped = failed = 0

    pdf_files = sorted(directory.rglob("*.pdf"))

    for pdf_path in pdf_files:
        filename = pdf_path.name
        try:
            data = pdf_path.read_bytes()
            file_hash = hashlib.sha256(data).hexdigest()

            existing = paper_crud.get_by_source_hash(db, file_hash, user=current_user)

            if existing:
                skipped += 1
                yield json.dumps({
                    "status": "SKIPPED",
                    "filename": filename,
                    "reason": "already exists",
                }) + _END_DELIMITER
            else:
                # Create and track the upload job
                paper_upload_job = paper_upload_job_crud.create(
                    db=db,
                    obj_in=PaperUploadJobCreate(
                        started_at=datetime.now(timezone.utc),
                        source_hash=file_hash,
                    ),
                    user=current_user,
                )
                paper_upload_job_crud.mark_as_running(
                    db=db,
                    job_id=str(paper_upload_job.id),
                    user=current_user,
                )
                try:
                    task_id = await jobs_client.submit_pdf_processing_job_with_upload(
                        pdf_bytes=data,
                        paper_upload_job=paper_upload_job,
                        db=db,
                        user=current_user,
                        project_id=None,
                    )
                    paper_upload_job_crud.update(
                        db=db,
                        db_obj=paper_upload_job,
                        obj_in=PaperUploadJobUpdate(task_id=task_id),
                        user=current_user,
                    )
                    imported += 1
                    yield json.dumps({
                        "status": "IMPORTED",
                        "filename": filename,
                    }) + _END_DELIMITER
                except Exception as e:
                    paper_upload_job_crud.mark_as_failed(
                        db=db,
                        job_id=str(paper_upload_job.id),
                        user=current_user,
                    )
                    failed += 1
                    yield json.dumps({
                        "status": "FAILED",
                        "filename": filename,
                        "reason": str(e),
                    }) + _END_DELIMITER

        except Exception as e:
            failed += 1
            yield json.dumps({
                "status": "FAILED",
                "filename": filename,
                "reason": str(e),
            }) + _END_DELIMITER

    yield json.dumps({
        "status": "DONE",
        "imported": imported,
        "skipped": skipped,
        "failed": failed,
    }) + _END_DELIMITER


@paper_upload_router.post("/import-zotero")
async def import_zotero_sse(
    request: ImportZoteroRequest,
    current_user: CurrentUser = Depends(get_required_user),
    db: Session = Depends(get_db),
):
    """
    Stream Zotero directory import results as SSE events.
    Only available when LOCAL_MODE=true.
    """
    if not LOCAL_MODE:
        return JSONResponse(
            status_code=403,
            content={"message": "Zotero import is only available in LOCAL_MODE."},
        )

    directory = Path(request.directory).expanduser().resolve()
    if not directory.exists():
        return JSONResponse(
            status_code=400,
            content={"message": f"Directory not found: {directory}"},
        )

    return StreamingResponse(
        _zotero_import_generator(directory, current_user, db),
        media_type="text/event-stream",
    )
```

Note: `jobs_client` is already imported at the top of `paper_upload_api.py` via `from app.helpers.pdf_jobs import jobs_client`. Check for duplicates before adding imports.

- [ ] **Step 4: Run the tests to confirm they pass**

```bash
cd server && uv run pytest tests/test_zotero_import_endpoint.py -v
```

Expected output:
```
PASSED tests/test_zotero_import_endpoint.py::TestImportZoteroGuard::test_returns_403_when_local_mode_false
PASSED tests/test_zotero_import_endpoint.py::TestImportZoteroGuard::test_returns_400_when_directory_not_found
PASSED tests/test_zotero_import_endpoint.py::TestImportZoteroStreaming::test_skipped_event_when_hash_exists
PASSED tests/test_zotero_import_endpoint.py::TestImportZoteroStreaming::test_done_event_has_correct_counts
PASSED tests/test_zotero_import_endpoint.py::TestImportZoteroStreaming::test_failed_event_when_jobs_client_raises
5 passed
```

- [ ] **Step 5: Run the full test suite to check for regressions**

```bash
cd server && uv run pytest tests/ -v 2>&1 | tail -20
```

Expected: all previously passing tests still pass.

- [ ] **Step 6: Commit**

```bash
cd server && git add app/api/paper_upload_api.py tests/test_zotero_import_endpoint.py
git commit -m "feat: add Zotero import SSE endpoint (LOCAL_MODE only)"
```

---

## Task 2: ZoteroImportDialog component

**Files:**
- Create: `client/src/components/ZoteroImportDialog.tsx`

- [ ] **Step 1: Create the component**

Create `client/src/components/ZoteroImportDialog.tsx` with this full content:

```tsx
"use client"

import { useRef, useState } from "react"
import {
    Dialog,
    DialogContent,
    DialogHeader,
    DialogTitle,
} from "@/components/ui/dialog"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { fetchStreamFromApi } from "@/lib/api"

interface LogEntry {
    status: "IMPORTED" | "SKIPPED" | "FAILED"
    filename: string
    reason?: string
}

interface DoneSummary {
    imported: number
    skipped: number
    failed: number
}

type Phase = "idle" | "running" | "done"

const END_DELIMITER = "END_OF_STREAM"

function LogEntryRow({ entry }: { entry: LogEntry }) {
    return (
        <div className="py-1.5 border-b border-border/40 last:border-0">
            <p className="text-sm font-medium truncate">{entry.filename}</p>
            <p className="text-xs mt-0.5">
                {entry.status === "IMPORTED" && (
                    <span className="text-green-600 dark:text-green-400">✓ Imported</span>
                )}
                {entry.status === "SKIPPED" && (
                    <span className="text-muted-foreground">— Skipped</span>
                )}
                {entry.status === "FAILED" && (
                    <span className="text-red-600 dark:text-red-400">✗ Failed</span>
                )}
                {entry.reason && (
                    <span className="text-muted-foreground"> · {entry.reason}</span>
                )}
            </p>
        </div>
    )
}

export function ZoteroImportDialog({
    open,
    onOpenChange,
}: {
    open: boolean
    onOpenChange: (open: boolean) => void
}) {
    const [directory, setDirectory] = useState("~/Zotero/storage")
    const [phase, setPhase] = useState<Phase>("idle")
    const [entries, setEntries] = useState<LogEntry[]>([])
    const [summary, setSummary] = useState<DoneSummary | null>(null)
    const logRef = useRef<HTMLDivElement>(null)

    const handleClose = () => {
        if (phase === "running") return
        setPhase("idle")
        setEntries([])
        setSummary(null)
        setDirectory("~/Zotero/storage")
        onOpenChange(false)
    }

    const handleStart = async () => {
        setPhase("running")
        setEntries([])
        setSummary(null)

        try {
            const stream = await fetchStreamFromApi("/api/paper/upload/import-zotero", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ directory }),
            })

            const reader = stream.getReader()
            const decoder = new TextDecoder()
            let buffer = ""

            while (true) {
                const { done, value } = await reader.read()
                if (done) break

                buffer += decoder.decode(value, { stream: true })
                const parts = buffer.split(END_DELIMITER)
                buffer = parts.pop() || ""

                for (const part of parts) {
                    if (!part.trim()) continue
                    try {
                        const event = JSON.parse(part.trim())
                        if (event.status === "DONE") {
                            setSummary({
                                imported: event.imported,
                                skipped: event.skipped,
                                failed: event.failed,
                            })
                            setPhase("done")
                        } else {
                            setEntries(prev => [...prev, event as LogEntry])
                            // Auto-scroll to bottom
                            setTimeout(() => {
                                if (logRef.current) {
                                    logRef.current.scrollTop = logRef.current.scrollHeight
                                }
                            }, 0)
                        }
                    } catch {
                        // ignore malformed events
                    }
                }
            }
        } catch (err) {
            setPhase("done")
            setSummary(null)
        }
    }

    return (
        <Dialog open={open} onOpenChange={handleClose}>
            <DialogContent className="sm:max-w-lg">
                <DialogHeader>
                    <DialogTitle>Import from Zotero</DialogTitle>
                </DialogHeader>

                <div className="space-y-4">
                    <div className="space-y-1.5">
                        <Label htmlFor="zotero-dir">Zotero storage directory</Label>
                        <Input
                            id="zotero-dir"
                            value={directory}
                            onChange={e => setDirectory(e.target.value)}
                            disabled={phase !== "idle"}
                            placeholder="~/Zotero/storage"
                        />
                    </div>

                    {(phase === "running" || phase === "done") && (
                        <div
                            ref={logRef}
                            className="h-64 overflow-y-auto rounded-md border bg-muted/30 p-3 space-y-0"
                        >
                            {entries.length === 0 && phase === "running" && (
                                <p className="text-sm text-muted-foreground">Scanning...</p>
                            )}
                            {entries.map((entry, i) => (
                                <LogEntryRow key={i} entry={entry} />
                            ))}
                        </div>
                    )}

                    {phase === "done" && summary && (
                        <p className="text-sm font-medium text-center">
                            Imported {summary.imported} · Skipped {summary.skipped} · Failed {summary.failed}
                        </p>
                    )}

                    {phase === "done" && !summary && (
                        <p className="text-sm text-red-600">Import failed. Check server logs.</p>
                    )}

                    <div className="flex justify-end">
                        {phase === "idle" && (
                            <Button onClick={handleStart} disabled={!directory.trim()}>
                                Start Import
                            </Button>
                        )}
                        {phase === "running" && (
                            <Button disabled>Running...</Button>
                        )}
                        {phase === "done" && (
                            <Button onClick={handleClose}>Close</Button>
                        )}
                    </div>
                </div>
            </DialogContent>
        </Dialog>
    )
}
```

- [ ] **Step 2: Commit**

```bash
cd client && git add src/components/ZoteroImportDialog.tsx
git commit -m "feat: add ZoteroImportDialog component"
```

---

## Task 3: Wire button into Library page

**Files:**
- Modify: `client/src/app/(main)/papers/page.tsx`

- [ ] **Step 1: Add the import and state to `PapersPageContent`**

In `client/src/app/(main)/papers/page.tsx`, add this import at the top (after the existing imports):

```tsx
import { ZoteroImportDialog } from "@/components/ZoteroImportDialog"
```

Inside the `PapersPageContent` function, add this state variable (after the existing `isUploadLimitDialogOpen` state):

```tsx
const [isZoteroDialogOpen, setZoteroDialogOpen] = useState(false)
const isLocalMode = process.env.NEXT_PUBLIC_LOCAL_MODE === "true"
```

- [ ] **Step 2: Mount the dialog and add the button**

In the JSX of `PapersPageContent`, find the section that renders `<UploadModal .../>` and add the `ZoteroImportDialog` right after it:

```tsx
<UploadModal open={isUploadModalOpen} onOpenChange={setUploadModalOpen} onUploadComplete={() => { mutate(); }} />
<ZoteroImportDialog open={isZoteroDialogOpen} onOpenChange={setZoteroDialogOpen} />
```

Find the existing "Upload" button in the header section:

```tsx
<Button onClick={handleUploadClick}>
    <Upload className="h-4 w-4 mr-2" />
    Upload
</Button>
```

Replace it with:

```tsx
<Button onClick={handleUploadClick}>
    <Upload className="h-4 w-4 mr-2" />
    Upload
</Button>
{isLocalMode && (
    <Button variant="outline" onClick={() => setZoteroDialogOpen(true)}>
        Import from Zotero
    </Button>
)}
```

- [ ] **Step 3: Verify the build compiles**

```bash
cd client && yarn build 2>&1 | tail -20
```

Expected: build completes without TypeScript errors.

- [ ] **Step 4: Commit**

```bash
cd client && git add src/app/\(main\)/papers/page.tsx
git commit -m "feat: add Import from Zotero button to Library page"
```

---

## Verification Checklist (AC mapping)

| AC | Verified by |
|----|-------------|
| AC-09: Button visible on Library page when LOCAL_MODE=true | Task 3 Step 2 + build |
| AC-10: Dialog opens with path input pre-filled | ZoteroImportDialog idle state |
| AC-11: Endpoint streams SSE events + 403 guard | Task 1 tests |
| AC-12: Log shows filename/status/reason, auto-scrolls, summary on done | ZoteroImportDialog component |
