"""Mazos: el comandante elegido a mano

Pedido del usuario el 2026-12-07: cambiar el comandante de un mazo ya cargado (el de Matías se
pegó sin la línea «Commander»). La elección se guarda para que volver a importar desde la fuente
la respete. Ver `coleccion-mazos.md`.

Revision ID: d7b3e2f8a164
Revises: c4e7a1b9d352
Create Date: 2026-12-07 23:30:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'd7b3e2f8a164'
down_revision: Union[str, Sequence[str], None] = 'c4e7a1b9d352'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # ADD COLUMN y no `batch_alter_table`: reconstruir `dim_mazo` choca con las FK que le apuntan
    # (`base-de-datos.md`).
    op.add_column('dim_mazo', sa.Column('comandantes_elegidos', sa.Text(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('dim_mazo', 'comandantes_elegidos')
