"""Registro con aprobación (2026-12-07, `cuentas.md`).

Pedido del usuario mientras compartía la app: que los amigos entren con su Gmail sin darle antes
el correo, pero que nadie entre sin que él lo apruebe.
"""
from fastapi.testclient import TestClient

from src.api import acceso
from src.db import solicitudes as db_solicitudes
from src.db.models import Mazo, Persona, SolicitudAcceso
from tests.test_api import base, entorno  # noqa: F401  (fixtures)
from tests.test_cuentas import TOKENS, _entrar, app  # noqa: F401  (fixtures)

EXTRANO = "token-de-extrano-00000000"


def _con_avisos(app) -> list:  # noqa: F811
    avisos: list = []
    app.state.avisar_solicitud = lambda correo, nombre: avisos.append((correo, nombre))
    return avisos


def test_una_cuenta_nueva_queda_pendiente_y_avisa_una_sola_vez(app, base) -> None:  # noqa: F811
    _, Sesion, _ = base
    avisos = _con_avisos(app)
    cliente = TestClient(app)
    for _ in range(2):
        respuesta = cliente.post("/api/sesion", json={"token": EXTRANO})
        assert respuesta.status_code == 403 and "pidió acceso" in respuesta.json()["detail"]
    assert avisos == [("extrano@ejemplo.cl", None)]
    assert cliente.get("/api/carrito").status_code == 401      # pendiente no es entrar
    with Sesion() as sesion:
        assert sesion.query(SolicitudAcceso).one().estado == "pendiente"


def test_el_administrador_aprueba_con_un_nombre_y_la_persona_entra(app, base) -> None:  # noqa: F811
    _con_avisos(app)
    TestClient(app).post("/api/sesion", json={"token": EXTRANO})
    pepe = _entrar(app, "pepe")
    [solicitud] = pepe.get("/api/solicitudes").json()["solicitudes"]
    assert solicitud["correo"] == "extrano@ejemplo.cl"
    assert pepe.post(f"/api/solicitudes/{solicitud['id']}/aprobar", json={"nombre": "Matías"}).status_code == 200

    nuevo = TestClient(app)
    assert nuevo.post("/api/sesion", json={"token": EXTRANO}).json() == {
        "persona": "Matías", "correo": "extrano@ejemplo.cl", "admin": False, "viendo_como": False}
    assert nuevo.get("/api/carrito").status_code == 200
    assert pepe.get("/api/solicitudes").json()["solicitudes"] == []


def test_aprobar_con_el_nombre_de_un_dueno_sin_cuenta_le_da_lo_suyo(app, base) -> None:  # noqa: F811
    """Como Adriano antes de las cuentas: dueño de un mazo, sin correo. Su cuenta nueva ve su mazo."""
    _, Sesion, _ = base
    with Sesion() as sesion:
        sesion.add(Mazo(nombre="Mazo de Pedro", dueno="Pedro"))
        sesion.commit()
    TestClient(app).post("/api/sesion", json={"token": EXTRANO})
    pepe = _entrar(app, "pepe")
    id_solicitud = pepe.get("/api/solicitudes").json()["solicitudes"][0]["id"]
    assert pepe.post(f"/api/solicitudes/{id_solicitud}/aprobar", json={"nombre": "Pedro"}).status_code == 200
    nuevo = TestClient(app)
    nuevo.post("/api/sesion", json={"token": EXTRANO})
    assert [m["nombre"] for m in nuevo.get("/api/mazos").json()["mazos"]] == ["Mazo de Pedro"]


def test_no_se_aprueba_con_el_nombre_de_otra_cuenta(app, base) -> None:  # noqa: F811
    TestClient(app).post("/api/sesion", json={"token": EXTRANO})
    pepe = _entrar(app, "pepe")
    id_solicitud = pepe.get("/api/solicitudes").json()["solicitudes"][0]["id"]
    respuesta = pepe.post(f"/api/solicitudes/{id_solicitud}/aprobar", json={"nombre": "Mari"})
    assert respuesta.status_code == 422 and "Mari" in respuesta.json()["detail"]
    _, Sesion, _ = base
    with Sesion() as sesion:   # el correo de Mari sigue siendo el suyo
        assert sesion.query(Persona).filter(Persona.nombre == "Mari").one().correo == "mari@ejemplo.cl"


def test_una_rechazada_no_entra_ni_vuelve_a_avisar(app) -> None:  # noqa: F811
    avisos = _con_avisos(app)
    TestClient(app).post("/api/sesion", json={"token": EXTRANO})
    pepe = _entrar(app, "pepe")
    id_solicitud = pepe.get("/api/solicitudes").json()["solicitudes"][0]["id"]
    assert pepe.post(f"/api/solicitudes/{id_solicitud}/rechazar").status_code == 200
    respuesta = TestClient(app).post("/api/sesion", json={"token": EXTRANO})
    assert respuesta.status_code == 403 and "no le dio acceso" in respuesta.json()["detail"]
    assert len(avisos) == 1
    # Sigue en la lista, por si fue un error: se puede aprobar igual.
    [rechazada] = pepe.get("/api/solicitudes").json()["solicitudes"]
    assert rechazada["estado"] == "rechazada"
    assert pepe.post(f"/api/solicitudes/{id_solicitud}/aprobar", json={"nombre": "Matías"}).status_code == 200


