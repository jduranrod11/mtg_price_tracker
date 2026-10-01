"""Pruebas del snapshot vigente: qué corrida representa a cada tienda.

Cubren la Regla de Negocio #2 desde el lado que faltaba. Que cada tienda mire su
última corrida ya estaba probado; lo nuevo es que una corrida **degradada** —la
tienda respondió a medias porque la bloquearon— deje de ser esa última y mande
la anterior sana, en vez de hacer desaparecer cartas del dashboard sin aviso.
"""

from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.analytics.dolar_efectivo import cargar_precios_vigentes
from src.db import ejecuciones
from src.db.ejecuciones import abrir_ejecucion, cerrar_ejecucion
from src.db.models import Base, Carta, CorridaTienda, HistorialPrecio, Tienda


@pytest.fixture
def engine():
    motor = create_engine("sqlite://")
    Base.metadata.create_all(motor)
    return motor


@pytest.fixture
def session(engine):
    sesion = sessionmaker(bind=engine)()
    sesion.add_all([
        Tienda(id=1, nombre="tienda-a", url_base="https://a.cl"),
        Carta(id=1, nombre="Defile", mazo="Mazo"),
        Carta(id=2, nombre="Skullclamp", mazo="Mazo"),
    ])
    sesion.commit()
    yield sesion
    sesion.close()


def _corrida(session, run_id: str, estado: str = ejecuciones.OK) -> None:
    abrir_ejecucion(session, run_id, tasa_usd_clp=950.0, tiendas_pedidas=1)
    cerrar_ejecucion(session, run_id, estado=estado, tiendas_con_datos=1)


def _cobertura(session, run_id: str, buscadas: int, con_oferta: int) -> None:
    session.add(CorridaTienda(
        ejecucion_id=run_id, tienda_id=1,
        cartas_buscadas=buscadas, cartas_con_oferta=con_oferta, ofertas=con_oferta,
    ))
    session.commit()


def _precio(session, run_id: str, carta_id: int, precio: float, **extra) -> None:
    session.add(HistorialPrecio(
        ejecucion_id=run_id, carta_id=carta_id, tienda_id=1,
        edicion="Ed", idioma="EN", acabado="Normal", estado="NM", variantes="Normal",
        precio_clp=precio,
        fecha_extraccion=datetime.now(timezone.utc),
        stock=extra.get("stock"), url_oferta=extra.get("url_oferta"),
    ))
    session.commit()


def test_una_corrida_degradada_no_reemplaza_a_la_sana(session, engine):
    """El caso que motivó todo: ayer la tienda trajo sus dos cartas, hoy la
    bloquearon y trajo una. Sin esto, `Skullclamp` desaparecía del dashboard."""
    _corrida(session, "20260821_100000")
    _cobertura(session, "20260821_100000", buscadas=2, con_oferta=2)
    _precio(session, "20260821_100000", 1, 500.0)
    _precio(session, "20260821_100000", 2, 900.0)

    _corrida(session, "20260822_100000", estado=ejecuciones.PARCIAL)
    _cobertura(session, "20260822_100000", buscadas=2, con_oferta=0)

    df = cargar_precios_vigentes(engine)
    assert sorted(df["Carta"]) == ["Defile", "Skullclamp"]
    assert sorted(df["Precio_CLP"]) == [500.0, 900.0]


def test_una_corrida_con_cobertura_normal_si_manda(session, engine):
    """El caso sano no debe quedar atrapado por el filtro: si la tienda trajo lo
    de siempre, sus precios de hoy son los vigentes."""
    _corrida(session, "20260821_100000")
    _cobertura(session, "20260821_100000", buscadas=2, con_oferta=2)
    _precio(session, "20260821_100000", 1, 500.0)

    _corrida(session, "20260822_100000")
    _cobertura(session, "20260822_100000", buscadas=2, con_oferta=2)
    _precio(session, "20260822_100000", 1, 650.0)

    df = cargar_precios_vigentes(engine)
    assert df["Precio_CLP"].tolist() == [650.0]


