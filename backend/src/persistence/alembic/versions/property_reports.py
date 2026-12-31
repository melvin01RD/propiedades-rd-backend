"""Reportes de anuncios."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

revision = "property_reports"
down_revision = "property_details"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "property_reports",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("property_id", UUID(as_uuid=True), sa.ForeignKey("properties.id", ondelete="CASCADE"), nullable=False),
        sa.Column("reporter_id", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("reason", sa.Enum("duplicate", "fake", "wrong_info", "unavailable", "other", name="report_reason"), nullable=False),
        sa.Column("details", sa.Text()),
        sa.Column("status", sa.Enum("open", "resolved", "dismissed", name="report_status"), nullable=False, server_default="open"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_property_reports_property_id", "property_reports", ["property_id"])
    op.create_index("ix_property_reports_status", "property_reports", ["status"])


def downgrade() -> None:
    op.drop_table("property_reports")
    op.execute("DROP TYPE report_status")
    op.execute("DROP TYPE report_reason")
