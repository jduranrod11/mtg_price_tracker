"""La API web (`src/api`), contra una base temporal cargada por el propio pipeline.

Como las del dashboard viejo, estas pruebas no salen a la red ni lanzan el
pipeline real: los subprocesos son un `python -c` que duerme, y el estado del
pase, del caché de Card Kingdom y del Programador de tareas se fija a mano para
no depender de la máquina donde corre la suite.
"""

import sqlite3
import sys
import time
from datetime import date, datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.db import agregar_a_wishlist, registrar_tienda
from src.db.models import Base, OfertaExcluida, TasaCambio

TIENDAS = ["https://www.catlotus.cl", "https://www.paytowin.cl", "https://www.cardkingdom.com"]


def _oferta(url: str, carta: str, precio: float, titulo: str, url_oferta=None) -> dict:
    return {
        "tienda_url": url, "carta_nombre": carta, "precio_clp": precio,
        "titulo_tienda": titulo, "stock": 1, "url_oferta": url_oferta,
    }


def _sembrar(Sesion, con_tasa: bool = True) -> None:
    from src.db.ejecuciones import abrir_ejecucion, cerrar_ejecucion
    from src.pipeline import cargar_precios, sincronizar_dimensiones

    cartas = {"Defile": "Sheoldred, the Apocalypse", "Sol Ring": "Sheoldred, the Apocalypse"}
    with Sesion() as sesion:
        for url in TIENDAS:
            registrar_tienda(sesion, url)
        for carta, mazo in cartas.items():
            agregar_a_wishlist(sesion, carta, mazo)
        if con_tasa:
            sesion.add(TasaCambio(fecha_vigencia=date(2026, 1, 1), valor_clp=1000.0))
        sesion.commit()
        sincronizar_dimensiones(sesion, TIENDAS, cartas)
        run_id = "20260915_120000"
        abrir_ejecucion(sesion, run_id, tasa_usd_clp=1000.0, tiendas_pedidas=3)
        cargar_precios(sesion, [
            # Defile: 700 local contra US$1 (=1.000 CLP) en CK -> DE 700, conveniente.
            _oferta(TIENDAS[0], "Defile", 700.0, "Defile [Dominaria United] - Inglés NM No Foil",
                    "https://www.catlotus.cl/defile-dmu"),
            _oferta(TIENDAS[2], "Defile", 1000.0, "Defile [Dominaria United] - Inglés NM No Foil"),
            # Sol Ring: 1.500 local contra US$1 -> DE 1.500, sobreprecio.
            _oferta(TIENDAS[1], "Sol Ring", 1500.0, "Sol Ring (CMM-379) - Commander Masters",
                    "https://www.paytowin.cl/products/sol-ring"),
            _oferta(TIENDAS[2], "Sol Ring", 1000.0, "Sol Ring [Commander Masters] - Inglés NM No Foil"),
        ], run_id)
        cerrar_ejecucion(sesion, run_id, tiendas_con_datos=3, filas_cargadas=4)


@pytest.fixture
def base(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'api.db'}")
    Base.metadata.create_all(engine)
    Sesion = sessionmaker(bind=engine)
    return engine, Sesion, tmp_path


@pytest.fixture
def entorno(monkeypatch, tmp_path):
    """Pase, caché de CK, tarea programada y subprocesos de mentira."""
    import src.api.rutas.operacion as operacion
    import src.runner as runner
    from src.programacion import EstadoTarea

    monkeypatch.setattr(operacion, "leer_pase", lambda *a, **k: None)
    monkeypatch.setattr(operacion, "antiguedad_cache_ck", lambda *a, **k: 2.0)
    monkeypatch.setattr(operacion, "fecha_pricelist_cache", lambda *a, **k: date(2026, 9, 15))
    monkeypatch.setattr(operacion, "estado_tarea", lambda *a, **k: EstadoTarea(existe=False))
    monkeypatch.setattr(operacion, "_cache_tarea", {"momento": 0.0, "valor": None})
    monkeypatch.setattr(operacion, "_seleccion", {"nombres": None})
    monkeypatch.setattr(operacion, "_encadenada", {"pendiente": False, "hilo": None, "cache": None})
    monkeypatch.setattr(runner, "COMANDO_PIPELINE",
                        [sys.executable, "-c", "import time; print('corriendo'); time.sleep(30)"])
    monkeypatch.setattr(runner, "LOG_ULTIMA_EJECUCION", tmp_path / "corrida.log")
    monkeypatch.setattr(runner, "COMANDO_RENOVAR_PASE",
                        [sys.executable, "-c", "import time; time.sleep(30)"])
    monkeypatch.setattr(runner, "LOG_ULTIMA_RENOVACION", tmp_path / "renovacion.log")
    runner.reiniciar_ejecutor()
    yield operacion, runner
    runner.obtener_ejecutor().cancelar()
    runner.obtener_ejecutor_pase().cancelar()
    runner.reiniciar_ejecutor()


