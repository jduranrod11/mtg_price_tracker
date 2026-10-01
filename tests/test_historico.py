"""Pruebas de la serie histórica del Dólar Efectivo (`src.analytics.historico`).

Tres cosas se fijan acá: que los snapshots diarios sean **as-of** (una tienda
que no corrió ese día repite su último snapshot, y una corrida acotada a una
tienda no borra a las demás), que el resumen por carta diga dónde está hoy el
precio respecto del período, y que los movimientos detecten bajas, alzas y
cambios de disponibilidad entre los dos últimos snapshots.
"""

from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.analytics.historico import (
    cargar_historial,
    movimientos,
    resumen_historico,
    serie_mejor_oferta,
    snapshots_por_dia,
)
from src.db import ejecuciones
from src.db.ejecuciones import abrir_ejecucion, cerrar_ejecucion
from src.db.models import Base, Carta, CorridaTienda, HistorialPrecio, Tienda


def _oferta(ejecucion: str, tienda: str, carta: str, precio: float, **extra) -> dict:
    """Una fila con la forma que devuelve `cargar_historial`."""
    # La fecha de la corrida sale del id: es cronológica por construcción.
    fecha = datetime.strptime(ejecucion, "%Y%m%d_%H%M%S").replace(tzinfo=timezone.utc)
    fila = {
        'Ejecucion': ejecucion, 'Fecha_Corrida': pd.Timestamp(fecha), 'Tasa_Corrida': 800.0,
        'Carta': carta, 'Mazo': 'Mazo', 'Tipo': 'carta', 'Generado_Por': None,
        'Tienda': tienda, 'Edicion': 'Ed', 'Acabado': 'Normal', 'Idioma': 'EN', 'Estado': 'NM',
        'Variantes': 'Normal', 'Precio_CLP': precio, 'Stock': None, 'URL_Oferta': None,
        'Fecha_Registro': pd.Timestamp(fecha), 'Benchmark_Fecha': None,
    }
    fila.update(extra)
    return fila


# Las corridas se lanzan a mediodía UTC para que el día local coincida con el
# del id sin importar la zona horaria del equipo que corre las pruebas.
def _mediodia(dia: str) -> str:
    return f"{dia}_120000"


def test_snapshot_asof_repite_la_ultima_corrida_de_cada_tienda():
    """El día 2 solo corrió la tienda B: A tiene que seguir apareciendo con su
    snapshot del día 1, que es lo que el dashboard mostraba ese día."""
    df = pd.DataFrame([
        _oferta(_mediodia("20260901"), "tienda-a", "Sol Ring", 1000),
        _oferta(_mediodia("20260901"), "tienda-b", "Sol Ring", 1200),
        _oferta(_mediodia("20260902"), "tienda-b", "Sol Ring", 900),
    ])
    snaps = snapshots_por_dia(df)

    dia1 = snaps[snaps['Fecha'] == date(2026, 9, 1)]
    dia2 = snaps[snaps['Fecha'] == date(2026, 9, 2)]
    assert sorted(dia1['Tienda']) == ["tienda-a", "tienda-b"]
    assert sorted(dia2['Tienda']) == ["tienda-a", "tienda-b"]
    assert dia2.set_index('Tienda').loc["tienda-a", "Precio_CLP"] == 1000
    assert dia2.set_index('Tienda').loc["tienda-b", "Precio_CLP"] == 900


def test_dos_corridas_el_mismo_dia_manda_la_ultima():
    df = pd.DataFrame([
        _oferta("20260901_100000", "tienda-a", "Sol Ring", 1000),
        _oferta("20260901_150000", "tienda-a", "Sol Ring", 800),
    ])
    snaps = snapshots_por_dia(df)
    assert len(snaps) == 1
    assert snaps.iloc[0]['Precio_CLP'] == 800


