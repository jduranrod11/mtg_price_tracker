"""Entrega, rechazos y veredictos de cada persona (2026-12-07).

Decisión del usuario con la app abierta a amigos: «mis decisiones en ajustes no debieran
afectar la experiencia de los usuarios». Retiro o envío, «No es esta» y los veredictos de
impresión son de quien los toma; el administrador sigue configurando qué ofrece cada tienda.
"""

from src.db.entregas import entrega_de, guardar_entrega
from src.db.models import OfertaExcluida, Tienda
from tests.test_api import base, entorno  # noqa: F401  (fixtures)
from tests.test_cuentas import _entrar, _mazo_de_mari, app  # noqa: F401  (fixtures)

CATLOTUS = "catlotus"


def _catlotus(Sesion) -> int:
    with Sesion() as sesion:
        return next(t.id for t in sesion.query(Tienda) if CATLOTUS in t.url_base)


def _con_entregas(Sesion) -> int:
    """catlotus: retiro gratis (el preferido del administrador) o envío por $3.000."""
    tienda_id = _catlotus(Sesion)
    with Sesion() as sesion:
        guardar_entrega(sesion, tienda_id, "retiro_tienda", costo=0.0, comuna="Las Condes", preferida=True)
        guardar_entrega(sesion, tienda_id, "envio_domicilio", costo=3000.0)
    return tienda_id


def _defile(cliente) -> dict:
    return next(c for c in cliente.get("/api/carrito").json()["cartas"] if c["carta"] == "Defile")


def test_sin_elegir_un_amigo_recibe_por_envio_y_el_administrador_por_su_preferida(app, base) -> None:  # noqa: F811
    _, Sesion, _ = base
    mari, _ = _mazo_de_mari(app)
    tienda_id = _con_entregas(Sesion)
    pepe = _entrar(app, "pepe")

    assert _defile(pepe)["precio_total"] == 700
    assert _defile(mari)["precio_total"] > 700          # el envío de $3.000, prorrateado
    entregas = {e["tienda_id"]: e for e in mari.get("/api/entregas").json()}
    assert entregas[tienda_id]["elegida"] == "envio_domicilio" and entregas[tienda_id]["por_defecto"]
    assert all("cardkingdom" not in e["url"] for e in entregas.values())   # Reglas #7
    with Sesion() as sesion:
        assert entrega_de(sesion, "Mari", tienda_id).modalidad == "envio_domicilio"
        assert entrega_de(sesion, None, tienda_id).modalidad == "retiro_tienda"


def test_un_amigo_elige_retiro_y_no_le_cambia_nada_al_administrador(app, base) -> None:  # noqa: F811
    _, Sesion, _ = base
    mari, _ = _mazo_de_mari(app)
    tienda_id = _con_entregas(Sesion)
    pepe = _entrar(app, "pepe")

    assert mari.put(f"/api/entregas/{tienda_id}", json={"modalidad": "retiro_tienda"}).status_code == 200
    assert _defile(mari)["precio_total"] == 700
    assert {e["tienda_id"]: e for e in mari.get("/api/entregas").json()}[tienda_id]["por_defecto"] is False

    # Y si el administrador pasa a envío, Mari sigue retirando.
    assert pepe.put(f"/api/entregas/{tienda_id}", json={"modalidad": "envio_domicilio"}).status_code == 200
    assert _defile(pepe)["precio_total"] > 700
    assert _defile(mari)["precio_total"] == 700


def test_una_modalidad_que_la_tienda_no_ofrece_no_se_guarda(app, base) -> None:  # noqa: F811
    _, Sesion, _ = base
    mari, _ = _mazo_de_mari(app)
    tienda_id = _con_entregas(Sesion)
    assert mari.put(f"/api/entregas/{tienda_id}", json={"modalidad": "punto_despacho"}).status_code == 422


