"""Buscar una carta desde la API web (`src/api/rutas/busqueda.py`).

Scryfall y las tiendas se reemplazan por respuestas fijas, con los títulos
reales del 2026-09-30 (Heliod, Sun-Crowned: la Secret Lair #2165 es "Dwight
Schrute, Hay King" y la #214 no). Lo que corre de verdad es la medición, los
veredictos y el historial, sobre una base temporal.
"""

import time
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import src.busqueda as busqueda
from src.db.models import Base, OfertaImpresion, TasaCambio
from src.db.tiendas import registrar_tienda


TASA = 800.0
CARDNEXUS = "https://cardnexus.cl/product/heliod-sun-crowned-5/"
PAYTOWIN = "https://www.paytowin.cl/products/heliod-sun-crowned-secret-lair-drop-series?variant=39313125114029"


def _dwight() -> busqueda.CartaResuelta:
    carta = {"name": "Heliod, Sun-Crowned", "flavor_name": "Dwight Schrute, Hay King",
             "set": "sld", "set_name": "Secret Lair Drop", "collector_number": "2165",
             "promo_types": ["universesbeyond"], "released_at": "2025-06-02"}
    otra = {"name": "Heliod, Sun-Crowned", "set": "sld", "set_name": "Secret Lair Drop", "collector_number": "214",
            "released_at": "2019-12-02"}
    return busqueda.carta_desde_scryfall("Dwight Schrute, Hay King", carta, [carta, otra])


def _registro(tienda, titulo, precio, url=None, stock=None):
    return {"tienda_url": tienda, "carta_nombre": "Heliod, Sun-Crowned", "titulo_tienda": titulo,
            "precio_clp": precio, "stock": stock, "url_oferta": url}


EXTRACCION = busqueda.Extraccion(
    registros=[
        _registro("https://www.catlotus.cl",
                  "Heliod, Sun-Crowned [Secret Lair] - Inglés NM No Foil #2165", 35850, stock=2),
        _registro("https://cardnexus.cl",
                  "Heliod, Sun-Crowned [Secret Lair Drop] - Inglés NM No Foil", 34990, CARDNEXUS),
        _registro("https://www.paytowin.cl",
                  "Heliod, Sun-Crowned [Secret Lair Drop Series] - Near Mint", 33600, PAYTOWIN),
        _registro("https://www.cardkingdom.com", "Heliod, Sun-Crowned [Secret Lair] - EN NM No Foil",
                  34.99 * TASA,
                  "https://www.cardkingdom.com/mtg/secret-lair/heliod-sun-crowned-2165-dwight-schrute-hay-king-non-foil",
                  stock=4),
    ],
    benchmark_fecha=date.today(),
)


@pytest.fixture
def cliente(tmp_path, monkeypatch):
    from src.api import crear_app

    engine = create_engine(f"sqlite:///{tmp_path / 'api.db'}")
    Base.metadata.create_all(engine)
    Sesion = sessionmaker(bind=engine)
    with Sesion() as sesion:
        for url in ("https://www.catlotus.cl", "https://cardnexus.cl", "https://www.paytowin.cl",
                    "https://www.cardkingdom.com"):
            registrar_tienda(sesion, url)
        sesion.add(TasaCambio(fecha_vigencia=date(2026, 1, 1), valor_clp=TASA))
        sesion.commit()

    llamadas = []
    monkeypatch.setattr(busqueda, "resolver_carta", lambda nombre: _dwight())

    def extraer_falso(carta, tiendas, tasa):
        # Card Kingdom se resuelve aparte y siempre (`extraer_con_cache`): no es salir a las tiendas.
        if not all('cardkingdom' in u for u in tiendas):
            llamadas.append((carta.consultas, tiendas))
        return EXTRACCION

    monkeypatch.setattr(busqueda, "extraer", extraer_falso)
    with TestClient(crear_app(engine=engine, sesiones=Sesion, vigilar=False, web_dist=None)) as c:
        yield c, Sesion, llamadas


def _buscar_y_esperar(cliente, actualizar: bool = False, **parametros) -> dict:
    pedido = {"nombre": "Dwight Schrute, Hay King", "actualizar": actualizar}
    id_busqueda = cliente.post("/api/busquedas", json=pedido).json()["id"]
    limite = time.monotonic() + 10
    while True:
        datos = cliente.get(f"/api/busquedas/{id_busqueda}", params=parametros).json()
        if datos["estado"] not in ("buscando", "en_cola"):
            return datos
        assert time.monotonic() < limite, "La búsqueda nunca terminó."
        time.sleep(0.05)


