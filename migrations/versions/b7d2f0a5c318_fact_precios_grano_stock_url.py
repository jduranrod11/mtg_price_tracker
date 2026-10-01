"""fact_precios: grano declarado, stock, url_oferta e índices

Tres cosas que iban juntas porque las tres son sobre el hecho:

1. **El grano queda declarado y se hace cumplir.** Una fila es "una oferta por
   corrida, tienda, impresión y precio". Antes no lo decía nadie y la base
   terminó con 607 filas idénticas en todos sus campos —precio incluido—
   indistinguibles de un duplicado de la extracción. El precio va dentro de la
   clave a propósito: sin él se colapsarían 2.595 filas y se perdería la
   dispersión real (catlotus lista 10 copias de la misma impresión entre $750 y
   $4.150; en el marketplace cada vendedor pone su precio).

   Las 607 filas sobrantes se **borran**: son copias exactas y la analítica
   nunca las usó (siempre agrupó por estas mismas columnas con `MIN(precio)`),
   así que ningún número que se muestre hoy cambia. Lo que no se puede
   reconstruir es cuántas de ellas eran copias reales en stock: quedan con
   `stock` en NULL, que es "no lo sabemos".

2. **`stock` y `url_oferta`.** Datos que los extractores ya tenían en la mano y
   tiraban: la cantidad exacta (Cat Lotus, marketplace, Card Kingdom) y el
   enlace a la publicación, sin el cual el reporte dice a qué precio está la
   carta pero no dónde comprarla.

3. **Índices.** La base tenía uno solo. La consulta analítica arranca con un
   `MAX(ejecucion_id)` agrupado por tienda sobre la tabla completa, y la tabla
   crece ~3.200 filas por corrida diaria.

La clave foránea a `dim_ejecucion` se agrega en modo batch porque SQLite no
soporta añadirla con un ALTER: reconstruye la tabla. Va después del backfill de
la migración anterior, o las corridas históricas la violarían.

Revision ID: b7d2f0a5c318
Revises: a1c4e7b90d21
Create Date: 2026-08-22 19:20:00.000000

"""
import logging
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b7d2f0a5c318'
down_revision: Union[str, Sequence[str], None] = 'a1c4e7b90d21'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

logger = logging.getLogger("alembic.runtime.migration")

# Las columnas que definen el grano. `precio_clp` incluido (ver docstring).
COLUMNAS_GRANO = (
    "ejecucion_id", "tienda_id", "carta_id",
    "edicion", "idioma", "acabado", "estado", "variantes", "precio_clp",
)


def upgrade() -> None:
    """Upgrade schema."""
    conexion = op.get_bind()
    grano = ", ".join(COLUMNAS_GRANO)

    # 1. Colapsar los duplicados exactos, quedándose con la fila más antigua de
    #    cada grupo. Se cuenta antes para dejar el número en el log: es un
    #    borrado y tiene que quedar registrado cuánto se borró.
    sobrantes = conexion.execute(
        sa.text(f"SELECT COALESCE(SUM(n - 1), 0) FROM (SELECT COUNT(*) AS n FROM fact_precios GROUP BY {grano} HAVING n > 1)")
    ).scalar()

    if sobrantes:
        logger.info(f"fact_precios: colapsando {sobrantes} fila(s) duplicadas al grano declarado.")
        conexion.execute(
            sa.text(
                f"DELETE FROM fact_precios WHERE id NOT IN "
                f"(SELECT MIN(id) FROM fact_precios GROUP BY {grano})"
            )
        )

    # 2. Columnas nuevas y la FK que convierte a `ejecucion_id` en una
    #    referencia de verdad. En SQLite la FK obliga a reconstruir la tabla,
    #    así que las tres cosas van en el mismo batch para pagar una sola copia.
    with op.batch_alter_table('fact_precios') as batch_op:
        batch_op.add_column(sa.Column('stock', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('url_oferta', sa.String(), nullable=True))
        batch_op.create_foreign_key(
            'fk_fact_precios_ejecucion', 'dim_ejecucion', ['ejecucion_id'], ['ejecucion_id']
        )

    # 3. Índices: el del grano (único) y los dos de acceso.
    op.create_index('uq_fact_precios_grano', 'fact_precios', list(COLUMNAS_GRANO), unique=True)
    op.create_index('ix_fact_precios_tienda_ejecucion', 'fact_precios', ['tienda_id', 'ejecucion_id'])
    op.create_index('ix_fact_precios_carta', 'fact_precios', ['carta_id'])


def downgrade() -> None:
    """Downgrade schema.

    Las filas borradas por el punto 1 no vuelven: el downgrade recupera el
    esquema, no los duplicados.
    """
    op.drop_index('ix_fact_precios_carta', table_name='fact_precios')
    op.drop_index('ix_fact_precios_tienda_ejecucion', table_name='fact_precios')
    op.drop_index('uq_fact_precios_grano', table_name='fact_precios')

    with op.batch_alter_table('fact_precios') as batch_op:
        batch_op.drop_constraint('fk_fact_precios_ejecucion', type_='foreignkey')
        batch_op.drop_column('url_oferta')
        batch_op.drop_column('stock')
