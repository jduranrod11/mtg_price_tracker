"""Mazos compartidos: una carta en varios mazos, de varias personas

Hasta acá cada carta de la wishlist tenía UN mazo (`dim_wishlist.mazo`) y su
`activa` mezclaba "ya la compré" con "ya no la sigo". Al importar el mazo de un
amigo, las cartas repetidas se quedaban con el tuyo y se perdía que él también
las necesitaba. Ahora:

* `dim_mazo` es la entidad: suma `dueno` y `fuente_url`.
* `dim_mazo_carta` dice qué cartas trae cada mazo (`en_mazo` en falso es "salió
  del mazo" al volver a importarlo).
* `dim_coleccion` dice qué cartas ya tiene cada persona: el "ya la compré".

Conversión de lo que había, sin perder nada:
* Cada nombre de `dim_wishlist.mazo` pasa a ser un mazo de "Yo" (los apagados
  siguen apagados) y cada carta queda en el suyo.
* Una carta de mazo desactivada era "ya la compré" (o "ya no la busco", que
  para ese mazo es lo mismo): pasa a la colección de "Yo" y se vuelve a
  activar, porque `activa` queda como "seguir la carta" para todos. Así, si el
  mazo de otra persona la necesita, se busca.
* Las cartas sin mazo y los tokens no cambian.

Revision ID: b7e4c2d9f150
Revises: a9c3e5f71d20
Create Date: 2026-11-08 21:00:00.000000

"""
from datetime import datetime, timezone
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b7e4c2d9f150'
down_revision: Union[str, Sequence[str], None] = 'a9c3e5f71d20'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

DUENO = "Yo"


def upgrade() -> None:
    """Upgrade schema."""
    with op.batch_alter_table('dim_mazo') as batch:
        batch.add_column(sa.Column('dueno', sa.String(), server_default=sa.text("'Yo'"), nullable=False))
        batch.add_column(sa.Column('fuente_url', sa.String(), nullable=True))

    op.create_table(
        'dim_mazo_carta',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('mazo_id', sa.Integer(), nullable=False),
        sa.Column('carta_nombre', sa.String(), nullable=False),
        sa.Column('seccion', sa.String(), nullable=True),
        sa.Column('en_mazo', sa.Boolean(), server_default=sa.text('1'), nullable=False),
        sa.ForeignKeyConstraint(['mazo_id'], ['dim_mazo.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['carta_nombre'], ['dim_wishlist.carta_nombre']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('mazo_id', 'carta_nombre', name='uq_mazo_carta'),
    )
    op.create_index('ix_dim_mazo_carta_carta_nombre', 'dim_mazo_carta', ['carta_nombre'])
    op.create_table(
        'dim_coleccion',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('dueno', sa.String(), nullable=False),
        sa.Column('carta_nombre', sa.String(), nullable=False),
        sa.Column('desde_utc', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['carta_nombre'], ['dim_wishlist.carta_nombre']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('dueno', 'carta_nombre', name='uq_coleccion'),
    )

    con_mazo = "w.mazo IS NOT NULL AND TRIM(w.mazo) != ''"
    op.execute(f"""
        INSERT INTO dim_mazo (nombre, activo, dueno)
        SELECT DISTINCT w.mazo, 1, '{DUENO}' FROM dim_wishlist w
        WHERE {con_mazo} AND w.mazo NOT IN (SELECT nombre FROM dim_mazo)
    """)
    op.execute(f"""
        INSERT INTO dim_mazo_carta (mazo_id, carta_nombre, seccion, en_mazo)
        SELECT m.id, w.carta_nombre, NULL, 1
        FROM dim_wishlist w JOIN dim_mazo m ON m.nombre = w.mazo
        WHERE {con_mazo}
    """)
    # El mismo formato con que SQLAlchemy guarda un DateTime en SQLite.
    ahora = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")
    op.execute(sa.text(f"""
        INSERT INTO dim_coleccion (dueno, carta_nombre, desde_utc)
        SELECT '{DUENO}', w.carta_nombre, :ahora FROM dim_wishlist w
        WHERE {con_mazo} AND w.activa = 0
    """).bindparams(ahora=ahora))
    op.execute(f"UPDATE dim_wishlist SET activa = 1 WHERE mazo IS NOT NULL AND TRIM(mazo) != '' AND activa = 0")

    # Sin `batch_alter_table`: reconstruir `dim_wishlist` (crear la copia, borrar
    # la original) choca con las claves foráneas que las dos tablas nuevas ya le
    # apuntan (`FOREIGN KEY constraint failed`, medido sobre una copia de la base
    # real). SQLite sabe borrar una columna sin reconstruir la tabla desde 3.35.
    op.execute("ALTER TABLE dim_wishlist DROP COLUMN mazo")


def downgrade() -> None:
    """Downgrade schema: cada carta vuelve a UN mazo (el de nombre menor) y lo comprado por "Yo" se desactiva."""
    with op.batch_alter_table('dim_wishlist') as batch:
        batch.add_column(sa.Column('mazo', sa.String(), nullable=True))
    op.execute("""
        UPDATE dim_wishlist SET mazo = (
            SELECT MIN(m.nombre) FROM dim_mazo_carta mc JOIN dim_mazo m ON m.id = mc.mazo_id
            WHERE mc.carta_nombre = dim_wishlist.carta_nombre AND mc.en_mazo = 1
        )
    """)
    op.execute(f"""
        UPDATE dim_wishlist SET activa = 0
        WHERE carta_nombre IN (SELECT carta_nombre FROM dim_coleccion WHERE dueno = '{DUENO}')
    """)
    op.drop_table('dim_coleccion')
    op.drop_index('ix_dim_mazo_carta_carta_nombre', table_name='dim_mazo_carta')
    op.drop_table('dim_mazo_carta')
    with op.batch_alter_table('dim_mazo') as batch:
        batch.drop_column('fuente_url')
        batch.drop_column('dueno')