def test_el_nombre_alterno_sale_con_los_dos_nombres_y_pide_confirmar_las_sin_numero(cliente):
    c, _, llamadas = cliente
    datos = _buscar_y_esperar(c)

    consultas, tiendas = llamadas[0]
    assert consultas == ["Heliod, Sun-Crowned", "Dwight Schrute, Hay King"]
    assert len(tiendas) == 3   # Card Kingdom va aparte
    assert datos["estado"] == "lista"
    assert datos["carta"]["impresion"]["numero"] == "2165"
    assert datos["mejor"]["tienda"] == "catlotus.cl"
    situaciones = {o["tienda"]: o["situacion"] for o in datos["ofertas"]}
    assert situaciones["cardnexus.cl"] == "sin_confirmar"
    assert situaciones["paytowin.cl"] == "sin_confirmar"
    assert datos["referencia"] and datos["referencia"][0]["usd"] == pytest.approx(34.99)
    # Benchmark por marco (2026-12-07): cada oferta dice su marco y contra qué se midió.
    assert all(o["marco"] == "" and o["comparabilidad"] for o in datos["ofertas"] if o["dolar_efectivo"] is not None)
    assert datos["referencia"][0]["marco"] == ""


def test_un_veredicto_cambia_la_mejor_compra_sin_volver_a_las_tiendas(cliente):
    c, Sesion, llamadas = cliente
    datos = _buscar_y_esperar(c)
    cardnexus = next(o for o in datos["ofertas"] if o["tienda"] == "cardnexus.cl")
    paytowin = next(o for o in datos["ofertas"] if o["tienda"] == "paytowin.cl")

    c.post(f"/api/busquedas/{datos['id']}/veredictos",
           json={"tienda": "cardnexus.cl", "clave": cardnexus["clave"], "es_la_impresion": True})
    c.post(f"/api/busquedas/{datos['id']}/veredictos",
           json={"tienda": "paytowin.cl", "clave": paytowin["clave"], "es_la_impresion": False})
    despues = c.get(f"/api/busquedas/{datos['id']}").json()

    assert len(llamadas) == 1
    assert despues["mejor"]["tienda"] == "cardnexus.cl"
    assert despues["mejor"]["precio_total"] == pytest.approx(34990)
    situaciones = {o["tienda"]: o["situacion"] for o in despues["ofertas"]}
    assert situaciones["cardnexus.cl"] == "confirmada"
    assert situaciones["paytowin.cl"] == "no_es_segun_tu"
    with Sesion() as sesion:
        assert sesion.query(OfertaImpresion).count() == 2

    # Volver a automático borra el veredicto.
    c.post(f"/api/busquedas/{datos['id']}/veredictos",
           json={"tienda": "paytowin.cl", "clave": paytowin["clave"], "es_la_impresion": None})
    with Sesion() as sesion:
        assert sesion.query(OfertaImpresion).count() == 1


def test_un_nombre_que_scryfall_no_conoce_responde_404(cliente, monkeypatch):
    c, _, llamadas = cliente

    def no_existe(nombre):
        raise busqueda.CartaNoEncontrada(f"Scryfall no conoce ninguna carta llamada '{nombre}'.")

    monkeypatch.setattr(busqueda, "resolver_carta", no_existe)
    respuesta = c.post("/api/busquedas", json={"nombre": "Carta Inventada"})

    assert respuesta.status_code == 404
    assert "Carta Inventada" in respuesta.json()["detail"]
    assert llamadas == []


def test_una_extraccion_que_revienta_se_informa(cliente, monkeypatch):
    c, _, _ = cliente

    def revienta(carta, tiendas, tasa):
        raise RuntimeError("se cayó todo")

    monkeypatch.setattr(busqueda, "extraer", revienta)
    datos = _buscar_y_esperar(c)
    assert datos["estado"] == "fallida"
    assert "se cayó todo" in datos["error"]


def test_una_busqueda_inexistente_responde_404(cliente):
    c, _, _ = cliente
    assert c.get("/api/busquedas/noexiste").status_code == 404


