"""Pruebas del zoom por vendedor del marketplace (`dim_vendedor_entrega`).

Un vendedor con condición propia reemplaza la entrega de la tienda en el
snapshot vigente y en el histórico; uno sin fila conserva el peor caso cargado
a nivel de tienda. Y los helpers de la grilla: alta desde una fila "vista",
edición, y volver a la condición de la tienda.
"""

from datetime import date, datetime, timezone

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.analytics import aplicar_entrega_vendedores, cargar_precios_vigentes, calcular_precio_total
from src.analytics.historico import cargar_historial
from src.db import (
    aplicar_cambios_vendedores,
    eliminar_vendedor,
    guardar_entrega,
    guardar_vendedor,
    listar_vendedores,
    registrar_tienda,
)
from src.db.ejecuciones import abrir_ejecucion, cerrar_ejecucion
from src.db.entregas import ModalidadDesconocida
from src.db.models import Base, Carta, HistorialPrecio


@pytest.fixture
def engine():
    motor = create_engine("sqlite://")
    Base.metadata.create_all(motor)
    return motor


@pytest.fixture
def session(engine):
    sesion = sessionmaker(bind=engine)()
    yield sesion
    sesion.close()


def _oferta(tienda, url, entrega=4000.0, gratis=np.nan):
    return {
        'Carta': 'Sol Ring', 'Tienda': tienda, 'URL_Oferta': url, 'Precio_CLP': 1000.0,
        'Modalidad_Entrega': 'envio_domicilio', 'Costo_Entrega': entrega,
        'Entrega_Gratis_Desde': gratis, 'Plazo_Dias': np.nan, 'Comuna': None,
        'Comision_Pct': 5.0, 'Descuento_Pct': 0.0,
    }


def test_el_vendedor_con_condicion_propia_reemplaza_la_de_la_tienda():
    df = pd.DataFrame([
        _oferta("marketplace.scry.cl", "https://marketplace.scry.cl/necropolis/sol-ring"),
        _oferta("marketplace.scry.cl", "https://marketplace.scry.cl/zanahoria/sol-ring"),
        _oferta("catlotus.cl", "https://www.catlotus.cl/x", entrega=0.0),
    ])
    condiciones = pd.DataFrame([{
        'Tienda': 'marketplace.scry.cl', 'Vendedor': 'necropolis', 'Modalidad_Entrega': 'punto_despacho',
        'Costo_Entrega': 0.0, 'Entrega_Gratis_Desde': None, 'Plazo_Dias': 7, 'Comuna': 'Providencia',
    }])
    resultado = aplicar_entrega_vendedores(df, condiciones).set_index('URL_Oferta')

    necro = resultado.loc["https://marketplace.scry.cl/necropolis/sol-ring"]
    assert necro['Vendedor'] == "necropolis"
    assert necro['Costo_Entrega'] == 0.0 and necro['Modalidad_Entrega'] == "punto_despacho"
    assert necro['Comuna'] == "Providencia"
    # Sin fila propia: sigue con el peor caso de la tienda.
    zana = resultado.loc["https://marketplace.scry.cl/zanahoria/sol-ring"]
    assert zana['Vendedor'] == "zanahoria" and zana['Costo_Entrega'] == 4000.0
    # Una tienda normal no tiene vendedor.
    assert resultado.loc["https://www.catlotus.cl/x", 'Vendedor'] is None

    # Y el costo real lo refleja: necropolis compite con entrega cero.
    totales = calcular_precio_total(resultado.reset_index()).set_index('URL_Oferta')
    assert totales.loc["https://marketplace.scry.cl/necropolis/sol-ring", 'Entrega_Prorrateada_CLP'] == 0.0
    assert totales.loc["https://marketplace.scry.cl/zanahoria/sol-ring", 'Entrega_Prorrateada_CLP'] == 4000.0


def test_sin_condiciones_solo_agrega_la_columna_vendedor():
    df = pd.DataFrame([_oferta("marketplace.scry.cl", "https://marketplace.scry.cl/moxes/sol-ring")])
    resultado = aplicar_entrega_vendedores(df, pd.DataFrame())
    assert list(resultado['Vendedor']) == ["moxes"]
    assert resultado['Costo_Entrega'].iloc[0] == 4000.0


