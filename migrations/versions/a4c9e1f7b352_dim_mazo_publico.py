"""dim_mazo.publico

Mazos públicos (Fase 4 del feedback de los amigos, 2026-12-08): el dueño comparte su mazo y
cualquiera que entró a la app lo puede abrir por su enlace o encontrarlo en «Públicos». Privado
por defecto: los mazos que ya existen siguen viéndolos solo sus dueños.

Revision ID: a4c9e1f7b352
Revises: d7b3e2f8a164
Create Date: 2026-12-08 22:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a4c9e1f7b352'
down_revision: Union[str, Sequence[str], None] = 'd7b3e2f8a164'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema.

    `ADD COLUMN` a secas, nunca `batch_alter_table`: el modo batch reconstruye `dim_mazo` (copia,
    DROP y RENAME) y el DROP borra en cascada `dim_mazo_carta` y `dim_mazo_entrada` (ON DELETE
    CASCADE). Medido el 2026-12-08 sobre una copia de producción: dejaba los 14 mazos sin sus 1281
    cartas. SQLite acepta agregar una columna NOT NULL con un valor por defecto constante.
    """
    op.add_column('dim_mazo', sa.Column('publico', sa.Boolean(), nullable=False, server_default=sa.text('0')))


def downgrade() -> None:
    """Downgrade schema."""
    # Tampoco batch al bajar, por lo mismo: `DROP COLUMN` nativo (la columna no tiene CHECK).
    op.drop_column('dim_mazo', 'publico')
