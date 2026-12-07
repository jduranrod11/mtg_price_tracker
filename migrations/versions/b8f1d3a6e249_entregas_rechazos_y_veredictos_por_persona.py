"""Entrega, rechazos y veredictos por persona

Decisión del usuario (2026-12-07), con la app abierta a amigos: cómo recibe de cada tienda,
qué ofertas rechaza («No es esta») y los veredictos de impresión son decisiones de cada
persona, no del administrador para todos.

* `dim_entrega_persona`: la modalidad que elige cada persona en cada tienda. La del
  administrador sigue en `dim_tienda_entrega.preferida`; sin fila, envío a domicilio.
* `persona` en `dim_oferta_excluida` y `dim_oferta_impresion`; las filas que había (8
  rechazos y 2 veredictos, medido ese día) son del administrador ('Pepe'). Los índices
  únicos pasan a incluir la persona: dos personas pueden rechazar la misma oferta.

Revision ID: b8f1d3a6e249
Revises: a3d9e6f1c072
Create Date: 2026-12-07 20:30:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'b8f1d3a6e249'
down_revision: Union[str, Sequence[str], None] = 'a3d9e6f1c072'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'dim_entrega_persona',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('persona', sa.String(), nullable=False),
        sa.Column('tienda_id', sa.Integer(), sa.ForeignKey('dim_tiendas.id'), nullable=False),
        sa.Column('modalidad', sa.String(), nullable=False),
        sa.Column('elegida_utc', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('uq_entrega_persona', 'dim_entrega_persona', ['persona', 'tienda_id'], unique=True)

    op.add_column('dim_oferta_excluida',
                  sa.Column('persona', sa.String(), nullable=False, server_default=sa.text("'Pepe'")))
    op.drop_index('uq_oferta_excluida', table_name='dim_oferta_excluida')
    op.create_index('uq_oferta_excluida', 'dim_oferta_excluida',
                    ['persona', 'carta_nombre', 'tienda', 'clave'], unique=True)

    op.add_column('dim_oferta_impresion',
                  sa.Column('persona', sa.String(), nullable=False, server_default=sa.text("'Pepe'")))
    op.drop_index('uq_oferta_impresion', table_name='dim_oferta_impresion')
    op.create_index('uq_oferta_impresion', 'dim_oferta_impresion',
                    ['persona', 'carta_nombre', 'set_code', 'numero', 'tienda', 'clave'], unique=True)


def downgrade() -> None:
    """Downgrade schema. Lo de los amigos se pierde: solo quedan las filas del administrador."""
    op.execute("DELETE FROM dim_oferta_impresion WHERE persona != 'Pepe'")
    op.drop_index('uq_oferta_impresion', table_name='dim_oferta_impresion')
    with op.batch_alter_table('dim_oferta_impresion') as batch:
        batch.drop_column('persona')
    op.create_index('uq_oferta_impresion', 'dim_oferta_impresion',
                    ['carta_nombre', 'set_code', 'numero', 'tienda', 'clave'], unique=True)

    op.execute("DELETE FROM dim_oferta_excluida WHERE persona != 'Pepe'")
    op.drop_index('uq_oferta_excluida', table_name='dim_oferta_excluida')
    with op.batch_alter_table('dim_oferta_excluida') as batch:
        batch.drop_column('persona')
    op.create_index('uq_oferta_excluida', 'dim_oferta_excluida',
                    ['carta_nombre', 'tienda', 'clave'], unique=True)

    op.drop_index('uq_entrega_persona', table_name='dim_entrega_persona')
    op.drop_table('dim_entrega_persona')
