"""La pestaña de Evolución renderiza sobre una base con dos corridas.

Es una prueba de humo con `AppTest`: la lógica de la serie está probada en
`test_historico.py`; acá se fija que la vista se arme sin excepciones con datos
reales cargados por el propio pipeline, incluida la columna de contexto que el
ranking de Análisis toma de la serie.
"""

from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.db import agregar_a_wishlist, registrar_tienda
from src.db.models import Base, TasaCambio


@pytest.fixture
def app_con_historia(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest
    import streamlit as st
    import requests

    import src.db as db
    from src.db.ejecuciones import abrir_ejecucion, cerrar_ejecucion
    from src.pipeline import cargar_precios, sincronizar_dimensiones

    engine_temp = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    Base.metadata.create_all(engine_temp)
    Sesion = sessionmaker(bind=engine_temp)
    tiendas = ["https://www.catlotus.cl", "https://www.cardkingdom.com"]

    def _oferta(url: str, precio: float) -> dict:
        return {
            "tienda_url": url, "carta_nombre": "Defile", "precio_clp": precio,
            "titulo_tienda": "Defile [Dominaria United] - Inglés NM No Foil",
            "stock": 1, "url_oferta": None,
        }

    with Sesion() as sesion:
        for url in tiendas:
            registrar_tienda(sesion, url)
        agregar_a_wishlist(sesion, "Defile", "Sheoldred, the Apocalypse")
        sesion.add(TasaCambio(fecha_vigencia=date(2026, 1, 1), valor_clp=800.0))
        sesion.commit()
        sincronizar_dimensiones(sesion, tiendas, {"Defile": "Sheoldred, the Apocalypse"})
        # Dos corridas en días distintos: la carta baja un 40%.
        for run_id, precio in (("20260914_120000", 1000.0), ("20260915_120000", 600.0)):
            abrir_ejecucion(sesion, run_id, tasa_usd_clp=800.0, tiendas_pedidas=2)
            cargar_precios(sesion, [_oferta(tiendas[0], precio), _oferta(tiendas[1], 800.0)], run_id)
            cerrar_ejecucion(sesion, run_id, tiendas_con_datos=2, filas_cargadas=2)

    monkeypatch.setattr(db, "SessionLocal", Sesion)
    monkeypatch.setattr(db, "engine", engine_temp)
    # La pestaña de actualización consulta el Programador de tareas por
    # PowerShell: la suite no sale del proceso, así que responde "sin tarea".
    import src.programacion as programacion
    monkeypatch.setattr(programacion, "_powershell", lambda script: "")
    st.cache_data.clear()

    def _sin_red(*args, **kwargs):
        raise requests.ConnectionError("sin red en la suite")

    monkeypatch.setattr(requests.Session, "get", _sin_red)
    ruta_dashboard = Path(__file__).resolve().parent.parent / "dashboard.py"
    return AppTest.from_file(str(ruta_dashboard), default_timeout=120).run()


def test_la_evolucion_muestra_el_movimiento_entre_las_dos_corridas(app_con_historia):
    at = app_con_historia

    assert not at.exception
    textos = [m.value for m in at.markdown] + [c.value for c in at.caption]
    assert any("Movimientos desde el snapshot anterior" in t for t in textos)
    assert any("14-09-2026" in t and "15-09-2026" in t for t in textos)
    # Una baja del 40% supera el umbral de movimiento por defecto.
    assert any(m.label == "📉 Bajas" and m.value == "1" for m in at.metric)