def _cliente(base, entorno, con_tasa: bool = True, sembrar: bool = True) -> TestClient:
    from src.api import crear_app

    engine, Sesion, _ = base
    if sembrar:
        _sembrar(Sesion, con_tasa=con_tasa)
    return TestClient(crear_app(engine=engine, sesiones=Sesion, vigilar=False, web_dist=None))


# --- Carrito -----------------------------------------------------------------

def test_el_carrito_ordena_por_dolar_efectivo_y_totaliza_los_pedidos(base, entorno):
    with _cliente(base, entorno) as cliente:
        datos = cliente.get("/api/carrito").json()

    assert [c["carta"] for c in datos["cartas"]] == ["Defile", "Sol Ring"]
    defile, sol_ring = datos["cartas"]
    assert defile["dolar_efectivo"] == pytest.approx(700.0)
    assert defile["evaluacion"] == "conveniente"
    assert sol_ring["evaluacion"] == "sobreprecio"
    assert defile["url"] == "https://www.catlotus.cl/defile-dmu"
    assert datos["total"]["cartas"] == 2
    assert {p["pedido"] for p in datos["pedidos"]} == {"catlotus.cl", "paytowin.cl"}
    assert datos["conteo_evaluacion"]["conveniente"] == 1
    assert datos["cartas_activas"] == 2
    # El benchmark no es una tienda donde se compre: no aparece en los filtros.
    assert datos["opciones"]["tiendas"] == ["catlotus.cl", "paytowin.cl"]


def test_filtrar_por_tienda_conserva_el_benchmark(base, entorno):
    with _cliente(base, entorno) as cliente:
        datos = cliente.get("/api/carrito", params={"tienda": "paytowin.cl"}).json()

    assert [c["carta"] for c in datos["cartas"]] == ["Sol Ring"]
    # Sin Card Kingdom no habría Dólar Efectivo.
    assert datos["cartas"][0]["ck_usd"] == pytest.approx(1.0)


def test_sin_tasa_el_carrito_responde_409_y_no_revienta(base, entorno):
    with _cliente(base, entorno, con_tasa=False) as cliente:
        respuesta = cliente.get("/api/carrito")

    assert respuesta.status_code == 409
    assert "tasa" in respuesta.json()["detail"].lower()


def test_una_carta_que_ya_tiene_su_dueno_no_se_ofrece_para_comprar(base, entorno):
    # Desde el 2026-12-07 "ya no la busco" de una carta de mazo es de su dueño ("ya la tengo"):
    # el interruptor de la wishlist no decide por los mazos.
    from src.db.wishlist import marcar_en_coleccion

    engine, Sesion, _ = base
    with _cliente(base, entorno) as cliente:
        with Sesion() as sesion:
            marcar_en_coleccion(sesion, "Pepe", "Defile", True)
        sin_inactivas = cliente.get("/api/carrito").json()
        con_inactivas = cliente.get("/api/carrito", params={"incluir_inactivas": True}).json()

    assert [c["carta"] for c in sin_inactivas["cartas"]] == ["Sol Ring"]
    assert {c["carta"] for c in con_inactivas["cartas"]} == {"Defile", "Sol Ring"}


# --- Ofertas de una carta y rechazo ------------------------------------------

def test_las_ofertas_de_una_carta_incluyen_la_referencia(base, entorno):
    with _cliente(base, entorno) as cliente:
        datos = cliente.get("/api/cartas/Defile/ofertas").json()
        inexistente = cliente.get("/api/cartas/Black Lotus/ofertas")

    tiendas = [(o["tienda"], o["es_benchmark"]) for o in datos["ofertas"]]
    assert tiendas == [("catlotus.cl", False), ("cardkingdom.com", True)]
    assert inexistente.status_code == 404


