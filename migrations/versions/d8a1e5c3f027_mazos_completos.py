"""Mazos completos: la lista entera de cada mazo y la marca de "armado"

F3 del plan de colección y mazos (`.claude/rules/coleccion-mazos.md`):

* `dim_mazo_entrada`: cada carta del mazo con su sección, cantidad (básicas incluidas)
  e impresión. Arranca vacía: se llena al volver a importar cada mazo.
* `dim_mazo.armado_utc`: cuándo se marcó como armado. Se agrega con ADD COLUMN, sin
  reconstruir la tabla (`dim_mazo_carta` le apunta con ON DELETE CASCADE).

Revision ID: d8a1e5c3f027
Revises: c3f9a7d2e418
Create Date: 2026-11-15 18:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd8a1e5c3f027'
down_revision: Union[str, Sequence[str], None] = 'c3f9a7d2e418'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('dim_mazo', sa.Column('armado_utc', sa.DateTime(timezone=True), nullable=True))
    op.create_table(
        'dim_mazo_entrada',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('mazo_id', sa.Integer(), nullable=False),
        sa.Column('seccion', sa.String(), nullable=False),
        sa.Column('carta_nombre', sa.String(), nullable=False),
        sa.Column('cantidad', sa.Integer(), nullable=False),
        sa.Column('scryfall_id', sa.String(), nullable=True),
        sa.Column('set_code', sa.String(), nullable=True),
        sa.Column('numero', sa.String(), nullable=True),
        sa.Column('acabado', sa.String(), nullable=False),
        sa.Column('idioma', sa.String(), nullable=True),
        sa.Column('proxy', sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(['mazo_id'], ['dim_mazo.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_dim_mazo_entrada_mazo_id', 'dim_mazo_entrada', ['mazo_id'])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_dim_mazo_entrada_mazo_id', table_name='dim_mazo_entrada')
    op.drop_table('dim_mazo_entrada')
    # DROP COLUMN y no batch: reconstruir dim_mazo choca con las FK que le apuntan
    # (lo mismo que la migración b7e4c2d9f150 con dim_wishlist).
    op.execute("ALTER TABLE dim_mazo DROP COLUMN armado_utc")
