"""La memoria de la búsqueda puntual por carta y tienda, y la fila hacia las tiendas (2026-12-06).

Con la app abierta a amigos, varias personas buscan la misma carta en la misma tarde. Lo que
trajo cada tienda sirve `HORAS_VIGENCIA_CONSULTA` (`extraer_con_cache`), y la red se usa de a
una búsqueda, en orden de llegada (`FilaTiendas`). Las tiendas se reemplazan: lo que se prueba
es qué se le pregunta a quién.
"""

import threading
import time
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine

import src.busqueda as busqueda
from src.api.rutas.busqueda import FilaTiendas
from src.db.models import Base
from tests.test_api_busqueda import EXTRACCION, _dwight

CATLOTUS, CARDNEXUS, PAYTOWIN, CK = (
    "https://www.catlotus.cl", "https://cardnexus.cl", "https://www.paytowin.cl", "https://www.cardkingdom.com",
)
TIENDAS = [CATLOTUS, CARDNEXUS, PAYTOWIN, CK]


@pytest.fixture
def motor(tmp_path, monkeypatch):
    """Una base vacía y un `extraer` falso que anota a qué tiendas se le preguntó."""
    engine = create_engine(f"sqlite:///{tmp_path / 'memoria.db'}")
    Base.metadata.create_all(engine)
    preguntas = []
    incompletas = []

    def extraer_falso(carta, tiendas, tasa):
        preguntas.append(sorted(tiendas))
        # Como un extractor de verdad: devuelve lo de las tiendas que se le pidieron.
        pedidas = {busqueda.normalizar_url(t) for t in tiendas}
        registros = [r for r in EXTRACCION.registros if busqueda.normalizar_url(r["tienda_url"]) in pedidas]
        return busqueda.Extraccion(
            registros, [], EXTRACCION.benchmark_fecha,
            [busqueda.normalizar_url(t) for t in tiendas if t in incompletas],
            consultada_utc=datetime.now(timezone.utc),
        )

    monkeypatch.setattr(busqueda, "extraer", extraer_falso)
    return engine, preguntas, incompletas


def test_la_segunda_busqueda_de_la_misma_carta_no_vuelve_a_las_tiendas(motor) -> None:
    engine, preguntas, _ = motor
    primera = busqueda.extraer_con_cache(_dwight(), TIENDAS, 800.0, engine)
    segunda = busqueda.extraer_con_cache(_dwight(), TIENDAS, 800.0, engine)

    assert preguntas[0] == sorted(TIENDAS)
    # Card Kingdom no sale a la red (índice en RAM): se resuelve siempre al momento.
    assert preguntas[1] == [CK]
    assert segunda.tiendas_en_memoria == 3 and primera.tiendas_en_memoria == 0
    clave = lambda r: (r["tienda_url"], r["titulo_tienda"], r["precio_clp"])  # noqa: E731
    assert sorted(map(clave, segunda.registros)) == sorted(map(clave, primera.registros))
    assert segunda.benchmark_fecha == EXTRACCION.benchmark_fecha
    assert segunda.consultada_utc <= primera.consultada_utc + timedelta(seconds=1)


def test_una_tienda_que_no_respondio_completa_no_se_recuerda_como_sin_stock(motor) -> None:
    engine, preguntas, incompletas = motor
    incompletas.append(CARDNEXUS)
    busqueda.extraer_con_cache(_dwight(), TIENDAS, 800.0, engine)
    busqueda.extraer_con_cache(_dwight(), TIENDAS, 800.0, engine)
    assert preguntas[1] == sorted([CARDNEXUS, CK])


def test_la_memoria_vence_y_el_administrador_puede_saltarla(motor) -> None:
    engine, preguntas, _ = motor
    busqueda.extraer_con_cache(_dwight(), TIENDAS, 800.0, engine)
    despues = datetime.now(timezone.utc) + timedelta(hours=busqueda.HORAS_VIGENCIA_CONSULTA, minutes=1)
    busqueda.extraer_con_cache(_dwight(), TIENDAS, 800.0, engine, ahora=despues)
    busqueda.extraer_con_cache(_dwight(), TIENDAS, 800.0, engine, forzar=True)
    assert preguntas[1] == sorted(TIENDAS) and preguntas[2] == sorted(TIENDAS)


def test_otros_nombres_consultados_son_otra_pregunta(motor) -> None:
    # Si Scryfall suma un nombre alterno, lo guardado no respondió esa pregunta.
    engine, preguntas, _ = motor
    busqueda.extraer_con_cache(_dwight(), TIENDAS, 800.0, engine)
    con_otro = replace(_dwight(), nombres_alternos=["Dwight Schrute, Hay King", "Otro nombre"])
    busqueda.extraer_con_cache(con_otro, TIENDAS, 800.0, engine)
    assert preguntas[1] == sorted(TIENDAS)


def test_la_que_esperaba_turno_usa_lo_que_trajo_la_de_adelante(motor) -> None:
    # Dos personas buscan la misma carta a la vez: la segunda, al tocarle el turno, vuelve a
    # mirar la memoria y solo le queda Card Kingdom.
    engine, preguntas, _ = motor
    fila = FilaTiendas()
    with fila.turno("primera"):
        hilo = threading.Thread(
            target=busqueda.extraer_con_cache, args=(_dwight(), TIENDAS, 800.0, engine),
            kwargs={"cerrojo": fila.turno("segunda")},
        )
        hilo.start()
        limite = time.monotonic() + 5
        while fila.posicion("segunda") != 1:
            assert time.monotonic() < limite
            time.sleep(0.01)
        busqueda.extraer_con_cache(_dwight(), TIENDAS, 800.0, engine)
    hilo.join(5)
    assert preguntas == [sorted(TIENDAS), [CK]]


def test_la_fila_atiende_en_orden_de_llegada_y_dice_la_posicion() -> None:
    fila, atendidas = FilaTiendas(), []

    def buscar(nombre: str) -> None:
        with fila.turno(nombre):
            atendidas.append(nombre)

    with fila.turno("a"):
        hilos = []
        for nombre in ("b", "c", "d"):
            hilos.append(threading.Thread(target=buscar, args=(nombre,)))
            hilos[-1].start()
            limite = time.monotonic() + 5
            while fila.posicion(nombre) is None:   # entra a la fila antes de lanzar la siguiente
                assert time.monotonic() < limite
                time.sleep(0.01)
        assert [fila.posicion(n) for n in "abcd"] == [0, 1, 2, 3]
        assert fila.esperando() == 3
    for hilo in hilos:
        hilo.join(5)
    assert atendidas == ["b", "c", "d"] and fila.posicion("a") is None
