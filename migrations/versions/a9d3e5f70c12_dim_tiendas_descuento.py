"""dim_tiendas.descuento_pct y descuento_nota

Promoción puntual de una tienda: porcentaje de descuento sobre el precio
publicado y la nota de cómo se obtiene (el código promocional). Espejo de
`comision_pct`: se descuenta primero y la comisión va sobre lo que queda.
Nace con oasisgames al 15% por código (2026-09-15); vuelve a cero cuando la
promoción termina.

Revision ID: a9d3e5f70c12
Revises: f2a7c4d81b35
Create Date: 2026-09-15 15:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a9d3e5f70c12'
down_revision: Union[str, Sequence[str], None] = 'f2a7c4d81b35'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        'dim_tiendas',
        sa.Column('descuento_pct', sa.Float(), server_default=sa.text('0'), nullable=False),
    )
    op.add_column('dim_tiendas', sa.Column('descuento_nota', sa.String(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table('dim_tiendas') as batch_op:
        batch_op.drop_column('descuento_nota')
        batch_op.drop_column('descuento_pct')
