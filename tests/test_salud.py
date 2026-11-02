"""Pruebas de la salud de los extractores (`src.analytics.salud`).

Lo que se fija: que el diagnóstico distinga una tienda caída (última corrida
bajo el corte de cobertura) de una en baja gradual (que el corte todavía no ve)
y de una sana; que la tendencia se mida por día y contra el inicio del período,
porque las corridas se apiñan en un mismo día; y que la consulta lea la tabla
de cobertura de una base real.
"""

from datetime import date

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.analytics.salud import (
    DIAGNOSTICO_CAIDA,
    DIAGNOSTICO_EN_BAJA,
    DIAGNOSTICO_SANA,
    DIAGNOSTICO_SIN_HISTORIA,
    cargar_cobertura,
    cobertura_por_dia,
    evaluar_salud,
    marcar_degradadas,
)
from src.db import ejecuciones
from src.db.ejecuciones import abrir_ejecucion, cerrar_ejecucion
from src.db.models import Base, CorridaTienda, Tienda


def _cobertura(tienda: str, *puntos) -> pd.DataFrame:
    """Filas de cobertura: (día, ratio). El id de corrida sale del día."""
    return pd.DataFrame([
        {
            'Ejecucion': f"{dia:%Y%m%d}_{12 + i:02d}0000", 'Tienda': tienda, 'Fecha': dia,
            'Modo': 'completa', 'Estado': 'ok', 'Cartas_Buscadas': 100,
            'Cartas_Con_Oferta': int(ratio * 100), 'Ofertas': int(ratio * 100), 'Cobertura': ratio,
        }
        for i, (dia, ratio) in enumerate(puntos)
    ])


def _dias(n: int):
    return [date(2026, 9, d) for d in range(1, n + 1)]


def test_una_tienda_estable_esta_sana():
    df = _cobertura("tienda-a", *zip(_dias(6), [0.80, 0.82, 0.79, 0.81, 0.80, 0.80]))
    fila = evaluar_salud(df).iloc[0]
    assert fila['Diagnostico'] == DIAGNOSTICO_SANA
    assert fila['Cobertura_Actual'] == 0.80
    assert fila['Mejor_Cobertura'] == 0.82
    assert fila['Descartadas'] == 0
    assert abs(fila['Tendencia_Pct']) < 0.05


def test_una_caida_brusca_queda_bajo_el_corte():
    """El caso cardnexus del 2026-08-30: de 0,76 a 0,04 en una corrida."""
    df = _cobertura("tienda-a", *zip(_dias(4), [0.76, 0.75, 0.76, 0.04]))
    fila = evaluar_salud(df).iloc[0]
    assert fila['Diagnostico'] == DIAGNOSTICO_CAIDA
    assert fila['Margen'] == pytest.approx(0.04 / 0.76)
    assert fila['Descartadas'] == 1


def test_una_baja_gradual_se_ve_antes_de_que_el_corte_la_descarte():
    """oasisgames en septiembre: 0,33 → 0,20 en un mes, siempre por encima del
    corte del 50% (margen 0,61), pero -28% de punta a punta."""
    ratios = [0.33, 0.31, 0.29, 0.27, 0.26, 0.25, 0.25, 0.23, 0.23, 0.24, 0.20]
    df = _cobertura("tienda-a", *zip(_dias(len(ratios)), ratios))
    fila = evaluar_salud(df).iloc[0]
    assert fila['Diagnostico'] == DIAGNOSTICO_EN_BAJA
    assert fila['Margen'] > 0.5
    assert fila['Tendencia_Pct'] < -0.15


def test_la_tendencia_se_mide_por_dia_y_no_por_corrida():
    """Tres corridas el mismo día no son tres puntos: contra el inicio del
    período la tienda bajó un 40%, y una ventana de corridas lo escondería."""
    df = pd.concat([
        _cobertura("tienda-a", (date(2026, 9, 1), 0.50), (date(2026, 9, 2), 0.50), (date(2026, 9, 3), 0.50)),
        _cobertura("tienda-a", (date(2026, 9, 10), 0.30), (date(2026, 9, 11), 0.30)),
        # Tres corridas el 12: mañana, mediodía y tarde.
        _cobertura("tienda-a", (date(2026, 9, 12), 0.30), (date(2026, 9, 12), 0.30), (date(2026, 9, 12), 0.30)),
    ], ignore_index=True)
    fila = evaluar_salud(df).iloc[0]
    assert fila['Tendencia_Pct'] == pytest.approx(-0.4)
    assert fila['Diagnostico'] == DIAGNOSTICO_EN_BAJA


def test_sin_historia_no_se_diagnostica():
    df = _cobertura("tienda-a", (date(2026, 9, 1), 0.5))
    fila = evaluar_salud(df).iloc[0]
    assert fila['Diagnostico'] == DIAGNOSTICO_SIN_HISTORIA
    assert np.isnan(fila['Tendencia_Pct'])


