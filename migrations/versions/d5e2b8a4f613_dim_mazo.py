"""dim_mazo: encender y apagar un mazo entero de la wishlist

Un flag por mazo, separado del `activa` de cada carta: apagar el mazo saca sus
cartas de las corridas y del carrito sin tocar lo que dice cada una ("ya la
compré"). Un mazo sin fila está encendido, así que la tabla arranca vacía y no
hace falta poblarla desde `dim_wishlist`.

Revision ID: d5e2b8a4f613
Revises: c9a3f0d4e217
Create Date: 2026-10-09 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd5e2b8a4f613'
down_revision: Union[str, Sequence[str], None] = 'c9a3f0d4e217'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'dim_mazo',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('nombre', sa.String(), nullable=False),
        sa.Column('activo', sa.Boolean(), server_default=sa.text('1'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('nombre'),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table('dim_mazo')
