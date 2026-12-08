"""Cuentas: login con Google y qué puede hacer cada uno (`cuentas.md`, 2026-12-06).

Con la base sembrada por el pipeline de `tests/test_api.py` (Defile y Sol Ring en el mazo de
Sheoldred, de Pepe). Pepe es el administrador; Mari y Adriano, amigos. El token de Google se
reemplaza: verificarlo de verdad sale a la red (la firma la comprueba `google-auth`).
"""
import pytest
from fastapi.testclient import TestClient

from src.api import acceso
from src.db.models import Mazo, Persona
from tests.test_api import _sembrar, base, entorno  # noqa: F401  (fixtures)
from tests.test_api_mazos import catalogo  # noqa: F401  (fixture)

CONFIG = acceso.ConfigAuth(proyecto="mtg-prueba", api_key="clave-publica", dominio_auth="mtg-prueba.firebaseapp.com",
                           secreto="s" * 40, administradores=("pepe@ejemplo.cl",))
TOKENS = {"token-de-pepe-0000000000": "pepe@ejemplo.cl", "token-de-mari-0000000000": "mari@ejemplo.cl",
          "token-de-adriano-000000000": "adriano@ejemplo.cl", "token-de-extrano-00000000": "extrano@ejemplo.cl"}


@pytest.fixture
def app(base, entorno, monkeypatch):  # noqa: F811
    from src.api import crear_app

    engine, Sesion, _ = base
    _sembrar(Sesion)
    with Sesion() as sesion:
        for nombre in ("Pepe", "Mari", "Adriano"):
            sesion.add(Persona(nombre=nombre, correo=f"{nombre.lower()}@ejemplo.cl"))
        sesion.commit()

    def verificar(token: str, proyecto: str) -> str:
        assert proyecto == "mtg-prueba"
        if token not in TOKENS:
            raise ValueError("token inválido")
        return TOKENS[token]

    monkeypatch.setattr(acceso, "verificar_token_google", verificar)
    return crear_app(engine=engine, sesiones=Sesion, vigilar=False, web_dist=None, auth=CONFIG)


def _entrar(app, quien: str) -> TestClient:
    cliente = TestClient(app)
    respuesta = cliente.post("/api/sesion", json={"token": next(t for t, c in TOKENS.items() if c.startswith(quien))})
    assert respuesta.status_code == 200, respuesta.text
    return cliente


def test_sin_sesion_la_api_pide_entrar_salvo_el_login(app) -> None:
    cliente = TestClient(app)
    assert cliente.get("/api/carrito").status_code == 401
    assert cliente.get("/api/sesion").status_code == 401
    assert cliente.get("/api/auth/config").json() == {
        "activo": True, "firebase": {"apiKey": "clave-publica", "authDomain": "mtg-prueba.firebaseapp.com",
                                     "projectId": "mtg-prueba"}}


def test_solo_entran_los_correos_registrados(app) -> None:
    cliente = TestClient(app)
    extrano = cliente.post("/api/sesion", json={"token": "token-de-extrano-00000000"})
    falso = cliente.post("/api/sesion", json={"token": "token-que-no-firmo-google"})
    assert extrano.status_code == 403 and "extrano@ejemplo.cl" in extrano.json()["detail"]
    assert falso.status_code == 401
    assert cliente.get("/api/carrito").status_code == 401


def test_la_sesion_dice_quien_es_y_si_es_administrador(app) -> None:
    pepe, mari = _entrar(app, "pepe"), _entrar(app, "mari")
    assert pepe.get("/api/sesion").json() == {"persona": "Pepe", "correo": "pepe@ejemplo.cl", "admin": True,
                                              "viendo_como": False}
    assert mari.get("/api/sesion").json() == {"persona": "Mari", "correo": "mari@ejemplo.cl", "admin": False,
                                              "viendo_como": False}
    mari.delete("/api/sesion")
    assert mari.get("/api/carrito").status_code == 401


def test_una_cookie_alterada_o_vencida_no_sirve(app) -> None:
    valida = acceso.firmar_sesion("mari@ejemplo.cl", CONFIG.secreto, ahora=1_000_000)
    assert acceso.leer_sesion(valida, CONFIG.secreto, ahora=1_000_001) == "mari@ejemplo.cl"
    assert acceso.leer_sesion(valida, CONFIG.secreto, ahora=1_000_000 + acceso.DURACION_SESION + 1) is None
    assert acceso.leer_sesion(valida, "otro" * 10, ahora=1_000_001) is None
    firma = valida.rsplit(".", 1)[1]
    otro_cuerpo = acceso.firmar_sesion("pepe@ejemplo.cl", CONFIG.secreto, ahora=1_000_000).rsplit(".", 1)[0]
    assert acceso.leer_sesion(f"{otro_cuerpo}.{firma}", CONFIG.secreto, ahora=1_000_001) is None   # firma de otra
    cliente = TestClient(app)
    cliente.cookies.set(acceso.COOKIE, f"{otro_cuerpo}.{firma}")
    assert cliente.get("/api/carrito").status_code == 401


def test_un_amigo_no_toca_lo_del_administrador(app) -> None:
    mari = _entrar(app, "mari")
    for metodo, ruta in [("post", "/api/corridas"), ("post", "/api/pase/renovacion"), ("get", "/api/ajustes/tiendas"),
                         ("post", "/api/ajustes/tasa"), ("get", "/api/whatsapp"), ("get", "/api/sondeos"),
                         ("post", "/api/personas"), ("get", "/api/evolucion"),
                         ("get", "/api/catalogo.csv")]:
        respuesta = getattr(mari, metodo)(ruta, **({"json": {}} if metodo == "post" else {}))
        assert respuesta.status_code == 403, (ruta, respuesta.status_code)
    estado = mari.get("/api/estado").json()
    assert estado["flujo"] == {"pase": "ok", "corrida": "ok"} and estado["whatsapp"] == []


def test_el_administrador_lo_hace_todo(app) -> None:
    pepe = _entrar(app, "pepe")
    assert pepe.get("/api/ajustes/tiendas").status_code == 200
    assert pepe.get("/api/evolucion").status_code == 200
    assert {p["nombre"] for p in pepe.get("/api/personas").json()["personas"]} >= {"Pepe", "Mari", "Adriano"}


def test_un_amigo_ve_solo_lo_suyo(app, base) -> None:  # noqa: F811
    _, Sesion, _ = base
    mari = _entrar(app, "mari")
    with Sesion() as sesion:
        id_pepe = sesion.query(Mazo).filter(Mazo.dueno == "Pepe").first().id
    assert mari.get("/api/mazos").json()["mazos"] == []
    assert mari.get(f"/api/mazos/{id_pepe}").status_code == 403
    assert mari.get(f"/api/mazos/{id_pepe}/analisis").status_code == 403
    coleccion = mari.get("/api/coleccion", params={"dueno": "Pepe"}).json()
    assert coleccion["dueno"] == "Mari" and coleccion["duenos"] == ["Mari"] and set(coleccion["resumen"]) <= {"Mari"}
    assert [p["nombre"] for p in mari.get("/api/personas").json()["personas"]] == ["Mari"]
    # El carrito de Pepe (Defile y Sol Ring de su Sheoldred) no es el de Mari.
    sin_mazos = mari.get("/api/carrito").json()
    assert sin_mazos["cartas"] == [] and sin_mazos["cartas_activas"] == 0 and sin_mazos["opciones"]["mazos"] == []
    assert mari.get("/api/compras", params={"persona": "Pepe"}).json()["compras"] == []