def test_una_caida_leve_no_descarta_la_corrida(session, engine):
    """El umbral es permisivo a propósito: perder una carta de cuatro es la
    variación normal del stock, no un bloqueo."""
    _corrida(session, "20260821_100000")
    _cobertura(session, "20260821_100000", buscadas=4, con_oferta=4)
    _precio(session, "20260821_100000", 1, 500.0)

    _corrida(session, "20260822_100000")
    _cobertura(session, "20260822_100000", buscadas=4, con_oferta=3)
    _precio(session, "20260822_100000", 1, 650.0)

    df = cargar_precios_vigentes(engine)
    assert df["Precio_CLP"].tolist() == [650.0]


def test_la_unica_corrida_de_una_tienda_nunca_se_autoexcluye(session, engine):
    """La cobertura se compara contra la mejor de la propia tienda: con una sola
    corrida, esa corrida ES la mejor. Si no, una tienda nueva no aparecería."""
    _corrida(session, "20260822_100000")
    _cobertura(session, "20260822_100000", buscadas=100, con_oferta=1)
    _precio(session, "20260822_100000", 1, 500.0)

    assert cargar_precios_vigentes(engine)["Precio_CLP"].tolist() == [500.0]


def test_las_corridas_sin_cobertura_registrada_entran(session, engine):
    """Las anteriores a `fact_corrida_tienda` no tienen con qué juzgarse: no se
    las puede descartar por un dato que nunca se registró."""
    _corrida(session, "20260820_100000", estado=ejecuciones.HISTORICA)
    _precio(session, "20260820_100000", 1, 500.0)

    assert cargar_precios_vigentes(engine)["Precio_CLP"].tolist() == [500.0]


def test_una_corrida_fallida_no_es_el_snapshot_vigente(session, engine):
    """Lo que alcanzó a escribir una corrida que reventó no representa a la
    tienda: manda la última que terminó bien."""
    _corrida(session, "20260821_100000")
    _cobertura(session, "20260821_100000", buscadas=2, con_oferta=2)
    _precio(session, "20260821_100000", 1, 500.0)

    _corrida(session, "20260822_100000", estado=ejecuciones.FALLIDA)
    _cobertura(session, "20260822_100000", buscadas=2, con_oferta=2)
    _precio(session, "20260822_100000", 1, 999.0)

    assert cargar_precios_vigentes(engine)["Precio_CLP"].tolist() == [500.0]


# --- Stock y enlace de la oferta que gana -----------------------------------

def test_el_stock_y_el_enlace_son_los_de_la_oferta_mas_barata(session, engine):
    """El grano incluye el precio, así que la misma impresión trae varias
    ofertas. Mostrar el enlace de otra mandaría a comprar a otro precio."""
    _corrida(session, "20260822_100000")
    _cobertura(session, "20260822_100000", buscadas=1, con_oferta=1)
    _precio(session, "20260822_100000", 1, 4150.0, stock=9, url_oferta="https://a.cl/cara")
    _precio(session, "20260822_100000", 1, 750.0, stock=2, url_oferta="https://a.cl/barata")

    fila = cargar_precios_vigentes(engine).iloc[0]
    assert fila["Precio_CLP"] == 750.0
    assert fila["Stock"] == 2
    assert fila["URL_Oferta"] == "https://a.cl/barata"


def test_sin_enlace_la_fila_igual_sale(session, engine):
    """Las tiendas que no publican enlace ni cantidad no pueden desaparecer del
    catálogo por eso."""
    _corrida(session, "20260822_100000")
    _cobertura(session, "20260822_100000", buscadas=1, con_oferta=1)
    _precio(session, "20260822_100000", 1, 750.0)

    fila = cargar_precios_vigentes(engine).iloc[0]
    assert fila["Precio_CLP"] == 750.0
    assert fila["URL_Oferta"] is None
