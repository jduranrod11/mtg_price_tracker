"""Solicitudes de acceso: entrar con Google y esperar la aprobación del administrador

Pedido del usuario el 2026-12-07, mientras compartía la app con amigos: que puedan registrarse
solos sin que él les pida el correo, pero que nadie entre sin su aprobación. Ver `cuentas.md`.

Revision ID: c4e7a1b9d352
Revises: b8f1d3a6e249
Create Date: 2026-12-07 22:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'c4e7a1b9d352'
down_revision: Union[str, Sequence[str], None] = 'b8f1d3a6e249'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'dim_solicitud_acceso',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('correo', sa.String(), nullable=False, unique=True),
        sa.Column('nombre_google', sa.String(), nullable=True),
        sa.Column('estado', sa.String(), nullable=False),
        sa.Column('creada_utc', sa.DateTime(timezone=True), nullable=False),
        sa.Column('ultimo_intento_utc', sa.DateTime(timezone=True), nullable=False),
        sa.Column('resuelta_utc', sa.DateTime(timezone=True), nullable=True),
        sa.Column('persona', sa.String(), nullable=True),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table('dim_solicitud_acceso')
