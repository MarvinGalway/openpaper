"""initial_schema

Revision ID: 0001_initial
Revises:
Create Date: 2026-03-28 00:01:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "0001_initial"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Create all tables from the current model definitions.
    # This single migration replaces the full PostgreSQL migration history.
    from app.database.models import Base

    bind = op.get_bind()
    Base.metadata.create_all(bind=bind, checkfirst=True)


def downgrade() -> None:
    from app.database.models import Base

    bind = op.get_bind()
    Base.metadata.drop_all(bind=bind)
