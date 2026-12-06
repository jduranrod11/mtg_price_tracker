"""Memoria de la búsqueda puntual por carta y tienda (`cache_consulta_tienda`)

Pedido del usuario el 2026-12-06, con la app abierta a amigos: que varias búsquedas de la
misma carta no salgan cada una a todas las tiendas (`busqueda.md`). Es una memoria de corto
plazo: nace vacía y no hay datos que migrar.

Revision ID: c81e5a2f9d04
Revises: a4d8e1c7b392
Create Date: 2026-12-06 21:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c81e5a2f9d04'
down_revision: Union[str, Sequence[str], None] = 'a4d8e1c7b392'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'cache_consulta_tienda',
        sa.Column('carta_nombre', sa.String(), nullable=False),
        sa.Column('tienda_url', sa.String(), nullable=False),
        sa.Column('consultas', sa.Text(), nullable=False),
        sa.Column('registros_json', sa.Text(), nullable=False),
        sa.Column('consultada_utc', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('carta_nombre', 'tienda_url'),
    )
    op.create_index('ix_cache_consulta_tienda_fecha', 'cache_consulta_tienda', ['consultada_utc'])


def downgrade() -> None:
    op.drop_index('ix_cache_consulta_tienda_fecha', table_name='cache_consulta_tienda')
    op.drop_table('cache_consulta_tienda')
