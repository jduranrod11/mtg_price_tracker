"""Veredictos de impresión por publicación (`dim_oferta_impresion`).

El caso real que los motivó (2026-09-30): buscando "Dwight Schrute, Hay King"
(Heliod SLD #2165), paytowin y cardnexus publican "Heliod [Secret Lair ...]"
sin número. Abriendo los enlaces: los de paytowin son la #214 y el de
cardnexus es la #2165.
"""
import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.busqueda import (
    MOTIVO_NO_ES_SEGUN_TU,
    MOTIVO_SIN_NUMERO,
    carta_desde_scryfall,
    marcar_impresion,
)
from src.db import (
    aplicar_cambios_veredictos,
    clave_publicacion,
    guardar_veredicto,
    listar_veredictos,
    veredictos_de,
)
from src.db.models import Base

PAYTOWIN_NM = "https://www.paytowin.cl/products/heliod-sun-crowned-secret-lair-drop-series?variant=39313125114029"
PAYTOWIN_FOIL = "https://www.paytowin.cl/products/heliod-sun-crowned-secret-lair-drop-series?variant=39313125277869"
CARDNEXUS = "https://cardnexus.cl/product/heliod-sun-crowned-5/"


@pytest.fixture
def session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    sesion = sessionmaker(bind=engine)()
    yield sesion
    sesion.close()


@pytest.fixture
def dwight():
    carta = {"name": "Heliod, Sun-Crowned", "flavor_name": "Dwight Schrute, Hay King",
             "set": "sld", "set_name": "Secret Lair Drop", "collector_number": "2165"}
    otra = {"name": "Heliod, Sun-Crowned", "set": "sld", "collector_number": "214"}
    return carta_desde_scryfall("Dwight Schrute, Hay King", carta, [carta, otra])


def test_las_variantes_de_un_producto_shopify_comparten_clave():
    """NM y foil son `?variant=` del mismo producto, que es una sola impresión:
    un veredicto tiene que valer para las dos."""
    assert clave_publicacion(PAYTOWIN_NM, "x") == clave_publicacion(PAYTOWIN_FOIL, "y")
    assert clave_publicacion(PAYTOWIN_NM, "x") == (
        "https://www.paytowin.cl/products/heliod-sun-crowned-secret-lair-drop-series"
    )


def test_sin_url_la_clave_es_el_titulo_y_no_la_edicion():
    """catlotus no publica enlace, y la edición sola no distingue la #214 de la #2165."""
    a = clave_publicacion(None, "Heliod, Sun-Crowned [Secret Lair] - Inglés NM No Foil #2165")
    b = clave_publicacion(None, "Heliod, Sun-Crowned [Secret Lair] - Inglés NM No Foil #214")
    assert a != b


def test_guardar_corregir_y_volver_a_automatico(session):
    clave = clave_publicacion(CARDNEXUS, None)
    guardar_veredicto(session, "Heliod, Sun-Crowned", "SLD", "2165", "cardnexus.cl", clave, False)
    guardar_veredicto(session, "Heliod, Sun-Crowned", "sld", "2165", "cardnexus.cl", clave, True)
    assert veredictos_de(session, "Heliod, Sun-Crowned", "sld", "2165") == {("cardnexus.cl", clave): True}
    assert len(listar_veredictos(session)) == 1

    guardar_veredicto(session, "Heliod, Sun-Crowned", "sld", "2165", "cardnexus.cl", clave, None)
    assert veredictos_de(session, "Heliod, Sun-Crowned", "sld", "2165") == {}


def test_el_veredicto_es_de_una_impresion_y_no_de_la_carta(session):
    """Que el SLD de paytowin no sea Dwight no dice nada de otra impresión."""
    clave = clave_publicacion(PAYTOWIN_NM, None)
    guardar_veredicto(session, "Heliod, Sun-Crowned", "sld", "2165", "paytowin.cl", clave, False)
    assert veredictos_de(session, "Heliod, Sun-Crowned", "sld", "214") == {}


def test_la_grilla_anota_el_veredicto_en_la_fila_de_esa_posicion(session):
    filas = [
        {"Tienda": "paytowin.cl", "Clave": clave_publicacion(PAYTOWIN_NM, None), "Titulo": "a"},
        {"Tienda": "cardnexus.cl", "Clave": clave_publicacion(CARDNEXUS, None), "Titulo": "b"},
    ]
    anotadas = aplicar_cambios_veredictos(
        session, "Heliod, Sun-Crowned", "sld", "2165", {1: True, 0: False, 7: True}, filas
    )
    assert sorted(anotadas) == ["cardnexus.cl: es", "paytowin.cl: no es"]
    assert veredictos_de(session, "Heliod, Sun-Crowned", "sld", "2165") == {
        ("paytowin.cl", filas[0]["Clave"]): False,
        ("cardnexus.cl", filas[1]["Clave"]): True,
    }


def _ofertas(*filas):
    df = pd.DataFrame([
        {"Tienda": t, "Titulo": titulo, "Edicion": edicion, "URL_Oferta": url,
         "Clave": clave_publicacion(url, titulo), "Elegible": True, "Motivo_Descarte": ""}
        for t, titulo, edicion, url in filas
    ])
    return df


def test_el_veredicto_manda_sobre_la_clasificacion_automatica(dwight):
    df = _ofertas(
        ("paytowin.cl", "Heliod, Sun-Crowned [Secret Lair Drop Series] - Near Mint Foil",
         "Secret Lair Drop Series", PAYTOWIN_FOIL),
        ("cardnexus.cl", "Heliod, Sun-Crowned [Secret Lair Drop] - Inglés NM No Foil",
         "Secret Lair Drop", CARDNEXUS),
        ("catlotus.cl", "Heliod, Sun-Crowned [Secret Lair] - Inglés NM Foil #2165",
         "Secret Lair", None),
    )
    veredictos = {
        ("paytowin.cl", clave_publicacion(PAYTOWIN_NM, None)): False,
        ("cardnexus.cl", clave_publicacion(CARDNEXUS, None)): True,
    }

    sin = marcar_impresion(df, dwight)
    assert list(sin["Motivo_Descarte"]) == [MOTIVO_SIN_NUMERO, MOTIVO_SIN_NUMERO, ""]

    con = marcar_impresion(df, dwight, veredictos)
    assert list(con["Elegible"]) == [False, True, True]
    assert list(con["Motivo_Descarte"]) == [MOTIVO_NO_ES_SEGUN_TU, "", ""]
    assert list(con["Veredicto"]) == [False, True, None]


def test_un_si_no_rescata_una_oferta_rechazada_a_mano(dwight):
    df = _ofertas(("cardnexus.cl", "Heliod, Sun-Crowned [Secret Lair Drop]", "Secret Lair Drop", CARDNEXUS))
    df.loc[0, ["Elegible", "Motivo_Descarte"]] = [False, "rechazada a mano"]
    con = marcar_impresion(df, dwight, {("cardnexus.cl", clave_publicacion(CARDNEXUS, None)): True})
    assert not con.loc[0, "Elegible"]
