"""fact_corrida_tienda: la salud de cada tienda en cada corrida

`dim_ejecucion.estado` marca si la corrida completa quedó a medias, pero el daño
que describe la Regla de Negocio #2 es por tienda: una que responde
parcialmente —trae 30 de 130 cartas porque la bloquearon a mitad de camino— se
convierte igual en "lo vigente" de esa tienda, y las 100 que faltaron
desaparecen del dashboard sin aviso.

Con `cartas_buscadas` y `cartas_con_oferta` la analítica compara la cobertura de
una corrida contra la mejor que esa misma tienda logró, y descarta la degradada
en favor del último snapshot sano (`UMBRAL_COBERTURA` en
`src/analytics/dolar_efectivo.py`).

**No hay backfill.** `cartas_con_oferta` se podría reconstruir contando cartas
distintas en `fact_precios`, pero `cartas_buscadas` no: la wishlist creció con
el tiempo y no se registró su tamaño en cada corrida. Inventar el denominador
haría ver corridas viejas como degradadas o sanas según un número inventado, así
que quedan sin fila y la consulta las trata como "no se pueden juzgar": entran.

Revision ID: c9e5a3b71f40
Revises: b7d2f0a5c318
Create Date: 2026-08-22 19:45:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c9e5a3b71f40'
down_revision: Union[str, Sequence[str], None] = 'b7d2f0a5c318'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'fact_corrida_tienda',
        sa.Column('ejecucion_id', sa.String(), nullable=False),
        sa.Column('tienda_id', sa.Integer(), nullable=False),
        sa.Column('cartas_buscadas', sa.Integer(), nullable=False),
        sa.Column('cartas_con_oferta', sa.Integer(), nullable=False),
        sa.Column('ofertas', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['ejecucion_id'], ['dim_ejecucion.ejecucion_id']),
        sa.ForeignKeyConstraint(['tienda_id'], ['dim_tiendas.id']),
        sa.PrimaryKeyConstraint('ejecucion_id', 'tienda_id'),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table('fact_corrida_tienda')