def test_serie_calcula_el_mejor_local_de_cada_dia_contra_card_kingdom():
    """La serie es el ranking del dashboard día por día: mejor costo local y su
    Dólar Efectivo contra el benchmark de la misma impresión."""
    df = pd.DataFrame([
        _oferta(_mediodia("20260901"), "tienda-a", "Sol Ring", 1000),
        _oferta(_mediodia("20260901"), "cardkingdom.com", "Sol Ring", 800),   # US$1 a tasa 800
        _oferta(_mediodia("20260902"), "tienda-a", "Sol Ring", 700),
        _oferta(_mediodia("20260902"), "cardkingdom.com", "Sol Ring", 800),
    ])
    serie = serie_mejor_oferta(df, tasa_ref=800.0)

    assert list(serie['Fecha']) == [date(2026, 9, 1), date(2026, 9, 2)]
    assert list(serie['Precio_Total_CLP']) == [1000, 700]
    assert list(serie['Dolar_Efectivo']) == [1000, 700]
    assert list(serie['Evaluación']) == ["🔴 Sobreprecio", "🟢 Conveniente"]


def _serie(*puntos) -> pd.DataFrame:
    """Serie ya calculada: (fecha, carta, tienda, precio_total, dolar_efectivo)."""
    return pd.DataFrame([
        {
            'Fecha': f, 'Carta': c, 'Mazo': 'Mazo', 'Tipo': 'carta', 'Tienda': t,
            'Precio_Total_CLP': p, 'Dolar_Efectivo': de, 'Evaluación': "🟡 Mercado",
            'URL_Oferta': None,
        }
        for f, c, t, p, de in puntos
    ])


def test_resumen_dice_donde_esta_hoy_respecto_del_periodo():
    d = date(2026, 9, 1)
    serie = _serie(
        (d, "Sol Ring", "tienda-a", 1000, 900),
        (d + timedelta(days=3), "Sol Ring", "tienda-b", 800, 750),
        (d + timedelta(days=10), "Sol Ring", "tienda-a", 900, 850),
    )
    resumen = resumen_historico(serie).set_index('Carta').loc["Sol Ring"]

    assert resumen['Precio_Total_CLP'] == 900
    assert resumen['Min_Periodo'] == 800
    assert resumen['Tienda_Min'] == "tienda-b"
    assert resumen['Fecha_Min'] == d + timedelta(days=3)
    assert resumen['Max_Periodo'] == 1000
    assert resumen['Mediana_Periodo'] == 900
    assert resumen['Vs_Minimo_Pct'] == pytest.approx(0.125)
    # Siete días atrás del último punto (día 11) es el día 4: el punto vigente
    # entonces era el del día 4 a $800.
    assert resumen['Variacion_Pct'] == pytest.approx(0.125)
    assert resumen['Dolar_Efectivo_Min'] == 750
    assert resumen['Dias'] == 3
    assert bool(resumen['Vigente']) is True


def test_resumen_sin_historia_suficiente_no_inventa_tendencia():
    d = date(2026, 9, 1)
    serie = _serie((d, "Sol Ring", "tienda-a", 1000, 900), (d + timedelta(days=2), "Sol Ring", "tienda-a", 950, 880))
    resumen = resumen_historico(serie).set_index('Carta').loc["Sol Ring"]
    assert np.isnan(resumen['Variacion_Pct'])
    assert resumen['Vs_Minimo_Pct'] == 0.0


def test_resumen_marca_como_no_vigente_la_carta_que_ya_no_se_ve():
    """Una carta retirada de la wishlist conserva su historia, pero su "precio
    actual" es de la última vez que se vio y las vistas tienen que saberlo."""
    d = date(2026, 9, 1)
    serie = _serie(
        (d, "Vieja", "tienda-a", 1000, 900),
        (d, "Sol Ring", "tienda-a", 500, 700),
        (d + timedelta(days=5), "Sol Ring", "tienda-a", 500, 700),
    )
    resumen = resumen_historico(serie).set_index('Carta')
    assert bool(resumen.loc["Sol Ring", "Vigente"]) is True
    assert bool(resumen.loc["Vieja", "Vigente"]) is False


