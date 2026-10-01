"""dim_ejecucion.benchmark_fecha

De cuándo es el pricelist de Card Kingdom con el que se midió cada corrida.
`fact_precios.fecha_extraccion` de las filas de CK dice cuándo corrió el
pipeline, no de cuándo son los precios: con el pase de Cloudflare vencido la
corrida sigue con el caché viejo (Reglas de Negocio #1), y el benchmark
parecía fresco cuando tenía dos semanas.

Backfill medido sobre `tracker.log`: el pricelist se bajó el 2026-08-29 22:50 y
el 2026-08-30 15:55 (hora local, -04:00); desde entonces todas las descargas
dieron 403. Así que la corrida `20260830_164651` midió con el del 29, todas
las posteriores con el del 30, y de las anteriores no se sabe.

Revision ID: f2a7c4d81b35
Revises: e6b1d9f42a07
Create Date: 2026-09-15 13:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f2a7c4d81b35'
down_revision: Union[str, Sequence[str], None] = 'e6b1d9f42a07'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# (primera corrida que lo usó, fecha del pricelist), en orden cronológico.
BACKFILL = (
    ("20260830_164651", "2026-08-29"),
    ("20260830_203415", "2026-08-30"),
)


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('dim_ejecucion', sa.Column('benchmark_fecha', sa.Date(), nullable=True))

    for desde, fecha in BACKFILL:
        op.execute(
            sa.text(
                "UPDATE dim_ejecucion SET benchmark_fecha = :fecha "
                "WHERE ejecucion_id >= :desde AND estado <> 'fallida'"
            ).bindparams(fecha=fecha, desde=desde)
        )


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table('dim_ejecucion') as batch_op:
        batch_op.drop_column('benchmark_fecha')