def test_rechazar_una_oferta_la_saca_del_carrito_al_instante(base, entorno):
    engine, Sesion, _ = base
    with _cliente(base, entorno) as cliente:
        antes = cliente.get("/api/carrito").json()
        respuesta = cliente.post("/api/rechazos", json={
            "carta": "Defile", "tienda": "catlotus.cl", "url": "https://www.catlotus.cl/defile-dmu",
            "edicion": "Dominaria United", "idioma": "EN", "estado": "NM", "precio": 700,
        })
        despues = cliente.get("/api/carrito").json()
        ofertas = cliente.get("/api/cartas/Defile/ofertas").json()["ofertas"]

    assert respuesta.status_code == 201
    assert "Defile" in [c["carta"] for c in antes["cartas"]]
    assert "Defile" not in [c["carta"] for c in despues["cartas"]]
    # Rechazada no es borrada: sigue en el detalle, con el motivo.
    local = next(o for o in ofertas if not o["es_benchmark"])
    assert local["elegible"] is False and local["motivo_descarte"]
    with Sesion() as sesion:
        assert sesion.query(OfertaExcluida).count() == 1


# --- Caché -------------------------------------------------------------------

def test_el_cache_se_invalida_cuando_otro_proceso_escribe(base, entorno):
    engine, Sesion, tmp_path = base
    with _cliente(base, entorno) as cliente:
        assert len(cliente.get("/api/carrito").json()["cartas"]) == 2
        # Otra conexión, como el pipeline o una consola: Pepe ya tiene Sol Ring.
        externa = sqlite3.connect(tmp_path / "api.db")
        externa.execute("INSERT INTO dim_coleccion (dueno, carta_nombre, desde_utc) "
                        "VALUES ('Pepe', 'Sol Ring', '2026-01-01 00:00:00')")
        externa.commit()
        externa.close()
        assert [c["carta"] for c in cliente.get("/api/carrito").json()["cartas"]] == ["Defile"]


# --- Estado y flujo diario ---------------------------------------------------

def test_el_estado_pide_renovar_el_pase_si_el_cache_de_ck_vencio(base, entorno, monkeypatch):
    operacion, _ = entorno
    monkeypatch.setattr(operacion, "antiguedad_cache_ck", lambda *a, **k: 30.0)
    with _cliente(base, entorno) as cliente:
        estado = cliente.get("/api/estado").json()

    assert estado["flujo"] == {"pase": "renovar", "corrida": "recomendada"}
    assert estado["tasa"] == 1000.0
    assert {t["tienda"] for t in estado["frescura"]["tiendas"]} == {
        "catlotus.cl", "paytowin.cl", "cardkingdom.com"
    }


def test_con_datos_de_hoy_y_el_cache_de_ck_fresco_no_hay_nada_que_hacer(base, entorno):
    with _cliente(base, entorno) as cliente:
        estado = cliente.get("/api/estado").json()

    # La carga estampa `fecha_extraccion` con la hora actual: datos de hoy. Y con
    # el caché de CK fresco, la corrida no usaría el pase: no hace falta.
    assert estado["flujo"] == {"pase": "ok", "corrida": "ok"}


# --- Corrida -----------------------------------------------------------------

def test_lanzar_la_corrida_es_exclusivo_y_se_puede_cancelar(base, entorno):
    _, runner = entorno
    with _cliente(base, entorno) as cliente:
        lanzada = cliente.post("/api/corridas", json={"tiendas": None})
        repetida = cliente.post("/api/corridas", json={"tiendas": None})
        avance = cliente.get("/api/corridas/actual").json()
        cancelada = cliente.delete("/api/corridas/actual")

    assert lanzada.status_code == 202
    assert repetida.status_code == 409
    assert avance["corriendo"] is True
    # Las tres activas aparecen en espera aunque el log todavía no las nombre.
    assert {t["nombre"] for t in avance["tiendas"]} == {"catlotus.cl", "paytowin.cl", "cardkingdom.com"}
    assert cancelada.json()["cancelada"] is True
    assert not runner.obtener_ejecutor().esta_corriendo()


