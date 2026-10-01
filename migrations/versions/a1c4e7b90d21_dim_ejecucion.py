"""dim_ejecucion: la corrida como entidad

`ejecucion_id` era una dimensión degenerada —un string suelto dentro de
`fact_precios`— y por eso no había dónde guardar dos datos que solo existen a
nivel de corrida:

* la **tasa CLP/USD** con la que se convirtió el benchmark de Card Kingdom ese
  día (el `fact_precios` guarda el precio ya convertido, así que sin esto una
  corrida vieja no se puede volver a interpretar: es el *pendiente conocido* de
  las Reglas de Negocio #3);
* si la corrida **terminó entera o a medias**, que es el primer paso para no
  dejar que un run degradado avance el snapshot vigente de una tienda.

Las corridas que ya estaban en la base se backfillean desde `fact_precios` con
lo único que se puede reconstruir: cuándo empezó y terminó, cuántas filas
escribió y sobre cuántas tiendas. Quedan en estado `historica` y con la tasa en
NULL, porque **no se sabe** con qué tasa se convirtieron y rellenarlo con la
tasa de hoy sería inventar el dato que esta tabla existe para conservar.

Revision ID: a1c4e7b90d21
Revises: 84fd18ff8acf
Create Date: 2026-08-22 19:05:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a1c4e7b90d21'
down_revision: Union[str, Sequence[str], None] = '84fd18ff8acf'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'dim_ejecucion',
        sa.Column('ejecucion_id', sa.String(), nullable=False),
        sa.Column('inicio_utc', sa.DateTime(timezone=True), nullable=False),
        sa.Column('fin_utc', sa.DateTime(timezone=True), nullable=True),
        sa.Column('tasa_usd_clp', sa.Float(), nullable=True),
        sa.Column('estado', sa.String(), server_default=sa.text("'en_curso'"), nullable=False),
        sa.Column('tiendas_pedidas', sa.Integer(), nullable=True),
        sa.Column('tiendas_con_datos', sa.Integer(), nullable=True),
        sa.Column('filas_cargadas', sa.Integer(), nullable=True),
        sa.Column('modo', sa.String(), nullable=True),
        sa.PrimaryKeyConstraint('ejecucion_id'),
    )

    # Backfill: una fila por corrida ya existente. `tiendas_pedidas` se iguala a
    # las que trajeron datos a propósito —no se puede saber cuántas se pidieron
    # de verdad— para que estas corridas no aparezcan como parciales por un dato
    # que nunca se registró.
    op.execute(
        sa.text(
            """
            INSERT INTO dim_ejecucion (
                ejecucion_id, inicio_utc, fin_utc, tasa_usd_clp, estado,
                tiendas_pedidas, tiendas_con_datos, filas_cargadas, modo
            )
            SELECT
                ejecucion_id,
                MIN(fecha_extraccion),
                MAX(fecha_extraccion),
                NULL,
                'historica',
                COUNT(DISTINCT tienda_id),
                COUNT(DISTINCT tienda_id),
                COUNT(*),
                NULL
            FROM fact_precios
            GROUP BY ejecucion_id
            """
        )
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table('dim_ejecucion')
