# Notes Panel Design

**Date:** 2026-03-28
**Status:** Approved

## Overview

Consolidate the "Write" sidebar tool into a two-state panel: a note list with an Add button, and a full-panel Tiptap editor. A paper can have multiple notes. The editor colors match the PDF dark-mode theme.

---

## Backend Changes

### Database

Remove the `unique=True` constraint from `PaperNote.paper_id` in `server/app/database/models.py`. Generate an Alembic migration: `alembic revision --autogenerate -m "allow_multiple_notes_per_paper"`.

### New / Modified API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/api/paper/notes?paper_id=<id>` | List all notes for a paper, ordered by `created_at` desc |
| `POST` | `/api/paper/note?paper_id=<id>` | Create a new note (unchanged) |
| `PUT` | `/api/paper/note/<note_id>` | Update a note by its own ID (currently uses `paper_id`; change to `note_id`) |
| `DELETE` | `/api/paper/note/<note_id>` | Delete a note |

Response shape for list: `{ notes: NoteItem[] }` where each `NoteItem` is the existing `to_dict()` output (`id`, `content`, `created_at`, `updated_at`).

---

## Frontend Changes

### WriterView (`components/paper/WriterView.tsx`)

**Props change:**
```ts
interface WriterViewProps {
  paperId: string;
  noteId?: string;        // if provided, load this note; if absent, start blank
  onBack: () => void;     // navigates back to list state
}
```

**Toolbar layout (left → right):**
`[← Notes]  [B] [I] [H1] [H2] [H3] [•] ["]  |spacer|  [Save] [status text]`

- "← Notes" back button (far left, calls `onBack`)
- Existing format buttons unchanged in the middle
- "Save" button (far right), followed by status text ("Saving…" / "Saved" / "Error")

**Colors:** Remove hardcoded `bg-stone-900`. Apply theme-aware classes:
- Dark mode: `bg-[#242424] text-[#b4b4b4]`
- Light mode: `bg-white text-gray-900`
- Use `useIsDarkMode()` to switch between them.

**Save logic:** On `noteId` provided → PUT `/api/paper/note/<noteId>`. On new note → POST, then store returned `id` for subsequent PUTs. Auto-save (1s debounce) remains; explicit Save button calls the same `saveContent` immediately.

### NotesPanel (`components/paper/NotesPanel.tsx`) — new file

Owns the list state. Props:
```ts
interface NotesPanelProps {
  paperId: string;
  onEdit: (noteId: string) => void;  // open editor for existing note
  onNew: () => void;                  // open editor for new note
}
```

**Layout:**
```
┌────────────────────────────┐
│ Notes              [+ New] │  ← header bar
├────────────────────────────┤
│ ┌──────────────────────┐   │
│ │ First line of note…  │   │  ← note card
│ │ Mar 28               │ ✏ 🗑 │
│ └──────────────────────┘   │
│ ┌──────────────────────┐   │
│ │ Untitled             │   │
│ │ Mar 27               │ ✏ 🗑 │
│ └──────────────────────┘   │
└────────────────────────────┘
```

- Header: "Notes" label + "+ New" button (right-aligned)
- Cards: white/dark bg, subtle border, rounded. First line extracted by stripping HTML tags from `content` and taking the first non-empty line (truncated to ~60 chars). Date: `created_at` formatted as "Mon DD".
- Edit/delete icon buttons appear on hover (or always visible on touch). Delete shows an inline confirmation ("Delete?" + confirm/cancel) rather than a modal.
- Empty state: "No notes yet. Click + New to start."
- Loading state: skeleton cards.

### SidePanelContent (`components/SidePanelContent.tsx`)

Replace the `rightSideFunction === 'Write'` block with a controlled two-state render:

```ts
type WriteSubview = { mode: 'list' } | { mode: 'editor'; noteId?: string };
const [writeSubview, setWriteSubview] = useState<WriteSubview>({ mode: 'list' });
```

When `rightSideFunction` changes away from 'Write', reset `writeSubview` to `{ mode: 'list' }`.

Render:
- `mode === 'list'` → `<NotesPanel paperId={id} onEdit={(nid) => setWriteSubview({ mode: 'editor', noteId: nid })} onNew={() => setWriteSubview({ mode: 'editor' })} />`
- `mode === 'editor'` → `<WriterView paperId={id} noteId={writeSubview.noteId} onBack={() => setWriteSubview({ mode: 'list' })} />`

---

## Error Handling

- Failed save: show "Error saving" in toolbar, do not clear editor content.
- Failed delete: show inline "Could not delete" message next to the card.
- Failed list load: show "Could not load notes" with a retry button.

---

## Out of Scope

- Note search / filtering
- Note reordering
- Rich note titles (title is always derived from first line of content)
- Sharing individual notes
