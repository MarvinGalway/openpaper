# Local-First Research Setup — Design Spec

**Date:** 2026-03-27
**Status:** Approved

## Overview

Transform OpenPaper from a cloud-first SaaS application into a local-first research tool. Four independent changes:

1. **MinIO storage** — replace AWS S3/Cloudflare R2 with a local MinIO container
2. **Subscription bypass** — `LOCAL_MODE` flag that disables all paywalls
3. **Zotero import script** — bulk-import PDFs from a local Zotero directory
4. **Writer Mode tab** — WYSIWYG Markdown editor (Tiptap) in the paper view right panel

---

## 1. Storage: MinIO (S3-Compatible)

### Goal
Run MinIO as a local Docker container. Point all existing `boto3` S3 calls at it via `endpoint_url`. Zero changes to S3 logic, URL generation, or the jobs service architecture.

### Code Changes

**`server/app/helpers/s3.py`** — add `endpoint_url` to boto3 client init:
```python
AWS_ENDPOINT_URL = os.environ.get("AWS_ENDPOINT_URL")  # None in production

self.s3_client = boto3.client(
    "s3",
    aws_access_key_id=AWS_ACCESS_KEY_ID,
    aws_secret_access_key=AWS_SECRET_ACCESS_KEY,
    region_name=AWS_REGION,
    endpoint_url=AWS_ENDPOINT_URL,  # ADD THIS LINE
)
```

**`jobs/src/s3_service.py`** — same 2-line change to its boto3 client init.

### Docker Compose Addition

```yaml
minio:
  image: minio/minio
  ports:
    - "9000:9000"
    - "9001:9001"
  environment:
    MINIO_ROOT_USER: minioadmin
    MINIO_ROOT_PASSWORD: minioadmin
  volumes:
    - ./minio_data:/data
  command: server /data --console-address ":9001"
```

Create the bucket on first run:
```bash
docker exec <minio_container> mc alias set local http://localhost:9000 minioadmin minioadmin
docker exec <minio_container> mc mb local/openpaper
```

### Environment Variables (server `.env` and jobs `.env`)

```
AWS_ACCESS_KEY_ID=minioadmin
AWS_SECRET_ACCESS_KEY=minioadmin
AWS_REGION=us-east-1
S3_BUCKET_NAME=openpaper
CLOUDFLARE_BUCKET_NAME=localhost:9000/openpaper
AWS_ENDPOINT_URL=http://localhost:9000
```

### Presigned URL & file_url Behavior

The frontend loads PDFs directly from `paper.file_url` (stored in DB). In `s3.py`, `file_url` is constructed as `f"https://{self.cloudflare_bucket_name}/{object_key}"`. For local MinIO (HTTP, not HTTPS), this produces an unreachable `https://` URL.

**Fix:** add a 3-line branch in `upload_file()` and `upload_any_file()` in `s3.py`:

```python
if AWS_ENDPOINT_URL:
    # Local MinIO: construct direct http:// URL
    file_url = f"{AWS_ENDPOINT_URL}/{self.bucket_name}/{object_key}"
else:
    file_url = f"https://{self.cloudflare_bucket_name}/{object_key}"
```

This adds 1 additional line change beyond the boto3 `endpoint_url` param (total: ~5 lines in `s3.py`).

---

## 2. Subscription Bypass: `LOCAL_MODE`

### Goal
A single env var disables all upload limits, chat limits, and storage quotas. No Stripe calls are made. Frontend never shows paywall toasts or upgrade prompts.

### Backend Changes

**`server/app/helpers/subscription_limits.py`** — add at the top, then guard every `can_user_*` function:

```python
LOCAL_MODE = os.getenv("LOCAL_MODE", "false").lower() == "true"

def can_user_upload_paper(user, db) -> tuple[bool, str | None]:
    if LOCAL_MODE:
        return True, None
    # ... existing logic unchanged

def can_user_create_audio_overview(user, db) -> tuple[bool, str | None]:
    if LOCAL_MODE:
        return True, None
    # ... existing logic

# Same pattern for:
# can_user_create_project()
# can_user_create_data_table_job()
# can_user_run_discover_search()
# can_user_access_knowledge_base()
```

**`server/app/auth/dependencies.py`** — `DEV_AUTO_LOGIN=true` already exists and creates a persistent local user. No changes needed here.

### Frontend Changes

**`client/src/hooks/useSubscription.ts`** — add early-return guard:

```typescript
const LOCAL_MODE = process.env.NEXT_PUBLIC_LOCAL_MODE === "true";

// In all isXAtLimit() / isXNearLimit() / getXUsagePercentage() helpers:
if (LOCAL_MODE) return false;  // for boolean helpers
if (LOCAL_MODE) return 0;      // for percentage helpers
```

This means the `useSubscription` hook still fetches usage data (useful for self-awareness), but never blocks the user.

### Environment Variables