def test_cancelar_cierra_la_corrida_que_el_pipeline_dejo_abierta(base, entorno):
    """Regresión del 2026-10-06: cancelada a los 2 s, quedó `en_curso` en la base
    (en Windows `terminate()` no deja correr el `finally` del pipeline) y la
    portada siguió mostrando "actualizando (corrida programada)" con 0/11 tiendas,
    aun reiniciando el servidor."""
    from src.db.ejecuciones import abrir_ejecucion, obtener_ejecucion

    _, Sesion, _ = base
    with _cliente(base, entorno) as cliente:
        cliente.post("/api/corridas", json={"tiendas": None})
        # Lo que hace el pipeline real al arrancar, antes de que lo maten.
        with Sesion() as sesion:
            abrir_ejecucion(sesion, "20261006_214430", tasa_usd_clp=800.0, tiendas_pedidas=11)
        cliente.delete("/api/corridas/actual")
        avance = cliente.get("/api/corridas/actual").json()
        estado = cliente.get("/api/estado").json()
        relanzada = cliente.post("/api/corridas", json={"tiendas": None})

    with Sesion() as sesion:
        assert obtener_ejecucion(sesion, "20261006_214430").estado == "fallida"
        # La corrida de la siembra, que ya estaba cerrada, no se toca.
        assert obtener_ejecucion(sesion, "20260915_120000").estado == "ok"
    assert avance["corriendo"] is False
    assert avance["externa"] is None
    assert estado["flujo"]["corrida"] != "en_curso"
    assert relanzada.status_code == 202


def test_una_corrida_acotada_pasa_las_tiendas_como_tienda(base, entorno):
    _, runner = entorno
    with _cliente(base, entorno) as cliente:
        cliente.post("/api/corridas", json={"tiendas": ["cardkingdom.com"]})
        avance = cliente.get("/api/corridas/actual").json()

    comando = runner.obtener_ejecutor().ultimo_comando
    assert comando[-2:] == ["--tienda", "https://www.cardkingdom.com"]
    assert [t["nombre"] for t in avance["tiendas"]] == ["cardkingdom.com"]


def test_una_tienda_desconocida_se_rechaza(base, entorno):
    with _cliente(base, entorno) as cliente:
        respuesta = cliente.post("/api/corridas", json={"tiendas": ["noexiste.cl"]})
    assert respuesta.status_code == 422


def test_el_avance_se_lee_del_log_con_el_contrato_del_tablero(base, entorno):
    _, runner = entorno
    with _cliente(base, entorno) as cliente:
        cliente.post("/api/corridas", json={"tiendas": None})
        (runner.LOG_ULTIMA_EJECUCION).write_text(
            "2026-10-04 10:00:00 | INFO | [catlotus.cl] Buscando (1/2): 'Defile'\n"
            "2026-10-04 10:00:02 | INFO | [catlotus.cl] Encontradas 3 ofertas para 'Defile'\n"
            "2026-10-04 10:00:04 | INFO | [catlotus.cl] Tienda terminada: 1/2 cartas con stock, 3 ofertas\n",
            encoding="utf-8",
        )
        avance = cliente.get("/api/corridas/actual").json()

    catlotus = next(t for t in avance["tiendas"] if t["nombre"] == "catlotus.cl")
    assert catlotus["estado"] == "terminada" and catlotus["ofertas"] == 3
    assert avance["resumen"]["terminadas"] == 1


# --- Pase --------------------------------------------------------------------

def test_mientras_se_renueva_el_pase_no_se_puede_correr(base, entorno):
    with _cliente(base, entorno) as cliente:
        assert cliente.post("/api/pase/renovacion", json={}).status_code == 202
        respuesta = cliente.post("/api/corridas", json={"tiendas": None})
        estado = cliente.get("/api/estado").json()

    assert respuesta.status_code == 409
    assert estado["flujo"]["pase"] == "renovando"


def test_renovar_y_correr_lanza_la_corrida_cuando_el_pase_queda_bien(base, entorno, monkeypatch):
    _, runner = entorno
    monkeypatch.setattr(runner, "COMANDO_RENOVAR_PASE", [sys.executable, "-c", "print('pase listo')"])
    runner.reiniciar_ejecutor()
    with _cliente(base, entorno) as cliente:
        cliente.post("/api/pase/renovacion", json={"luego_correr": True})
        limite = time.monotonic() + 20
        while not runner.obtener_ejecutor().esta_corriendo():
            assert time.monotonic() < limite, "La corrida encadenada nunca arrancó."
            time.sleep(0.1)

    assert runner.obtener_ejecutor_pase().estado().exitosa


