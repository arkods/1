"""baseline_schema

Revision ID: 76293b6ea863
Revises:
Create Date: 2026-04-27 09:00:18.990164
"""

from alembic import op

from app.db.base import Base
from app.db import models  # noqa: F401



# revision identifiers, used by Alembic.
revision = '76293b6ea863'
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind)


def downgrade() -> None:
    bind = op.get_bind()
    Base.metadata.drop_all(bind=bind)
