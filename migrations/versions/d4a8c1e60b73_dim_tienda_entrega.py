"""dim_tienda_entrega: la entrega como filas, no como columnas

El precio publicado no es lo que sale la carta, y cómo llega tampoco es un dato
único por tienda: una misma tienda ofrece a la vez "retiro gratis en
Providencia" y "despacho $3.500, gratis sobre $50.000". Con `costo_envio` +
`retiro_en_tienda` eso no se podía escribir, y el retiro quedaba de adorno
—era informativo, no descontaba nada—, así que una tienda con retiro gratis a la
vuelta de la esquina perdía en el ranking contra una que despacha por $4.000.

`preferida` es lo que responde "para esta tienda, ¿retiro o envío?": la
analítica arma el `Precio_Total_CLP` con esa modalidad, y a falta de una marcada
toma la más barata.

**Solo se migran las tiendas que tenían algún dato de entrega.** Las que estaban
con `costo_envio = 0` no es que despachen gratis: es que nadie completó su
condición todavía (deuda conocida del CLAUDE.md). Sembrarles una fila en cero
enterraría esa deuda y las dejaría compitiendo con ventaja para siempre; sin
fila, `tiendas_sin_entrega()` las lista y el dashboard las muestra como
pendientes.

`comision_pct` NO se migra: se aplica sobre el precio y no depende de cómo
llegue la carta, así que se queda en `dim_tiendas`.

Revision ID: d4a8c1e60b73
Revises: c9e5a3b71f40
Create Date: 2026-08-22 20:10:00.000000

"""
import logging
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd4a8c1e60b73'
down_revision: Union[str, Sequence[str], None] = 'c9e5a3b71f40'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

logger = logging.getLogger("alembic.runtime.migration")

COLUMNAS_VIEJAS = ('costo_envio', 'envio_gratis_desde', 'retiro_en_tienda', 'comuna')


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'dim_tienda_entrega',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('tienda_id', sa.Integer(), nullable=False),
        sa.Column('modalidad', sa.String(), nullable=False),
        sa.Column('costo', sa.Float(), server_default=sa.text('0'), nullable=False),
        sa.Column('gratis_desde', sa.Float(), nullable=True),
        sa.Column('plazo_dias', sa.Integer(), nullable=True),
        sa.Column('comuna', sa.String(), nullable=True),
        sa.Column('preferida', sa.Boolean(), server_default=sa.text('0'), nullable=False),
        sa.ForeignKeyConstraint(['tienda_id'], ['dim_tiendas.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_dim_tienda_entrega_tienda_id', 'dim_tienda_entrega', ['tienda_id'])
    op.create_index(
        'uq_tienda_entrega', 'dim_tienda_entrega', ['tienda_id', 'modalidad'], unique=True
    )

    conexion = op.get_bind()

    # Despacho: solo donde había algo declarado (ver docstring). Queda como
    # preferida porque es lo que la analítica venía usando.
    conexion.execute(
        sa.text(
            """
            INSERT INTO dim_tienda_entrega
                (tienda_id, modalidad, costo, gratis_desde, comuna, preferida)
            SELECT id, 'envio_domicilio', costo_envio, envio_gratis_desde, NULL, 1
            FROM dim_tiendas
            WHERE costo_envio > 0 OR envio_gratis_desde IS NOT NULL
            """
        )
    )

    # Retiro: la comuna viajaba en `dim_tiendas` pero describe el retiro, no la
    # tienda. Sin costo declarado se asume gratis, que es lo que significa
    # retirar en persona.
    conexion.execute(
        sa.text(
            """
            INSERT INTO dim_tienda_entrega
                (tienda_id, modalidad, costo, gratis_desde, comuna, preferida)
            SELECT id, 'retiro_tienda', 0, NULL, comuna, 0
            FROM dim_tiendas
            WHERE retiro_en_tienda = 1
            """
        )
    )

    migradas = conexion.execute(sa.text("SELECT COUNT(*) FROM dim_tienda_entrega")).scalar()
    logger.info(f"dim_tienda_entrega: {migradas} modalidad(es) migradas desde dim_tiendas.")

    # `drop_column` directo, sin `batch_alter_table`: SQLite soporta
    # ALTER TABLE DROP COLUMN de forma nativa desde 3.35 y así no hay que
    # reconstruir la tabla. El modo batch sí la reconstruye, y reconstruir
    # `dim_tiendas` —a la que apuntan `fact_precios`, `fact_corrida_tienda` y la
    # tabla que acabamos de crear— rompe con las claves foráneas activadas.
    for columna in COLUMNAS_VIEJAS:
        op.drop_column('dim_tiendas', columna)


def downgrade() -> None:
    """Downgrade schema.

    Devuelve a `dim_tiendas` lo que se pueda: el despacho preferido de cada
    tienda y si tenía retiro. Lo que no vuelve es lo que el modelo viejo no sabía
    representar — una segunda modalidad, los plazos, la comuna del punto de
    despacho.
    """
    op.add_column(
        'dim_tiendas',
        sa.Column('costo_envio', sa.Float(), server_default=sa.text('0'), nullable=False),
    )
    op.add_column('dim_tiendas', sa.Column('envio_gratis_desde', sa.Float(), nullable=True))
    op.add_column(
        'dim_tiendas',
        sa.Column('retiro_en_tienda', sa.Boolean(), server_default=sa.text('0'), nullable=False),
    )
    op.add_column('dim_tiendas', sa.Column('comuna', sa.String(), nullable=True))

    conexion = op.get_bind()
    conexion.execute(
        sa.text(
            """
            UPDATE dim_tiendas SET
                costo_envio = COALESCE((
                    SELECT costo FROM dim_tienda_entrega e
                    WHERE e.tienda_id = dim_tiendas.id AND e.modalidad = 'envio_domicilio'
                ), 0),
                envio_gratis_desde = (
                    SELECT gratis_desde FROM dim_tienda_entrega e
                    WHERE e.tienda_id = dim_tiendas.id AND e.modalidad = 'envio_domicilio'
                ),
                retiro_en_tienda = CASE WHEN EXISTS (
                    SELECT 1 FROM dim_tienda_entrega e
                    WHERE e.tienda_id = dim_tiendas.id AND e.modalidad = 'retiro_tienda'
                ) THEN 1 ELSE 0 END,
                comuna = (
                    SELECT comuna FROM dim_tienda_entrega e
                    WHERE e.tienda_id = dim_tiendas.id AND e.modalidad = 'retiro_tienda'
                )
            """
        )
    )

    op.drop_index('uq_tienda_entrega', table_name='dim_tienda_entrega')
    op.drop_index('ix_dim_tienda_entrega_tienda_id', table_name='dim_tienda_entrega')
    op.drop_table('dim_tienda_entrega')
