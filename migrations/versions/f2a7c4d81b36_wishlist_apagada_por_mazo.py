"""Wishlist: marcar las cartas que apagó un mazo borrado

Desde el 2026-12-07 los amigos borran sus propios mazos desde *Mazos*. Borrar un mazo apaga
las cartas que quedan sin ningún mazo, y antes volver a importarlo (o importar otro con esas
cartas) las dejaba apagadas en silencio. Decisión del usuario: se reactivan solas. Esta marca
separa "la apagó un mazo borrado" (se reactiva al volver con un mazo) de "la apagó alguien a
mano" (sigue apagada). Se agrega con ADD COLUMN, sin reconstruir la tabla: `dim_mazo_carta`
le apunta.

Revision ID: f2a7c4d81b36
Revises: c81e5a2f9d04
Create Date: 2026-12-07 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f2a7c4d81b36'
down_revision: Union[str, Sequence[str], None] = 'c81e5a2f9d04'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('dim_wishlist', sa.Column(
        'apagada_por_mazo', sa.Boolean(), nullable=False, server_default=sa.text('0')))


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table('dim_wishlist') as batch:
        batch.drop_column('apagada_por_mazo')
