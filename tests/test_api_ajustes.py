"""Ajustes desde la API web (`src/api/rutas/ajustes.py`).

Cada escritura pasa por los helpers de `src/db/` (Reglas #6); acá se fija que
la API los use con la fila correcta y que el carrito vea el cambio al instante.
"""

from datetime import datetime, timezone

import pytest

from src.db import MODALIDADES, listar_entregas, listar_wishlist, membresias
from src.db.models import OfertaExcluida, Tienda, TokenImpresion, VendedorEntrega, Wishlist
from tests.test_api import _cliente, base, entorno  # noqa: F401  (fixtures)


def test_agregar_una_carta_y_un_token(base, entorno):
    with _cliente(base, entorno) as cliente:
        carta = cliente.post("/api/ajustes/wishlist", json={"nombre": "Swords to Plowshares", "mazo": "Nuevo"})
        token = cliente.post("/api/ajustes/wishlist", json={"nombre": "Bird", "tipo": "token", "generado_por": "Swan Song"})
        repetida = cliente.post("/api/ajustes/wishlist", json={"nombre": "Defile", "mazo": "Otro"})
        lista = cliente.get("/api/ajustes/wishlist").json()

    assert carta.status_code == 201 and carta.json() == {
        "nombre": "Swords to Plowshares", "ya_estaba": False, "buscada": True, "mazo_apagado": False,
    }
    # El token queda canonizado con la marca, que es lo que activa su filtro.
    assert token.json()["nombre"] == "Bird Token"
    assert repetida.json()["ya_estaba"] is True
    assert "Nuevo" in lista["mazos"]
    assert lista["activas"] == 4


def test_una_barra_simple_se_rechaza(base, entorno):
    with _cliente(base, entorno) as cliente:
        respuesta = cliente.post("/api/ajustes/wishlist", json={"nombre": "Fire / Ice"})
    assert respuesta.status_code == 422
    assert "//" in respuesta.json()["detail"]


def test_una_carta_de_mazo_no_tiene_interruptor(base, entorno):
    """Decisión del usuario (2026-12-07): sus decisiones en *Ajustes* no deciden por los mazos de
    nadie. Una carta de mazo se busca mientras a alguien le falte; apagarla responde 409 y no la
    saca de ningún carrito. El interruptor queda para las sueltas y los tokens."""
    engine, Sesion, _ = base
    with _cliente(base, entorno) as cliente:
        assert len(cliente.get("/api/carrito").json()["cartas"]) == 2
        cartas = cliente.get("/api/ajustes/wishlist").json()["cartas"]
        defile = next(c for c in cartas if c["carta_nombre"] == "Defile")
        respuesta = cliente.patch(f"/api/ajustes/wishlist/{defile['id']}", json={"activa": False})
        assert respuesta.status_code == 409
        assert len(cliente.get("/api/carrito").json()["cartas"]) == 2
    with Sesion() as sesion:
        assert [m.mazo for m in membresias(sesion)["Defile"]] == ["Sheoldred, the Apocalypse"]
        assert sesion.query(Wishlist).filter(Wishlist.carta_nombre == "Defile").one().activa is True


def test_apagar_un_mazo_lo_saca_del_carrito_y_lo_anuncia(base, entorno):
    mazo = "Sheoldred, the Apocalypse"
    with _cliente(base, entorno) as cliente:
        apagado = cliente.patch("/api/ajustes/wishlist/mazos", json={"mazo": mazo, "activo": False})
        carrito = cliente.get("/api/carrito").json()
        lista = cliente.get("/api/ajustes/wishlist").json()
        # Una carta nueva en el mazo apagado queda activa, pero no se busca.
        alta = cliente.post("/api/ajustes/wishlist", json={"nombre": "Skullclamp", "mazo": mazo}).json()
        ajeno = cliente.patch("/api/ajustes/wishlist/mazos", json={"mazo": "No existe", "activo": False})
        cliente.patch("/api/ajustes/wishlist/mazos", json={"mazo": mazo, "activo": True})
        de_vuelta = cliente.get("/api/carrito").json()

    assert apagado.json() == {"mazo": mazo, "activo": False, "dueno": None, "cartas": 2}
    assert carrito["cartas"] == []
    assert lista["activas"] == 0
    assert [{k: v for k, v in m.items() if k != "id"} for m in lista["estado_mazos"]] == [{
        "nombre": mazo, "dueno": "Pepe", "activo": False, "fuente_url": None,
        "cartas": 2, "pendientes": 2, "salieron": 0,
    }]
    assert all(c["activa"] and not c["buscada"] for c in lista["cartas"])
    assert alta["mazo_apagado"] is True
    assert ajeno.status_code == 404
    assert len(de_vuelta["cartas"]) == 2


