# OpenPaper Desktop App Conversion — Design Spec

**Date:** 2026-03-27
**Status:** Approved

## Summary

Convert OpenPaper from a multi-user SaaS application to a free, single-user Electron desktop app for Windows and Linux. Remove all subscription, authentication, collaboration, and external service infrastructure. Replace PostgreSQL with SQLite, S3 with local filesystem, and Celery+RabbitMQ with FastAPI BackgroundTasks. Wrap in Electron with a bundled Python runtime.

---

## Target Architecture

**Before (SaaS):**
```
Browser → Next.js (:3000) → FastAPI (:8000) → PostgreSQL
                                             → S3/MinIO
                          → Celery Worker   → RabbitMQ/Redis
                          → Stripe / Resend / PostHog
```

**After (Desktop):**
```
Electron Shell
  ├── Chromium → Next.js (static export) → FastAPI (:8000, embedded process)
  │                                          ├── SQLite (~/.openpaper/openpaper.db)
  │                                          ├── Local filesystem (~/.openpaper/files/)
  │                                          └── FastAPI BackgroundTasks (PDF processing)
  └── Main process (Node) → manages FastAPI Python subprocess lifecycle
```

Key principles:
- **Single process tree** — Electron spawns FastAPI as a child process, kills it on app close
- **Zero external services** at runtime (except user-configured LLM API calls)
- **Single data file** — `~/.openpaper/openpaper.db` (SQLite), PDFs in `~/.openpaper/files/`
- **`jobs/` service deleted** — logic folded into `server/app/background/` using FastAPI BackgroundTasks
- **Single anonymous user** — one hardcoded local User record seeded on first run, no auth layer

---

## Phase 1 — De-SaaS

Remove all SaaS-specific code. App still runs on PostgreSQL/S3 at the end of this phase.

### Delete Entirely

**Server:**
- `server/app/api/subscription_api.py` — all Stripe endpoints
- `server/app/api/auth_api.py` — all auth endpoints
- `server/app/api/projects/projects_invitation_api.py` — collaboration invites
- `server/app/helpers/subscription_limits.py` — all feature gates
- `server/app/helpers/email.py` + `server/app/helpers/templates/` — Resend integration
- `server/app/database/telemetry.py` — PostHog
- `server/app/auth/google.py` — Google OAuth
- `server/app/auth/email.py` — email OTP
- `server/app/auth/utils.py` — session cookie helpers
- `server/app/database/crud/subscription_crud.py`

**Client:**
- `client/src/app/(home)/` — marketing landing page
- `client/src/app/(blog)/` — blog
- `client/src/app/(legal)/` — privacy/TOS pages
- `client/src/app/(main)/pricing/` — pricing + checkout pages
- `client/src/app/(main)/login/` — login page
- `client/src/lib/auth.tsx` — auth context
- `client/src/hooks/useSubscription.ts` — subscription hook
- `client/src/components/ProjectInvitations.tsx`
- `client/src/components/ProjectCollaborators.tsx`
- `client/src/lib/providers.tsx` — PostHog init

### Simplify (don't delete)

**Server:**
- `server/app/database/models.py` — remove `Subscription`, `Session`, `AuthProvider` models; keep `User` as a simple local record (id, name only, no auth fields)
- `server/app/auth/dependencies.py` — replace `get_required_user` with a stub that always returns the single seeded local user; no token validation
- All API route files — remove `Depends(get_required_user)`, inject local user directly
- `server/app/api/webhook_api.py` — strip Stripe webhook handler, keep PDF processing completion handler

**Client:**
- `client/src/app/(main)/settings/page.tsx` — strip profile/email fields; will become API key config UI in Phase 3
- Root layout — remove auth guards, remove PostHog provider, remove subscription context

### Seed on Startup

A single `User` row (id=1, name="Local User") inserted at DB init time if no users exist. All data belongs to this user. No login screen, no session tokens, no cookies.

---

## Phase 2 — De-Infra

Swap all external infrastructure for local equivalents. Zero external services after this phase.

### PostgreSQL → SQLite

