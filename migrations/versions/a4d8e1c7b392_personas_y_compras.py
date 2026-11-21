"""Personas (`dim_persona`) y compras registradas desde una oferta (`fact_compra`)

Pedido del usuario el 2026-11-21: un botón "La compré" en cada oferta, para sumar la carta a
la colección de quien la compró y sacar estadísticas de tiendas y de gasto (`compras.md`).
Las personas pasan de ser solo una etiqueta a tener su fila, con el correo que usará una
cuenta de verdad; las columnas `dueno` de las otras tablas siguen siendo texto (ver el
docstring de `Persona`).

Siembra una persona por cada dueño que ya existe (mazos, marcas y copias) más "Pepe" y "Mari"
(`DUENOS_COLECCION`), así la lista nace igual a la que la app mostraba.

Revision ID: a4d8e1c7b392
Revises: f7c3d9e2b518
Create Date: 2026-11-21 12:00:00.000000

"""
from datetime import datetime, timezone
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a4d8e1c7b392'
down_revision: Union[str, Sequence[str], None] = 'f7c3d9e2b518'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'dim_persona',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('nombre', sa.String(), nullable=False),
        sa.Column('correo', sa.String(), nullable=True),
        sa.Column('creada_utc', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('nombre'),
        sa.UniqueConstraint('correo'),
    )
    # El mismo formato con que SQLAlchemy guarda un DateTime en SQLite (como `b7e4c2d9f150`).
    ahora = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")
    op.execute(sa.text("""
        INSERT INTO dim_persona (nombre, creada_utc)
        SELECT nombre, :ahora FROM (
            SELECT dueno AS nombre FROM dim_mazo
            UNION SELECT dueno FROM dim_coleccion
            UNION SELECT dueno FROM dim_copia
            UNION SELECT 'Pepe' UNION SELECT 'Mari'
        ) WHERE nombre IS NOT NULL AND TRIM(nombre) <> ''
    """).bindparams(ahora=ahora))
    op.create_table(
        'fact_compra',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('comprada_utc', sa.DateTime(timezone=True), nullable=False),
        sa.Column('persona', sa.String(), nullable=False),
        sa.Column('carta_nombre', sa.String(), nullable=False),
        sa.Column('tienda_id', sa.Integer(), nullable=False),
        sa.Column('pedido', sa.String(), nullable=False),
        sa.Column('url_oferta', sa.String(), nullable=True),
        sa.Column('edicion', sa.String(), nullable=True),
        sa.Column('idioma', sa.String(length=3), nullable=True),
        sa.Column('acabado', sa.String(length=10), nullable=True),
        sa.Column('estado', sa.String(length=10), nullable=True),
        sa.Column('cantidad', sa.Integer(), nullable=False),
        sa.Column('precio_publicado', sa.Float(), nullable=False),
        sa.Column('costo_real', sa.Float(), nullable=False),
        sa.Column('pagado', sa.Float(), nullable=False),
        sa.Column('precio_ck_clp', sa.Float(), nullable=True),
        sa.Column('ck_usd', sa.Float(), nullable=True),
        sa.Column('tasa', sa.Float(), nullable=True),
        sa.Column('dolar_efectivo', sa.Float(), nullable=True),
        sa.Column('comparabilidad', sa.String(), nullable=True),
        sa.Column('canasta', sa.Integer(), nullable=True),
        sa.Column('destino', sa.String(), nullable=False),
        sa.Column('scryfall_id', sa.String(), nullable=True),
        sa.Column('set_code', sa.String(), nullable=True),
        sa.Column('numero', sa.String(), nullable=True),
        sa.Column('acabado_copia', sa.String(length=10), nullable=True),
        sa.Column('anulada_utc', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['tienda_id'], ['dim_tiendas.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_fact_compra_persona', 'fact_compra', ['persona'])
    op.create_index('ix_fact_compra_carta_nombre', 'fact_compra', ['carta_nombre'])
    op.create_index('ix_fact_compra_tienda_id', 'fact_compra', ['tienda_id'])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_fact_compra_tienda_id', table_name='fact_compra')
    op.drop_index('ix_fact_compra_carta_nombre', table_name='fact_compra')
    op.drop_index('ix_fact_compra_persona', table_name='fact_compra')
    op.drop_table('fact_compra')
    op.drop_table('dim_persona')
