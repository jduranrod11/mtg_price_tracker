"""Impresiones aceptadas por token y rechazo manual de ofertas

`dim_token_impresion` (qué impresiones son el token que busca la wishlist) y
`dim_oferta_excluida` (ofertas rechazadas a mano), más `dim_wishlist.ficha` y
`dim_wishlist.scryfall_oracle_id` para saber **qué** token es cada fila.

El nombre de un token no lo identifica: "Plant Token" son el 0/1 de Zendikar,
el 0/2 de Ixalan y el 1/1 de Karlov Manor, y como el ranking se queda con el
más barato ganaba el que no era. La impresión sí lo identifica, y las tiendas
la publican.

Nada de esto cambia el comportamiento por sí solo: un token sin impresiones
declaradas sigue compitiendo por precio, como hasta ahora.

Revision ID: c3f8a1d47e29
Revises: b8e4d2c61a97
Create Date: 2026-09-17 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c3f8a1d47e29'
down_revision: Union[str, Sequence[str], None] = 'b8e4d2c61a97'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('dim_wishlist', sa.Column('ficha', sa.String(), nullable=True))
    op.add_column('dim_wishlist', sa.Column('scryfall_oracle_id', sa.String(), nullable=True))

    op.create_table(
        'dim_token_impresion',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('carta_nombre', sa.String(), nullable=False),
        sa.Column('set_code', sa.String(), nullable=False),
        sa.Column('set_nombre', sa.String(), nullable=True),
        sa.Column('padre_code', sa.String(), nullable=True),
        sa.Column('padre_nombre', sa.String(), nullable=True),
        sa.Column('numero', sa.String(), nullable=True),
        sa.Column('aceptada', sa.Boolean(), server_default=sa.text('1'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(
        'ix_dim_token_impresion_carta_nombre', 'dim_token_impresion', ['carta_nombre']
    )
    op.create_index(
        'uq_token_impresion', 'dim_token_impresion', ['carta_nombre', 'set_code'], unique=True
    )

    op.create_table(
        'dim_oferta_excluida',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('carta_nombre', sa.String(), nullable=False),
        sa.Column('tienda', sa.String(), nullable=False),
        sa.Column('clave', sa.String(), nullable=False),
        sa.Column('etiqueta', sa.String(), nullable=True),
        sa.Column('motivo', sa.String(), nullable=True),
        sa.Column('creada_utc', sa.DateTime(timezone=True), nullable=False),
        sa.Column('activa', sa.Boolean(), server_default=sa.text('1'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(
        'ix_dim_oferta_excluida_carta_nombre', 'dim_oferta_excluida', ['carta_nombre']
    )
    op.create_index(
        'uq_oferta_excluida', 'dim_oferta_excluida',
        ['carta_nombre', 'tienda', 'clave'], unique=True,
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('uq_oferta_excluida', table_name='dim_oferta_excluida')
    op.drop_index('ix_dim_oferta_excluida_carta_nombre', table_name='dim_oferta_excluida')
    op.drop_table('dim_oferta_excluida')

    op.drop_index('uq_token_impresion', table_name='dim_token_impresion')
    op.drop_index('ix_dim_token_impresion_carta_nombre', table_name='dim_token_impresion')
    op.drop_table('dim_token_impresion')

    with op.batch_alter_table('dim_wishlist') as batch_op:
        batch_op.drop_column('scryfall_oracle_id')
        batch_op.drop_column('ficha')