def test_acotar_las_tiendas(cliente):
    c, _, llamadas = cliente
    respuesta = c.post("/api/busquedas", json={"nombre": "Heliod", "tiendas": ["cardnexus.cl"]})
    assert respuesta.status_code == 202
    limite = time.monotonic() + 10
    while not llamadas:
        assert time.monotonic() < limite
        time.sleep(0.05)
    assert llamadas[0][1] == ["https://cardnexus.cl"]
    assert c.post("/api/busquedas", json={"nombre": "Heliod", "tiendas": ["noexiste.cl"]}).status_code == 422


# --- Historial ---------------------------------------------------------------

def _esperar(c, id_busqueda):
    limite = time.monotonic() + 10
    while (datos := c.get(f"/api/busquedas/{id_busqueda}").json())["estado"] == "buscando":
        assert time.monotonic() < limite
        time.sleep(0.05)
    return datos


def test_cada_busqueda_queda_en_el_historial_con_su_fecha_y_su_resumen(cliente):
    c, _, _ = cliente
    datos = _buscar_y_esperar(c)
    historial = c.get("/api/busquedas/historial").json()

    assert [h["id"] for h in historial] == [datos["id"]]
    fila = historial[0]
    assert fila["origen"] == "web" and fila["pedido"] == "Dwight Schrute, Hay King"
    assert fila["carta"] == "Heliod, Sun-Crowned" and fila["numero"] == "2165"
    assert fila["nombre_alterno"] == "Dwight Schrute, Hay King"
    assert fila["mejor_tienda"] == "catlotus.cl" and fila["estado"] == "ok"
    assert fila["creada"].endswith("+00:00")


def test_una_busqueda_vieja_se_reabre_desde_el_historial(cliente):
    """El servidor se reinició: la búsqueda ya no está en memoria pero sí en la base."""
    import src.api.rutas.busqueda as rutas

    c, _, llamadas = cliente
    datos = _buscar_y_esperar(c)
    rutas._guardadas.clear()
    reabierta = c.get(f"/api/busquedas/{datos['id']}").json()

    assert reabierta["estado"] == "lista"
    assert reabierta["mejor"]["tienda"] == "catlotus.cl"
    assert {o["tienda"] for o in reabierta["ofertas"]} == {o["tienda"] for o in datos["ofertas"]}
    assert len(llamadas) == 1  # No volvió a las tiendas.
    # Los veredictos siguen funcionando sobre una búsqueda reabierta.
    cardnexus = next(o for o in reabierta["ofertas"] if o["tienda"] == "cardnexus.cl")
    respuesta = c.post(f"/api/busquedas/{datos['id']}/veredictos",
                       json={"tienda": "cardnexus.cl", "clave": cardnexus["clave"], "es_la_impresion": True})
    assert respuesta.status_code == 200


def test_comparar_dos_busquedas_de_la_misma_carta(cliente, monkeypatch):
    c, _, _ = cliente
    antes = _buscar_y_esperar(c)

    # Una semana después: catlotus bajó, paytowin ya no la tiene y llega una oferta nueva.
    registros = []
    for r in EXTRACCION.registros:
        if "paytowin" in r["tienda_url"]:
            continue
        r = dict(r)
        if "catlotus" in r["tienda_url"]:
            r["precio_clp"] = 30000
        registros.append(r)
    registros.append({"tienda_url": "https://www.catlotus.cl", "carta_nombre": "Heliod, Sun-Crowned",
                      "titulo_tienda": "Heliod, Sun-Crowned [Secret Lair] - Inglés NM Foil #2165",
                      "precio_clp": 45000, "stock": 1, "url_oferta": None})
    nueva = busqueda.Extraccion(registros=registros, benchmark_fecha=EXTRACCION.benchmark_fecha)
    monkeypatch.setattr(busqueda, "extraer", lambda carta, tiendas, tasa: nueva)
    # Recién buscada, la carta saldría de la memoria: el administrador pide precios de ahora.
    ahora = _buscar_y_esperar(c, actualizar=True)

    comparacion = c.get(f"/api/busquedas/{antes['id']}/comparar/{ahora['id']}").json()
    cambios = {(o["tienda"], o["acabado"]): o for o in comparacion["ofertas"]}

    assert comparacion["antes"]["mejor"]["precio_total"] == pytest.approx(35850)
    assert comparacion["ahora"]["mejor"]["precio_total"] == pytest.approx(30000)
    catlotus = cambios[("catlotus.cl", "Normal")]
    assert catlotus["cambio"] == "baja" and catlotus["precio_antes"] == pytest.approx(35850)
    assert catlotus["variacion"] == pytest.approx(30000 / 35850 - 1)
    assert cambios[("catlotus.cl", "Foil")]["cambio"] == "nueva"
    # 2026-12-08: también lo publicado por la tienda, que la app muestra grande (el costo real abajo).
    assert catlotus["publicado_antes"] is not None and catlotus["publicado_ahora"] is not None
    assert catlotus["publicado_ahora"] <= catlotus["precio_ahora"]
    assert comparacion["ahora"]["mejor"]["precio"] is not None
    # La baja va primero: es la que hay que mirar.
    assert comparacion["ofertas"][0]["cambio"] == "baja"

    misma = c.get("/api/busquedas/historial", params={
        "carta": "Heliod, Sun-Crowned", "set_code": "sld", "numero": "2165", "misma_impresion": True,
    }).json()
    assert [h["id"] for h in misma] == [ahora["id"], antes["id"]]


