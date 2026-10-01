"""Pruebas de `dim_ejecucion`: el ciclo de vida de una corrida.

La corrida dejó de ser un string suelto dentro de `fact_precios`. Lo que se
verifica acá es que quede registrado con qué tasa corrió y cómo terminó, que es
lo que permite volver a interpretar una corrida vieja.
"""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.db import ejecuciones
from src.db.ejecuciones import (
    abrir_ejecucion,
    cerrar_ejecucion,
    evaluar_estado,
    listar_ejecuciones,
    obtener_ejecucion,
)
from src.db.models import Base

RUN_ID = "20260822_150000"


@pytest.fixture
def session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    sesion = sessionmaker(bind=engine)()
    yield sesion
    sesion.close()


def test_abrir_deja_la_corrida_en_curso_con_su_tasa(session):
    """La tasa es el dato que la tabla existe para conservar: `fact_precios`
    guarda el benchmark ya convertido y sin esto no hay forma de saber con qué
    vara se midió esa corrida."""
    corrida = abrir_ejecucion(session, RUN_ID, tasa_usd_clp=973.5, tiendas_pedidas=11)

    assert corrida.estado == ejecuciones.EN_CURSO
    assert corrida.tasa_usd_clp == 973.5
    assert corrida.tiendas_pedidas == 11
    assert corrida.modo == ejecuciones.COMPLETA
    assert corrida.inicio_utc is not None
    assert corrida.fin_utc is None


def test_una_corrida_que_nunca_cierra_se_queda_en_curso(session):
    """Un corte a mitad de camino no debe dejar la corrida como exitosa."""
    abrir_ejecucion(session, RUN_ID, 950.0, 5)
    assert obtener_ejecucion(session, RUN_ID).estado == ejecuciones.EN_CURSO


def test_cerrar_con_todas_las_tiendas_marca_ok(session):
    abrir_ejecucion(session, RUN_ID, 950.0, tiendas_pedidas=3)
    corrida = cerrar_ejecucion(session, RUN_ID, tiendas_con_datos=3, filas_cargadas=1200)

    assert corrida.estado == ejecuciones.OK
    assert corrida.filas_cargadas == 1200
    assert corrida.fin_utc is not None


def test_una_tienda_sin_datos_marca_la_corrida_como_parcial(session):
    """El caso que hoy pasa desapercibido: la tienda avanza igual su snapshot
    vigente y sus cartas desaparecen del dashboard sin aviso."""
    abrir_ejecucion(session, RUN_ID, 950.0, tiendas_pedidas=3)
    corrida = cerrar_ejecucion(session, RUN_ID, tiendas_con_datos=2, filas_cargadas=800)

    assert corrida.estado == ejecuciones.PARCIAL


def test_el_estado_explicito_gana_sobre_la_cobertura(session):
    """El pipeline cierra como `fallida` cuando reventó, aunque haya alcanzado
    a traer datos de todas las tiendas."""
    abrir_ejecucion(session, RUN_ID, 950.0, tiendas_pedidas=1)
    corrida = cerrar_ejecucion(
        session, RUN_ID, estado=ejecuciones.FALLIDA, tiendas_con_datos=1
    )

    assert corrida.estado == ejecuciones.FALLIDA


@pytest.mark.parametrize("pedidas, con_datos, esperado", [
    (3, 3, ejecuciones.OK),
    (3, 4, ejecuciones.OK),        # Más de las pedidas no es un problema
    (3, 0, ejecuciones.PARCIAL),
    (None, 2, ejecuciones.OK),     # Corrida vieja sin el dato: no se la acusa
    (3, None, ejecuciones.OK),
])
def test_evaluar_estado(pedidas, con_datos, esperado):
    assert evaluar_estado(pedidas, con_datos) == esperado


def test_cerrar_una_corrida_inexistente_no_revienta(session):
    """Perder el estado es malo; tumbar una corrida que ya cargó sus datos por
    no encontrar su fila sería peor."""
    assert cerrar_ejecucion(session, "20990101_000000") is None


def test_listar_ordena_por_id_de_corrida(session):
    """El id es `YYYYMMDD_HHMMSS` en UTC: su orden lexicográfico es el
    cronológico, el mismo criterio de las consultas analíticas."""
    for run_id in ("20260820_100000", "20260822_090000", "20260821_235959"):
        abrir_ejecucion(session, run_id, 950.0, 1)

    assert [c.ejecucion_id for c in listar_ejecuciones(session)] == [
        "20260822_090000", "20260821_235959", "20260820_100000",
    ]


# --- Exclusividad entre procesos ---------------------------------------------

def test_una_corrida_recien_abierta_cuenta_como_viva(session):
    """Es el cerrojo entre procesos: la corrida programada y la del dashboard no
    se conocen, y dos pipelines a la vez se pelean la base."""
    abrir_ejecucion(session, RUN_ID, tasa_usd_clp=800.0, tiendas_pedidas=11)
    viva = ejecuciones.corrida_en_curso(session)
    assert viva is not None and viva.ejecucion_id == RUN_ID


def test_una_corrida_cerrada_no_bloquea(session):
    abrir_ejecucion(session, RUN_ID, tasa_usd_clp=800.0, tiendas_pedidas=11)
    cerrar_ejecucion(session, RUN_ID, tiendas_con_datos=11)
    assert ejecuciones.corrida_en_curso(session) is None


def test_una_en_curso_vieja_es_una_corrida_muerta_y_no_bloquea(session):
    """Una corrida que murió de un corte se queda `en_curso` para siempre
    (Reglas #8); pasadas `HORAS_CORRIDA_VIVA` deja de contar como viva."""
    from datetime import datetime, timedelta, timezone

    corrida = abrir_ejecucion(session, RUN_ID, tasa_usd_clp=800.0, tiendas_pedidas=11)
    corrida.inicio_utc = datetime.now(timezone.utc) - timedelta(hours=ejecuciones.HORAS_CORRIDA_VIVA + 1)
    session.commit()

    assert ejecuciones.corrida_en_curso(session) is None
    assert ejecuciones.corrida_en_curso(session, max_horas=48) is not None


def test_la_corrida_anterior_es_la_inmediatamente_previa(session):
    """Las alertas la usan para saber si hoy ya hubo otra corrida: los
    snapshots son diarios, así que la segunda del día repite el mismo diff."""
    for rid in ["20260915_080000", "20260915_140000", "20260916_080000"]:
        abrir_ejecucion(session, rid, tasa_usd_clp=800.0, tiendas_pedidas=11)
        cerrar_ejecucion(session, rid, tiendas_con_datos=11)

    anterior = ejecuciones.ejecucion_anterior(session, "20260915_140000")
    assert anterior is not None and anterior.ejecucion_id == "20260915_080000"
    # La más vieja no tiene ninguna antes.
    assert ejecuciones.ejecucion_anterior(session, "20260915_080000") is None
    # Nunca mira hacia adelante: la del 16 no es "anterior" a la del 15.
    assert ejecuciones.ejecucion_anterior(session, "20260916_080000").ejecucion_id == "20260915_140000"