def test_si_la_renovacion_falla_la_corrida_no_se_lanza(base, entorno, monkeypatch):
    _, runner = entorno
    monkeypatch.setattr(runner, "COMANDO_RENOVAR_PASE", [sys.executable, "-c", "raise SystemExit(1)"])
    runner.reiniciar_ejecutor()
    with _cliente(base, entorno) as cliente:
        cliente.post("/api/pase/renovacion", json={"luego_correr": True})
        limite = time.monotonic() + 20
        while runner.obtener_ejecutor_pase().esta_corriendo():
            assert time.monotonic() < limite
            time.sleep(0.1)
        cliente.get("/api/estado")

    assert not runner.obtener_ejecutor().estado().hubo_corrida


# --- Imágenes ----------------------------------------------------------------

def test_la_imagen_de_un_token_se_busca_con_su_tipo(base, entorno, monkeypatch):
    import src.api.rutas.imagenes as imagenes

    consultas = []

    class _Respuesta:
        status_code = 200

        def json(self):
            return {"data": [{"image_uris": {"normal": "https://cards.scryfall.io/bird.jpg"}}]}

    def _get(url, timeout):
        consultas.append(url)
        return _Respuesta()

    monkeypatch.setattr(imagenes._sesion, "get", _get)
    monkeypatch.setattr(imagenes, "_resueltas", None)
    monkeypatch.setattr(imagenes, "ARCHIVO_CACHE", base[2] / "cache_imagenes.json")
    monkeypatch.setattr(imagenes, "PAUSA_ENTRE_PEDIDOS", 0)
    with _cliente(base, entorno) as cliente:
        respuesta = cliente.get("/api/imagen", params={"carta": "Bird Token"}, follow_redirects=False)
        otra_vez = cliente.get("/api/imagen", params={"carta": "Bird Token"}, follow_redirects=False)

    assert respuesta.status_code == 302
    assert respuesta.headers["location"] == "https://cards.scryfall.io/bird.jpg"
    assert "t%3Atoken" in consultas[0]
    # La segunda vez sale del caché, sin volver a Scryfall, y quedó en disco.
    assert otra_vez.headers["location"] == "https://cards.scryfall.io/bird.jpg"
    assert len(consultas) == 1
    assert (base[2] / "cache_imagenes.json").exists()


def test_sin_edicion_el_servidor_resuelve_la_imagen_y_no_el_navegador(base, entorno, monkeypatch):
    """El navegador solo debe ir al CDN: la API de Scryfall limita a ~10 pedidos/s."""
    import src.api.rutas.imagenes as imagenes

    class _Respuesta:
        status_code = 200

        def json(self):
            return {"object": "card", "image_uris": {"small": "https://cards.scryfall.io/small/sol.jpg"}}

    monkeypatch.setattr(imagenes._sesion, "get", lambda url, timeout: _Respuesta())
    monkeypatch.setattr(imagenes, "_resueltas", None)
    monkeypatch.setattr(imagenes, "ARCHIVO_CACHE", base[2] / "cache_imagenes.json")
    monkeypatch.setattr(imagenes, "PAUSA_ENTRE_PEDIDOS", 0)
    with _cliente(base, entorno) as cliente:
        respuesta = cliente.get("/api/imagen", params={"carta": "Sol Ring", "version": "small"},
                                follow_redirects=False)

    assert respuesta.headers["location"] == "https://cards.scryfall.io/small/sol.jpg"


def test_si_scryfall_no_responde_no_se_guarda_el_respaldo(base, entorno, monkeypatch):
    import requests

    import src.api.rutas.imagenes as imagenes

    def _caido(url, timeout):
        raise requests.ConnectionError("sin red")

    monkeypatch.setattr(imagenes._sesion, "get", _caido)
    monkeypatch.setattr(imagenes, "_resueltas", None)
    monkeypatch.setattr(imagenes, "ARCHIVO_CACHE", base[2] / "cache_imagenes.json")
    with _cliente(base, entorno) as cliente:
        respuesta = cliente.get("/api/imagen", params={"carta": "Sol Ring"}, follow_redirects=False)

    assert "cards/named?exact=Sol+Ring" in respuesta.headers["location"]
    assert not (base[2] / "cache_imagenes.json").exists()


