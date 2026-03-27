# Zotero Import Button Design

**Date:** 2026-03-27
**Status:** Approved

## Overview

Add a "Import from Zotero" button to the Library page that lets users bulk-import PDFs from a local Zotero storage directory. Streams per-file progress to a live log modal. Only visible when `LOCAL_MODE` is enabled.

## Backend

### New endpoint

`POST /api/paper/upload/import-zotero`

- **Auth:** `get_required_user` (same as all upload endpoints)
- **Guard:** Returns `403` if `LOCAL_MODE` env var is not set/true
- **Request body:**
  ```json
  { "directory": "~/Zotero/storage" }
  ```
- **Response:** `text/event-stream` (SSE)

### SSE event format

Each event is a JSON object on a `data:` line:

```
data: {"status": "IMPORTED", "filename": "paper.pdf"}
data: {"status": "SKIPPED", "filename": "old.pdf", "reason": "already exists"}
data: {"status": "FAILED", "filename": "bad.pdf", "reason": "HTTP 403"}
data: {"status": "DONE", "imported": 12, "skipped": 3, "failed": 1}
```

### Processing logic

Mirrors `server/scripts/import_zotero.py`:

1. Expand and validate the directory path
2. Recursively find all `.pdf` files
3. For each file:
   a. Read bytes, compute SHA-256
   b. Call `paper_crud.get_by_source_hash()` to check for duplicates
   c. If exists: stream `SKIPPED` event
   d. If new: call `upload_raw_file_microservice()` synchronously, stream `IMPORTED` or `FAILED`
4. Stream `DONE` event with final counts

The endpoint runs synchronously within the SSE generator (no background task) so events stream as each file completes.

## Frontend

### Button placement

Added to the Library page header (`client/src/app/(main)/papers/page.tsx`), next to the existing "Upload" button. Only rendered when `process.env.NEXT_PUBLIC_LOCAL_MODE === 'true'`.

### Import dialog

A modal (`ZoteroImportDialog`) with the following states:

**Idle state:**
- Text input pre-filled with `~/Zotero/storage`
- "Start Import" button

**Running state:**
- Input locked (read-only)
- Button shows "Running..." (disabled)
- Scrollable log area streams entries as they arrive (auto-scrolls to bottom)

**Done state:**
- Summary line: "Imported 12 · Skipped 3 · Failed 1"
- Button changes to "Close"

### Log entry format

Each entry displays:
- **Filename** as the title
- **Status** with color coding:
  - Green check for `IMPORTED`
  - Muted dash for `SKIPPED`
  - Red cross for `FAILED`
- **Reason** inline when present (e.g. "already exists", "HTTP 403")

### SSE streaming

Uses the browser `fetch` + `ReadableStream` pattern (same approach as chat streaming in the existing codebase) to consume the SSE response and append log entries to state.

## Constraints

- Only available when `NEXT_PUBLIC_LOCAL_MODE=true` (frontend) and `LOCAL_MODE=true` (backend)
- No new DB models or migrations required
- Reuses existing upload infrastructure (`upload_raw_file_microservice`, `paper_crud`)