def test_un_amigo_no_ve_ni_aprueba_solicitudes(app) -> None:  # noqa: F811
    TestClient(app).post("/api/sesion", json={"token": EXTRANO})
    mari = _entrar(app, "mari")
    assert mari.get("/api/solicitudes").status_code == 403
    assert mari.post("/api/solicitudes/1/aprobar", json={"nombre": "Mari 2"}).status_code == 403


def test_hay_un_tope_de_pendientes(app, base, monkeypatch) -> None:  # noqa: F811
    monkeypatch.setattr(db_solicitudes, "MAXIMO_PENDIENTES", 1)
    TestClient(app).post("/api/sesion", json={"token": EXTRANO})
    TOKENS["token-de-otro-0000000000"] = "otro@ejemplo.cl"
    try:
        respuesta = TestClient(app).post("/api/sesion", json={"token": "token-de-otro-0000000000"})
    finally:
        del TOKENS["token-de-otro-0000000000"]
    assert respuesta.status_code == 429


def test_el_nombre_de_google_sale_del_token_ya_verificado() -> None:
    import base64
    import json
    cuerpo = base64.urlsafe_b64encode(json.dumps({"name": "Matías R", "email": "x@y.cl"}).encode()).decode().rstrip("=")
    assert acceso.nombre_del_token(f"cabeza.{cuerpo}.firma") == "Matías R"
    assert acceso.nombre_del_token("no-es-un-jwt") is None


def test_las_fechas_salen_en_utc_con_zona(app) -> None:  # noqa: F811
    TestClient(app).post("/api/sesion", json={"token": EXTRANO})
    [s] = _entrar(app, "pepe").get("/api/solicitudes").json()["solicitudes"]
    assert s["creada"].endswith("+00:00") and s["ultimo_intento"].endswith("+00:00")


def test_una_pendiente_registrada_a_mano_se_cierra_sola(app, base) -> None:  # noqa: F811
    """Como Matías (2026-12-07): el administrador lo agregó con su correo desde el menú."""
    _, Sesion, _ = base
    TestClient(app).post("/api/sesion", json={"token": EXTRANO})
    with Sesion() as sesion:
        sesion.add(Persona(nombre="Matías", correo="extrano@ejemplo.cl"))
        sesion.commit()
    assert _entrar(app, "pepe").get("/api/solicitudes").json()["solicitudes"] == []
    with Sesion() as sesion:
        fila = sesion.query(SolicitudAcceso).one()
        assert (fila.estado, fila.persona) == ("aprobada", "Matías")


def test_el_nombre_sin_caracteres_de_control(base) -> None:  # noqa: F811
    _, Sesion, _ = base
    with Sesion() as sesion:
        fila, nueva = db_solicitudes.registrar_solicitud(sesion, "X@Y.cl", "Ana\nFALSO: aprobada\x07")
        assert nueva and fila.correo == "x@y.cl" and fila.nombre_google == "AnaFALSO: aprobada"


def test_el_aviso_de_telegram_va_escapado(monkeypatch) -> None:
    import threading

    from src import alertas
    from src.api import app as modulo_app

    enviados: list = []
    monkeypatch.setattr(alertas, "leer_config", lambda: object())
    monkeypatch.setattr(alertas, "enviar_telegram", lambda config, texto: enviados.append(texto))
    hilos: list = []
    original = threading.Thread

    class HiloInmediato(original):  # type: ignore[misc, valid-type]
        def start(self) -> None:
            hilos.append(self)
            self.run()

    monkeypatch.setattr(threading, "Thread", HiloInmediato)
    modulo_app.avisar_solicitud_por_telegram("a@b.cl", '<b>x</b><a href="https://malo">y</a>')
    assert hilos and len(enviados) == 1
    assert "<b>x</b>" not in enviados[0] and "&lt;b&gt;x&lt;/b&gt;" in enviados[0]
    assert 'href="https://malo"' not in enviados[0]


def test_las_pruebas_no_pueden_avisar_por_telegram(base) -> None:  # noqa: F811
    """Con su propio motor (todas las pruebas), la app no enchufa el aviso real: la suite corre
    también en producción, donde está `telegram.env`."""
    from src.api import crear_app

    engine, Sesion, _ = base
    assert crear_app(engine=engine, sesiones=Sesion, vigilar=False, web_dist=None).state.avisar_solicitud is None
