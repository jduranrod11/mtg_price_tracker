"""Tokens y emblemas en la wishlist

`dim_wishlist.tipo` (`carta` | `token`) y `dim_wishlist.generado_por` (texto
libre con las cartas que producen el token), más `dim_cartas.tipo` para que la
analítica los separe sin adivinarlo por el nombre.

Un token no pertenece a un mazo: lo genera cualquier carta con el efecto, y
por eso lleva `generado_por` en vez de `mazo`. Todo lo que ya existe queda como
`carta`, que es lo que era.

Revision ID: e6b1d9f42a07
Revises: d4a8c1e60b73
Create Date: 2026-09-15 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e6b1d9f42a07'
down_revision: Union[str, Sequence[str], None] = 'd4a8c1e60b73'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        'dim_wishlist',
        sa.Column('tipo', sa.String(), server_default=sa.text("'carta'"), nullable=False),
    )
    op.add_column('dim_wishlist', sa.Column('generado_por', sa.String(), nullable=True))
    op.add_column(
        'dim_cartas',
        sa.Column('tipo', sa.String(), server_default=sa.text("'carta'"), nullable=False),
    )


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table('dim_cartas') as batch_op:
        batch_op.drop_column('tipo')
    with op.batch_alter_table('dim_wishlist') as batch_op:
        batch_op.drop_column('generado_por')
        batch_op.drop_column('tipo')
