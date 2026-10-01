"""Pruebas del historial de tasa CLP/USD (`dim_tasa_cambio`).

La tasa dejó de ser la constante `TASA_USD_CLP_REFERENCIA`: lo que se prueba
acá es la regla de vigencia (gana la fila más reciente que no sea futura) y
que la ausencia de tasa falle ruidosamente en vez de caer a un valor por
defecto.
"""

from datetime import date

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.db.models import Base
from src.db.tasas import (
    TasaCambioNoDisponible,
    historial_tasas,
    obtener_tasa_vigente,
    registrar_tasa,
)


@pytest.fixture
def session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    sesion = sessionmaker(bind=engine)()
    yield sesion
    sesion.close()


def test_sin_tasas_registradas_aborta(session):
    with pytest.raises(TasaCambioNoDisponible):
        obtener_tasa_vigente(session, date(2026, 8, 21))


def test_toma_la_vigencia_mas_reciente_no_posterior_a_la_fecha(session):
    registrar_tasa(session, date(2026, 1, 1), 800.0)
    registrar_tasa(session, date(2026, 6, 1), 900.0)
    registrar_tasa(session, date(2026, 8, 15), 950.0)

    assert obtener_tasa_vigente(session, date(2026, 8, 21)) == 950.0
    assert obtener_tasa_vigente(session, date(2026, 7, 1)) == 900.0
    assert obtener_tasa_vigente(session, date(2026, 3, 3)) == 800.0
    # El día exacto de vigencia ya cuenta.
    assert obtener_tasa_vigente(session, date(2026, 6, 1)) == 900.0


def test_una_tasa_futura_no_afecta_la_corrida_de_hoy(session):
    registrar_tasa(session, date(2026, 1, 1), 800.0)
    registrar_tasa(session, date(2027, 1, 1), 1200.0)

    assert obtener_tasa_vigente(session, date(2026, 8, 21)) == 800.0


def test_una_fecha_anterior_a_todo_el_historial_aborta(session):
    """No se inventa una tasa hacia atrás: convertir con un valor supuesto
    escribiría precios silenciosamente equivocados."""
    registrar_tasa(session, date(2026, 6, 1), 900.0)

    with pytest.raises(TasaCambioNoDisponible):
        obtener_tasa_vigente(session, date(2026, 1, 1))


def test_registrar_la_misma_fecha_corrige_en_vez_de_duplicar(session):
    registrar_tasa(session, date(2026, 8, 21), 950.0)
    registrar_tasa(session, date(2026, 8, 21), 970.0)

    assert obtener_tasa_vigente(session, date(2026, 8, 21)) == 970.0
    assert len(historial_tasas(session)) == 1


def test_historial_queda_ordenado_cronologicamente(session):
    registrar_tasa(session, date(2026, 8, 15), 950.0)
    registrar_tasa(session, date(2026, 1, 1), 800.0)
    registrar_tasa(session, date(2026, 6, 1), 900.0)

    assert [t.valor_clp for t in historial_tasas(session)] == [800.0, 900.0, 950.0]
