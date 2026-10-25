"""Listas de venta de los grupos de WhatsApp

Tres tablas fuera de la estrella: los grupos (y cuándo se importó cada uno, para
recordar exportarlos antes de que los mensajes temporales los borren), las
listas de venta publicadas ahí (ManaBox o Moxfield, con el factor sobre Card
Kingdom que declara el mensaje) y las cartas de cada lista en su última
descarga. No tocan `fact_precios`: el precio de una lista no es por carta.

Revision ID: 17a32dd76717
Revises: d5e2b8a4f613
Create Date: 2026-10-25 15:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '17a32dd76717'
down_revision: Union[str, Sequence[str], None] = 'd5e2b8a4f613'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'dim_grupo_whatsapp',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('nombre', sa.String(), nullable=False),
        sa.Column('importado_utc', sa.DateTime(timezone=True), nullable=False),
        sa.Column('ultimo_mensaje_utc', sa.DateTime(timezone=True), nullable=True),
        sa.Column('mensajes', sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('nombre'),
    )
    op.create_table(
        'dim_lista_venta',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('url', sa.String(), nullable=False),
        sa.Column('fuente', sa.String(), nullable=False),
        sa.Column('grupo_id', sa.Integer(), nullable=False),
        sa.Column('autor', sa.String(), nullable=False),
        sa.Column('tipo', sa.String(), nullable=False),
        sa.Column('factor_ck', sa.Float(), nullable=True),
        sa.Column('precio_clp', sa.Float(), nullable=True),
        sa.Column('texto', sa.Text(), nullable=True),
        sa.Column('primera_vez_utc', sa.DateTime(timezone=True), nullable=False),
        sa.Column('ultima_vez_utc', sa.DateTime(timezone=True), nullable=False),
        sa.Column('nombre', sa.String(), nullable=True),
        sa.Column('descargada_utc', sa.DateTime(timezone=True), nullable=True),
        sa.Column('error', sa.String(), nullable=True),
        sa.ForeignKeyConstraint(['grupo_id'], ['dim_grupo_whatsapp.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('url'),
    )
    op.create_table(
        'fact_carta_lista_venta',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('lista_id', sa.Integer(), nullable=False),
        sa.Column('carta_nombre', sa.String(), nullable=False),
        sa.Column('set_code', sa.String(), nullable=True),
        sa.Column('numero', sa.String(), nullable=True),
        sa.Column('foil', sa.Boolean(), nullable=False),
        sa.Column('cantidad', sa.Integer(), nullable=False),
        sa.Column('ck_usd', sa.Float(), nullable=True),
        sa.ForeignKeyConstraint(['lista_id'], ['dim_lista_venta.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_fact_carta_lista_venta_lista', 'fact_carta_lista_venta', ['lista_id'])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_fact_carta_lista_venta_lista', table_name='fact_carta_lista_venta')
    op.drop_table('fact_carta_lista_venta')
    op.drop_table('dim_lista_venta')
    op.drop_table('dim_grupo_whatsapp')
