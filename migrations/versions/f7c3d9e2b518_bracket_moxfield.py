"""El bracket que da Moxfield a cada mazo: su estimado y el que declara el dueño

F4 del plan de colección y mazos (`.claude/rules/coleccion-mazos.md`): Moxfield trae
`autoBracket` (su estimado) y `bracket` (el que puso el dueño del mazo) en la misma
respuesta que ya se baja al importar. Se guardan para mostrarlos al lado del estimado
propio y del de Commander Spellbook. Nulos hasta volver a importar el mazo.

Revision ID: f7c3d9e2b518
Revises: e5b2c8a1d904
Create Date: 2026-11-15 21:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f7c3d9e2b518'
down_revision: Union[str, Sequence[str], None] = 'e5b2c8a1d904'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('dim_mazo', sa.Column('bracket_moxfield', sa.Integer(), nullable=True))
    op.add_column('dim_mazo', sa.Column('bracket_declarado', sa.Integer(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    # DROP COLUMN y no batch: reconstruir dim_mazo choca con las FK que le apuntan (d8a1e5c3f027).
    op.execute("ALTER TABLE dim_mazo DROP COLUMN bracket_declarado")
    op.execute("ALTER TABLE dim_mazo DROP COLUMN bracket_moxfield")
