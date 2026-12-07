"""El interruptor de la wishlist ya no decide por los mazos: lo apagado en los de Pepe pasa a ser suyo

Desde el 2026-12-07 una carta de mazo se busca si a su dueño le falta, sin mirar el
interruptor de *Ajustes* (`se_busca`, decisión del usuario: «mis decisiones en ajustes no
debieran afectar la experiencia de los usuarios»). Las cartas que Pepe había apagado venían
de antes de la colección, cuando apagar era «ya la tengo». Para que su carrito no cambie,
las apagadas que están en sus mazos pasan a ser marcas suyas en `dim_coleccion`, salvo que
ya la tenga (marca o copia que cuenta). Las de los mazos de otras personas no se tocan: con
la regla nueva vuelven a buscarse para ellas.

Medido sobre producción ese día: 70 apagadas en los mazos de Pepe (19 ya marcadas, 58 con
copia); 35 apagadas en mazos encendidos de Mari y Adriano vuelven a buscarse. Solo agrega
marcas (no toca `activa`), así que deshacerla es borrar las que agregó, que no se pueden
distinguir de las de antes: el downgrade no hace nada.

Revision ID: a3d9e6f1c072
Revises: f2a7c4d81b36
Create Date: 2026-12-07 19:30:00.000000

"""
from datetime import datetime, timezone
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'a3d9e6f1c072'
down_revision: Union[str, Sequence[str], None] = 'f2a7c4d81b36'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# El administrador: es quien manejaba *Ajustes* antes de las cuentas.
DUENO = "Pepe"


def upgrade() -> None:
    """Upgrade schema."""
    # El mismo formato con que SQLAlchemy guarda un DateTime en SQLite (como `b7e4c2d9f150`).
    ahora = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")
    op.execute(sa.text(f"""
        INSERT INTO dim_coleccion (dueno, carta_nombre, desde_utc)
        SELECT '{DUENO}', w.carta_nombre, :ahora
        FROM dim_wishlist w
        WHERE w.activa = 0
          AND EXISTS (SELECT 1 FROM dim_mazo_carta mc JOIN dim_mazo m ON m.id = mc.mazo_id
                      WHERE mc.carta_nombre = w.carta_nombre AND mc.en_mazo = 1 AND m.dueno = '{DUENO}')
          AND NOT EXISTS (SELECT 1 FROM dim_coleccion k
                          WHERE k.dueno = '{DUENO}' AND k.carta_nombre = w.carta_nombre)
          AND NOT EXISTS (SELECT 1 FROM dim_copia k
                          WHERE k.dueno = '{DUENO}' AND k.carta_nombre = w.carta_nombre
                            AND k.proxy = 0 AND k.cantidad > 0)
    """).bindparams(ahora=ahora))


def downgrade() -> None:
    """Downgrade schema."""