def test_la_coleccion_es_de_cada_persona(base, entorno):
    """Mi copia de Defile no apaga la que necesita el mazo de Pedro (2026-11-08)."""
    with _cliente(base, entorno) as cliente:
        cliente.post("/api/ajustes/wishlist", json={"nombre": "Defile", "mazo": "Mazo de Pedro", "dueno": "Pedro"})
        defile = next(c for c in cliente.get("/api/ajustes/wishlist").json()["cartas"] if c["carta_nombre"] == "Defile")
        mia = cliente.put(f"/api/ajustes/wishlist/{defile['id']}/coleccion", json={"dueno": "Pepe", "la_tiene": True})
        carrito = cliente.get("/api/carrito").json()
        lista = cliente.get("/api/ajustes/wishlist").json()
        de_pedro = cliente.put(f"/api/ajustes/wishlist/{defile['id']}/coleccion", json={"dueno": "Pedro", "la_tiene": True})
        sin_defile = cliente.get("/api/carrito").json()
        mal = cliente.put("/api/ajustes/wishlist/999999/coleccion", json={"dueno": "Pepe", "la_tiene": True})

    assert mia.json()["buscada"] is True
    fila = next(c for c in carrito["cartas"] if c["carta"] == "Defile")
    assert (fila["mazo"], fila["necesitan"]) == ("Mazo de Pedro", "Pedro")
    defile = next(c for c in lista["cartas"] if c["carta_nombre"] == "Defile")
    assert defile["la_tienen"] == ["Pepe"]
    assert lista["duenos"] == ["Pepe", "Pedro"]
    assert de_pedro.json()["buscada"] is False
    assert [c["carta"] for c in sin_defile["cartas"]] == ["Sol Ring"]
    assert mal.status_code == 404


def test_una_carta_que_le_falta_a_dos_personas_es_compartida(base, entorno):
    with _cliente(base, entorno) as cliente:
        cliente.post("/api/ajustes/wishlist", json={"nombre": "Defile", "mazo": "Mazo de Pedro", "dueno": "Pedro"})
        lista = cliente.get("/api/ajustes/wishlist").json()
        carrito = cliente.get("/api/carrito").json()
        filtrado = cliente.get("/api/carrito", params={"mazo": "Mazo de Pedro"}).json()

    assert lista["compartidas"] == 1
    fila = next(c for c in carrito["cartas"] if c["carta"] == "Defile")
    assert sorted(fila["necesitan"].split(",")) == ["Pedro", "Pepe"]
    assert "Mazo de Pedro" in carrito["opciones"]["mazos"]
    assert "Sheoldred, the Apocalypse" in carrito["opciones"]["mazos"]
    # Filtrar por el mazo de Pedro trae la carta aunque también sea de otro mazo.
    assert [c["carta"] for c in filtrado["cartas"]] == ["Defile"]


