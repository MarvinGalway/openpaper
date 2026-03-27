"""add source_hash to paper and paper_upload_jobs

Revision ID: c4d5e6f7a8b9
Revises: b3c4d5e6f7a8
Create Date: 2026-03-27 12:00:00.000000+00:00

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c4d5e6f7a8b9"
down_revision: Union[str, None] = "b3c4d5e6f7a8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "papers",
        sa.Column("source_hash", sa.String(), nullable=True),
    )
    op.create_index("ix_papers_source_hash", "papers", ["source_hash"])

    op.add_column(
        "paper_upload_jobs",
        sa.Column("source_hash", sa.String(), nullable=True),
    )


def downgrade() -> None:
    op.drop_index("ix_papers_source_hash", table_name="papers")
    op.drop_column("papers", "source_hash")
    op.drop_column("paper_upload_jobs", "source_hash")