```
# server/.env
LOCAL_MODE=true
DEV_AUTO_LOGIN=true

# client/.env.local
NEXT_PUBLIC_LOCAL_MODE=true
```

### What Still Works in LOCAL_MODE
- Pricing page at `/pricing` still renders (just never reached organically)
- Subscription DB table still exists (no migration)
- Stripe env vars can be omitted entirely — the subscription API is never called when `LOCAL_MODE=true` blocks all limit checks upstream

---

## 3. Zotero Import Script

### Goal
A standalone script that scans a local Zotero PDF directory and bulk-imports all PDFs into OpenPaper via the existing upload API.

### Location
`server/scripts/import_zotero.py`

### Behavior
1. Read `ZOTERO_PDF_DIR` env var (or `--dir` CLI arg)
2. Recursively find all `.pdf` files in that directory
3. For each PDF:
   - Compute SHA-256 hash of file contents
   - Check DB: skip if a paper with matching `source_hash` already exists
   - POST to `http://localhost:8000/api/paper/upload` with file bytes + auth token
   - Print result: `[IMPORTED] filename.pdf` or `[SKIPPED] filename.pdf (already exists)`
4. Print summary: `Imported: N | Skipped: M | Failed: K`

### Database Change
Add `source_hash` column to `Paper` model for deduplication:

```python
# server/app/database/models.py
source_hash = Column(String, nullable=True, index=True)
```

Migration: `alembic revision --autogenerate -m "add source_hash to paper"`

### Script Interface

```bash
# Using env var
ZOTERO_PDF_DIR=~/Zotero/storage uv run python scripts/import_zotero.py

# Using CLI arg
uv run python scripts/import_zotero.py --dir ~/Zotero/storage --api-url http://localhost:8000
```

### Auth
No authentication needed. When `DEV_AUTO_LOGIN=true` on the server, the `get_required_user()` dependency skips token validation entirely and auto-returns the local dev user for every request. The script makes unauthenticated HTTP requests and they succeed as the dev user.

---

## 4. Writer Mode: WYSIWYG Markdown Tab

### Goal
Add a "Write" tab to the right panel of the paper detail view. Full-height WYSIWYG Markdown editor where formatting renders inline as you type (no split code/preview). Content is persisted to `Paper.notes`.

### Library
**Tiptap** (`@tiptap/react`, `@tiptap/starter-kit`, `@tiptap/extension-typography`) — markdown shortcuts active out of the box (`###` → H3, `**` → bold, `-` → bullet, etc.).

### New Component
`client/src/components/paper/WriterView.tsx`

```tsx
// Renders a full-height Tiptap editor
// - initialContent from paper.notes (parsed as HTML or plain text)
// - onChange: debounced 1000ms → PATCH /api/papers/{id} with { notes: content }
// - dark theme via TailwindCSS prose-invert
// - toolbar: optional minimal toolbar (Bold, Italic, H1/H2/H3, Bullet, Quote)
```

### Integration in Paper View

**`client/src/app/(paper)/paper/[id]/page.tsx`** — add "Write" to the `rightSideFunction` options alongside existing tabs. The `SidePanelContent` component renders `<WriterView paperId={id} initialNotes={paperData.notes} />` when `rightSideFunction === "Write"`.

### Backend Changes

`Paper.notes` column already exists as `TEXT` — no migration needed.

`PATCH /api/papers/{id}` already accepts partial updates via `PaperUpdate` schema — confirm `notes` field is included (it is, in `paper_crud.py`).

### Styling
- Background: matches existing dark panel background (`bg-stone-900` or equivalent)
- Typography: `prose prose-invert prose-sm` TailwindCSS classes
- Headings render with visual hierarchy, bold/italic render inline
- No border between "code" and "preview" — single unified surface

---

## Files Changed Summary

| File | Change |
|------|--------|
| `server/app/helpers/s3.py` | Add `endpoint_url=AWS_ENDPOINT_URL` to boto3 client + local `file_url` construction (~5 lines) |
| `jobs/src/s3_service.py` | Same boto3 `endpoint_url` change (2 lines) |
| `server/app/helpers/subscription_limits.py` | Add `LOCAL_MODE` flag + early return in 6 functions |
| `server/app/database/models.py` | Add `source_hash` column to `Paper` |
| `client/src/hooks/useSubscription.ts` | Add `LOCAL_MODE` guard to all limit helpers |
| `client/src/components/paper/WriterView.tsx` | New Tiptap editor component |
| `client/src/app/(paper)/paper/[id]/page.tsx` | Add "Write" tab + render WriterView |
| `docker-compose.yml` (new or existing) | Add MinIO service |
| `server/scripts/import_zotero.py` | New Zotero import script |

## New Alembic Migration
- `add_source_hash_to_paper` — adds `source_hash VARCHAR` nullable with index

## New Dependencies
- Client: `@tiptap/react`, `@tiptap/starter-kit`, `@tiptap/extension-typography`
- Server: no new deps (script uses stdlib + existing httpx/requests)
