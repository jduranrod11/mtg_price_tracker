"""Colección con copias (`dim_copia`) y el dueño "Yo" pasa a llamarse "Pepe"

F2 del plan de colección y mazos (`.claude/rules/coleccion-mazos.md`):

* `dim_copia`: lo que cada persona tiene de verdad (impresión, cantidad, acabado,
  idioma, estado), importado de ManaBox. Arranca vacía.
* Desde el 2026-11-15 hay dos colecciones con nombre, la de Pepe y la de Mari
  (decisión del usuario), y la etiqueta "Yo" de mazos y colección pasa a "Pepe": si
  no, lo que Pepe importe de ManaBox no apagaría lo que sus mazos piden. El
  `server_default` de `dim_mazo.dueno` queda en 'Yo' (cambiarlo reconstruye la tabla,
  y `dim_mazo_carta` le apunta con ON DELETE CASCADE); el ORM manda siempre el valor.

Revision ID: c3f9a7d2e418
Revises: b7e4c2d9f150
Create Date: 2026-11-15 15:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c3f9a7d2e418'
down_revision: Union[str, Sequence[str], None] = 'b7e4c2d9f150'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

ANTES, AHORA = "Yo", "Pepe"


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'dim_copia',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('dueno', sa.String(), nullable=False),
        sa.Column('origen', sa.String(), nullable=False),
        sa.Column('lista', sa.String(), nullable=False),
        sa.Column('scryfall_id', sa.String(), nullable=False),
        sa.Column('oracle_id', sa.String(), nullable=True),
        sa.Column('carta_nombre', sa.String(), nullable=False),
        sa.Column('set_code', sa.String(), nullable=False),
        sa.Column('set_nombre', sa.String(), nullable=False),
        sa.Column('numero', sa.String(), nullable=False),
        sa.Column('acabado', sa.String(), nullable=False),
        sa.Column('idioma', sa.String(), nullable=False),
        sa.Column('estado', sa.String(), nullable=False),
        sa.Column('cantidad', sa.Integer(), nullable=False),
        sa.Column('proxy', sa.Boolean(), nullable=False),
        sa.Column('firmada', sa.Boolean(), nullable=False),
        sa.Column('alterada', sa.Boolean(), nullable=False),
        sa.Column('mal_impresa', sa.Boolean(), nullable=False),
        sa.Column('precio_compra', sa.Float(), nullable=True),
        sa.Column('moneda_compra', sa.String(), nullable=True),
        sa.Column('agregada_utc', sa.DateTime(timezone=True), nullable=True),
        sa.Column('importada_utc', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('dueno', 'origen', 'lista', 'scryfall_id', 'acabado', 'idioma', 'estado',
                            'proxy', 'firmada', 'alterada', 'mal_impresa', name='uq_copia'),
    )
    op.create_index('ix_dim_copia_dueno', 'dim_copia', ['dueno'])
    op.create_index('ix_dim_copia_carta_nombre', 'dim_copia', ['carta_nombre'])

    op.execute(sa.text("UPDATE dim_mazo SET dueno = :ahora WHERE dueno = :antes").bindparams(ahora=AHORA, antes=ANTES))
    op.execute(sa.text("UPDATE dim_coleccion SET dueno = :ahora WHERE dueno = :antes").bindparams(ahora=AHORA, antes=ANTES))


def downgrade() -> None:
    """Downgrade schema: vuelve a "Yo" lo de Pepe y borra las copias importadas."""
    op.execute(sa.text("UPDATE dim_coleccion SET dueno = :antes WHERE dueno = :ahora").bindparams(ahora=AHORA, antes=ANTES))
    op.execute(sa.text("UPDATE dim_mazo SET dueno = :antes WHERE dueno = :ahora").bindparams(ahora=AHORA, antes=ANTES))
    op.drop_index('ix_dim_copia_carta_nombre', table_name='dim_copia')
    op.drop_index('ix_dim_copia_dueno', table_name='dim_copia')
    op.drop_table('dim_copia')
