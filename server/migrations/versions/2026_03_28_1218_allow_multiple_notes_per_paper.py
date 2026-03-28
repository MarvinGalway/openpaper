"""allow_multiple_notes_per_paper

Revision ID: 059f5df2095d
Revises: 0001_initial
Create Date: 2026-03-28 12:18:15.383187+00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '059f5df2095d'
down_revision: Union[str, None] = '0001_initial'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Drop unique constraint on paper_notes.paper_id to allow multiple notes per paper.

    SQLite does not support DROP CONSTRAINT, so we recreate the table without
    the UNIQUE clause on paper_id using the standard rename-create-copy-drop approach.
    """
    op.execute("ALTER TABLE paper_notes RENAME TO _paper_notes_old")
    op.execute("""
        CREATE TABLE paper_notes (
            id CHAR(32) NOT NULL,
            paper_id CHAR(32) NOT NULL,
            content TEXT NOT NULL,
            created_at DATETIME DEFAULT (CURRENT_TIMESTAMP),
            user_id CHAR(32),
            updated_at DATETIME DEFAULT (CURRENT_TIMESTAMP),
            PRIMARY KEY (id),
            FOREIGN KEY(paper_id) REFERENCES papers (id) ON DELETE CASCADE,
            FOREIGN KEY(user_id) REFERENCES users (id)
        )
    """)
    op.execute("""
        INSERT INTO paper_notes (id, paper_id, content, created_at, user_id, updated_at)
        SELECT id, paper_id, content, created_at, user_id, updated_at
        FROM _paper_notes_old
    """)
    op.execute("DROP TABLE _paper_notes_old")


def downgrade() -> None:
    """Restore unique constraint on paper_notes.paper_id."""
    op.execute("ALTER TABLE paper_notes RENAME TO _paper_notes_old")
    op.execute("""
        CREATE TABLE paper_notes (
            id CHAR(32) NOT NULL,
            paper_id CHAR(32) NOT NULL,
            content TEXT NOT NULL,
            created_at DATETIME DEFAULT (CURRENT_TIMESTAMP),
            user_id CHAR(32),
            updated_at DATETIME DEFAULT (CURRENT_TIMESTAMP),
            PRIMARY KEY (id),
            UNIQUE (paper_id),
            FOREIGN KEY(paper_id) REFERENCES papers (id) ON DELETE CASCADE,
            FOREIGN KEY(user_id) REFERENCES users (id)
        )
    """)
    op.execute("""
        INSERT INTO paper_notes (id, paper_id, content, created_at, user_id, updated_at)
        SELECT id, paper_id, content, created_at, user_id, updated_at
        FROM _paper_notes_old
    """)
    op.execute("DROP TABLE _paper_notes_old")
