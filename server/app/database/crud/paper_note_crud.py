from typing import List, Optional
from uuid import UUID

from app.database.crud.base_crud import CRUDBase, _coerce_id
from app.database.models import PaperNote
from app.schemas.user import CurrentUser
from pydantic import BaseModel
from sqlalchemy.orm import Session


class PaperNoteBase(BaseModel):
    paper_id: UUID
    content: Optional[str] = None


class PaperNoteCreate(PaperNoteBase):
    pass


class PaperNoteUpdate(BaseModel):
    content: str


class PaperNoteCRUD(CRUDBase[PaperNote, PaperNoteCreate, PaperNoteUpdate]):
    """CRUD operations specifically for PaperNote model"""

    def get_paper_note_by_paper_id(
        self, db: Session, *, paper_id: str, user: CurrentUser
    ):
        """Get first paper note associated with document (legacy single-note use)"""
        return (
            db.query(PaperNote)
            .filter(
                PaperNote.paper_id == _coerce_id(paper_id),
                PaperNote.user_id == _coerce_id(user.id),
            )
            .order_by(PaperNote.created_at)
            .first()
        )

    def get_notes_by_paper_id(
        self, db: Session, *, paper_id: str, user: CurrentUser
    ) -> List[PaperNote]:
        """List all notes for a paper, newest first"""
        return (
            db.query(PaperNote)
            .filter(
                PaperNote.paper_id == _coerce_id(paper_id),
                PaperNote.user_id == _coerce_id(user.id),
            )
            .order_by(PaperNote.created_at.desc())
            .all()
        )

    def get_note_by_id(
        self, db: Session, *, note_id: str, user: CurrentUser
    ) -> Optional[PaperNote]:
        """Get a single note by its own ID, scoped to the user"""
        return (
            db.query(PaperNote)
            .filter(
                PaperNote.id == _coerce_id(note_id),
                PaperNote.user_id == _coerce_id(user.id),
            )
            .first()
        )


# Create a single instance to use throughout the application
paper_note_crud = PaperNoteCRUD(PaperNote)