def test_lo_que_necesita_atencion_va_primero():
    df = pd.concat([
        _cobertura("sana", *zip(_dias(4), [0.8, 0.8, 0.8, 0.8])),
        _cobertura("caida", *zip(_dias(4), [0.8, 0.8, 0.8, 0.1])),
        _cobertura("baja", *zip(_dias(6), [0.8, 0.8, 0.8, 0.6, 0.6, 0.6])),
    ], ignore_index=True)
    assert list(evaluar_salud(df)['Tienda']) == ["caida", "baja", "sana"]


def test_cobertura_por_dia_toma_la_ultima_corrida_del_dia():
    df = _cobertura("tienda-a", (date(2026, 9, 1), 0.5), (date(2026, 9, 1), 0.7))
    ancho = cobertura_por_dia(df)
    assert list(ancho['tienda-a']) == [0.7]


# --- La consulta contra una base real ---------------------------------------

@pytest.fixture
def engine():
    motor = create_engine("sqlite://")
    Base.metadata.create_all(motor)
    return motor


def test_cargar_cobertura_lee_la_tabla_de_corridas(engine):
    with sessionmaker(bind=engine)() as session:
        session.add(Tienda(id=1, nombre="tienda-a", url_base="https://a.cl"))
        session.commit()
        for run_id, con_oferta in (("20260901_120000", 80), ("20260902_120000", 40)):
            abrir_ejecucion(session, run_id, tasa_usd_clp=800.0, tiendas_pedidas=1)
            session.add(CorridaTienda(ejecucion_id=run_id, tienda_id=1, cartas_buscadas=100,
                                      cartas_con_oferta=con_oferta, ofertas=con_oferta))
            cerrar_ejecucion(session, run_id, estado=ejecuciones.OK, tiendas_con_datos=1)

    df = cargar_cobertura(engine)
    assert list(df['Cobertura']) == [0.8, 0.4]
    assert list(df['Tienda']) == ["tienda-a", "tienda-a"]

    acotado = cargar_cobertura(engine, dias=0, hoy=date(2026, 9, 2))
    assert list(acotado['Ejecucion']) == ["20260902_120000"]
    # La corrida del período se juzga contra la anterior, aunque el recorte la deje fuera.
    assert acotado['Referencia'].tolist() == [0.8]
    assert acotado['Degradada'].tolist() == [False]


def test_una_corrida_con_otra_wishlist_no_deja_la_tienda_caida():
    """cartaslafortaleza, 2026-10-31: una corrida con tres mazos de staples
    encendidos trajo 50 de 87 (0,57) y su cobertura normal es 10 de 73 (0,14).
    Contra ese récord quedaba "caída" para siempre; contra la mediana de sus
    corridas recientes está sana."""
    ratios = [0.14, 0.13, 0.14, 0.12, 0.14, 0.57, 0.14, 0.12, 0.14]
    df = _cobertura("cartaslafortaleza.cl", *zip(_dias(len(ratios)), ratios))
    fila = evaluar_salud(df).iloc[0]
    assert fila['Diagnostico'] == DIAGNOSTICO_SANA
    assert fila['Mejor_Cobertura'] == 0.57
    assert fila['Referencia_Cobertura'] == pytest.approx(0.14)
    assert fila['Descartadas'] == 0


def test_la_mediana_es_de_las_corridas_anteriores_y_no_incluye_la_actual():
    df = marcar_degradadas(_cobertura("t", *zip(_dias(4), [0.6, 0.8, 0.7, 0.3])))
    assert np.isnan(df['Referencia'].iloc[0])
    assert df['Referencia'].tolist()[1:] == pytest.approx([0.6, 0.7, 0.7])
    assert df['Degradada'].tolist() == [False, False, False, True]


def test_la_ventana_olvida_lo_que_quedo_atras():
    """Con ventana 3, la cuarta corrida ya no ve la primera."""
    df = marcar_degradadas(_cobertura("t", *zip(_dias(5), [0.9, 0.2, 0.2, 0.2, 0.2])), ventana=3)
    assert df['Referencia'].tolist()[4] == pytest.approx(0.2)
    assert not df['Degradada'].iloc[4]


def test_cero_cartas_tras_haber_traido_algo_es_caida_aunque_dure():
    """marketplace.scry.cl, 2026-09-18 a 25: una semana en cero. Pasada media
    ventana la mediana también es cero y la caída pasaría por normal."""
    ratios = [0.9, 0.9, 0.9] + [0.0] * 12
    fila = evaluar_salud(_cobertura("t", *zip(_dias(len(ratios)), ratios))).iloc[0]
    assert fila['Diagnostico'] == DIAGNOSTICO_CAIDA
    assert fila['Descartadas'] == 12
