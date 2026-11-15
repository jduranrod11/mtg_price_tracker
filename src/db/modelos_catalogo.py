"""Modelos del catálogo local de Scryfall (F1 de `coleccion-mazos.md`).

**Viven en su propio archivo, `catalogo_scryfall.db`, y no en `mtg_tracker.db`**
(decisión del usuario, 2026-11-15). Es un caché: todo se vuelve a bajar de Scryfall
en ~30 s, y dentro de la base principal duplicaba el respaldo de cada corrida
(32 → 64 MB comprimido, medido sobre una copia de producción). Por eso:

* tienen su propia `Base`: ni `Base.metadata.create_all` de `main.py` ni Alembic
  los ven;
* **no hay migraciones**: si cambia la forma de una tabla se sube
  `VERSION_ESQUEMA` y `asegurar_esquema` borra y recrea el archivo, que se recarga
  solo en la próxima actualización (excepción documentada a "Alembic es el dueño del
  esquema", que rige para la base principal);
* la base principal no les apunta con claves foráneas: lo que guarde un `scryfall_id`
  (la colección, F2) guarda también lo necesario para mostrarse sin el catálogo.
"""
from datetime import datetime, timezone

from sqlalchemy import Boolean, Column, Date, DateTime, Float, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.orm import declarative_base

BaseCatalogo = declarative_base()

# Súbelo cuando cambie la forma de cualquier tabla de este archivo.
VERSION_ESQUEMA = 1


class CartaOracle(BaseCatalogo):
    """Una carta según Scryfall (una fila por `oracle_id`, no por impresión).

    El `oracle_id` es lo que agrupa a la misma carta entre todas sus ediciones;
    el nombre también la identifica (es el que usan la wishlist y las tiendas),
    pero no es único entre los objetos de Scryfall (hay tokens que se llaman
    como cartas), así que es índice y no clave.
    """
    __tablename__ = 'dim_carta_oracle'
    # Sin rowid: la clave ya es el `oracle_id`, y con rowid SQLite guarda además un
    # índice aparte con la misma cadena de 36 caracteres.
    __table_args__ = ({'sqlite_with_rowid': False},)
    oracle_id = Column(String, primary_key=True)
    nombre = Column(String, nullable=False, index=True)
    layout = Column(String, nullable=False)
    coste = Column(String, nullable=True)          # "{2}{G}{U}"; caras unidas con " // "
    valor_mana = Column(Float, nullable=False, default=0.0)
    tipo = Column(String, nullable=False, default="")
    texto = Column(Text, nullable=False, default="")  # caras unidas con "\n//\n"
    colores = Column(String, nullable=False, default="")          # orden WUBRG: "GU" → "UG"
    identidad_color = Column(String, nullable=False, default="")  # lo que decide en Commander
    palabras_clave = Column(Text, nullable=False, default="[]")    # JSON
    produce_mana = Column(String, nullable=False, default="")     # "W,U" (Scryfall `produced_mana`)
    # legal | banned | not_legal | restricted, tal cual Scryfall (`legalities.commander`)
    legal_commander = Column(String, nullable=False, default="not_legal")
    # En la lista de Game Changers de los brackets. Lo marca Scryfall; la lista
    # cambia (2026-02-09, la última) y llega sola con cada actualización.
    game_changer = Column(Boolean, nullable=False, default=False, server_default=text("0"))


class Impresion(BaseCatalogo):
    """Una impresión concreta de una carta: lo que se escanea y lo que se compra.

    ManaBox exporta el `scryfall_id` de cada copia; el escáner propio (F6) leería
    set y número. Por eso los dos caminos están indexados.
    """
    __tablename__ = 'dim_impresion'
    __table_args__ = (Index('ix_impresion_set_numero', 'set_code', 'numero'), {'sqlite_with_rowid': False})
    scryfall_id = Column(String, primary_key=True)
    oracle_id = Column(String, ForeignKey('dim_carta_oracle.oracle_id'), nullable=False, index=True)
    set_code = Column(String, nullable=False)
    set_nombre = Column(String, nullable=False, default="")
    numero = Column(String, nullable=False)
    idioma = Column(String, nullable=False, default="en")
    rareza = Column(String, nullable=False, default="")
    acabados = Column(String, nullable=False, default="")  # "nonfoil,foil,etched"
    lanzada = Column(Date, nullable=True)


class EtiquetaOracle(BaseCatalogo):
    """Una etiqueta funcional de Scryfall Tagger ("ramp", "removal"...).

    Son jerárquicas: `removal` no etiqueta cartas directamente, sus hijas sí
    (medido el 2026-11-15). Por eso se guardan los padres y el rol de una carta
    se resuelve bajando por la jerarquía (F4), no con la etiqueta suelta.
    """
    __tablename__ = 'dim_etiqueta_oracle'
    # Clave entera propia y no el UUID de Scryfall: la relación con las cartas
    # tiene ~240 mil filas y repetir ahí 36 caracteres por fila pesaba.
    id = Column(Integer, primary_key=True, autoincrement=True)
    scryfall_id = Column(String, nullable=False, unique=True)
    slug = Column(String, nullable=False, unique=True)
    descripcion = Column(Text, nullable=False, default="")
    padres = Column(Text, nullable=False, default="[]")  # JSON con el `scryfall_id` de cada padre


class CartaEtiqueta(BaseCatalogo):
    """Qué cartas lleva cada etiqueta funcional, con el peso que le da Scryfall."""
    __tablename__ = 'rel_carta_etiqueta'
    __table_args__ = ({'sqlite_with_rowid': False},)
    oracle_id = Column(String, ForeignKey('dim_carta_oracle.oracle_id', ondelete='CASCADE'), primary_key=True)
    etiqueta_id = Column(Integer, ForeignKey('dim_etiqueta_oracle.id', ondelete='CASCADE'), primary_key=True, index=True)
    peso = Column(String, nullable=True)


class CatalogoActualizacion(BaseCatalogo):
    """De cuándo es cada archivo masivo cargado, para no bajarlo si no cambió."""
    __tablename__ = 'dim_catalogo_actualizacion'
    archivo = Column(String, primary_key=True)  # oracle_cards | default_cards | oracle_tags
    actualizado_scryfall = Column(String, nullable=False)  # `updated_at` del archivo
    cargado_utc = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    filas = Column(Integer, nullable=False, default=0)
