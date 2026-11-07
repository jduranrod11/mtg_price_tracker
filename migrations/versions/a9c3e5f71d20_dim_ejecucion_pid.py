"""dim_ejecucion.pid

El proceso que corre cada corrida, para que el cerrojo entre procesos (Reglas de
Negocio #8) pregunte si sigue vivo en vez de deducirlo de la edad. El
2026-11-07 la regla de "menos de 2 h" se equivocó en las dos direcciones: a las
11:17 bloqueó por una corrida ya detenida, y a las 19:00 dejó partir la
programada con otra viva, que llevaba más de 2 h porque el equipo se suspendió
4 h 48 min a mitad de la corrida.

Sin backfill: el PID de una corrida vieja no se sabe, y esas filas siguen con la
regla de la edad.

Revision ID: a9c3e5f71d20
Revises: 17a32dd76717
Create Date: 2026-11-07 20:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a9c3e5f71d20'
down_revision: Union[str, Sequence[str], None] = '17a32dd76717'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('dim_ejecucion', sa.Column('pid', sa.Integer(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table('dim_ejecucion') as batch_op:
        batch_op.drop_column('pid')
