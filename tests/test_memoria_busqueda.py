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
LOCALES = sorted([CATLOTUS, CARDNEXUS, PAYTOWIN])


def a_la_red(preguntas):
    """Las preguntas a tiendas de verdad: Card Kingdom se resuelve aparte y siempre."""
    return [p for p in preguntas if p != [CK]]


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

    # Card Kingdom no sale a la red (índice en RAM): se resuelve siempre, aparte.
    assert preguntas == [LOCALES, [CK], [CK]]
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
    assert a_la_red(preguntas) == [LOCALES, [CARDNEXUS]]


def test_la_memoria_vence_y_el_administrador_puede_saltarla(motor) -> None:
    engine, preguntas, _ = motor
    busqueda.extraer_con_cache(_dwight(), TIENDAS, 800.0, engine)
    despues = datetime.now(timezone.utc) + timedelta(hours=busqueda.HORAS_VIGENCIA_CONSULTA, minutes=1)
    busqueda.extraer_con_cache(_dwight(), TIENDAS, 800.0, engine, ahora=despues)
    busqueda.extraer_con_cache(_dwight(), TIENDAS, 800.0, engine, forzar=True)
    assert a_la_red(preguntas) == [LOCALES, LOCALES, LOCALES]


def test_otros_nombres_consultados_son_otra_pregunta(motor) -> None:
    # Si Scryfall suma un nombre alterno, lo guardado no respondió esa pregunta.
    engine, preguntas, _ = motor
    busqueda.extraer_con_cache(_dwight(), TIENDAS, 800.0, engine)
    con_otro = replace(_dwight(), nombres_alternos=["Dwight Schrute, Hay King", "Otro nombre"])
    busqueda.extraer_con_cache(con_otro, TIENDAS, 800.0, engine)
    assert a_la_red(preguntas) == [LOCALES, LOCALES]


def test_la_que_esperaba_turno_usa_lo_que_trajo_la_de_adelante(motor, monkeypatch) -> None:
    # Dos búsquedas de la misma carta (otra impresión, por eso no se unen) a la vez: la segunda,
    # al tocarle el turno, encuentra en la memoria lo que trajo la primera. La memoria se guarda
    # antes de soltar el turno: guardándola después, la segunda volvía a todas las tiendas
    # (lo encontró `revisor-reglas`).
    engine, preguntas, _ = motor
    extraer_rapido, soltar = busqueda.extraer, threading.Event()

    def extraer_lento(carta, tiendas, tasa):
        if tiendas != [CK]:
            soltar.wait(5)
        return extraer_rapido(carta, tiendas, tasa)

    monkeypatch.setattr(busqueda, "extraer", extraer_lento)
    fila = FilaTiendas()
    hilos = []
    for nombre in ("primera", "segunda"):
        hilos.append(threading.Thread(
            target=busqueda.extraer_con_cache, args=(_dwight(), TIENDAS, 800.0, engine),
            kwargs={"cerrojo": fila.turno(nombre)},
        ))
        hilos[-1].start()
        limite = time.monotonic() + 5
        while fila.posicion(nombre) is None:
            assert time.monotonic() < limite
            time.sleep(0.01)
    soltar.set()
    for hilo in hilos:
        hilo.join(5)
    assert a_la_red(preguntas) == [LOCALES]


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


def test_un_404_deja_la_tienda_incompleta_sin_contar_para_el_cortacircuitos() -> None:
    # Un `wp-json` movido responde 404: no es "sin stock" y no se guarda en la memoria.
    import asyncio

    import httpx

    from src.extractors.woocommerce import WooCommerceExtractor

    extractor = WooCommerceExtractor(delay_entre_peticiones=0)

    async def pedir() -> object:
        transporte = httpx.MockTransport(lambda pedido: httpx.Response(404))
        async with httpx.AsyncClient(transport=transporte) as client:
            return await extractor._get_with_retry(client, "https://cardnexus.cl/wp-json/wc/store/products?search=x")

    assert asyncio.run(pedir()) is None
    assert extractor.quedo_incompleta("https://cardnexus.cl")
    assert not extractor._tienda_caida("https://cardnexus.cl")
    assert not extractor.quedo_incompleta("https://www.catlotus.cl")


def test_una_busqueda_que_espera_turno_no_se_saca_de_la_lista(monkeypatch) -> None:
    from collections import OrderedDict

    from src.api.rutas import busqueda as ruta

    guardadas = OrderedDict(
        (f"b{i}", {"fin": None if i == 0 else datetime.now(timezone.utc), "error": None})
        for i in range(ruta.MAXIMO_GUARDADAS + 3)
    )
    monkeypatch.setattr(ruta, "_guardadas", guardadas)
    ruta._recortar_guardadas()
    assert len(guardadas) == ruta.MAXIMO_GUARDADAS
    assert "b0" in guardadas and "b1" not in guardadas   # la más vieja, pero en curso, se queda


def test_el_bot_dice_de_cuando_son_los_precios_si_salieron_de_la_memoria() -> None:
    import pandas as pd

    from src.bot_telegram import nota_memoria

    ahora = datetime.now(timezone.utc)
    resultado = busqueda.ResultadoBusqueda(_dwight(), pd.DataFrame(), None, 800.0)
    assert nota_memoria(resultado, ahora) is None
    resultado.consultada_utc, resultado.tiendas_en_memoria = ahora - timedelta(minutes=95), 3
    assert "hace 1,6 h" in nota_memoria(resultado, ahora)
