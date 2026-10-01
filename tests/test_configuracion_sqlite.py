"""Pruebas de la configuración de SQLite (`src/db/session.py`).

Son los PRAGMA que sostienen dos cosas que el proyecto ya hace: el dashboard
leyendo mientras el pipeline escribe desde otro proceso, y las claves foráneas
declaradas en el esquema. Se prueban sobre un archivo real porque el modo WAL no
existe en las bases en memoria.
"""

from sqlalchemy import create_engine, text

import src.db.session  # noqa: F401  (registra el listener de PRAGMA en `Engine`)


def _valor(engine, pragma: str):
    with engine.connect() as conexion:
        return conexion.execute(text(f"PRAGMA {pragma}")).scalar()


def test_las_claves_foraneas_se_aplican(tmp_path):
    """SQLite ignora las FK salvo que se pidan por conexión. Estaban declaradas
    en el DDL desde el esquema inicial y no se aplicaban: borrar una tienda
    dejaba hechos huérfanos sin un solo error."""
    engine = create_engine(f"sqlite:///{tmp_path / 'prueba.db'}")
    assert _valor(engine, "foreign_keys") == 1


def test_el_journal_queda_en_wal(tmp_path):
    """Con el modo `delete` por defecto, un lector bloquea al escritor: es
    exactamente el patrón dashboard/pipeline."""
    engine = create_engine(f"sqlite:///{tmp_path / 'prueba.db'}")
    assert _valor(engine, "journal_mode") == "wal"


def test_hay_espera_ante_un_lock_tomado(tmp_path):
    """El default de 5 s es corto para el INSERT masivo del final de la corrida
    si el dashboard está leyendo en ese momento."""
    engine = create_engine(f"sqlite:///{tmp_path / 'prueba.db'}")
    assert _valor(engine, "busy_timeout") >= 30000


def test_una_base_en_memoria_sigue_siendo_usable(tmp_path):
    """El PRAGMA de WAL no aplica en memoria y no debe romper: media suite
    corre sobre `sqlite://`."""
    engine = create_engine("sqlite://")
    with engine.connect() as conexion:
        assert conexion.execute(text("SELECT 1")).scalar() == 1