def test_corregir_el_dueno_o_borrar_un_mazo_mal_importado(base, entorno):
    """Regresión del 2026-11-08: un mazo propio importado con el nombre de otra persona."""
    with _cliente(base, entorno) as cliente:
        cliente.post("/api/ajustes/wishlist", json={"nombre": "Mana Vault", "mazo": "Mi mazo", "dueno": "Pedro"})
        dueno = cliente.patch("/api/ajustes/wishlist/mazos", json={"mazo": "Mi mazo", "dueno": "Pepe"})
        mazos = cliente.get("/api/ajustes/wishlist").json()["estado_mazos"]
        id_mazo = next(m["id"] for m in mazos if m["nombre"] == "Mi mazo")
        borrado = cliente.delete(f"/api/ajustes/wishlist/mazos/{id_mazo}")
        de_nuevo = cliente.delete(f"/api/ajustes/wishlist/mazos/{id_mazo}")
        lista = cliente.get("/api/ajustes/wishlist").json()

    assert dueno.status_code == 200
    assert next(m for m in mazos if m["nombre"] == "Mi mazo")["dueno"] == "Pepe"
    assert borrado.json() == {"mazo": "Mi mazo", "cartas": 1, "sin_mazo": ["Mana Vault"]}
    assert de_nuevo.status_code == 404
    assert "Mi mazo" not in lista["mazos"]
    mana_vault = next(c for c in lista["cartas"] if c["carta_nombre"] == "Mana Vault")
    assert (mana_vault["activa"], mana_vault["buscada"]) == (False, False)


def test_importar_un_mazo_pegado(base, entorno):
    texto = "Commander\n1 Frodo, Adventurous Hobbit\nDeck\n1 Sol Ring\n1 Forest\nSideboard\n1 Naturalize"
    with _cliente(base, entorno) as cliente:
        vista = cliente.post("/api/ajustes/mazos", json={"texto": texto, "nombre": "Frodo"}).json()
        secciones = {s["clave"]: s for s in vista["secciones"]}
        resultado = cliente.post(
            f"/api/ajustes/mazos/{vista['id']}/importar",
            json={"secciones": ["comandante", "mainboard"], "nombre_mazo": "Frodo"},
        ).json()
        de_nuevo = cliente.post(
            f"/api/ajustes/mazos/{vista['id']}/importar", json={"secciones": ["mainboard"], "nombre_mazo": "Frodo"},
        )

    assert secciones["comandante"]["por_defecto"] and not secciones["sideboard"]["por_defecto"]
    assert resultado["agregadas"] == ["Frodo, Adventurous Hobbit"]
    assert resultado["ya_estaban"] == ["Sol Ring"]
    assert resultado["omitidas"] == ["Forest"]
    assert de_nuevo.status_code == 404


def test_un_enlace_que_no_es_de_moxfield_ni_archidekt(base, entorno):
    with _cliente(base, entorno) as cliente:
        respuesta = cliente.post("/api/ajustes/mazos", json={"url": "https://example.com/mazo"})
    assert respuesta.status_code == 422


def test_las_condiciones_de_una_tienda_se_validan_y_mueven_el_costo(base, entorno):
    with _cliente(base, entorno) as cliente:
        tiendas = {t["nombre"]: t for t in cliente.get("/api/ajustes/tiendas").json()}
        paytowin = tiendas["paytowin.cl"]["id"]
        mala = cliente.patch(f"/api/ajustes/tiendas/{paytowin}", json={"comision_pct": 500})
        buena = cliente.patch(f"/api/ajustes/tiendas/{paytowin}", json={"descuento_pct": 10, "descuento_nota": "CODIGO"})
        sol_ring = next(c for c in cliente.get("/api/carrito").json()["cartas"] if c["carta"] == "Sol Ring")
        estado = cliente.get("/api/estado").json()

    assert mala.status_code == 422
    assert buena.json()["descuento_pct"] == 10
    assert sol_ring["precio_total"] == pytest.approx(1350)
    assert estado["promociones"] == [{"tienda": "paytowin.cl", "pct": 10.0, "nota": "CODIGO"}]


