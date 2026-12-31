"""Más tipos de propiedad, mantenimiento y amueblado."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "property_details"
down_revision = "email_accounts"
branch_labels = None
depends_on = None

NEW_TYPES = ("land", "penthouse", "office", "farm", "warehouse", "building", "townhouse", "room")


def upgrade() -> None:
    for value in NEW_TYPES:
        op.execute(f"ALTER TYPE property_type ADD VALUE IF NOT EXISTS '{value}'")
    op.add_column("properties", sa.Column("furnished", sa.Boolean()))
    op.add_column("properties", sa.Column("maintenance_included", sa.Boolean(), nullable=False, server_default="false"))
    op.add_column("properties", sa.Column("maintenance_fee", sa.Numeric(15, 2)))
    op.add_column("properties", sa.Column(
        "maintenance_currency", postgresql.ENUM(name="currency", create_type=False), nullable=False, server_default="DOP",
    ))


def downgrade() -> None:
    # PostgreSQL no permite quitar valores de un enum; los tipos nuevos se quedan
    for column in ("maintenance_currency", "maintenance_fee", "maintenance_included", "furnished"):
        op.drop_column("properties", column)