def test_no_se_comparan_busquedas_de_impresiones_distintas(cliente, monkeypatch):
    c, _, _ = cliente
    dwight = _buscar_y_esperar(c)
    cualquiera = busqueda.CartaResuelta(nombre="Heliod, Sun-Crowned")
    monkeypatch.setattr(busqueda, "resolver_carta", lambda nombre: cualquiera)
    otra = _esperar(c, c.post("/api/busquedas", json={"nombre": "Heliod"}).json()["id"])

    assert c.get(f"/api/busquedas/{dwight['id']}/comparar/{otra['id']}").status_code == 422
    sin_impresion = c.get("/api/busquedas/historial", params={
        "carta": "Heliod, Sun-Crowned", "misma_impresion": True,
    }).json()
    assert [h["id"] for h in sin_impresion] == [otra["id"]]


def test_una_busqueda_fallida_tambien_queda_registrada(cliente, monkeypatch):
    c, _, _ = cliente

    def revienta(carta, tiendas, tasa):
        raise RuntimeError("se cayó todo")

    monkeypatch.setattr(busqueda, "extraer", revienta)
    datos = _buscar_y_esperar(c)
    fila = c.get("/api/busquedas/historial").json()[0]
    assert fila["id"] == datos["id"] and fila["estado"] == "fallida"


def test_elegir_la_version_mide_de_nuevo_sin_volver_a_las_tiendas(cliente):
    """Fase 2 (2026-12-07): la versión se elige después de buscar, con `?version=`."""
    c, Sesion, llamadas = cliente
    datos = _buscar_y_esperar(c)
    assert datos["version_pedida"] == datos["version"] == "sld:2165"
    assert [(v["numero"], v["ub"], v["nombre"]) for v in datos["versiones"]] == [
        ("2165", True, "Dwight Schrute, Hay King"), ("214", False, None)]

    id_ = datos["id"]
    cualquiera = c.get(f"/api/busquedas/{id_}", params={"version": "cualquiera"}).json()
    assert cualquiera["version"] == "cualquiera" and cualquiera["carta"]["impresion"] is None
    assert not cualquiera["editable"]
    assert {o["situacion"] for o in cualquiera["ofertas"]} == {"compite"}

    # Solo UB: la #2165 de catlotus dice su número; cardnexus no, y Heliod tiene Secret Lair UB y no UB.
    ub = c.get(f"/api/busquedas/{id_}", params={"version": "ub"}).json()
    assert ub["carta"]["grupo"] == "ub"
    situaciones = {o["tienda"]: o["situacion"] for o in ub["ofertas"]}
    assert situaciones["catlotus.cl"] == "compite"
    assert situaciones["cardnexus.cl"] == "sin_confirmar"

    otra = c.get(f"/api/busquedas/{id_}", params={"version": "sld:214"}).json()
    assert otra["carta"]["impresion"]["numero"] == "214" and otra["editable"]
    # El veredicto va para la versión que se está mirando.
    paytowin = next(o for o in otra["ofertas"] if o["tienda"] == "paytowin.cl")
    c.post(f"/api/busquedas/{id_}/veredictos", json={
        "tienda": "paytowin.cl", "clave": paytowin["clave"], "es_la_impresion": True, "version": "sld:214"})
    with Sesion() as sesion:
        assert [f.numero for f in sesion.query(OfertaImpresion).all()] == ["214"]

    assert c.get(f"/api/busquedas/{id_}", params={"version": "sld:9999"}).status_code == 422
    assert len(llamadas) == 1
