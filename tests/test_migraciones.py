"""Las migraciones de Alembic dejan la base igual que los modelos (`src/db/models.py`).

Alembic es el dueño del esquema (`base-de-datos.md`), pero nada detectaba un modelo
cambiado sin su migración: la suite crea sus bases con `Base.metadata.create_all`, así
que pasaba igual, y la producción se enteraba al primer INSERT. Esta prueba sube todas
las migraciones sobre una base vacía y la compara con los modelos.
"""
from pathlib import Path
from typing import Dict, Set

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

from src.db.models import Base

RAIZ = Path(__file__).resolve().parent.parent


def _columnas_migradas(base: Path) -> Dict[str, Set[str]]:
    inspector = inspect(create_engine(f"sqlite:///{base.as_posix()}"))
    return {
        tabla: {c["name"] for c in inspector.get_columns(tabla)}
        for tabla in inspector.get_table_names()
        if tabla != "alembic_version"
    }


@pytest.fixture
def base_migrada(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    base = tmp_path / "migrada.db"
    monkeypatch.setenv("MTG_DB_URL", f"sqlite:///{base.as_posix()}")
    config = Config()  # sin alembic.ini: no reconfigura el logging de la suite
    config.set_main_option("script_location", str(RAIZ / "migrations"))
    command.upgrade(config, "head")
    return base


def test_las_migraciones_crean_las_mismas_tablas_que_los_modelos(base_migrada: Path) -> None:
    migradas = set(_columnas_migradas(base_migrada))
    modelos = set(Base.metadata.tables)
    assert migradas - modelos == set(), "tablas de una migración que ningún modelo declara"
    assert modelos - migradas == set(), "modelos sin su migración"


def test_las_migraciones_crean_las_mismas_columnas_que_los_modelos(base_migrada: Path) -> None:
    migradas = _columnas_migradas(base_migrada)
    diferencias = {
        tabla: {
            "solo_en_modelo": sorted(set(t.columns.keys()) - migradas.get(tabla, set())),
            "solo_en_migracion": sorted(migradas.get(tabla, set()) - set(t.columns.keys())),
        }
        for tabla, t in Base.metadata.tables.items()
    }
    diferencias = {t: d for t, d in diferencias.items() if d["solo_en_modelo"] or d["solo_en_migracion"]}
    assert diferencias == {}
