"""Verificación de correo, cierre de sesiones y fecha de publicación.

- users.email_verified_at: cuándo confirmó su correo (NULL: pendiente)
- users.token_version: al cambiar la contraseña sube, y los tokens anteriores dejan de servir
- properties.published_at: primera vez que se publicó; las alertas avisan según esta fecha
"""

from alembic import op
import sqlalchemy as sa

revision = "email_accounts"
down_revision = "normalize_user_emails"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("email_verified_at", sa.DateTime(timezone=True)))
    op.add_column("users", sa.Column("token_version", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("properties", sa.Column("published_at", sa.DateTime(timezone=True)))
    op.execute("UPDATE properties SET published_at = created_at WHERE status <> 'draft'")
    op.create_index("ix_properties_published_at", "properties", ["published_at"])


def downgrade() -> None:
    op.drop_index("ix_properties_published_at", table_name="properties")
    op.drop_column("properties", "published_at")
    op.drop_column("users", "token_version")
    op.drop_column("users", "email_verified_at")
