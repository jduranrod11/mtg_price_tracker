"""La corrida y el sondeo de un set no recorren las tiendas al mismo tiempo.

Regresión del 2026-11-07: un sondeo lanzado desde la app (10:23 a 11:16) corrió
en paralelo con la corrida programada pendiente (10:27), y desde las 12:47
Shopify bloqueó la IP el resto del día. `conftest.py` apunta el cerrojo a un
archivo temporal.
"""
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone

import pytest

from src import cerrojo_sondeo


def _proceso_terminado() -> int:
    proceso = subprocess.Popen([sys.executable, "-c", "pass"])
    proceso.wait()
    return proceso.pid


def test_mientras_dura_el_sondeo_se_ve_vivo_y_al_terminar_no():
    assert cerrojo_sondeo.sondeo_vivo() is None
    with cerrojo_sondeo.sondeo_registrado("mbc"):
        vivo = cerrojo_sondeo.sondeo_vivo()
        assert vivo is not None and vivo["set_code"] == "mbc"
    assert cerrojo_sondeo.sondeo_vivo() is None
    assert not cerrojo_sondeo.ARCHIVO_SONDEO.exists()


def test_el_cerrojo_se_suelta_aunque_el_sondeo_reviente():
    with pytest.raises(RuntimeError):
        with cerrojo_sondeo.sondeo_registrado("mbc"):
            raise RuntimeError("Scryfall no respondió")
    assert cerrojo_sondeo.sondeo_vivo() is None


def test_un_archivo_de_un_sondeo_muerto_no_bloquea():
    """Un sondeo matado desde afuera no alcanza a borrar su archivo."""
    cerrojo_sondeo.ARCHIVO_SONDEO.write_text(json.dumps({
        "pid": _proceso_terminado(), "set_code": "mbc", "inicio_utc": datetime.now(timezone.utc).isoformat(),
    }), encoding="utf-8")
    assert cerrojo_sondeo.sondeo_vivo() is None


def test_un_pid_reciclado_no_es_el_sondeo():
    """Un proceso vivo creado después del sondeo heredó el número."""
    import os

    hace_un_mes = datetime.now(timezone.utc) - timedelta(days=30)
    cerrojo_sondeo.ARCHIVO_SONDEO.write_text(json.dumps({
        "pid": os.getpid(), "set_code": "mbc", "inicio_utc": hace_un_mes.isoformat(),
    }), encoding="utf-8")
    assert cerrojo_sondeo.sondeo_vivo() is None


def test_un_archivo_ilegible_no_bloquea():
    cerrojo_sondeo.ARCHIVO_SONDEO.write_text("{no es json", encoding="utf-8")
    assert cerrojo_sondeo.sondeo_vivo() is None


def test_la_corrida_espera_a_que_termine_el_sondeo(monkeypatch):
    estados = iter([{"pid": 1, "set_code": "mbc"}, {"pid": 1, "set_code": "mbc"}, None])
    monkeypatch.setattr(cerrojo_sondeo, "sondeo_vivo", lambda: next(estados))
    dormidas = []

    assert cerrojo_sondeo.esperar_sondeo(max_minutos=45, pausa=30, dormir=dormidas.append) is True
    assert dormidas == [30]


def test_si_el_sondeo_no_termina_la_corrida_sigue_igual(monkeypatch):
    """La corrida del día importa más que evitar la carga doble."""
    monkeypatch.setattr(cerrojo_sondeo, "sondeo_vivo", lambda: {"pid": 1, "set_code": "mbc"})
    dormidas = []

    assert cerrojo_sondeo.esperar_sondeo(max_minutos=2, pausa=30, dormir=dormidas.append) is False
    assert sum(dormidas) == 120


def test_sin_sondeo_no_se_espera_nada(monkeypatch):
    dormidas = []
    assert cerrojo_sondeo.esperar_sondeo(dormir=dormidas.append) is True
    assert dormidas == []


def test_el_pipeline_espera_al_sondeo_antes_de_abrir_su_corrida(monkeypatch):
    """La corrida programada y la consola no pasan por la API: el pipeline mismo
    tiene que esperar. Con `forzar` no espera."""
    from datetime import date

    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from src import pipeline
    from src.db.models import Base
    from src.db.tasas import registrar_tasa
    from src.db.tiendas import registrar_tienda
    from src.db.wishlist import agregar_a_wishlist

    engine_temp = create_engine("sqlite://")
    Base.metadata.create_all(engine_temp)
    monkeypatch.setattr(pipeline, "engine", engine_temp)
    monkeypatch.setattr(pipeline, "SessionLocal", sessionmaker(bind=engine_temp))
    with sessionmaker(bind=engine_temp)() as sesion:
        registrar_tienda(sesion, "https://ejemplo.cl")
        agregar_a_wishlist(sesion, "Defile", "Sheoldred, the Apocalypse")
        registrar_tasa(sesion, date(2026, 1, 1), 973.5)

    esperas = []
    monkeypatch.setattr(cerrojo_sondeo, "esperar_sondeo", lambda: esperas.append(True) or True)

    pipeline.ejecutar_pipeline(generar_reporte_final=False)
    assert esperas == [True]
    pipeline.ejecutar_pipeline(generar_reporte_final=False, forzar=True)
    assert esperas == [True]
