"""Historial de búsquedas puntuales (`fact_busqueda`)

Cada búsqueda de una carta suelta (la pestaña «Buscar carta» de la app web y el
bot de Telegram) queda guardada con su fecha y lo que trajeron las tiendas, para
comparar una búsqueda vieja con una reciente. No toca ninguna tabla existente:
la búsqueda sigue sin escribir en `fact_precios`.

Revision ID: c9a3f0d4e217
Revises: b4d7e2a91c58
Create Date: 2026-10-04 23:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c9a3f0d4e217'
down_revision: Union[str, Sequence[str], None] = 'b4d7e2a91c58'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'fact_busqueda',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('creada_utc', sa.DateTime(timezone=True), nullable=False),
        sa.Column('terminada_utc', sa.DateTime(timezone=True), nullable=True),
        sa.Column('origen', sa.String(), nullable=False),
        sa.Column('pedido', sa.String(), nullable=False),
        sa.Column('carta_nombre', sa.String(), nullable=False),
        sa.Column('set_code', sa.String(), nullable=True),
        sa.Column('numero', sa.String(), nullable=True),
        sa.Column('carta_json', sa.Text(), nullable=False),
        sa.Column('tiendas', sa.Integer(), nullable=False),
        sa.Column('tasa_usd_clp', sa.Float(), nullable=False),
        sa.Column('benchmark_fecha', sa.Date(), nullable=True),
        sa.Column('estado', sa.String(), nullable=False),
        sa.Column('error', sa.String(), nullable=True),
        sa.Column('registros_json', sa.Text(), nullable=True),
        sa.Column('errores_json', sa.Text(), nullable=True),
        sa.Column('mejor_tienda', sa.String(), nullable=True),
        sa.Column('mejor_precio_total', sa.Float(), nullable=True),
        sa.Column('mejor_dolar_efectivo', sa.Float(), nullable=True),
        sa.Column('ofertas', sa.Integer(), nullable=True),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_fact_busqueda_carta_nombre', 'fact_busqueda', ['carta_nombre'])
    op.create_index('ix_fact_busqueda_creada', 'fact_busqueda', ['creada_utc'])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_fact_busqueda_creada', table_name='fact_busqueda')
    op.drop_index('ix_fact_busqueda_carta_nombre', table_name='fact_busqueda')
    op.drop_table('fact_busqueda')