# --- Evolución ---------------------------------------------------------------

def _segunda_corrida(Sesion, precio_defile: float) -> None:
    """Otra corrida, un día después de la sembrada: Defile cambia de precio."""
    from src.db.ejecuciones import abrir_ejecucion, cerrar_ejecucion
    from src.pipeline import cargar_precios

    run_id = "20260916_120000"
    with Sesion() as sesion:
        abrir_ejecucion(sesion, run_id, tasa_usd_clp=1000.0, tiendas_pedidas=3)
        cargar_precios(sesion, [
            _oferta(TIENDAS[0], "Defile", precio_defile, "Defile [Dominaria United] - Inglés NM No Foil",
                    "https://www.catlotus.cl/defile-dmu"),
            _oferta(TIENDAS[2], "Defile", 1000.0, "Defile [Dominaria United] - Inglés NM No Foil"),
            _oferta(TIENDAS[1], "Sol Ring", 1500.0, "Sol Ring (CMM-379) - Commander Masters",
                    "https://www.paytowin.cl/products/sol-ring"),
            _oferta(TIENDAS[2], "Sol Ring", 1000.0, "Sol Ring [Commander Masters] - Inglés NM No Foil"),
        ], run_id)
        cerrar_ejecucion(sesion, run_id, tiendas_con_datos=3, filas_cargadas=4)


def test_la_evolucion_detecta_la_baja_entre_dos_dias(base, entorno):
    engine, Sesion, _ = base
    _sembrar(Sesion)
    _segunda_corrida(Sesion, precio_defile=420.0)
    with _cliente(base, entorno, sembrar=False) as cliente:
        datos = cliente.get("/api/evolucion", params={"dias": 0}).json()
        series = cliente.get("/api/evolucion/series", params={"dias": 0, "carta": ["Defile"]}).json()
        detalle = cliente.get("/api/evolucion/cartas/Defile", params={"dias": 0}).json()
        inexistente = cliente.get("/api/evolucion/cartas/Black Lotus", params={"dias": 0})

    assert len(datos["fechas"]) == 2
    baja = next(m for m in datos["movimientos"] if m["carta"] == "Defile")
    assert baja["tipo"] == "baja" and baja["variacion"] == pytest.approx(-0.4)
    assert datos["por_defecto"][0] == "Defile"
    defile = next(r for r in datos["resumen"] if r["carta"] == "Defile")
    assert defile["vs_minimo"] == pytest.approx(0.0) and defile["minimo"] == pytest.approx(420.0)
    assert [p["precio_total"] for p in series["series"]["Defile"]] == [700.0, 420.0]
    assert detalle["resumen"]["evaluacion"] == "conveniente"
    assert inexistente.status_code == 404


def test_la_salud_diagnostica_cada_tienda(base, entorno):
    from src.db.models import CorridaTienda, Tienda

    engine, Sesion, _ = base
    _sembrar(Sesion)
    with Sesion() as sesion:
        for tienda in sesion.query(Tienda).all():
            sesion.add(CorridaTienda(ejecucion_id="20260915_120000", tienda_id=tienda.id,
                                     cartas_buscadas=2, cartas_con_oferta=1, ofertas=3))
        sesion.commit()
    with _cliente(base, entorno, sembrar=False) as cliente:
        salud = cliente.get("/api/salud", params={"dias": 0}).json()

    assert {t["tienda"] for t in salud["tiendas"]} == {"catlotus.cl", "paytowin.cl", "cardkingdom.com"}
    assert salud["por_dia"][0]["catlotus.cl"] == pytest.approx(0.5)


