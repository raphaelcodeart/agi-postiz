"""accedi con Mamify: identificativo, codice invito, email confermata, telefono

Revision ID: b3e8f1a6c4d9
Revises: a7d3c9e1f5b2
Create Date: 2026-12-16

Solo colonne facoltative: nessuna riga esistente cambia. mamify_id e' testo
perche' e' l'identificativo opaco di un altro sistema; l'unicita' ammette quanti
NULL si vuole, quindi chi non e' ancora collegato non entra in conflitto.
"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "b3e8f1a6c4d9"
down_revision: Union[str, None] = "a7d3c9e1f5b2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("users", sa.Column("mamify_id", sa.String(255), nullable=True))
    op.add_column("users", sa.Column("mamify_invite_code", sa.String(100), nullable=True))
    op.add_column("users", sa.Column("mamify_email_verified", sa.Boolean(), nullable=True))
    op.add_column("users", sa.Column("phone", sa.String(40), nullable=True))
    op.create_index("ix_users_mamify_id", "users", ["mamify_id"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_users_mamify_id", table_name="users")
    op.drop_column("users", "phone")
    op.drop_column("users", "mamify_email_verified")
    op.drop_column("users", "mamify_invite_code")
    op.drop_column("users", "mamify_id")
