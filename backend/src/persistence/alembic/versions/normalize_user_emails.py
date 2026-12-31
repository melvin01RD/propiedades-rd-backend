"""
Correos sin distinguir mayúsculas.
- Pasa a minúsculas los correos existentes
- Crea un índice único sobre lower(email)

Si ya hay dos cuentas que solo difieren en mayúsculas, se detiene sin cambiar
nada: decidir cuál conservar requiere revisarlas a mano.
"""

from alembic import op
import sqlalchemy as sa

revision = "normalize_user_emails"
down_revision = "add_catalogs_option_b"
branch_labels = None
depends_on = None


def upgrade() -> None:
    duplicates = op.get_bind().execute(sa.text(
        "SELECT count(*) FROM (SELECT 1 FROM users GROUP BY lower(email) HAVING count(*) > 1) d"
    )).scalar()
    if duplicates:
        raise RuntimeError(
            f"Hay {duplicates} correo(s) con más de una cuenta. Revísalos con: "
            "SELECT lower(email), array_agg(id) FROM users GROUP BY 1 HAVING count(*) > 1;"
        )
    op.execute("UPDATE users SET email = lower(email) WHERE email <> lower(email)")
    op.create_index("uq_users_email_lower", "users", [sa.text("lower(email)")], unique=True)


def downgrade() -> None:
    op.drop_index("uq_users_email_lower", table_name="users")