def test_una_corrida_viva_que_la_api_no_conoce_se_sigue_por_su_log(base, entorno, monkeypatch):
    """La API se reinició con una corrida suya en marcha: la ve por `dim_ejecucion`."""
    import os

    from src.db.ejecuciones import abrir_ejecucion
    import src.api.rutas.operacion as operacion

    _, runner = entorno
    engine, Sesion, tmp_path = base
    programada = tmp_path / "programada.log"
    programada.write_text("vieja\n", encoding="utf-8")
    monkeypatch.setattr(operacion, "LOG_CORRIDA_PROGRAMADA", programada)
    runner.LOG_ULTIMA_EJECUCION.write_text(
        "2026-10-04 10:00:00 | INFO | [catlotus.cl] Buscando (1/2): 'Defile'\n", encoding="utf-8"
    )
    os.utime(programada, (1, 1))
    with _cliente(base, entorno) as cliente:
        with Sesion() as sesion:
            abrir_ejecucion(sesion, datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S"),
                            tasa_usd_clp=1000.0, tiendas_pedidas=3)
        avance = cliente.get("/api/corridas/actual").json()
        relanzar = cliente.post("/api/corridas", json={"tiendas": None})

    assert avance["corriendo"] is True and avance["origen"] == "externa"
    catlotus = next(t for t in avance["tiendas"] if t["nombre"] == "catlotus.cl")
    assert catlotus["estado"] == "buscando"
    assert relanzar.status_code == 409


# --- Lo que traía el dashboard viejo -----------------------------------------

def test_el_catalogo_completo_sale_en_csv_con_todas_las_ofertas(base, entorno):
    with _cliente(base, entorno) as cliente:
        completo = cliente.get("/api/catalogo.csv")
        acotado = cliente.get("/api/catalogo.csv", params={"tienda": "paytowin.cl"})

    assert completo.headers["content-type"].startswith("text/csv")
    texto = completo.content.decode("utf-8-sig")
    assert texto.splitlines()[0].startswith("Carta,Tipo,Mazo,Tienda")
    # Las cuatro ofertas, Card Kingdom incluida: es el catálogo, no el ranking.
    assert len(texto.splitlines()) == 5
    assert "catlotus.cl" not in acotado.content.decode("utf-8-sig")


def test_el_estado_cuenta_las_cartas_activas(base, entorno):
    with _cliente(base, entorno) as cliente:
        assert cliente.get("/api/estado").json()["cartas_activas"] == 2


def test_el_registro_completo_se_descarga(base, entorno):
    _, runner = entorno
    with _cliente(base, entorno) as cliente:
        cliente.post("/api/corridas", json={"tiendas": None})
        runner.LOG_ULTIMA_EJECUCION.write_text("\n".join(f"linea {i}" for i in range(100)), encoding="utf-8")
        respuesta = cliente.get("/api/corridas/actual/registro")

    assert len(respuesta.text.splitlines()) == 100
    assert "attachment" in respuesta.headers["content-disposition"]


def test_el_reporte_del_dia_se_genera_y_se_descarga(base, entorno, monkeypatch, tmp_path):
    import reporte_oportunidades
    import src.api.rutas.operacion as operacion

    engine, Sesion, _ = base
    monkeypatch.setattr(reporte_oportunidades, "SessionLocal", Sesion)
    monkeypatch.setattr(operacion, "RAIZ_PROYECTO", tmp_path)
    with _cliente(base, entorno) as cliente:
        antes = cliente.get("/api/reporte").json()
        sin_reporte = cliente.get("/api/reporte/descarga")
        generado = cliente.post("/api/reporte")
        descarga = cliente.get("/api/reporte/descarga")

    assert antes["existe"] is False and sin_reporte.status_code == 404
    assert generado.status_code == 201
    assert "Defile" in descarga.text


def test_con_scryfall_en_pausa_la_imagen_responde_503_y_no_manda_a_la_api(base, entorno, monkeypatch):
    """Mandar al navegador a la API de Scryfall en plena pausa (429) empeoraba el bloqueo."""
    import time

    import src.api.rutas.imagenes as imagenes

    monkeypatch.setattr(imagenes, "_pausa_hasta", [time.monotonic() + 60])
    monkeypatch.setattr(imagenes, "_resueltas", None)
    monkeypatch.setattr(imagenes, "ARCHIVO_CACHE", base[2] / "cache_imagenes.json")
    with _cliente(base, entorno) as cliente:
        respuesta = cliente.get("/api/imagen", params={"carta": "Bird Token"}, follow_redirects=False)
    assert respuesta.status_code == 503 and 55 <= int(respuesta.headers["retry-after"]) <= 60
