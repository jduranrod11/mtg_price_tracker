"""dim_vendedor_entrega

Cómo entrega cada vendedor del marketplace, cuando se sabe. `dim_tienda_entrega`
tiene una fila por tienda y en marketplace.scry.cl la unidad de costo es el
vendedor: se había cargado el peor caso ($4.000 por vendedor) por no tener dónde
guardar el dato fino (deuda conocida "hacer zoom en los vendedores"). Un vendedor
sin fila sigue con la condición de la tienda.

Revision ID: b8e4d2c61a97
Revises: a9d3e5f70c12
Create Date: 2026-09-15 17:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b8e4d2c61a97'
down_revision: Union[str, Sequence[str], None] = 'a9d3e5f70c12'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'dim_vendedor_entrega',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('tienda_id', sa.Integer(), nullable=False),
        sa.Column('vendedor', sa.String(), nullable=False),
        sa.Column('modalidad', sa.String(), nullable=False),
        sa.Column('costo', sa.Float(), server_default=sa.text('0'), nullable=False),
        sa.Column('gratis_desde', sa.Float(), nullable=True),
        sa.Column('plazo_dias', sa.Integer(), nullable=True),
        sa.Column('comuna', sa.String(), nullable=True),
        sa.Column('nota', sa.String(), nullable=True),
        sa.ForeignKeyConstraint(['tienda_id'], ['dim_tiendas.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_dim_vendedor_entrega_tienda_id', 'dim_vendedor_entrega', ['tienda_id'])
    op.create_index('uq_vendedor_entrega', 'dim_vendedor_entrega', ['tienda_id', 'vendedor'], unique=True)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('uq_vendedor_entrega', table_name='dim_vendedor_entrega')
    op.drop_index('ix_dim_vendedor_entrega_tienda_id', table_name='dim_vendedor_entrega')
    op.drop_table('dim_vendedor_entrega')
