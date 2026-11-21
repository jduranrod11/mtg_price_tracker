"""«La compré» desde una oferta y las personas (`compras.md`, 2026-11-21).

Con la base sembrada por el pipeline de `tests/test_api.py` (Defile a $700 en catlotus contra
US$1 en Card Kingdom; Sol Ring a $1.500 en paytowin; tasa 1.000; las dos en el mazo de
Sheoldred de Pepe) y, para la copia, el catálogo con las líneas reales de Scryfall.
"""
import pytest
from sqlalchemy import select

from src.analytics import compras as analitica
from src.db import catalogo as db_catalogo
from src.db.models import Coleccion, Compra, Copia
from tests.test_api import _cliente, base, entorno  # noqa: F401  (fixtures)
from tests.test_api_mazos import catalogo  # noqa: F401  (fixture)


@pytest.fixture
def sin_catalogo(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(db_catalogo, "sesion_si_hay_catalogo", lambda: None)


def _oferta(cliente, carta: str) -> dict:
    return next(o for o in cliente.get(f"/api/cartas/{carta}/ofertas").json()["ofertas"] if not o["es_benchmark"])


def _pedido(oferta: dict, carta: str, **extra) -> dict:
    return {"persona": "Pepe", "carta": carta, "tienda": oferta["tienda"], "url": oferta["url"],
            "edicion": oferta["edicion"], "idioma": oferta["idioma"], "estado": oferta["estado"],
            "acabado": oferta["acabado"], "precio": oferta["precio"], **extra}


def test_las_personas_incluyen_a_pepe_y_mari_y_se_agregan_con_correo(base, entorno) -> None:
    with _cliente(base, entorno) as cliente:
        antes = [p["nombre"] for p in cliente.get("/api/personas").json()["personas"]]
        creada = cliente.post("/api/personas", json={"nombre": "Adriano", "correo": "Adriano@Ejemplo.cl"})
        repetido = cliente.post("/api/personas", json={"nombre": "Mari", "correo": "adriano@ejemplo.cl"})
        malo = cliente.post("/api/personas", json={"nombre": "Otro", "correo": "no-es-correo"})
        coma = cliente.post("/api/personas", json={"nombre": "Ana, Luis"})
        despues = cliente.get("/api/personas").json()["personas"]
        coleccion = cliente.get("/api/coleccion").json()
    assert antes[:2] == ["Pepe", "Mari"]
    assert creada.status_code == 201 and creada.json()["correo"] == "adriano@ejemplo.cl"
    assert repetido.status_code == 422 and "Adriano" in repetido.json()["detail"]
    assert malo.status_code == 422 and coma.status_code == 422
    assert {"nombre": "Adriano", "correo": "adriano@ejemplo.cl"} in despues
    assert "Adriano" in coleccion["duenos"]   # aparece en Colección aunque no tenga nada


def test_sin_catalogo_la_compra_deja_la_marca_y_se_mide_como_el_ranking(base, entorno, sin_catalogo) -> None:
    _, Sesion, _ = base
    with _cliente(base, entorno) as cliente:
        oferta = _oferta(cliente, "Defile")
        impresiones = cliente.get("/api/compras/impresiones",
                                  params={"carta": "Defile", "edicion": oferta["edicion"]}).json()
        compra = cliente.post("/api/compras", json=_pedido(oferta, "Defile", cantidad=2, pagado=650))
        carrito = {c["carta"] for c in cliente.get("/api/carrito").json()["cartas"]}
        listado = cliente.get("/api/compras").json()
    assert impresiones == {"impresiones": [], "calzan": 0, "catalogo": False}
    assert compra.status_code == 201, compra.text
    c = compra.json()
    # El costo real y la referencia los mide `medir_oferta` (Reglas #4): $700 contra US$1 a 1.000.
    assert c["destino"] == "marca" and c["costo_real"] == 700 and c["precio_ck_clp"] == 1000
    assert c["ck_usd"] == 1.0 and c["pagado"] == 650 and c["dolar_efectivo"] == 650 and c["tasa"] == 1000
    assert c["comparabilidad"] == "exacta" and c["tienda"] == "catlotus.cl"
    with Sesion() as sesion:
        assert sesion.scalars(select(Coleccion).where(Coleccion.dueno == "Pepe",
                                                      Coleccion.carta_nombre == "Defile")).first()
    # Pepe era el único que la necesitaba: deja de ofrecerse (`catalogo.md`).
    assert "Defile" not in carrito and "Sol Ring" in carrito
    t = listado["totales"]
    assert t["compras"] == 1 and t["cartas"] == 2 and t["gastado"] == 1300
    assert t["valor_ck"] == 2000 and t["ahorro"] == 700 and t["dolar_efectivo"] == 650
    assert listado["por_tienda"][0]["clave"] == "catlotus.cl" and listado["por_persona"][0]["clave"] == "Pepe"


def test_anular_saca_la_marca_y_no_se_anula_dos_veces(base, entorno, sin_catalogo) -> None:
    _, Sesion, _ = base
    with _cliente(base, entorno) as cliente:
        compra = cliente.post("/api/compras", json=_pedido(_oferta(cliente, "Defile"), "Defile")).json()
        anulada = cliente.post(f"/api/compras/{compra['id']}/anular")
        otra_vez = cliente.post(f"/api/compras/{compra['id']}/anular")
        carrito = {c["carta"] for c in cliente.get("/api/carrito").json()["cartas"]}
        listado = cliente.get("/api/compras").json()
    assert anulada.status_code == 200 and anulada.json()["anulada"] is not None
    assert otra_vez.status_code == 422
    with Sesion() as sesion:
        assert not sesion.scalars(select(Coleccion).where(Coleccion.carta_nombre == "Defile")).first()
        assert sesion.get(Compra, compra["id"]) is not None   # la historia no se borra
    assert "Defile" in carrito
    assert listado["totales"]["compras"] == 0 and len(listado["compras"]) == 1


def test_si_ya_tenia_la_marca_anular_no_se_la_quita(base, entorno, sin_catalogo) -> None:
    _, Sesion, _ = base
    with _cliente(base, entorno) as cliente:
        with Sesion() as sesion:
            sesion.add(Coleccion(dueno="Pepe", carta_nombre="Defile"))
            sesion.commit()
        compra = cliente.post("/api/compras", json=_pedido(_oferta(cliente, "Sol Ring"), "Sol Ring")).json()
        oferta_defile = cliente.get("/api/cartas/Defile/ofertas").json()["ofertas"]
        defile = cliente.post("/api/compras", json=_pedido(next(o for o in oferta_defile if not o["es_benchmark"]),
                                                            "Defile")).json()
        cliente.post(f"/api/compras/{defile['id']}/anular")
    assert compra["destino"] == "marca" and defile["destino"] == "ya_la_tenia"
    with Sesion() as sesion:
        assert sesion.scalars(select(Coleccion).where(Coleccion.carta_nombre == "Defile")).first()


def test_una_oferta_que_ya_no_esta_o_una_persona_que_no_existe_se_rechazan(base, entorno, sin_catalogo) -> None:
    with _cliente(base, entorno) as cliente:
        oferta = _oferta(cliente, "Defile")
        cambiada = cliente.post("/api/compras", json={**_pedido(oferta, "Defile"), "precio": 999})
        nadie = cliente.post("/api/compras", json=_pedido(oferta, "Defile", persona="Nadie"))
        de_ck = cliente.post("/api/compras", json={**_pedido(oferta, "Defile"), "tienda": "cardkingdom.com",
                                                   "url": None, "precio": 1000})
    assert cambiada.status_code == 409 and "vigentes" in cambiada.json()["detail"]
    assert nadie.status_code == 422
    assert de_ck.status_code == 409   # Card Kingdom es la referencia, no una compra (Reglas #7)


def test_con_catalogo_entra_como_copia_a_la_lista_compras(base, entorno, catalogo) -> None:
    _, Sesion, _ = base
    with _cliente(base, entorno) as cliente:
        oferta = _oferta(cliente, "Sol Ring")
        impresiones = cliente.get("/api/compras/impresiones",
                                  params={"carta": "Sol Ring", "edicion": oferta["edicion"]}).json()
        elegida = impresiones["impresiones"][0]
        compra = cliente.post("/api/compras", json=_pedido(oferta, "Sol Ring", scryfall_id=elegida["scryfall_id"]))
        de_defile = cliente.get("/api/compras/impresiones", params={"carta": "Damn"}).json()["impresiones"]
        de_otra = cliente.post("/api/compras", json=_pedido(oferta, "Sol Ring", scryfall_id=de_defile[0]["scryfall_id"]))
        coleccion = cliente.get("/api/coleccion", params={"dueno": "Pepe"}).json()
        anulada = cliente.post(f"/api/compras/{compra.json()['id']}/anular")
    assert impresiones["catalogo"] is True and impresiones["impresiones"]
    assert compra.status_code == 201, compra.text
    assert compra.json()["destino"] == "copia" and compra.json()["set_code"] == elegida["set_code"]
    assert de_otra.status_code == 422   # la impresión de otra carta no entra
    assert any(lst["lista"] == "Compras" for lst in coleccion["listas"])
    assert anulada.status_code == 200
    with Sesion() as sesion:
        assert not sesion.scalars(select(Copia).where(Copia.lista == "Compras")).first()


def test_el_dolar_efectivo_de_un_grupo_pondera_por_valor_y_la_mejor_tienda_pide_tres_compras() -> None:
    compras = [
        # Una carta de US$40 bien comprada y una de US$0,25 cara: el promedio simple diría 1.850.
        {"persona": "Pepe", "tienda": "a.cl", "comprada": "2026-11-01T10:00:00+00:00", "cantidad": 1,
         "pagado": 28000, "precio_ck_clp": 40000, "ck_usd": 40.0},
        {"persona": "Pepe", "tienda": "a.cl", "comprada": "2026-11-02T10:00:00+00:00", "cantidad": 1,
         "pagado": 750, "precio_ck_clp": 250, "ck_usd": 0.25},
        {"persona": "Mari", "tienda": "b.cl", "comprada": "2026-10-02T10:00:00+00:00", "cantidad": 1,
         "pagado": 500, "precio_ck_clp": None, "ck_usd": None},
        {"persona": "Mari", "tienda": "b.cl", "comprada": "2026-10-03T10:00:00+00:00", "cantidad": 1,
         "pagado": 999, "precio_ck_clp": None, "ck_usd": None, "anulada": "2026-10-04T00:00:00+00:00"},
    ]
    r = analitica.resumen(compras)
    assert r["totales"]["compras"] == 3 and r["totales"]["sin_referencia"] == 1
    assert round(r["totales"]["dolar_efectivo"], 1) == round(28750 / 40.25, 1)   # ≈ 714
    assert [m["clave"] for m in r["por_mes"]] == ["2026-11", "2026-10"]
    assert analitica.mejor_tienda(r["por_tienda"]) is None   # ninguna con tres compras
    assert analitica.mejor_tienda(r["por_tienda"], minimo_compras=2) == "a.cl"


def test_la_edicion_de_la_tienda_calza_por_codigo_o_por_nombre_del_set(catalogo) -> None:
    """Las tiendas publican "40K" o "Warhammer 40,000 Commander": las dos calzan con la impresión."""
    with catalogo() as sesion:
        por_codigo, n_codigo = db_catalogo.impresiones_para_edicion(sesion, "Sol Ring", "40K")
        por_nombre, n_nombre = db_catalogo.impresiones_para_edicion(sesion, "Sol Ring", por_codigo[0].set_nombre)
        ninguna, n_ninguna = db_catalogo.impresiones_para_edicion(sesion, "Sol Ring", "CMM")
    assert n_codigo >= 1 and por_codigo[0].set_code == "40k"
    assert n_nombre == n_codigo and por_nombre[0].set_code == "40k"
    assert n_ninguna == 0 and ninguna   # sin calce, igual se ofrecen todas para elegir


def test_dentro_del_set_se_propone_primero_la_impresion_normal() -> None:
    """Cloudsteel Kirin en NEO (la captura del usuario, 2026-11-21): la normal es la #8; la #364
    (showcase) y la #435 (phyrexiana) se numeran después del set."""
    assert sorted(["364", "435", "8"], key=db_catalogo._numero_de_coleccion) == ["8", "364", "435"]
    assert sorted(["250★", "250", "8p", "8"], key=db_catalogo._numero_de_coleccion) == ["8", "8p", "250", "250★"]


def test_anular_la_compra_que_puso_la_marca_no_la_quita_si_otra_compra_vigente_la_sostiene(
        base, entorno, sin_catalogo) -> None:
    """A deja la marca; B (misma persona y carta) sale «ya la tenía» por A. Anular A no puede borrar
    la marca: B sigue vigente y la carta volvería a ofrecerse estando comprada (`revisor-reglas`)."""
    _, Sesion, _ = base
    with _cliente(base, entorno) as cliente:
        oferta = _oferta(cliente, "Defile")
        a = cliente.post("/api/compras", json=_pedido(oferta, "Defile")).json()
        b = cliente.post("/api/compras", json=_pedido(oferta, "Defile")).json()
        cliente.post(f"/api/compras/{a['id']}/anular")
        carrito = {c["carta"] for c in cliente.get("/api/carrito").json()["cartas"]}
        cliente.post(f"/api/compras/{b['id']}/anular")
        carrito_sin_compras = {c["carta"] for c in cliente.get("/api/carrito").json()["cartas"]}
    assert a["destino"] == "marca" and b["destino"] == "ya_la_tenia"
    assert "Defile" not in carrito
    with Sesion() as sesion:   # anulada también B, ya nadie la sostiene: la marca se va
        assert not sesion.scalars(select(Coleccion).where(Coleccion.carta_nombre == "Defile")).first()
    assert "Defile" in carrito_sin_compras


def test_un_nombre_en_blanco_no_le_cambia_el_correo_a_pepe(base, entorno) -> None:
    with _cliente(base, entorno) as cliente:
        respuesta = cliente.post("/api/personas", json={"nombre": "  ", "correo": "x@y.cl"})
        pepe = next(p for p in cliente.get("/api/personas").json()["personas"] if p["nombre"] == "Pepe")
    assert respuesta.status_code == 422 and pepe["correo"] is None


def test_las_fechas_viajan_con_zona_y_el_mes_es_el_local() -> None:
    from datetime import datetime, timezone

    from src.api.rutas.compras import _iso_utc

    assert _iso_utc(datetime(2026, 11, 1, 1, 0)) == "2026-11-01T01:00:00+00:00"   # sin zona de SQLite: UTC
    # 01:00 UTC del 1 de noviembre es el 31 de octubre en Chile (UTC-3): el mes es el del equipo.
    assert analitica.mes_local("2026-11-01T01:00:00+00:00") == \
        datetime(2026, 11, 1, 1, tzinfo=timezone.utc).astimezone().strftime("%Y-%m")


def test_card_kingdom_se_rechaza_con_su_motivo(base, entorno, sin_catalogo) -> None:
    with _cliente(base, entorno) as cliente:
        oferta = _oferta(cliente, "Defile")
        respuesta = cliente.post("/api/compras", json={**_pedido(oferta, "Defile"), "tienda": "cardkingdom.com"})
    assert respuesta.status_code == 409 and "referencia" in respuesta.json()["detail"]


def test_la_impresion_propuesta_de_un_set_es_la_normal_con_el_catalogo(catalogo) -> None:
    """La función completa (no solo el orden): con el catálogo, la de número más bajo del set primero."""
    with catalogo() as sesion:
        lista, calzan = db_catalogo.impresiones_para_edicion(sesion, "Sol Ring", "40K")
    numeros = [db_catalogo._numero_de_coleccion(i.numero) for i in lista[:calzan]]
    assert numeros == sorted(numeros)
