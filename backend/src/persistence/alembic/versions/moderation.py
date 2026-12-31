"""Sello de documentos revisados y suspensión de anuncios."""

from alembic import op
import sqlalchemy as sa

revision = "moderation"
down_revision = "property_reports"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("properties", sa.Column("documents_reviewed_at", sa.DateTime(timezone=True)))
    op.add_column("properties", sa.Column("suspension_reason", sa.String(500)))


def downgrade() -> None:
    op.drop_column("properties", "suspension_reason")
    op.drop_column("properties", "documents_reviewed_at")