def test_el_rechazo_de_un_amigo_es_solo_suyo(app, base) -> None:  # noqa: F811
    _, Sesion, _ = base
    mari, _ = _mazo_de_mari(app)
    pepe = _entrar(app, "pepe")
    rechazo = {"carta": "Defile", "tienda": "catlotus", "url": "https://www.catlotus.cl/defile-dmu",
               "edicion": "Dominaria United"}
    oferta = next(o for o in mari.get("/api/cartas/Defile/ofertas").json()["ofertas"] if not o["es_benchmark"])
    rechazo["tienda"] = oferta["tienda"]

    assert mari.post("/api/rechazos", json=rechazo).status_code == 201
    de_mari = [o for o in mari.get("/api/cartas/Defile/ofertas").json()["ofertas"] if not o["es_benchmark"]]
    de_pepe = [o for o in pepe.get("/api/cartas/Defile/ofertas").json()["ofertas"] if not o["es_benchmark"]]
    assert [o["elegible"] for o in de_mari] == [False]
    assert [o["elegible"] for o in de_pepe] == [True]
    # Ajustes muestra los del administrador, y no deja tocar los de otra persona.
    assert pepe.get("/api/ajustes/rechazos").json() == []
    with Sesion() as sesion:
        id_mari = sesion.query(OfertaExcluida).one().id
    assert pepe.patch(f"/api/ajustes/rechazos/{id_mari}", json={"activa": False}).status_code == 404

    assert mari.post("/api/rechazos/deshacer", json=rechazo).status_code == 200
    de_mari = [o for o in mari.get("/api/cartas/Defile/ofertas").json()["ofertas"] if not o["es_benchmark"]]
    assert [o["elegible"] for o in de_mari] == [True]
    assert mari.post("/api/rechazos/deshacer", json=rechazo).status_code == 404


def test_los_rechazos_de_antes_siguen_siendo_del_administrador(app, base) -> None:  # noqa: F811
    from src.db.exclusiones import clave_oferta, excluir_oferta
    _, Sesion, _ = base
    mari, _ = _mazo_de_mari(app)
    pepe = _entrar(app, "pepe")
    tienda = next(o["tienda"] for o in pepe.get("/api/cartas/Defile/ofertas").json()["ofertas"] if not o["es_benchmark"])
    with Sesion() as sesion:   # como los 8 que había en producción: sin persona, del administrador
        excluir_oferta(sesion, "Defile", tienda, clave_oferta("https://www.catlotus.cl/defile-dmu", None))
    assert [o["elegible"] for o in pepe.get("/api/cartas/Defile/ofertas").json()["ofertas"] if not o["es_benchmark"]] == [False]
    assert [o["elegible"] for o in mari.get("/api/cartas/Defile/ofertas").json()["ofertas"] if not o["es_benchmark"]] == [True]


def test_el_veredicto_de_una_persona_no_cambia_el_de_otra(base) -> None:  # noqa: F811
    from src.db.models import Base
    from src.db.veredictos import guardar_veredicto, veredictos_de
    engine, Sesion, _ = base
    Base.metadata.create_all(engine)
    publicacion = ("paytowin", "https://www.paytowin.cl/products/heliod-sun-crowned-secret-lair-drop-series")
    with Sesion() as sesion:
        guardar_veredicto(sesion, "Heliod, Sun-Crowned", "SLD", "2165", *publicacion, False, persona="Mari")
        guardar_veredicto(sesion, "Heliod, Sun-Crowned", "SLD", "2165", *publicacion, True)   # el administrador
        assert veredictos_de(sesion, "Heliod, Sun-Crowned", "sld", "2165", "Mari") == {publicacion: False}
        assert veredictos_de(sesion, "Heliod, Sun-Crowned", "sld", "2165") == {publicacion: True}
        assert veredictos_de(sesion, "Heliod, Sun-Crowned", "sld", "2165", "Adriano") == {}
        # Volver a automático borra solo el suyo.
        guardar_veredicto(sesion, "Heliod, Sun-Crowned", "SLD", "2165", *publicacion, None, persona="Mari")
        assert veredictos_de(sesion, "Heliod, Sun-Crowned", "sld", "2165") == {publicacion: True}


def test_la_busqueda_mide_con_la_entrega_de_quien_mira(base) -> None:  # noqa: F811
    from src.busqueda import condiciones_tiendas
    from src.db.models import Base
    from src.db.tiendas import registrar_tienda
    engine, Sesion, _ = base
    Base.metadata.create_all(engine)
    with Sesion() as sesion:
        registrar_tienda(sesion, "https://www.catlotus.cl")
    _con_entregas(Sesion)
    with Sesion() as sesion:
        de_pepe = condiciones_tiendas(sesion).set_index("Tienda")["Modalidad_Entrega"].iloc[0]
        de_mari = condiciones_tiendas(sesion, "Mari").set_index("Tienda")["Modalidad_Entrega"].iloc[0]
    assert (de_pepe, de_mari) == ("retiro_tienda", "envio_domicilio")
