"""Entrada de mazo editada a mano: su impresión se respeta al volver a importar

Plan de colección y mazos (`.claude/rules/coleccion-mazos.md`, *Ajustes después de la
F3*): el usuario corrige la impresión de una carta de su mazo (cargó otra edición sin
querer) y esa corrección no debe perderse cuando el mazo se vuelve a bajar de Moxfield.

Revision ID: e5b2c8a1d904
Revises: d8a1e5c3f027
Create Date: 2026-11-15 20:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e5b2c8a1d904'
down_revision: Union[str, Sequence[str], None] = 'd8a1e5c3f027'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('dim_mazo_entrada',
                  sa.Column('editada', sa.Boolean(), nullable=False, server_default=sa.text('0')))


def downgrade() -> None:
    """Downgrade schema."""
    # DROP COLUMN y no batch, como d8a1e5c3f027: nada le apunta, pero se mantiene el mismo camino.
    op.execute("ALTER TABLE dim_mazo_entrada DROP COLUMN editada")