def test_un_amigo_importa_su_mazo_a_su_nombre_y_ve_su_carrito(app) -> None:
    mari = _entrar(app, "mari")
    cargado = mari.post("/api/ajustes/mazos", json={"texto": "1 Sol Ring\n1 Defile", "nombre": "Mazo de Mari"})
    assert cargado.status_code == 200, cargado.text
    importado = mari.post(f"/api/ajustes/mazos/{cargado.json()['id']}/importar",
                          json={"secciones": ["mainboard"], "nombre_mazo": "Mazo de Mari", "dueno": "Pepe"})
    assert importado.status_code == 200, importado.text
    # Sin datos de la wishlist común: Pepe también pide Defile y Sol Ring, y eso no se le cuenta a Mari.
    resultado = importado.json()
    assert sorted(resultado["agregadas"]) == ["Defile", "Sol Ring"]
    assert resultado["compartidas"] == [] and resultado["ya_estaban"] == []
    mazos = mari.get("/api/mazos").json()["mazos"]
    assert [(m["nombre"], m["dueno"]) for m in mazos] == [("Mazo de Mari", "Mari")]   # pidió "Pepe": queda suyo
    carrito = mari.get("/api/carrito").json()
    assert {c["carta"] for c in carrito["cartas"]} == {"Defile", "Sol Ring"}
    # Sus filas no nombran el mazo de Pepe ni a Pepe, aunque él también necesita esas cartas.
    assert {c["mazo"] for c in carrito["cartas"]} == {"Mazo de Mari"}
    assert {c["necesitan"] for c in carrito["cartas"]} == {"Mari"}
    assert carrito["opciones"]["mazos"] == ["Mazo de Mari"]
    assert carrito["cartas_activas"] == 2   # las que le faltan a ella, no las de toda la wishlist
    # Y el de Pepe sigue con sus dos cartas.
    pepe = _entrar(app, "pepe")
    assert {c["carta"] for c in pepe.get("/api/carrito").json()["cartas"]} == {"Defile", "Sol Ring"}



def test_un_amigo_que_actualiza_su_mazo_ve_solo_lo_nuevo_en_su_mazo(app, monkeypatch) -> None:
    # Adriano (2026-12-06) volvió a importar y le aparecía que había cartas "ya cargadas": lo de
    # la wishlist común. Al actualizar, un amigo ve lo nuevo en su mazo, por los dos caminos.
    from dataclasses import replace

    from src.api.rutas import mazos as rutas_mazos
    from src.mazos import parsear_texto

    SALTO = chr(10)
    mari = _entrar(app, "mari")
    cargado = mari.post("/api/ajustes/mazos", json={"texto": "1 Sol Ring" + SALTO + "1 Defile", "nombre": "Mazo de Mari"})
    mari.post(f"/api/ajustes/mazos/{cargado.json()['id']}/importar",
              json={"secciones": ["mainboard"], "nombre_mazo": "Mazo de Mari"})
    otra_vez = mari.post("/api/ajustes/mazos", json={"texto": "1 Sol Ring" + SALTO + "1 Defile" + SALTO + "1 Mana Tithe", "nombre": "Mazo de Mari"})
    resultado = mari.post(f"/api/ajustes/mazos/{otra_vez.json()['id']}/importar",
                          json={"secciones": ["mainboard"], "nombre_mazo": "Mazo de Mari"}).json()
    assert resultado["sincronizado"] and resultado["agregadas"] == ["Mana Tithe"]
    assert resultado["ya_estaban"] == [] and resultado["compartidas"] == []

    # "Volver a importar" desde su URL: sale Defile, entra Swords to Plowshares.
    mazo_id = mari.get("/api/mazos").json()["mazos"][0]["id"]
    url = "https://moxfield.com/decks/mazo-de-mari"
    with app.state.cache.sesiones() as sesion:
        from src.db.models import Mazo
        sesion.get(Mazo, mazo_id).fuente_url = url
        sesion.commit()
    descargado = replace(parsear_texto("1 Sol Ring" + SALTO + "1 Mana Tithe" + SALTO + "1 Swords to Plowshares", nombre="Mazo de Mari"), url=url)
    monkeypatch.setattr(rutas_mazos, "descargar_mazo", lambda _url: descargado)
    reimportado = mari.post(f"/api/mazos/{mazo_id}/reimportar")
    assert reimportado.status_code == 200, reimportado.text
    r = reimportado.json()
    assert r["agregadas"] == ["Swords to Plowshares"] and r["salieron"] == ["Defile"]
    assert r["ya_estaban"] == [] and r["compartidas"] == []
    # El administrador sigue viendo la wishlist común.
    pepe = _entrar(app, "pepe")
    r_pepe = pepe.post(f"/api/mazos/{mazo_id}/reimportar").json()
    assert r_pepe["agregadas"] == [] and set(r_pepe["ya_estaban"]) == {"Sol Ring", "Mana Tithe", "Swords to Plowshares"}

def test_un_amigo_compra_a_su_nombre_y_no_anula_lo_ajeno(app, monkeypatch) -> None:
    from src.db import catalogo as db_catalogo

    monkeypatch.setattr(db_catalogo, "sesion_si_hay_catalogo", lambda: None)
    pepe, mari = _entrar(app, "pepe"), _entrar(app, "mari")
    oferta = next(o for o in pepe.get("/api/cartas/Defile/ofertas").json()["ofertas"] if not o["es_benchmark"])
    pedido = {"carta": "Defile", "tienda": oferta["tienda"], "url": oferta["url"], "edicion": oferta["edicion"],
              "idioma": oferta["idioma"], "estado": oferta["estado"], "acabado": oferta["acabado"],
              "precio": oferta["precio"]}
    de_pepe = pepe.post("/api/compras", json={**pedido, "persona": "Pepe"}).json()
    de_mari = mari.post("/api/compras", json={**pedido, "persona": "Pepe"}).json()
    assert de_pepe["persona"] == "Pepe" and de_mari["persona"] == "Mari"   # pidió a nombre de Pepe: queda suya
    assert mari.post(f"/api/compras/{de_pepe['id']}/anular").status_code == 403
    assert [c["persona"] for c in mari.get("/api/compras").json()["compras"]] == ["Mari"]


def test_sin_auth_env_la_app_no_pide_login(base, entorno) -> None:  # noqa: F811
    from src.api import crear_app

    engine, Sesion, _ = base
    _sembrar(Sesion)
    cliente = TestClient(crear_app(engine=engine, sesiones=Sesion, vigilar=False, web_dist=None))
    assert cliente.get("/api/auth/config").json() == {"activo": False}
    assert cliente.get("/api/sesion").json() == {"persona": None, "correo": None, "admin": True, "viendo_como": False}
    assert cliente.get("/api/carrito").status_code == 200


