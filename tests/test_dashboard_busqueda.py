"""La pestaña «Buscar carta» del dashboard, con `AppTest`.

La red no se toca: `resolver_carta` (Scryfall) y `extraer` (las tiendas) se
reemplazan por respuestas fijas, con los títulos reales del 2026-09-30. Lo que
corre de verdad es todo lo demás: la medición, los veredictos guardados en la
base temporal y el dibujo. No se importa `dashboard` (ver test_dashboard_admin).
"""
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import src.busqueda as busqueda
from src.db.models import Base, TasaCambio
from src.db.tiendas import registrar_tienda
from src.db.veredictos import clave_publicacion, guardar_veredicto

TASA = 800.0
CARDNEXUS = "https://cardnexus.cl/product/heliod-sun-crowned-5/"
PAYTOWIN = "https://www.paytowin.cl/products/heliod-sun-crowned-secret-lair-drop-series?variant=39313125114029"


def _dwight() -> busqueda.CartaResuelta:
    carta = {"name": "Heliod, Sun-Crowned", "flavor_name": "Dwight Schrute, Hay King",
             "set": "sld", "set_name": "Secret Lair Drop", "collector_number": "2165"}
    otra = {"name": "Heliod, Sun-Crowned", "set": "sld", "collector_number": "214"}
    return busqueda.carta_desde_scryfall("Dwight Schrute, Hay King", carta, [carta, otra])


def _registro(tienda, titulo, precio, url=None, stock=None):
    return {"tienda_url": tienda, "carta_nombre": "Heliod, Sun-Crowned", "titulo_tienda": titulo,
            "precio_clp": precio, "stock": stock, "url_oferta": url}


EXTRACCION = busqueda.Extraccion(
    registros=[
        _registro("https://www.catlotus.cl",
                  "Heliod, Sun-Crowned [Secret Lair] - Inglés NM No Foil #2165", 35850, stock=2),
        _registro("https://cardnexus.cl",
                  "Heliod, Sun-Crowned [Secret Lair Drop] - Inglés NM No Foil", 34990, CARDNEXUS),
        _registro("https://www.paytowin.cl",
                  "Heliod, Sun-Crowned [Secret Lair Drop Series] - Near Mint", 33600, PAYTOWIN),
        _registro("https://www.cardkingdom.com", "Heliod, Sun-Crowned [Secret Lair] - EN NM No Foil",
                  34.99 * TASA,
                  "https://www.cardkingdom.com/mtg/secret-lair/heliod-sun-crowned-2165-dwight-schrute-hay-king-non-foil",
                  stock=4),
    ],
    benchmark_fecha=date.today(),
)


@pytest.fixture
def app(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest

    import src.db as db
    import src.programacion as programacion

    engine_temp = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    Base.metadata.create_all(engine_temp)
    Sesion = sessionmaker(bind=engine_temp)
    with Sesion() as sesion:
        for url in ("https://www.catlotus.cl", "https://cardnexus.cl", "https://www.paytowin.cl",
                    "https://www.cardkingdom.com"):
            registrar_tienda(sesion, url)
        sesion.add(TasaCambio(fecha_vigencia=date(2026, 1, 1), valor_clp=TASA))
        sesion.commit()

    monkeypatch.setattr(db, "SessionLocal", Sesion)
    monkeypatch.setattr(db, "engine", engine_temp)
    monkeypatch.setattr(programacion, "_powershell", lambda script: "")

    llamadas = []
    monkeypatch.setattr(busqueda, "resolver_carta", lambda nombre: _dwight())

    def extraer_falso(carta, tiendas, tasa):
        llamadas.append((carta.consultas, tiendas))
        return EXTRACCION

    monkeypatch.setattr(busqueda, "extraer", extraer_falso)

    ruta = Path(__file__).resolve().parent.parent / "dashboard.py"
    return AppTest.from_file(str(ruta), default_timeout=120).run(), Sesion, llamadas


def _buscar(at, nombre="Dwight Schrute, Hay King"):
    at.text_input(key="busqueda_nombre").input(nombre)
    at.button(key="busqueda_buscar").click().run()
    assert not at.exception
    return at


def _metrica(at, etiqueta):
    return next(m.value for m in at.metric if m.label == etiqueta)


def _tabla_ofertas(at):
    return next(d.value for d in at.dataframe if "Situacion" in getattr(d.value, "columns", []))


def test_la_pestana_existe_y_no_busca_hasta_que_se_pide(app):
    at, _, llamadas = app
    assert not at.exception
    assert "🔎 Buscar carta" in [t.label for t in at.tabs]
    assert llamadas == []


def test_buscar_el_nombre_alterno_sale_con_los_dos_nombres_a_todas_las_activas(app):
    at, _, llamadas = app
    _buscar(at)

    consultas, tiendas = llamadas[0]
    assert consultas == ["Heliod, Sun-Crowned", "Dwight Schrute, Hay King"]
    assert len(tiendas) == 4
    # Sin veredictos solo compite la que declara el número; las Secret Lair sin
    # número quedan a confirmar, más baratas y todo.
    assert _metrica(at, "Dónde") == "catlotus.cl"
    situaciones = dict(zip(_tabla_ofertas(at)["Tienda"], _tabla_ofertas(at)["Situacion"]))
    assert situaciones["cardnexus.cl"].startswith("❔")
    assert situaciones["paytowin.cl"].startswith("❔")


def test_los_veredictos_guardados_cambian_la_mejor_compra(app):
    """Lo que dijo el usuario: paytowin es la #214 y cardnexus la #2165, que
    además es más barata que catlotus."""
    at, Sesion, _ = app
    with Sesion() as sesion:
        guardar_veredicto(sesion, "Heliod, Sun-Crowned", "sld", "2165", "paytowin.cl",
                          clave_publicacion(PAYTOWIN, None), False)
        guardar_veredicto(sesion, "Heliod, Sun-Crowned", "sld", "2165", "cardnexus.cl",
                          clave_publicacion(CARDNEXUS, None), True)
    _buscar(at)

    assert _metrica(at, "Dónde") == "cardnexus.cl"
    assert _metrica(at, "Mejor compra") == "$34.990"
    tabla = _tabla_ofertas(at)
    situaciones = dict(zip(tabla["Tienda"], tabla["Situacion"]))
    assert situaciones["cardnexus.cl"] == "✅ es esta (según tú)"
    # La de otra impresión se esconde por defecto, detrás del interruptor.
    assert "paytowin.cl" not in situaciones
    assert any("otras impresiones" in t.label for t in at.toggle)


def test_el_resultado_sobrevive_a_un_rerun_sin_volver_a_salir_a_las_tiendas(app):
    at, _, llamadas = app
    _buscar(at)
    at.run()
    assert not at.exception
    assert len(llamadas) == 1
    assert _metrica(at, "Dónde") == "catlotus.cl"


def test_un_nombre_que_scryfall_no_conoce_se_avisa(app, monkeypatch):
    at, _, llamadas = app

    def no_existe(nombre):
        raise busqueda.CartaNoEncontrada(f"Scryfall no conoce ninguna carta llamada '{nombre}'.")

    monkeypatch.setattr(busqueda, "resolver_carta", no_existe)
    _buscar(at, "Carta Inventada")
    assert llamadas == []
    assert any("Carta Inventada" in e.value for e in at.error)