def test_desactivar_una_tienda(base, entorno):
    engine, Sesion, _ = base
    with _cliente(base, entorno) as cliente:
        catlotus = next(t for t in cliente.get("/api/ajustes/tiendas").json() if t["nombre"] == "catlotus.cl")
        cliente.patch(f"/api/ajustes/tiendas/{catlotus['id']}", json={"activa": False})
    with Sesion() as sesion:
        assert sesion.get(Tienda, catlotus["id"]).activa is False


def test_alta_edicion_y_baja_de_una_entrega(base, entorno):
    engine, Sesion, _ = base
    with _cliente(base, entorno) as cliente:
        tiendas = {t["nombre"]: t["id"] for t in cliente.get("/api/ajustes/tiendas").json()}
        cliente.post("/api/ajustes/entregas", json={
            "tienda_id": tiendas["paytowin.cl"], "modalidad": "envio_domicilio", "costo": 3000, "preferida": True,
        })
        listado = cliente.get("/api/ajustes/entregas").json()
        entrega = listado["entregas"][0]
        sol_ring = next(c for c in cliente.get("/api/carrito").json()["cartas"] if c["carta"] == "Sol Ring")
        negativo = cliente.patch(f"/api/ajustes/entregas/{entrega['id']}", json={"costo": -1})
        cliente.patch(f"/api/ajustes/entregas/{entrega['id']}", json={"gratis_desde": 1000})
        gratis = next(c for c in cliente.get("/api/carrito").json()["cartas"] if c["carta"] == "Sol Ring")
        cliente.delete(f"/api/ajustes/entregas/{entrega['id']}")

    assert listado["modalidades"] == MODALIDADES
    assert "paytowin.cl" not in listado["sin_entrega"]
    # $3.000 por pedido repartidos entre 6 cartas.
    assert sol_ring["precio_total"] == pytest.approx(1500 + 500)
    assert negativo.status_code == 422
    assert gratis["precio_total"] == pytest.approx(1500)
    with Sesion() as sesion:
        assert listar_entregas(sesion) == []


def test_un_vendedor_con_condicion_propia_y_de_vuelta_al_peor_caso(base, entorno):
    engine, Sesion, _ = base
    with _cliente(base, entorno) as cliente:
        tienda_id = cliente.get("/api/ajustes/tiendas").json()[0]["id"]
        guardado = cliente.put("/api/ajustes/vendedores", json={
            "tienda_id": tienda_id, "vendedor": "Stubi-Store", "modalidad": "Retiro en tienda", "costo": 0,
            "nota": "PiedraBruja los sábados",
        })
        mala = cliente.put("/api/ajustes/vendedores", json={
            "tienda_id": tienda_id, "vendedor": "otro", "modalidad": "teletransporte",
        })
        listado = cliente.get("/api/ajustes/vendedores").json()
        quitado = cliente.delete(f"/api/ajustes/vendedores/{tienda_id}/stubi-store")

    assert guardado.status_code == 200
    assert mala.status_code == 422
    assert listado[0]["vendedor"] == "stubi-store" and listado[0]["propia"] is True
    assert quitado.status_code == 200
    with Sesion() as sesion:
        assert sesion.query(VendedorEntrega).count() == 0


def test_deshacer_un_rechazo(base, entorno):
    engine, Sesion, _ = base
    with _cliente(base, entorno) as cliente:
        cliente.post("/api/rechazos", json={
            "carta": "Defile", "tienda": "catlotus.cl",
            "url": "https://www.catlotus.cl/defile-dmu", "edicion": "Dominaria United",
        })
        rechazo = cliente.get("/api/ajustes/rechazos").json()[0]
        sin_defile = [c["carta"] for c in cliente.get("/api/carrito").json()["cartas"]]
        cliente.patch(f"/api/ajustes/rechazos/{rechazo['id']}", json={"activa": False})
        con_defile = [c["carta"] for c in cliente.get("/api/carrito").json()["cartas"]]

    assert "Defile" not in sin_defile and "Defile" in con_defile
    with Sesion() as sesion:
        assert sesion.get(OfertaExcluida, rechazo["id"]).activa is False


