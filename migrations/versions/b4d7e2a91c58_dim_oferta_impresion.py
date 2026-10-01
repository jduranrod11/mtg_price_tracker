"""Veredictos de impresión por publicación (`dim_oferta_impresion`)

Para la búsqueda puntual de una impresión concreta ("Dwight Schrute, Hay King"
= Heliod SLD #2165): cuando la tienda publica la edición sin el número, el
usuario abre el enlace y anota si es o no esa impresión. No toca ninguna tabla
existente ni cambia el ranking: la wishlist es por nombre, no por impresión.

Revision ID: b4d7e2a91c58
Revises: e1f7b3a92c46
Create Date: 2026-09-30 21:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b4d7e2a91c58'
down_revision: Union[str, Sequence[str], None] = 'e1f7b3a92c46'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'dim_oferta_impresion',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('carta_nombre', sa.String(), nullable=False),
        sa.Column('set_code', sa.String(), nullable=False),
        sa.Column('numero', sa.String(), nullable=False),
        sa.Column('tienda', sa.String(), nullable=False),
        sa.Column('clave', sa.String(), nullable=False),
        sa.Column('es_la_impresion', sa.Boolean(), nullable=False),
        sa.Column('etiqueta', sa.String(), nullable=True),
        sa.Column('creada_utc', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(
        'uq_oferta_impresion', 'dim_oferta_impresion',
        ['carta_nombre', 'set_code', 'numero', 'tienda', 'clave'], unique=True,
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('uq_oferta_impresion', table_name='dim_oferta_impresion')
    op.drop_table('dim_oferta_impresion')
