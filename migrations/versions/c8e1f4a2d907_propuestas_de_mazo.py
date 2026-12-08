"""dim_mazo.pide_ofertas y dim_propuesta_mazo

Compartir un mazo con un amigo, ronda 2 (2026-12-08): «yo la tengo» (el amigo ve cuáles de las
cartas que le faltan al dueño tiene él y se las ofrece; el dueño lo activa, `pide_ofertas`) y
«sugerir cambios» (saca esta, pon esta). Las dos son propuestas que el dueño acepta o descarta.

Revision ID: c8e1f4a2d907
Revises: a4c9e1f7b352
Create Date: 2026-12-08 23:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c8e1f4a2d907'
down_revision: Union[str, Sequence[str], None] = 'a4c9e1f7b352'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema.

    `ADD COLUMN` a secas en `dim_mazo`, nunca `batch_alter_table`: el modo batch la reconstruye y
    el DROP borra en cascada las cartas de los mazos (`base-de-datos.md`).
    """
    op.add_column('dim_mazo', sa.Column('pide_ofertas', sa.Boolean(), nullable=False, server_default=sa.text('0')))
    op.create_table(
        'dim_propuesta_mazo',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('mazo_id', sa.Integer(), sa.ForeignKey('dim_mazo.id', ondelete='CASCADE'), nullable=False),
        sa.Column('autor', sa.String(), nullable=False),
        sa.Column('tipo', sa.String(length=10), nullable=False),
        sa.Column('pon', sa.String(), nullable=True),
        sa.Column('saca', sa.String(), nullable=True),
        sa.Column('nota', sa.String(), nullable=True),
        sa.Column('estado', sa.String(length=12), nullable=False, server_default=sa.text("'pendiente'")),
        sa.Column('creada_utc', sa.DateTime(timezone=True), nullable=False),
        sa.Column('resuelta_utc', sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index('ix_dim_propuesta_mazo_mazo_id', 'dim_propuesta_mazo', ['mazo_id'])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_dim_propuesta_mazo_mazo_id', table_name='dim_propuesta_mazo')
    op.drop_table('dim_propuesta_mazo')
    # Tampoco batch al bajar: `DROP COLUMN` nativo.
    op.drop_column('dim_mazo', 'pide_ofertas')