def test_auth_env_incompleto_no_arranca_abierta(tmp_path) -> None:
    ruta = tmp_path / "auth.env"
    ruta.write_text("firebase_proyecto=mtg\nfirebase_api_key=x\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="secreto_sesion"):
        acceso.leer_config(ruta)
    ruta.write_text("firebase_proyecto=mtg\nfirebase_api_key=x\nsecreto_sesion=corto\nadministradores=a@b.cl\n",
                    encoding="utf-8")
    with pytest.raises(RuntimeError, match="32"):
        acceso.leer_config(ruta)


# --- Regresiones de la revisión de seguridad (2026-12-06) -----------------------------------------

def test_un_amigo_no_se_apropia_de_un_mazo_ajeno_por_su_nombre(app, base) -> None:  # noqa: F811
    """B1: `importar_a_wishlist` reusa el mazo que encuentra por nombre (de quien sea) y le cambia el
    dueño con sus copias. Mari pega una lista con el nombre del mazo de Pepe: 409, y sigue de Pepe."""
    _, Sesion, _ = base
    mari = _entrar(app, "mari")
    cargado = mari.post("/api/ajustes/mazos", json={"texto": "1 Sol Ring", "nombre": "x"}).json()
    respuesta = mari.post(f"/api/ajustes/mazos/{cargado['id']}/importar",
                          json={"secciones": ["mainboard"], "nombre_mazo": "Sheoldred, the Apocalypse"})
    assert respuesta.status_code == 409 and "Pepe" not in respuesta.json()["detail"]
    with Sesion() as sesion:
        mazo = sesion.query(Mazo).filter(Mazo.nombre == "Sheoldred, the Apocalypse").one()
        assert mazo.dueno == "Pepe"


def test_el_optimizador_no_comparte_su_resultado_entre_personas(app) -> None:
    """B2: el caché es uno para todos; sin la persona en la clave, Mari recibía el pedido de Pepe."""
    pepe, mari = _entrar(app, "pepe"), _entrar(app, "mari")
    de_pepe = pepe.get("/api/optimizador").json()
    de_mari = mari.get("/api/optimizador").json()
    assert {a["carta"] for a in de_pepe["asignacion"]} == {"Defile", "Sol Ring"}
    assert de_mari["asignacion"] == [] and de_mari["pedidos"] == []
    # Y al revés: si Mari optimiza primero, Pepe sigue recibiendo el suyo.
    assert {a["carta"] for a in pepe.get("/api/optimizador").json()["asignacion"]} == {"Defile", "Sol Ring"}


def test_las_ofertas_de_una_carta_no_nombran_mazos_ajenos(app) -> None:
    """C2: la ruta devolvía el `Mazo` de todos ("Sheoldred, the Apocalypse")."""
    mari, pepe = _entrar(app, "mari"), _entrar(app, "pepe")
    assert mari.get("/api/cartas/Defile/ofertas").json()["mazo"] is None
    assert pepe.get("/api/cartas/Defile/ofertas").json()["mazo"] == "Sheoldred, the Apocalypse"


def test_el_historial_de_busquedas_es_del_administrador(app) -> None:
    """C4: el historial muestra las búsquedas de todos (y del bot); `fact_busqueda` no tiene persona."""
    assert _entrar(app, "mari").get("/api/busquedas/historial").status_code == 403
    assert _entrar(app, "pepe").get("/api/busquedas/historial").status_code == 200


def test_con_login_el_mapa_de_la_api_no_queda_publico(app) -> None:
    """C5: `/docs` y `/openapi.json` quedaban abiertos a internet."""
    cliente = TestClient(app)
    assert cliente.get("/docs").status_code == 404 and cliente.get("/openapi.json").status_code == 404


def test_sin_login_solo_atiende_a_este_pc(base, entorno) -> None:  # noqa: F811
    """C1: sin `auth.env` la app entra como administrador; lo que llega por Tailscale Funnel (un proxy:
    `X-Forwarded-For`, otro `Host`) se rechaza en vez de dar acceso de administrador a internet."""
    from src.api import crear_app

    engine, Sesion, _ = base
    _sembrar(Sesion)
    cliente = TestClient(crear_app(engine=engine, sesiones=Sesion, vigilar=False, web_dist=None))
    assert cliente.get("/api/carrito").status_code == 200
    assert cliente.get("/api/carrito", headers={"X-Forwarded-For": "200.1.2.3"}).status_code == 403
    assert cliente.get("/api/carrito", headers={"Host": "mi-pc.tail1234.ts.net"}).status_code == 403
    assert cliente.post("/api/corridas", json={}, headers={"X-Forwarded-For": "200.1.2.3"}).status_code == 403


def test_quitar_el_correo_corta_el_acceso_al_instante(app, base) -> None:  # noqa: F811
    """C6: el middleware busca la persona en cada pedido: sin correo, la cookie que tenía ya no sirve."""
    from src.db.personas import quitar_correo

    _, Sesion, _ = base
    mari = _entrar(app, "mari")
    assert mari.get("/api/carrito").status_code == 200
    with Sesion() as sesion:
        assert quitar_correo(sesion, "Mari") is True
    assert mari.get("/api/carrito").status_code == 401


def test_un_token_que_no_es_de_google_no_entra(monkeypatch) -> None:
    """El acceso es "con Google": un token de Firebase de otro proveedor (correo y clave) no sirve."""
    import google.oauth2.id_token as id_token

    datos = {"email": "mari@ejemplo.cl", "email_verified": True, "firebase": {"sign_in_provider": "password"}}
    monkeypatch.setattr(id_token, "verify_firebase_token", lambda *a, **k: datos)
    with pytest.raises(ValueError, match="Google"):
        acceso.verificar_token_google("token", "mtg-prueba")
    datos["firebase"]["sign_in_provider"] = "google.com"
    assert acceso.verificar_token_google("token", "mtg-prueba") == "mari@ejemplo.cl"


def test_los_certificados_de_google_se_bajan_una_vez_por_hora() -> None:
    """El primer login real (2026-12-06) dio un 500: el caché de los certificados, hecho sobrescribiendo
    `get` y `request` de la sesión de `requests`, se llamaba a sí mismo en bucle (RecursionError). Las
    pruebas reemplazaban la verificación entera y no lo veían: esta ejercita el transporte de verdad."""
    from google.auth.transport import requests as transporte

    pedidos = []

    class Respuesta:
        status = 200
        headers: dict = {}
        data = b"{}"

    def interno(url, method="GET", **kwargs):
        pedidos.append((method, url))
        return Respuesta()

    t = acceso.TransporteConCache(interno)
    url = "https://www.googleapis.com/robot/v1/metadata/x509/securetoken@system.gserviceaccount.com"
    assert t(url, method="GET") is t(url, method="GET")
    assert pedidos == [("GET", url)]
    # El transporte real de google-auth se puede envolver y llamar sin recursión (sin red: se reemplaza su sesión).
    real = transporte.Request()
    llamados = []
    real.session.request = lambda method, url, **kw: llamados.append(url) or type(
        "R", (), {"status_code": 200, "headers": {}, "content": b"{}"})()
    acceso.TransporteConCache(real)(url, method="GET")
    assert llamados == [url]


def test_la_verificacion_tolera_unos_segundos_de_diferencia_de_reloj(monkeypatch) -> None:
    """Primer login real (2026-12-06): "Token used too early, 1796590847 < 1796590848". El token de
    Google venía 1 s adelantado respecto del reloj del PC; se admite una diferencia de reloj."""
    import google.oauth2.id_token as id_token

    recibido = {}

    def verificar(token, transporte, audience=None, clock_skew_in_seconds=0):
        recibido["tolerancia"] = clock_skew_in_seconds
        return {"email": "pepe@ejemplo.cl", "email_verified": True, "firebase": {"sign_in_provider": "google.com"}}

    monkeypatch.setattr(id_token, "verify_firebase_token", verificar)
    assert acceso.verificar_token_google("token", "mtg-prueba") == "pepe@ejemplo.cl"
    assert recibido["tolerancia"] >= 10


def test_el_login_de_google_corre_en_el_dominio_de_la_app(app, monkeypatch) -> None:
    """El primer login de Mari en su iPhone (2026-12-06) se quedó en la entrada: "missing initial state".
    Con `authDomain` en `<proyecto>.firebaseapp.com`, Safari y los navegadores de Telegram aíslan su
    almacenamiento. Desde fuera del PC el `authDomain` es el dominio de la app, que reenvía `/__/auth/`
    (y solo eso) a Firebase."""
    import httpx

    cliente = TestClient(app)
    local = cliente.get("/api/auth/config").json()["firebase"]["authDomain"]
    publico = cliente.get("/api/auth/config", headers={"Host": "mi-pc.tail000000.ts.net",
                                                       "X-Forwarded-For": "200.1.2.3"}).json()
    assert local == "mtg-prueba.firebaseapp.com" and publico["firebase"]["authDomain"] == "mi-pc.tail000000.ts.net"
    con_puerto = cliente.get("/api/auth/config", headers={"Host": "Mi-PC.Tail000000.ts.net:443",
                                                          "X-Forwarded-For": "200.1.2.3"}).json()
    assert con_puerto["firebase"]["authDomain"] == "mi-pc.tail000000.ts.net"   # Google compara letra por letra

    pedidos = []

    def get(url, params=None, **kw):
        pedidos.append((url, params))
        return httpx.Response(200, content=b"<html>manejador</html>", headers={"content-type": "text/html", "set-cookie": "x=1"})

    monkeypatch.setattr(httpx, "get", get)
    manejador = cliente.get("/__/auth/handler", params={"apiKey": "k", "authType": "signInViaRedirect"})
    assert manejador.status_code == 200 and manejador.text == "<html>manejador</html>"
    assert "set-cookie" not in manejador.headers   # no se reenvían cookies de Firebase
    assert pedidos == [("https://mtg-prueba.firebaseapp.com/__/auth/handler", {"apiKey": "k", "authType": "signInViaRedirect"})]
    assert cliente.get("/__/firebase/init.json").status_code == 200
    # No es un proxy abierto.
    assert cliente.get("/__/otra/cosa").status_code == 404
    assert cliente.get("/__/auth/../../secreto").status_code == 404


def test_las_busquedas_de_amigos_hacen_fila_y_la_misma_carta_se_comparte(app, monkeypatch) -> None:
    # 2026-12-06: con varios amigos, buscar ya no responde 409 si hay otra en curso. Una búsqueda
    # igual a la que va camino a las tiendas se suma a esa; cada amigo, una a la vez.
    import threading
    import time

    import src.busqueda as busqueda
    from tests.test_api_busqueda import EXTRACCION, _dwight

    soltar, preguntas = threading.Event(), []

    def extraer_lento(carta, tiendas, tasa):
        if not all('cardkingdom' in u for u in tiendas):
            preguntas.append(len(tiendas))
        soltar.wait(5)
        return EXTRACCION

    monkeypatch.setattr(busqueda, "resolver_carta",
                        lambda nombre: _dwight() if "dwight" in nombre.lower() else busqueda.CartaResuelta(nombre))
    monkeypatch.setattr(busqueda, "extraer", extraer_lento)
    mari, adriano = _entrar(app, "mari"), _entrar(app, "adriano")
    try:
        de_mari = mari.post("/api/busquedas", json={"nombre": "Dwight Schrute, Hay King"}).json()
        de_adriano = adriano.post("/api/busquedas", json={"nombre": "dwight schrute"}).json()
        assert de_adriano["id"] == de_mari["id"] and de_adriano["unida"]
        assert mari.post("/api/busquedas", json={"nombre": "Sol Ring"}).status_code == 429
        # Quien se sumó también la tiene en curso: cuenta para su tope.
        assert adriano.post("/api/busquedas", json={"nombre": "Sol Ring"}).status_code == 429
    finally:
        soltar.set()
    limite = time.monotonic() + 10
    while (datos := mari.get(f"/api/busquedas/{de_mari['id']}").json())["estado"] != "lista":
        assert time.monotonic() < limite
        time.sleep(0.05)
    assert datos["tiendas_en_memoria"] == 0 and datos["consultada"]
    assert datos["pedido"] is None   # lo que escribió quien buscó no se le muestra a un amigo
    assert len(preguntas) == 1   # una sola salida a las tiendas para los dos (sin Card Kingdom)

    # Un amigo no puede saltarse la memoria: `actualizar` es del administrador.
    otra = adriano.post("/api/busquedas", json={"nombre": "Dwight Schrute, Hay King", "actualizar": True}).json()
    limite = time.monotonic() + 10
    while (datos := adriano.get(f"/api/busquedas/{otra['id']}").json())["estado"] != "lista":
        assert time.monotonic() < limite
        time.sleep(0.05)
    assert datos["tiendas_en_memoria"] == preguntas[0] and len(preguntas) == 1


def test_el_administrador_ve_la_app_como_la_ve_otra_persona(app, base) -> None:  # noqa: F811
    """«Ver como» (2026-12-07): el administrador usa la app como Mari (sus mazos, sin permisos de
    administrador) y vuelve cuando quiere. Lo mismo consigo mismo: Pepe sin ser administrador."""
    _, Sesion, _ = base
    with Sesion() as sesion:
        id_pepe = sesion.query(Mazo).filter(Mazo.dueno == "Pepe").first().id
    pepe = _entrar(app, "pepe")
    vista = pepe.post("/api/sesion/ver-como", json={"persona": "Mari"})
    assert vista.status_code == 200 and vista.json()["viendo_como"] is True
    assert pepe.get("/api/sesion").json() == {"persona": "Mari", "correo": "pepe@ejemplo.cl", "admin": False,
                                              "viendo_como": True}
    # Exactamente lo de Mari: nada de administrador y nada ajeno.
    assert pepe.get("/api/ajustes/tiendas").status_code == 403
    assert pepe.post("/api/corridas", json={}).status_code == 403
    assert pepe.get(f"/api/mazos/{id_pepe}").status_code in (403, 404)
    assert [p["nombre"] for p in pepe.get("/api/personas").json()["personas"]] == ["Mari"]
    # Puede cambiar de persona sin volver, y verse a sí mismo sin permisos.
    assert pepe.post("/api/sesion/ver-como", json={"persona": "Pepe"}).status_code == 200
    assert pepe.get("/api/sesion").json()["admin"] is False
    assert pepe.get(f"/api/mazos/{id_pepe}").status_code == 200
    assert pepe.get("/api/evolucion").status_code == 403
    # Volver.
    pepe.delete("/api/sesion/ver-como")
    assert pepe.get("/api/sesion").json()["admin"] is True
    assert pepe.get("/api/ajustes/tiendas").status_code == 200


def test_ver_como_es_solo_del_administrador(app) -> None:
    mari = _entrar(app, "mari")
    assert mari.post("/api/sesion/ver-como", json={"persona": "Adriano"}).status_code == 403
    # Una cookie puesta a mano no le sirve a quien no es administrador.
    mari.cookies.set(acceso.COOKIE_VER_COMO, "Adriano")
    assert mari.get("/api/sesion").json()["persona"] == "Mari"
    assert [p["nombre"] for p in mari.get("/api/personas").json()["personas"]] == ["Mari"]
    pepe = _entrar(app, "pepe")
    assert pepe.post("/api/sesion/ver-como", json={"persona": "Nadie"}).status_code == 404
    # Salir también termina la vista.
    pepe.post("/api/sesion/ver-como", json={"persona": "Mari"})
    pepe.delete("/api/sesion")
    assert acceso.COOKIE_VER_COMO not in pepe.cookies
    # Entrar de nuevo tampoco hereda una vista que haya sobrevivido (el navegador restaura cookies).
    pepe.post("/api/sesion/ver-como", json={"persona": "Mari"})
    entrada = pepe.post("/api/sesion", json={"token": "token-de-pepe-0000000000"})
    assert any(c.startswith(f"{acceso.COOKIE_VER_COMO}=") and "Max-Age=0" in c
               for c in entrada.headers.get_list("set-cookie"))
    assert pepe.get("/api/sesion").json()["admin"] is True


def test_es_persona_sin_leer_las_tablas_enteras(base) -> None:  # noqa: F811
    from src.db.personas import es_persona, listar_personas

    _, Sesion, _ = base
    _sembrar(Sesion)
    with Sesion() as sesion:
        sesion.add(Persona(nombre="Adriano", correo=None))
        sesion.commit()
        for p in listar_personas(sesion):
            assert es_persona(sesion, p["nombre"]), p
        assert not es_persona(sesion, "Nadie")


def test_ver_como_funciona_sin_login_en_este_pc(base, entorno) -> None:  # noqa: F811
    """Sin `auth.env` (la app solo en este PC) el administrador local también puede ver como otra persona."""
    from src.api import crear_app

    engine, Sesion, _ = base
    _sembrar(Sesion)
    with Sesion() as sesion:
        sesion.add(Persona(nombre="Adrián", correo=None))
        sesion.commit()
    cliente = TestClient(crear_app(engine=engine, sesiones=Sesion, vigilar=False, web_dist=None))
    assert cliente.post("/api/sesion/ver-como", json={"persona": "Adrián"}).status_code == 200
    assert cliente.get("/api/sesion").json() == {"persona": "Adrián", "correo": None, "admin": False,
                                                 "viendo_como": True}
    assert cliente.get("/api/ajustes/tiendas").status_code == 403
    cliente.delete("/api/sesion/ver-como")
    assert cliente.get("/api/sesion").json()["admin"] is True


def _mazo_de_mari(app, extra: str = "") -> tuple:
    mari = _entrar(app, "mari")
    texto = "1 Sol Ring\n1 Defile\n1 Swamp" + (f"\n1 {extra}" if extra else "")
    cargado = mari.post("/api/ajustes/mazos", json={"texto": texto, "nombre": "Mazo de Mari"})
    mari.post(f"/api/ajustes/mazos/{cargado.json()['id']}/importar",
              json={"secciones": ["mainboard"], "nombre_mazo": "Mazo de Mari"})
    return mari, mari.get("/api/mazos").json()["mazos"][0]["id"]


def test_un_amigo_pausa_y_borra_su_mazo_desde_mazos(app, base) -> None:  # noqa: F811
    """Pedido del usuario (2026-12-07): un amigo no entra a *Ajustes*, así que pausar y borrar su
    mazo tienen que estar en *Mazos*. Solo los suyos."""
    _, Sesion, _ = base
    mari, id_mari = _mazo_de_mari(app)
    with Sesion() as sesion:
        id_pepe = sesion.query(Mazo).filter(Mazo.dueno == "Pepe").first().id
    assert mari.patch(f"/api/mazos/{id_pepe}", json={"activo": False}).status_code == 403
    assert mari.delete(f"/api/mazos/{id_pepe}").status_code == 403
    # Cambiar el comandante (2026-12-07), ni siquiera la vista previa.
    assert mari.post(f"/api/mazos/{id_pepe}/comandante", json={"comandantes": ["Sol Ring"]}).status_code == 403
    # Pausado: sus cartas salen de su carrito, sin borrar el mazo.
    assert mari.patch(f"/api/mazos/{id_mari}", json={"activo": False}).json()["activo"] is False
    assert mari.get("/api/carrito").json()["cartas"] == []
    assert mari.get("/api/mazos").json()["mazos"][0]["activo"] is False
    mari.patch(f"/api/mazos/{id_mari}", json={"activo": True})
    assert {c["carta"] for c in mari.get("/api/carrito").json()["cartas"]} == {"Defile", "Sol Ring"}
    # Borrado: la respuesta no cuenta qué deja de seguirse para todos.
    borrado = mari.delete(f"/api/mazos/{id_mari}")
    assert borrado.status_code == 200 and borrado.json() == {"mazo": "Mazo de Mari"}
    assert mari.get("/api/mazos").json()["mazos"] == []
    assert mari.get(f"/api/mazos/{id_mari}").status_code == 404
    # El de Pepe sigue entero.
    assert _entrar(app, "pepe").get(f"/api/mazos/{id_pepe}").status_code == 200


def test_un_amigo_marca_ya_la_tengo_desde_su_mazo(app, base) -> None:  # noqa: F811
    _, Sesion, _ = base
    mari, id_mari = _mazo_de_mari(app)
    with Sesion() as sesion:
        id_pepe = sesion.query(Mazo).filter(Mazo.dueno == "Pepe").first().id
    assert mari.put(f"/api/mazos/{id_pepe}/coleccion", json={"carta": "Sol Ring", "la_tiene": True}).status_code == 403
    marcado = mari.put(f"/api/mazos/{id_mari}/coleccion", json={"carta": "Sol Ring", "la_tiene": True})
    assert marcado.status_code == 200 and marcado.json()["cambio"] is True
    filas = {e["carta_nombre"]: e for e in mari.get(f"/api/mazos/{id_mari}").json()["entradas"]}
    assert filas["Sol Ring"]["la_tiene"] and filas["Sol Ring"]["marcada"]
    assert not filas["Defile"]["la_tiene"] and not filas["Defile"]["marcada"]
    # Ya no le falta a Mari; a Pepe le sigue faltando (la marca es de ella).
    assert {c["carta"] for c in mari.get("/api/carrito").json()["cartas"]} == {"Defile"}
    pepe = _entrar(app, "pepe")
    assert "Sol Ring" in {c["carta"] for c in pepe.get("/api/carrito").json()["cartas"]}
    # Solo cartas del mazo, y no las básicas.
    assert mari.put(f"/api/mazos/{id_mari}/coleccion", json={"carta": "Black Lotus", "la_tiene": True}).status_code == 404
    assert mari.put(f"/api/mazos/{id_mari}/coleccion", json={"carta": "Swamp", "la_tiene": True}).status_code == 422
    # Y se deshace.
    mari.put(f"/api/mazos/{id_mari}/coleccion", json={"carta": "Sol Ring", "la_tiene": False})
    assert {c["carta"] for c in mari.get("/api/carrito").json()["cartas"]} == {"Defile", "Sol Ring"}


def _wishlist(Sesion, carta: str):
    from src.db.models import Wishlist
    with Sesion() as sesion:
        fila = sesion.query(Wishlist).filter(Wishlist.carta_nombre == carta).one()
        return fila.activa, fila.apagada_por_mazo


def _cartas_de_otros_mazos(Sesion, mazo_id: int) -> set:
    from src.db.models import MazoCarta
    with Sesion() as sesion:
        return {f.carta_nombre for f in sesion.query(MazoCarta).filter(MazoCarta.mazo_id != mazo_id)}


def test_borrar_un_mazo_y_volver_a_importarlo_reactiva_sus_cartas(app, base) -> None:  # noqa: F811
    """Revisión del 2026-12-07 (B1) y decisión del usuario: borrar un mazo apaga para todos las
    cartas que ningún otro mazo pide, pero volver a importarlo las reactiva solas. Antes quedaban
    apagadas en silencio y Mari no veía por qué su mazo nuevo no se buscaba."""
    _, Sesion, _ = base
    mari, id_mari = _mazo_de_mari(app, extra="Brainstorm")
    assert "Brainstorm" not in _cartas_de_otros_mazos(Sesion, id_mari)
    assert "Sol Ring" in _cartas_de_otros_mazos(Sesion, id_mari)
    mari.delete(f"/api/mazos/{id_mari}")
    assert _wishlist(Sesion, "Brainstorm") == (False, True)
    # Lo que pide otro mazo sigue buscándose: el Sol Ring de Pepe no sale de su carrito.
    assert _wishlist(Sesion, "Sol Ring") == (True, False)
    assert "Sol Ring" in {c["carta"] for c in _entrar(app, "pepe").get("/api/carrito").json()["cartas"]}
    _mazo_de_mari(app, extra="Brainstorm")
    assert _wishlist(Sesion, "Brainstorm") == (True, False)
    from src.db.wishlist import obtener_wishlist_activa
    with Sesion() as sesion:
        assert "Brainstorm" in obtener_wishlist_activa(sesion)


def test_lo_apagado_a_mano_igual_se_busca_si_un_mazo_lo_pide(app, base) -> None:  # noqa: F811
    """Decisión del usuario (2026-12-07): el interruptor no decide por los mazos de nadie. Si el
    administrador apagó una carta suelta y después Mari la trae en su mazo, se busca para ella;
    el interruptor queda como estaba (vuelve a contar solo si la carta se queda sin mazos)."""
    from src.db.wishlist import desactivar_carta, obtener_wishlist_activa
    _, Sesion, _ = base
    mari, id_mari = _mazo_de_mari(app, extra="Brainstorm")
    mari.delete(f"/api/mazos/{id_mari}")
    with Sesion() as sesion:
        desactivar_carta(sesion, "Brainstorm")
        assert "Brainstorm" not in obtener_wishlist_activa(sesion)
    assert _wishlist(Sesion, "Brainstorm") == (False, False)
    _mazo_de_mari(app, extra="Brainstorm")
    assert _wishlist(Sesion, "Brainstorm") == (False, False)
    with Sesion() as sesion:
        assert "Brainstorm" in obtener_wishlist_activa(sesion)


def test_un_amigo_no_borra_un_mazo_que_no_existe(app, base) -> None:  # noqa: F811
    mari, _ = _mazo_de_mari(app)
    assert mari.delete("/api/mazos/999999").status_code == 404
    assert mari.patch("/api/mazos/999999", json={"activo": False}).status_code == 404
    assert mari.put("/api/mazos/999999/coleccion", json={"carta": "Sol Ring", "la_tiene": True}).status_code == 404


def test_borrar_un_mazo_no_toca_la_coleccion(app, base) -> None:  # noqa: F811
    from src.db.coleccion import agregar_copia
    from src.db.models import Copia
    _, Sesion, _ = base
    mari, id_mari = _mazo_de_mari(app)
    copia = {"scryfall_id": "sol-ring-c21", "carta_nombre": "Sol Ring", "set_code": "C21", "numero": "263",
             "acabado": "normal", "idioma": "en", "estado": "near_mint", "proxy": False, "firmada": False,
             "alterada": False, "mal_impresa": False, "cantidad": 1}
    with Sesion() as sesion:
        agregar_copia(sesion, "Mari", copia)
    mari.delete(f"/api/mazos/{id_mari}")
    with Sesion() as sesion:
        assert sesion.query(Copia).filter(Copia.dueno == "Mari", Copia.carta_nombre == "Sol Ring").count() == 1


def test_deshacer_solo_se_ofrece_si_la_marca_es_lo_unico(app, base) -> None:  # noqa: F811
    """C1 de la revisión: con una copia además de la marca, "deshacer" no le quitaba la carta y
    respondía 422. `marcada` solo es verdadera si la marca es lo único."""
    from src.db.coleccion import agregar_copia
    _, Sesion, _ = base
    mari, id_mari = _mazo_de_mari(app)
    mari.put(f"/api/mazos/{id_mari}/coleccion", json={"carta": "Sol Ring", "la_tiene": True})
    copia = {"scryfall_id": "sol-ring-c21", "carta_nombre": "Sol Ring", "set_code": "C21", "numero": "263",
             "acabado": "normal", "idioma": "en", "estado": "near_mint", "proxy": False, "firmada": False,
             "alterada": False, "mal_impresa": False, "cantidad": 1}
    with Sesion() as sesion:
        agregar_copia(sesion, "Mari", copia)
    fila = {e["carta_nombre"]: e for e in mari.get(f"/api/mazos/{id_mari}").json()["entradas"]}["Sol Ring"]
    assert fila["la_tiene"] and not fila["marcada"]


def test_el_interruptor_a_mano_limpia_la_marca_y_otro_mazo_tambien_reactiva(app, base) -> None:  # noqa: F811
    """Lo que promete `catalogo.md`: cualquier interruptor a mano limpia `apagada_por_mazo`, y la
    reactivación no es solo del mismo mazo: cualquier mazo que traiga la carta la enciende."""
    from src.db.wishlist import aplicar_cambios_activa
    _, Sesion, _ = base
    mari, id_mari = _mazo_de_mari(app, extra="Brainstorm")
    mari.delete(f"/api/mazos/{id_mari}")
    assert _wishlist(Sesion, "Brainstorm") == (False, True)
    with Sesion() as sesion:
        aplicar_cambios_activa(sesion, {0: {"activa": True}}, [{"carta_nombre": "Brainstorm"}])
    assert _wishlist(Sesion, "Brainstorm") == (True, False)

    mari, id_mari = _mazo_de_mari(app, extra="Brainstorm")
    mari.delete(f"/api/mazos/{id_mari}")
    adriano = _entrar(app, "adriano")
    cargado = adriano.post("/api/ajustes/mazos", json={"texto": "1 Brainstorm", "nombre": "Mazo de Adriano"})
    adriano.post(f"/api/ajustes/mazos/{cargado.json()['id']}/importar",
                 json={"secciones": ["mainboard"], "nombre_mazo": "Mazo de Adriano"})
    assert _wishlist(Sesion, "Brainstorm") == (True, False)


def test_un_mazo_publico_lo_abre_cualquiera_sin_poder_cambiarlo(app, base) -> None:  # noqa: F811
    """Fase 4 (2026-12-08): el dueño comparte su mazo; otro que entró a la app lo abre (solo lectura)
    y lo ve medido con SU colección, sin la fuente ni los otros mazos del dueño."""
    _, Sesion, _ = base
    mari, id_mari = _mazo_de_mari(app)
    adriano = _entrar(app, "adriano")
    # Privado: ni abrirlo, ni su análisis, ni encontrarlo.
    assert adriano.get(f"/api/mazos/{id_mari}").status_code == 403
    assert adriano.get(f"/api/mazos/{id_mari}/analisis").status_code == 403
    assert adriano.get("/api/mazos/publicos").json()["mazos"] == []
    # Solo su dueño lo comparte.
    assert adriano.put(f"/api/mazos/{id_mari}/publico", json={"publico": True}).status_code == 403
    with Sesion() as sesion:
        mazo = sesion.get(Mazo, id_mari)
        mazo.fuente_url = "https://moxfield.com/decks/privado-de-mari"
        sesion.commit()
    assert mari.put(f"/api/mazos/{id_mari}/publico", json={"publico": True}).json()["publico"] is True
    # Mari marcó Sol Ring como suya: a Adriano le sigue faltando (se mide con lo de él).
    mari.put(f"/api/mazos/{id_mari}/coleccion", json={"carta": "Sol Ring", "la_tiene": True})
    publicos = adriano.get("/api/mazos/publicos").json()["mazos"]
    assert [(m["nombre"], m["dueno"], m["faltan"], m["fuente_url"]) for m in publicos] == [("Mazo de Mari", "Mari", 2, None)]
    visto = adriano.get(f"/api/mazos/{id_mari}").json()
    assert visto["propio"] is False and visto["publico"] is True and visto["fuente_url"] is None
    assert {e["carta_nombre"]: e["la_tiene"] for e in visto["entradas"]}["Sol Ring"] is False
    assert visto["faltan"] == 2
    # Sin pesos ni dónde comprarlo (2026-12-08): se comparte para mostrarlo, no para cotizarlo.
    assert visto["costo"] is None
    assert all(e["precio_clp"] is None and e["tienda"] is None for e in visto["entradas"])
    # Sin poder cambiarlo.
    assert adriano.patch(f"/api/mazos/{id_mari}", json={"activo": False}).status_code == 403
    assert adriano.delete(f"/api/mazos/{id_mari}").status_code == 403
    assert adriano.put(f"/api/mazos/{id_mari}/coleccion", json={"carta": "Defile", "la_tiene": True}).status_code == 403
    # Su dueña lo sigue viendo como suyo, con su colección y su fuente; y no le sale en «Públicos».
    propio = mari.get(f"/api/mazos/{id_mari}").json()
    assert propio["propio"] is True and propio["faltan"] == 1 and propio["fuente_url"]
    assert propio["costo"] is not None
    assert mari.get("/api/mazos/publicos").json()["mazos"] == []
    # Deja de compartirlo: se cierra al instante.
    mari.put(f"/api/mazos/{id_mari}/publico", json={"publico": False})
    assert adriano.get(f"/api/mazos/{id_mari}").status_code == 403
    assert visto["armado"] is None and visto["activo"] is True
    assert all(e["otros_mazos"] == [] and e["otra_impresion_en"] == [] for e in visto["entradas"])
    # Sin cuenta, nunca.
    from fastapi.testclient import TestClient
    mari.put(f"/api/mazos/{id_mari}/publico", json={"publico": True})
    assert TestClient(app).get(f"/api/mazos/{id_mari}").status_code == 401


def test_el_analisis_de_un_mazo_ajeno_no_usa_la_fuente_del_dueno(app, base, catalogo, monkeypatch) -> None:  # noqa: F811
    """revisor-reglas (2026-12-08): consultar Commander Salt importa el mazo en su sitio desde la URL
    del dueño. Quien mira un mazo público ajeno solo recibe lo ya guardado, sin la URL ni el enlace."""
    from src import commander_salt
    from src.api.rutas import mazos as rutas_mazos

    _, Sesion, _ = base
    mari, id_mari = _mazo_de_mari(app)
    with Sesion() as sesion:
        mazo = sesion.get(Mazo, id_mari)
        mazo.fuente_url = "https://moxfield.com/decks/privado-de-mari"
        sesion.commit()
    mari.put(f"/api/mazos/{id_mari}/publico", json={"publico": True})
    consultas = []
    guardado = {"bracket": 2, "bracket_continuo": 2.1, "poder": 3, "salt": 1, "arquetipo": None, "categoria": None,
                "resena": None, "criterios": [], "razones": [], "subirlo": [], "bajarlo": [], "combos": [],
                "enlace": "https://commandersalt.com/details/deck/123", "comandante": None}
    monkeypatch.setattr(commander_salt, "consultar_mazo", lambda url, clave, ahora=None: consultas.append(url) or guardado)
    monkeypatch.setattr(commander_salt, "mazo_en_cache", lambda url, clave: guardado)
    monkeypatch.setattr(rutas_mazos.spellbook, "consultar", lambda *a, **k: None)
    respuesta = _entrar(app, "adriano").get(f"/api/mazos/{id_mari}/analisis")
    assert respuesta.status_code == 200, respuesta.text
    fuentes = respuesta.json()["fuentes"]
    assert consultas == []
    assert fuentes["moxfield"]["url"] is None
    assert "enlace" not in fuentes["commander_salt"]


def test_copiar_un_mazo_compartido_a_los_propios(app, base) -> None:  # noqa: F811
    """2026-12-08: quien mira un mazo compartido se lleva una copia para armar su versión: a su
    nombre, privada, sin la fuente del original y medida con su colección."""
    _, Sesion, _ = base
    mari, id_mari = _mazo_de_mari(app)
    adriano = _entrar(app, "adriano")
    assert adriano.post(f"/api/mazos/{id_mari}/copiar").status_code == 403   # privado: ni copiarlo
    with Sesion() as sesion:
        sesion.get(Mazo, id_mari).fuente_url = "https://moxfield.com/decks/privado-de-mari"
        sesion.commit()
    mari.put(f"/api/mazos/{id_mari}/publico", json={"publico": True})
    copia = adriano.post(f"/api/mazos/{id_mari}/copiar").json()
    assert copia["nombre"] == "Mazo de Mari (de Mari)"
    vista = adriano.get(f"/api/mazos/{copia['id']}").json()
    original = mari.get(f"/api/mazos/{id_mari}").json()
    assert vista["propio"] is True and vista["dueno"] == "Adriano" and vista["publico"] is False
    assert vista["fuente_url"] is None and vista["costo"] is not None
    assert sorted((e["seccion"], e["carta_nombre"], e["cantidad"]) for e in vista["entradas"]) == sorted(
        (e["seccion"], e["carta_nombre"], e["cantidad"]) for e in original["entradas"])
    # Otra vez: otro nombre, no se mezcla con la primera copia.
    assert adriano.post(f"/api/mazos/{id_mari}/copiar").json()["nombre"] == "Mazo de Mari (de Mari) 2"
    # El original no cambió de dueño ni de cartas.
    assert mari.get(f"/api/mazos/{id_mari}").json()["entradas"] == original["entradas"]


def test_yo_la_tengo_solo_si_el_dueno_lo_pide(app, base, monkeypatch) -> None:  # noqa: F811
    """2026-12-08: quien mira un mazo compartido ve cuáles de las cartas que le faltan al dueño tiene
    él, para ofrecérselas; solo si el dueño lo pidió, y solo esas (no todo lo que le falta)."""
    from src.db import catalogo as db_catalogo
    from src.db.wishlist import marcar_en_coleccion

    monkeypatch.setattr(db_catalogo, "sesion_si_hay_catalogo", lambda: None)
    _, Sesion, _ = base
    mari, id_mari = _mazo_de_mari(app)
    adriano = _entrar(app, "adriano")
    with Sesion() as sesion:
        marcar_en_coleccion(sesion, "Adriano", "Sol Ring", True)
    mari.put(f"/api/mazos/{id_mari}/publico", json={"publico": True})
    visto = adriano.get(f"/api/mazos/{id_mari}").json()
    assert visto["puedes_ofrecer"] == [] and visto["pide_ofertas"] is False
    assert adriano.post(f"/api/mazos/{id_mari}/propuestas", json={"tipo": "tengo", "pon": "Sol Ring"}).status_code == 403

    assert mari.put(f"/api/mazos/{id_mari}/publico", json={"publico": True, "pide_ofertas": True}).json()["pide_ofertas"]
    assert adriano.get(f"/api/mazos/{id_mari}").json()["puedes_ofrecer"] == ["Sol Ring"]   # Defile no: no la tiene
    oferta = adriano.post(f"/api/mazos/{id_mari}/propuestas",
                          json={"tipo": "tengo", "pon": "Sol Ring", "nota": "te la presto"})
    assert oferta.status_code == 200 and oferta.json()["estado"] == "pendiente"
    assert adriano.post(f"/api/mazos/{id_mari}/propuestas", json={"tipo": "tengo", "pon": "Sol Ring"}).status_code == 422
    assert adriano.post(f"/api/mazos/{id_mari}/propuestas", json={"tipo": "tengo", "pon": "Defile"}).status_code == 422
    # Mari la ve en su mazo y en la tarjeta; Adriano no puede responder por ella.
    assert [(p["autor"], p["pon"], p["nota"]) for p in mari.get(f"/api/mazos/{id_mari}").json()["propuestas"]] == [
        ("Adriano", "Sol Ring", "te la presto")]
    assert mari.get("/api/mazos").json()["mazos"][0]["propuestas_pendientes"] == 1
    pid = oferta.json()["id"]
    assert adriano.put(f"/api/mazos/{id_mari}/propuestas/{pid}", json={"estado": "aceptada"}).status_code == 403
    assert mari.put(f"/api/mazos/{id_mari}/propuestas/{pid}", json={"estado": "aceptada"}).json()["estado"] == "aceptada"
    assert adriano.get(f"/api/mazos/{id_mari}").json()["propuestas"][0]["estado"] == "aceptada"
    # Dejar de compartirlo apaga también el «yo la tengo».
    assert mari.put(f"/api/mazos/{id_mari}/publico", json={"publico": False}).json()["pide_ofertas"] is False


def test_sugerir_un_cambio_y_aceptarlo_lo_aplica(app, base, tmp_path, monkeypatch) -> None:  # noqa: F811
    """2026-12-08: el amigo propone «saca esta, pon esta»; se valida que la carta exista, sea legal
    y calce con la identidad; el dueño la acepta y el mazo cambia (y lo que se busca para él)."""
    from sqlalchemy import create_engine, select
    from sqlalchemy.orm import Session as SesionCatalogo

    from src.db import catalogo as db_catalogo
    from src.db.modelos_catalogo import CartaOracle
    from src.db.models import MazoCarta, MazoEntrada, Wishlist

    motor = create_engine(f"sqlite:///{(tmp_path / 'catalogo.db').as_posix()}")
    db_catalogo.asegurar_esquema(motor)
    with SesionCatalogo(motor) as s:
        for oid, nombre, identidad, legal in [("t", "Tergrid, God of Fright // Tergrid's Lantern", "B", "legal"),
                                              ("d", "Dark Ritual", "B", "legal"), ("b", "Lightning Bolt", "R", "legal"),
                                              ("l", "Black Lotus", "", "banned"), ("s", "Sol Ring", "", "legal")]:
            s.add(CartaOracle(oracle_id=oid, nombre=nombre, layout="modal_dfc" if oid == "t" else "normal",
                              identidad_color=identidad, legal_commander=legal))
        s.commit()
    monkeypatch.setattr(db_catalogo, "sesion_si_hay_catalogo", lambda: SesionCatalogo(motor))
    _, Sesion, _ = base
    mari, id_mari = _mazo_de_mari(app)
    with Sesion() as sesion:
        sesion.add(MazoEntrada(mazo_id=id_mari, seccion="comandante", carta_nombre="Tergrid, God of Fright", cantidad=1))
        sesion.commit()
    mari.put(f"/api/mazos/{id_mari}/publico", json={"publico": True})
    adriano = _entrar(app, "adriano")

    def proponer(**cuerpo) -> object:
        return adriano.post(f"/api/mazos/{id_mari}/propuestas", json={"tipo": "cambio", **cuerpo})
    assert proponer(saca="Defile", pon="Lightning Bolt").status_code == 422   # rojo en un mazo negro
    assert proponer(pon="Black Lotus").status_code == 422                     # prohibida
    assert proponer(pon="Nonexistent Card").status_code == 422
    assert proponer(pon="Sol Ring").status_code == 422                        # ya está
    assert proponer(saca="Tergrid, God of Fright").status_code == 422         # el comandante no
    cambio = proponer(saca="Defile", pon="dark ritual", nota="más rápido")
    assert cambio.status_code == 200 and (cambio.json()["saca"], cambio.json()["pon"]) == ("Defile", "Dark Ritual")

    pid = cambio.json()["id"]
    assert mari.put(f"/api/mazos/{id_mari}/propuestas/{pid}", json={"estado": "aceptada"}).status_code == 200
    with Sesion() as sesion:
        entradas = {e.carta_nombre: e.seccion for e in sesion.scalars(select(MazoEntrada).where(MazoEntrada.mazo_id == id_mari))}
        assert "Defile" not in entradas and entradas["Dark Ritual"] == "mainboard"
        miembros = {m.carta_nombre: m.en_mazo for m in sesion.scalars(select(MazoCarta).where(MazoCarta.mazo_id == id_mari))}
        assert miembros["Dark Ritual"] is True and miembros["Defile"] is False
        assert sesion.scalar(select(Wishlist).where(Wishlist.carta_nombre == "Dark Ritual")) is not None
    # Ya respondida: no se responde dos veces (ni se aplica dos veces: el UPDATE condicional de `tomar`).
    assert mari.put(f"/api/mazos/{id_mari}/propuestas/{pid}", json={"estado": "aceptada"}).status_code == 422
    with Sesion() as sesion:
        assert sum(e.cantidad for e in sesion.scalars(select(MazoEntrada).where(
            MazoEntrada.mazo_id == id_mari, MazoEntrada.carta_nombre == "Dark Ritual"))) == 1

    # Revisión (2026-12-08): solo se saca del principal, y la que estaba en el maybeboard se mueve.
    with Sesion() as sesion:
        sesion.add(MazoEntrada(mazo_id=id_mari, seccion="considerando", carta_nombre="Black Lotus", cantidad=1))
        ritual = sesion.scalars(select(MazoEntrada).where(
            MazoEntrada.mazo_id == id_mari, MazoEntrada.carta_nombre == "Dark Ritual")).one()
        ritual.seccion = "considerando"
        sesion.commit()
    assert proponer(saca="Black Lotus").status_code == 422          # solo en el maybeboard: no se juega
    movida = proponer(pon="Dark Ritual", nota="del maybeboard al mazo")
    assert movida.status_code == 200
    assert mari.put(f"/api/mazos/{id_mari}/propuestas/{movida.json()['id']}", json={"estado": "aceptada"}).status_code == 200
    with Sesion() as sesion:
        secciones = [e.seccion for e in sesion.scalars(select(MazoEntrada).where(
            MazoEntrada.mazo_id == id_mari, MazoEntrada.carta_nombre == "Dark Ritual"))]
    assert secciones == ["mainboard"]

    # Un tercer amigo no ve lo que le propuso otro; en un mazo privado no se propone nada.
    with Sesion() as sesion:
        sesion.add(Persona(nombre="Extraño", correo="extrano@ejemplo.cl"))
        sesion.commit()
    tercero = _entrar(app, "extrano")
    assert tercero.get(f"/api/mazos/{id_mari}").json()["propuestas"] == []
    mari.put(f"/api/mazos/{id_mari}/publico", json={"publico": False})
    assert tercero.post(f"/api/mazos/{id_mari}/propuestas", json={"tipo": "cambio", "pon": "Dark Ritual"}).status_code == 403


def test_la_vista_previa_del_enlace_solo_dice_nombre_e_imagen_de_un_mazo_publico(
        base, entorno, tmp_path, monkeypatch) -> None:  # noqa: F811
    """2026-12-08: WhatsApp y Telegram piden el enlace sin sesión. De un mazo público ven el nombre
    y la imagen del comandante (el CDN de Scryfall, que se abre sin login); de uno privado o que no
    existe, el index de siempre, sin nada que delate que existe."""
    from fastapi.testclient import TestClient

    from src.api import crear_app
    from src.db import catalogo as db_catalogo
    from src.db.models import MazoEntrada

    monkeypatch.setattr(db_catalogo, "sesion_si_hay_catalogo", lambda: None)
    engine, Sesion, _ = base
    _sembrar(Sesion)
    with Sesion() as sesion:
        sesion.add(Persona(nombre="Mari", correo="mari@ejemplo.cl"))
        mazo = Mazo(nombre="Tergrid <de Mari>", dueno="Mari", publico=False)
        sesion.add(mazo)
        sesion.flush()
        sesion.add(MazoEntrada(mazo_id=mazo.id, seccion="comandante", carta_nombre="Tergrid, God of Fright", cantidad=1,
                               scryfall_id="4a2e9ba1-c254-41e3-9845-4e81f9fec38d"))
        sesion.commit()
        mazo_id = mazo.id
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<html><head><title>MTG Price Tracker</title></head><body></body></html>",
                                     encoding="utf-8")
    anonimo = TestClient(crear_app(engine=engine, sesiones=Sesion, vigilar=False, web_dist=dist, auth=CONFIG))

    privado = anonimo.get(f"/mazos/{mazo_id}").text
    assert "og:" not in privado and "Tergrid" not in privado
    assert "og:" not in anonimo.get("/mazos/9999").text
    with Sesion() as sesion:
        sesion.get(Mazo, mazo_id).publico = True
        sesion.commit()
    publico = anonimo.get(f"/mazos/{mazo_id}").text
    assert 'property="og:title" content="Tergrid &lt;de Mari&gt;"' in publico           # escapado
    assert "God of Fright" not in publico      # solo el nombre del mazo y la imagen
    assert "og:" not in anonimo.get("/mazos/99999999999999999999").text   # sin desbordar (antes, un 500)
    assert ("https://cards.scryfall.io/art_crop/front/4/a/4a2e9ba1-c254-41e3-9845-4e81f9fec38d.jpg" in publico)
    assert "MTG Price Tracker" not in publico and "Mari" not in publico.replace("de Mari", "")   # ni el dueño
    # La API sigue cerrada sin sesión.
    assert anonimo.get(f"/api/mazos/{mazo_id}").status_code == 401