- Change `DATABASE_URL` to `sqlite+aiosqlite:///{home}/.openpaper/openpaper.db` where `{home}` is resolved via `pathlib.Path.home()` at startup (cross-platform: `~` on Linux, `%USERPROFILE%` on Windows)
- SQLAlchemy supports SQLite with no ORM changes
- Alembic migrations reset to a clean initial migration (fresh install, no upgrade path needed yet)
- Audit all models for PostgreSQL-specific types (`ARRAY`, `UUID` with `as_uuid`); replace with `JSON` / `String`
- Remove `asyncpg` dependency, add `aiosqlite`

### S3/MinIO → Local Filesystem

- Replace `server/app/helpers/s3.py` with a local file adapter implementing the same interface:
  - `upload_file(paper_id, file_bytes, filename) → str`
  - `get_file_url(paper_id, filename) → str` — returns `/api/files/{paper_id}/{filename}`
  - `delete_file(paper_id, filename)`
- Files stored at `{home}/.openpaper/files/{paper_id}/` (resolved via `pathlib.Path.home()`)
- FastAPI serves files via a new `GET /api/files/{paper_id}/{filename}` static route
- Delete `jobs/src/s3_service.py` (entire `jobs/` service deleted this phase)

### Celery + RabbitMQ/Redis → FastAPI BackgroundTasks

- Delete the entire `jobs/` directory
- Create `server/app/background/pdf_processor.py` — port PDF processing logic from `jobs/src/pdf_processor.py` and `jobs/src/tasks.py`
- Replace `JobsClient` (`server/app/helpers/pdf_jobs.py`) with direct `BackgroundTasks.add_task()` call in the upload endpoint
- The existing webhook round-trip (`jobs` POSTs to `/api/webhooks/pdf-processing`) becomes a direct internal function call — no HTTP needed
- LLM calls for metadata extraction use the existing `server/app/llm/` stack directly

### Dependency Cleanup

**Remove:** `stripe`, `resend`, `posthog`, `celery`, `redis`, `aio-pika`, `asyncpg`, `boto3`, `aiobotocore`
**Add:** `aiosqlite`

---

## Phase 3 — Electron Shell

Wrap the app in an Electron container with native desktop experience.

### Electron Main Process

New `electron/` directory at repo root:
- `electron/main.js` — entry point
  - On launch: spawn FastAPI subprocess (`python -m app.main` or PyInstaller binary), poll `GET /api/health` until ready, open Chromium window at `http://localhost:8000`
  - On close: gracefully terminate FastAPI subprocess
  - System tray: "Open" and "Quit" actions
  - Native file dialog for PDF import (passes file path to upload API)

### Frontend Serving (Single Port)

- Next.js built to static export (`next build` with `output: 'export'`) → `client/out/`
- FastAPI mounts `client/out/` at `/` via `StaticFiles(html=True)`
- Production: only port `8000`, Electron opens one URL
- Development: keep `yarn dev` on `:3000` pointing at FastAPI on `:8000` as today

### Settings Screen (API Keys)

- Repurpose `client/src/app/(main)/settings/page.tsx`
- Fields: LLM provider selector (Gemini / OpenAI / Groq / OpenRouter / Cerebras), API key input
- New endpoints: `GET /api/settings/llm` and `POST /api/settings/llm`
- Config stored at `~/.openpaper/config.json` (not env vars) so provider/key can change without restart
- FastAPI reads config on each LLM call

### Packaging

- `electron-builder` for platform installers:
  - Windows: NSIS `.exe` installer
  - Linux: `.AppImage`
- Python runtime bundled with **PyInstaller** — produces self-contained binary; users need no Python installed
- Build pipeline:
  1. PyInstaller → `server/dist/openpaper-server` binary
  2. `next build` → `client/out/` static files (copied into server dist)
  3. `electron-builder` bundles Electron + server binary → final installer

---

## Data Layout

```
~/.openpaper/
  openpaper.db          # SQLite database
  config.json           # LLM provider + API key
  files/
    {paper_id}/
      original.pdf
      {other processed files}
```

---

## What Is NOT Changed

- Core paper features: PDF viewer, annotations, highlights, AI chat, search
- Project grouping (without collaboration/invites)
- Writer Mode (Tiptap)
- Audio overviews
- Data tables
- Discover search
- All existing LLM provider implementations in `server/app/llm/`

---

## Out of Scope

- Auto-update mechanism (can be added later via `electron-updater`)
- Data export/backup UI
- Multiple local profiles/users
- Offline LLM support (Ollama integration is a separate future feature)