def test_movimientos_detecta_bajas_alzas_y_disponibilidad():
    d = date(2026, 9, 1)
    serie = _serie(
        (d, "Baja", "tienda-a", 1000, 900),
        (d + timedelta(days=1), "Baja", "tienda-b", 600, 540),
        (d, "Alza", "tienda-a", 1000, 900),
        (d + timedelta(days=1), "Alza", "tienda-a", 1300, 1170),
        (d, "Quieta", "tienda-a", 1000, 900),
        (d + timedelta(days=1), "Quieta", "tienda-a", 1050, 945),   # +5%: bajo el umbral
        (d, "Desaparecida", "tienda-a", 1000, 900),
        (d + timedelta(days=1), "Nueva", "tienda-a", 200, 800),
    )
    resultado = movimientos(serie, umbral=0.10).set_index('Carta')

    assert "Quieta" not in resultado.index
    assert resultado.loc["Baja", "Tipo_Movimiento"] == "baja"
    assert resultado.loc["Baja", "Tienda_Anterior"] == "tienda-a"
    assert resultado.loc["Baja", "Tienda"] == "tienda-b"
    assert resultado.loc["Baja", "Variacion_Pct"] == pytest.approx(-0.4)
    assert resultado.loc["Alza", "Tipo_Movimiento"] == "alza"
    assert resultado.loc["Nueva", "Tipo_Movimiento"] == "nueva"
    assert resultado.loc["Desaparecida", "Tipo_Movimiento"] == "sin oferta"
    assert resultado.loc["Desaparecida", "Precio_Anterior"] == 1000
    # Las bajas van primero: son las que hay que mirar antes de que se agoten.
    assert resultado.index[0] == "Baja"


def test_movimientos_con_un_solo_snapshot_devuelve_vacio():
    serie = _serie((date(2026, 9, 1), "Sol Ring", "tienda-a", 1000, 900))
    assert movimientos(serie).empty


# --- La consulta histórica contra una base real ----------------------------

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
        Carta(id=1, nombre="Sol Ring", mazo="Mazo"),
    ])
    sesion.commit()
    yield sesion
    sesion.close()


def _corrida(session, run_id: str, estado: str = ejecuciones.OK) -> None:
    abrir_ejecucion(session, run_id, tasa_usd_clp=800.0, tiendas_pedidas=1)
    cerrar_ejecucion(session, run_id, estado=estado, tiendas_con_datos=1)


def _precio(session, run_id: str, precio: float) -> None:
    session.add(HistorialPrecio(
        ejecucion_id=run_id, carta_id=1, tienda_id=1,
        edicion="Ed", idioma="EN", acabado="Normal", estado="NM", variantes="Normal",
        precio_clp=precio, fecha_extraccion=datetime.now(timezone.utc),
    ))
    session.commit()


def test_cargar_historial_trae_todas_las_corridas_sanas(session, engine):
    """A diferencia del snapshot vigente, entran todas las corridas usables, cada
    una etiquetada con su id y su tasa; la fallida sigue afuera."""
    _corrida(session, "20260901_120000")
    _precio(session, "20260901_120000", 1000)
    _corrida(session, "20260902_120000", estado=ejecuciones.FALLIDA)
    _precio(session, "20260902_120000", 1)
    _corrida(session, "20260903_120000")
    _precio(session, "20260903_120000", 900)

    df = cargar_historial(engine, dias=None)

    assert list(df['Ejecucion']) == ["20260901_120000", "20260903_120000"]
    assert list(df['Precio_CLP']) == [1000, 900]
    assert list(df['Tasa_Corrida']) == [800.0, 800.0]
    assert str(df['Fecha_Corrida'].dt.tz) == "UTC"


def test_cargar_historial_acota_por_dias(session, engine):
    _corrida(session, "20260801_120000")
    _precio(session, "20260801_120000", 1000)
    _corrida(session, "20260901_120000")
    _precio(session, "20260901_120000", 900)

    df = cargar_historial(engine, dias=7, hoy=date(2026, 9, 3))
    assert list(df['Ejecucion']) == ["20260901_120000"]


def test_una_corrida_degradada_queda_fuera_de_la_serie(session, engine):
    """Mismo criterio que el snapshot vigente: una corrida en la que la tienda
    se derrumbó no la representaba ese día tampoco."""
    _corrida(session, "20260901_120000")
    session.add(CorridaTienda(ejecucion_id="20260901_120000", tienda_id=1, cartas_buscadas=2, cartas_con_oferta=2, ofertas=2))
    _precio(session, "20260901_120000", 1000)
    _corrida(session, "20260902_120000", estado=ejecuciones.PARCIAL)
    session.add(CorridaTienda(ejecucion_id="20260902_120000", tienda_id=1, cartas_buscadas=2, cartas_con_oferta=0, ofertas=0))
    _precio(session, "20260902_120000", 5)

    df = cargar_historial(engine, dias=None)
    assert list(df['Ejecucion']) == ["20260901_120000"]
