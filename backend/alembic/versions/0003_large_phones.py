"""partial backups and virtual phones with some folders

Revision ID: 0003
Revises: 0002
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("backups", sa.Column("partial", sa.Boolean(), server_default=sa.false(), nullable=False))
    op.alter_column("backups", "partial", server_default=None)
    op.add_column("virtual_phones", sa.Column("folders", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("virtual_phones", "folders")
    op.drop_column("backups", "partial")
