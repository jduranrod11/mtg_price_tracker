"""dim_wishlist.token_homonimo: el token se llama igual que una carta

El Offspring de `Coruscation Mage` es un token llamado "Coruscation Mage", y
magic4ever, el marketplace y otras publican los tokens sin la palabra "token":
el filtro de nombres no puede separarlos. La edición sí, salvo por el set
padre del token (`BLB`), que es justo el set de la carta. La columna le dice a
la analítica que, para ese token, el padre solo vale en Card Kingdom.

Arranca en falso para todas las filas: se completa al volver a identificar el
token desde Administración → Tokens (lo decide Scryfall, no la migración).

Revision ID: e1f7b3a92c46
Revises: c3f8a1d47e29
Create Date: 2026-09-26 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e1f7b3a92c46'
down_revision: Union[str, Sequence[str], None] = 'c3f8a1d47e29'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        'dim_wishlist',
        sa.Column('token_homonimo', sa.Boolean(), server_default=sa.text('0'), nullable=False),
    )


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table('dim_wishlist') as batch:
        batch.drop_column('token_homonimo')