def test_apagar_una_impresion_de_token(base, entorno):
    engine, Sesion, _ = base
    with Sesion() as sesion:
        sesion.add(TokenImpresion(carta_nombre="Plant Token", set_code="txln", set_nombre="Ixalan Tokens",
                                  padre_code="xln", padre_nombre="Ixalan", aceptada=True))
        sesion.commit()
        impresion_id = sesion.query(TokenImpresion).one().id
    with _cliente(base, entorno) as cliente:
        listado = cliente.get("/api/ajustes/tokens").json()
        cliente.patch(f"/api/ajustes/tokens/impresiones/{impresion_id}", json={"aceptada": False})
        identificar_nada = cliente.post("/api/ajustes/tokens/identificar", json={"nombres": []}).json()

    assert listado["impresiones"][0]["set_code"] == "txln"
    assert identificar_nada == {"identificados": [], "fallidos": []}
    with Sesion() as sesion:
        assert sesion.get(TokenImpresion, impresion_id).aceptada is False


def test_registrar_la_tasa_de_hoy(base, entorno):
    with _cliente(base, entorno) as cliente:
        antes = cliente.get("/api/ajustes/tasa").json()
        guardada = cliente.post("/api/ajustes/tasa", json={"valor": 950})
        corregida = cliente.post("/api/ajustes/tasa", json={"valor": 960})
        despues = cliente.get("/api/ajustes/tasa").json()
        absurda = cliente.post("/api/ajustes/tasa", json={"valor": 0})
        carrito = cliente.get("/api/carrito").json()

    hoy = datetime.now(timezone.utc).date().isoformat()
    assert antes["vigente"] == 1000.0 and not antes["hay_de_hoy"]
    assert guardada.json()["fecha"] == hoy and corregida.status_code == 201
    assert despues["vigente"] == 960.0 and despues["hay_de_hoy"]
    # Corregir el mismo día no duplica la fila.
    assert len(despues["historial"]) == 2
    assert absurda.status_code == 422
    assert carrito["tasa"] == 960.0


SOL_RING_40K = "508b2c62-a344-4897-a3a4-4f0555627fc1"  # Sol Ring 40K 250, la de cardnexus `sol-ring-28`


def test_lo_importado_de_manabox_sale_del_carrito(base, entorno):
    """La consulta de precios repite en SQL la regla de `quien_la_tiene` (F2,
    2026-11-15): una copia importada de ManaBox apaga la carta igual que la marca a
    mano, y un proxy no. La fila es la Sol Ring 40K 250 real del catálogo."""
    from src.coleccion import importar_manabox

    encabezado = ("Name,Set code,Set name,Collector number,Foil,Rarity,Quantity,ManaBox ID,Scryfall ID,"
                  "Purchase price,Misprint,Altered,Signed,Condition,Language,Proxy,Purchase price currency,Added")
    fila = ("Sol Ring,40K,Warhammer 40000 Commander,250,normal,uncommon,1,1,{id},1.5,false,false,false,"
            "near_mint,en,{proxy},USD,2026-11-15T12:00:00.000Z")
    _, Sesion, _ = base
    with _cliente(base, entorno) as cliente:
        assert {c["carta"] for c in cliente.get("/api/carrito").json()["cartas"]} == {"Sol Ring", "Defile"}
        with Sesion() as sesion:
            importar_manabox(sesion, encabezado + "\n" + fila.format(id=SOL_RING_40K, proxy="true"), "Pepe", "Todo")
        con_proxy = {c["carta"] for c in cliente.get("/api/carrito").json()["cartas"]}
        with Sesion() as sesion:
            importar_manabox(sesion, encabezado + "\n" + fila.format(id=SOL_RING_40K, proxy="false"), "Pepe", "Todo")
        sin_sol_ring = {c["carta"] for c in cliente.get("/api/carrito").json()["cartas"]}

    assert con_proxy == {"Sol Ring", "Defile"}
    assert sin_sol_ring == {"Defile"}