def _cargar_marketplace(session):
    registrar_tienda(session, "https://marketplace.scry.cl")
    tienda_id = 1
    guardar_entrega(session, tienda_id, "envio_domicilio", costo=4000.0, preferida=True)
    session.add(Carta(id=1, nombre="Sol Ring", mazo="Mazo"))
    session.commit()
    abrir_ejecucion(session, "20260915_120000", tasa_usd_clp=800.0, tiendas_pedidas=1)
    # Precios distintos a propósito: el grano de `fact_precios` lleva el precio
    # y no la URL, así que dos vendedores al mismo precio serían una sola fila.
    for vendedor, precio in (("necropolis", 1000.0), ("zanahoria", 1100.0)):
        session.add(HistorialPrecio(
            ejecucion_id="20260915_120000", carta_id=1, tienda_id=tienda_id,
            edicion="Ed", idioma="EN", acabado="Normal", estado="NM", variantes="Normal",
            precio_clp=precio, fecha_extraccion=datetime.now(timezone.utc),
            url_oferta=f"https://marketplace.scry.cl/{vendedor}/sol-ring",
        ))
    session.commit()
    cerrar_ejecucion(session, "20260915_120000", tiendas_con_datos=1)
    return tienda_id


def test_el_snapshot_vigente_y_el_historico_aplican_la_condicion_del_vendedor(session, engine):
    tienda_id = _cargar_marketplace(session)
    guardar_vendedor(session, tienda_id, "necropolis", "Punto de despacho", costo=0.0, comuna="Providencia")

    for df in (cargar_precios_vigentes(engine), cargar_historial(engine, dias=None)):
        por_vendedor = df.set_index('Vendedor')
        assert por_vendedor.loc["necropolis", 'Costo_Entrega'] == 0.0
        assert por_vendedor.loc["necropolis", 'Modalidad_Entrega'] == "punto_despacho"
        assert por_vendedor.loc["zanahoria", 'Costo_Entrega'] == 4000.0


def test_guardar_vendedor_normaliza_y_valida(session):
    tienda_id = _cargar_marketplace(session)
    fila = guardar_vendedor(session, tienda_id, "  Necropolis ", "retiro_tienda", costo=0, nota=" sábados ")
    assert fila.vendedor == "necropolis" and fila.nota == "sábados"
    # Actualiza en vez de duplicar.
    guardar_vendedor(session, tienda_id, "necropolis", "envio_domicilio", costo=2500)
    assert len(listar_vendedores(session, tienda_id)) == 1
    assert listar_vendedores(session, tienda_id)[0].costo == 2500

    with pytest.raises(ModalidadDesconocida):
        guardar_vendedor(session, tienda_id, "otro", "paloma mensajera")
    with pytest.raises(ValueError):
        guardar_vendedor(session, tienda_id, "   ", "retiro_tienda")

    assert eliminar_vendedor(session, tienda_id, "necropolis") is True
    assert eliminar_vendedor(session, tienda_id, "necropolis") is False


def test_la_grilla_da_de_alta_un_vendedor_visto_y_puede_quitarlo(session):
    """La grilla mezcla vendedores guardados (con id) y vistos en el snapshot
    (sin id): editar uno visto lo crea con lo editado más lo que mostraba."""
    tienda_id = _cargar_marketplace(session)
    filas = [
        {"id": None, "tienda_id": tienda_id, "vendedor": "necropolis", "modalidad": "Envío a domicilio",
         "costo": 4000.0, "gratis_desde": None, "plazo_dias": None, "comuna": None, "nota": None, "quitar": False},
    ]
    aplicados, errores = aplicar_cambios_vendedores(
        session, {0: {"modalidad": "Punto de despacho", "costo": 0.0, "comuna": "Providencia"}}, filas
    )
    assert not errores and len(aplicados) == 1
    guardado = listar_vendedores(session, tienda_id)[0]
    assert (guardado.vendedor, guardado.modalidad, guardado.costo, guardado.comuna) == (
        "necropolis", "punto_despacho", 0.0, "Providencia"
    )

    # Un valor inválido se rechaza sin tumbar el resto.
    _, errores = aplicar_cambios_vendedores(session, {0: {"costo": -5}}, filas)
    assert errores and "costo" in errores[0]

    filas[0]["id"] = guardado.id
    aplicados, _ = aplicar_cambios_vendedores(session, {0: {"quitar": True}}, filas)
    assert aplicados and listar_vendedores(session, tienda_id) == []
