"""Mazos y carta suelta desde la API web (F3 de `coleccion-mazos.md`).

Con la base sembrada por el pipeline de `tests/test_api.py` (Sol Ring y Defile del mazo de
Sheoldred, de Pepe, con ofertas locales), el catálogo de Scryfall de los fixtures reales
de la F3 y el pricelist real recortado de la F2b.
"""
from pathlib import Path
from typing import Callable

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from src import catalogo_scryfall as cs
from src.analytics import valor_coleccion
from src.db import catalogo as db_catalogo
from src.mazos import importar_a_wishlist, parsear_texto
from tests.test_api import _cliente, base, entorno  # noqa: F401  (fixtures)

MOXFIELD = Path(__file__).parent / "fixtures" / "moxfield"
MANABOX = Path(__file__).parent / "fixtures" / "manabox"
SCRYFALL = Path(__file__).parent / "fixtures" / "scryfall"  # trae la Sol Ring 40K 250
SHEOLDRED = "Sheoldred, the Apocalypse"


@pytest.fixture
def catalogo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[[], Session]:
    motor = create_engine(f"sqlite:///{(tmp_path / 'catalogo.db').as_posix()}")
    db_catalogo.asegurar_esquema(motor)
    with Session(motor) as s:
        for carpeta in (MOXFIELD, MANABOX, SCRYFALL):
            cs.cargar_archivo(s, "oracle_cards", carpeta / "oracle_cards.jsonl", "v1")
        for carpeta in (MOXFIELD, MANABOX, SCRYFALL):
            cs.cargar_archivo(s, "default_cards", carpeta / "default_cards.jsonl", "v1")
    fabrica = lambda: Session(motor)  # noqa: E731
    monkeypatch.setattr(db_catalogo, "sesion_si_hay_catalogo", fabrica)
    monkeypatch.setattr(valor_coleccion, "ARCHIVO_PRICELIST", MANABOX / "ck_pricelist.json")
    return fabrica


def _con_lista(base) -> int:
    """Le da al mazo de Sheoldred (sembrado antes de la F3) su lista completa."""
    _, Sesion, _ = base
    with Sesion() as sesion:
        importar_a_wishlist(sesion, parsear_texto("1 Sol Ring (40K) 250\n1 Defile\n8 Swamp"),
                            nombre_mazo=SHEOLDRED, dueno="Pepe")
    return 1


def _id(cliente) -> int:
    return next(m["id"] for m in cliente.get("/api/mazos").json()["mazos"] if m["nombre"] == SHEOLDRED)


def test_un_mazo_de_antes_de_la_f3_avisa_que_no_tiene_su_lista(base, entorno, catalogo) -> None:
    with _cliente(base, entorno) as cliente:
        mazo = next(m for m in cliente.get("/api/mazos").json()["mazos"] if m["nombre"] == SHEOLDRED)
    assert mazo["sin_lista"] is True and mazo["cartas"] == 0


def test_el_detalle_cuesta_lo_que_cuestan_los_pedidos_locales(base, entorno, catalogo) -> None:
    with _cliente(base, entorno) as cliente:
        _con_lista(base)
        detalle = cliente.get(f"/api/mazos/{_id(cliente)}").json()

    assert detalle["cartas"] == 10 and detalle["distintas"] == 2 and detalle["faltan"] == 2
    swamp = next(e for e in detalle["entradas"] if e["carta_nombre"] == "Swamp")
    assert swamp["basica"] is True and swamp["precio_clp"] is None
    sol = next(e for e in detalle["entradas"] if e["carta_nombre"] == "Sol Ring")
    assert (sol["set_code"], sol["numero"], sol["origen_precio"]) == ("40k", "250", "local")
    assert sol["tienda"] and sol["precio_clp"] > 0
    # Todo tiene oferta local: el total es el de los pedidos, con su entrega.
    costo = detalle["costo"]
    assert costo["referencia_clp"] == 0 and costo["total_clp"] == costo["local_clp"] > 0
    assert costo["pedidos"]


def test_armar_y_desarmar_desde_la_api(base, entorno, catalogo) -> None:
    with _cliente(base, entorno) as cliente:
        _con_lista(base)
        mazo_id = _id(cliente)
        previa = cliente.post(f"/api/mazos/{mazo_id}/armado", json={"armado": True, "guardar": False}).json()
        sigue = cliente.get(f"/api/mazos/{mazo_id}").json()
        armado = cliente.post(f"/api/mazos/{mazo_id}/armado", json={"armado": True}).json()
        con_todo = cliente.get(f"/api/mazos/{mazo_id}").json()
        carrito = cliente.get("/api/carrito").json()
        desarmado = cliente.post(f"/api/mazos/{mazo_id}/armado", json={"armado": False}).json()
        de_vuelta = cliente.get(f"/api/mazos/{mazo_id}").json()

    # Defile y Swamp no están en el catálogo de la prueba: no se pueden armar y lo dice.
    assert previa["guardado"] is False and previa["cambios"]["copias"] == 1 and sigue["armado"] is None
    assert sorted(e["motivo"].split("'")[1] for e in previa["errores"]) == ["Defile", "Swamp"]
    assert armado["ya_no_le_faltan"] == ["Sol Ring"]
    assert con_todo["armado"] is not None and con_todo["faltan"] == 1
    assert [c["carta"] for c in carrito["cartas"]] == ["Defile"]  # la Sol Ring del mazo armado ya no se compra
    assert desarmado["sacadas"] == 1 and de_vuelta["faltan"] == 2


def test_una_carta_suelta(base, entorno, catalogo) -> None:
    with _cliente(base, entorno) as cliente:
        nombres = cliente.get("/api/coleccion/buscar", params={"q": "dam"}).json()["cartas"]
        impresiones = cliente.get("/api/coleccion/impresiones", params={"nombre": "Damn"}).json()["impresiones"]
        etched = next(i for i in impresiones if "etched" in i["acabados"])
        pedido = {"dueno": "Mari", "scryfall_id": etched["scryfall_id"], "acabado": "etched", "cantidad": 1}
        primera = cliente.post("/api/coleccion/carta", json=pedido).json()
        segunda = cliente.post("/api/coleccion/carta", json=pedido).json()
        mari = cliente.get("/api/coleccion", params={"dueno": "Mari"}).json()

    assert nombres[0] == "Damn"
    assert primera == {"carta": "Damn", "lista": "Sueltas", "cantidad": 1} and segunda["cantidad"] == 2
    [copia] = mari["copias"]
    assert (copia["acabado"], copia["cantidad"], copia["precio_usd"]) == ("etched", 2, 3.99)


def test_sin_catalogo_la_carta_suelta_lo_dice(base, entorno, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(db_catalogo, "sesion_si_hay_catalogo", lambda: None)
    with _cliente(base, entorno) as cliente:
        respuesta = cliente.get("/api/coleccion/buscar", params={"q": "sol"})
    assert respuesta.status_code == 409 and "actualizar_catalogo" in respuesta.json()["detail"]


def test_volver_a_importar_un_mazo_de_antes_de_la_f3(base, entorno, catalogo, monkeypatch: pytest.MonkeyPatch) -> None:
    import json

    from src.api.rutas import mazos as ruta_mazos
    from src.db.models import Mazo
    from src.mazos import parsear_moxfield

    datos = json.loads((MOXFIELD / "mazo_priest.json").read_text(encoding="utf-8"))
    monkeypatch.setattr(ruta_mazos, "descargar_mazo", lambda url: parsear_moxfield(datos))
    _, Sesion, _ = base
    with _cliente(base, entorno) as cliente:
        mazo_id = _id(cliente)
        sin_url = cliente.post(f"/api/mazos/{mazo_id}/reimportar")
        with Sesion() as sesion:
            sesion.get(Mazo, mazo_id).fuente_url = "https://moxfield.com/decks/J66hAYatT3yGS_koIQXXEw"
            sesion.commit()
        hecho = cliente.post(f"/api/mazos/{mazo_id}/reimportar").json()
        detalle = cliente.get(f"/api/mazos/{mazo_id}").json()

    assert sin_url.status_code == 422
    assert (hecho["mazo"], hecho["dueno"]) == (SHEOLDRED, "Pepe") and hecho["entradas"] == 7  # se conservan
    assert detalle["sin_lista"] is False and detalle["cartas"] == 35 and detalle["identidad"] == "W"


def test_volver_a_importar_respeta_las_secciones_con_que_se_importo(base, entorno, catalogo,
                                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    import json

    from src.api.rutas import mazos as ruta_mazos
    from src.db.wishlist import membresias
    from src.mazos import parsear_moxfield

    descargado = parsear_moxfield(json.loads((MOXFIELD / "mazo_priest.json").read_text(encoding="utf-8")))
    descargado.url = "https://moxfield.com/decks/J66hAYatT3yGS_koIQXXEw"
    monkeypatch.setattr(ruta_mazos, "descargar_mazo", lambda url: descargado)
    _, Sesion, _ = base
    with Sesion() as sesion:
        importar_a_wishlist(sesion, descargado, ("comandante", "mainboard", "sideboard"), dueno="Pepe")
    with _cliente(base, entorno) as cliente:
        mazo_id = next(m["id"] for m in cliente.get("/api/mazos").json()["mazos"] if m["nombre"] == descargado.nombre)
        hecho = cliente.post(f"/api/mazos/{mazo_id}/reimportar").json()
        sin_previa = cliente.post(f"/api/mazos/{mazo_id}/armado", json={"armado": False, "guardar": False})
    # Con las secciones por defecto, la del sideboard pasaba a "salió del mazo" y dejaba de buscarse.
    assert hecho["salieron"] == []
    with Sesion() as sesion:
        assert any(m.en_mazo for m in membresias(sesion)["Crashing Drawbridge"])
    assert sin_previa.status_code == 422


def test_la_carta_suelta_no_acepta_un_acabado_que_esa_impresion_no_tiene(base, entorno, catalogo) -> None:
    with _cliente(base, entorno) as cliente:
        impresiones = cliente.get("/api/coleccion/impresiones", params={"nombre": "Sol Ring"}).json()["impresiones"]
        sin_etched = next(i for i in impresiones if "etched" not in i["acabados"])
        respuesta = cliente.post("/api/coleccion/carta", json={"dueno": "Pepe", "scryfall_id": sin_etched["scryfall_id"],
                                                               "acabado": "etched", "cantidad": 1})
    assert respuesta.status_code == 422 and "no existe en etched" in respuesta.json()["detail"]


def test_corregir_una_carta_del_mazo_desde_la_api(base, entorno, catalogo) -> None:
    with _cliente(base, entorno) as cliente:
        _con_lista(base)
        mazo_id = _id(cliente)
        sol = next(e for e in cliente.get(f"/api/mazos/{mazo_id}").json()["entradas"] if e["carta_nombre"] == "Sol Ring")
        # La Sol Ring 40K 250 era en realidad la 250★, que solo existe en foil.
        mal = cliente.post(f"/api/mazos/{mazo_id}/entradas/{sol['id']}",
                           json={"scryfall_id": "6714ffab-5950-4cb7-9b25-d7423dda9ccc", "acabado": "nonfoil"})
        bien = cliente.post(f"/api/mazos/{mazo_id}/entradas/{sol['id']}",
                            json={"scryfall_id": "6714ffab-5950-4cb7-9b25-d7423dda9ccc", "acabado": "foil"})
        despues = next(e for e in cliente.get(f"/api/mazos/{mazo_id}").json()["entradas"] if e["carta_nombre"] == "Sol Ring")

    assert mal.status_code == 422 and "no existe en nonfoil" in mal.json()["detail"]
    assert bien.status_code == 200 and bien.json()["armado"] is False
    assert (despues["numero"], despues["acabado"], despues["editada"]) == ("250★", "foil", True)


def test_el_analisis_del_mazo_con_sus_fuentes(base, entorno, catalogo, monkeypatch: pytest.MonkeyPatch) -> None:
    from src import spellbook

    llamadas = []
    monkeypatch.setattr(spellbook, "consultar", lambda comandantes, principal: llamadas.append(principal) or None)
    with _cliente(base, entorno) as cliente:
        _con_lista(base)
        mazo_id = _id(cliente)
        analisis = cliente.get(f"/api/mazos/{mazo_id}/analisis").json()

    # Sol Ring está en el catálogo de la prueba (valor de maná 1); Defile y Swamp no.
    assert analisis["curva"]["barras"][1]["cartas"] == 1 and analisis["sin_catalogo"] == ["Defile", "Swamp"]
    # Spellbook no respondió: el estimado lo dice y la fuente queda vacía.
    assert analisis["fuentes"]["spellbook"] is None and analisis["bracket"]["combos_revisados"] is False
    assert analisis["fuentes"]["moxfield"]["estimado"] is None and llamadas


def test_sin_lista_no_hay_analisis(base, entorno, catalogo) -> None:
    with _cliente(base, entorno) as cliente:
        respuesta = cliente.get(f"/api/mazos/{_id(cliente)}/analisis")
    assert respuesta.status_code == 422


def test_el_analisis_no_se_cae_sin_commander_salt_ni_estadisticas(base, entorno, catalogo,
                                                                   monkeypatch: pytest.MonkeyPatch) -> None:
    from src import commander_salt, spellbook
    from src.db.models import Mazo

    monkeypatch.setattr(spellbook, "consultar", lambda comandantes, principal: None)
    monkeypatch.setattr(commander_salt, "consultar_mazo",
                        lambda url, clave: {"comandante": "sheoldred_the_apocalypse", "categorias": {}, "bracket": 3,
                                            "bracket_continuo": 3.7, "poder": 6.9, "salt": 10.0, "arquetipo": None,
                                            "categoria": None, "resena": None, "criterios": {}, "razones": [],
                                            "subirlo": [], "bajarlo": [], "combos": 0, "enlace": None})
    monkeypatch.setattr(commander_salt, "consultar_estadisticas", lambda comandante, bracket: None)
    _, Sesion, _ = base
    with _cliente(base, entorno) as cliente:
        _con_lista(base)
        mazo_id = _id(cliente)
        with Sesion() as sesion:
            sesion.get(Mazo, mazo_id).fuente_url = "https://moxfield.com/decks/LFKfAemPYnmSvpMIdjELCA"
            sesion.commit()
        respuesta = cliente.get(f"/api/mazos/{mazo_id}/analisis")

    assert respuesta.status_code == 200
    datos = respuesta.json()
    # El mazo de la prueba no tiene sección comandante: identidad desconocida, y la plantilla lo dice bien.
    assert datos["identidad"] is None and datos["fuentes"]["commander_salt"]["bracket"] == 3
    assert "no respondió" in datos["plantilla"]["detalle"]


def test_mejorar_un_mazo_desde_la_api(base, entorno, catalogo, monkeypatch: pytest.MonkeyPatch) -> None:
    import json

    from src import commander_salt, edhrec, spellbook
    from src.mazos import parsear_moxfield

    monkeypatch.setattr(spellbook, "consultar", lambda comandantes, principal: None)
    monkeypatch.setattr(commander_salt, "consultar_mazo", lambda url, clave: None)
    # EDHREC sin red: su respuesta real recortada (K'rrik en el 4), para ver que el dato llega.
    respuesta = json.loads((Path(__file__).parent / "fixtures" / "edhrec" / "krrik_optimized.json").read_text(encoding="utf-8"))
    pedidos = []
    monkeypatch.setattr(edhrec, "consultar", lambda comandantes, bracket, ahora=None, tema=None: pedidos.append(bracket) or edhrec.resumir(respuesta, bracket))
    _, Sesion, _ = base
    with Sesion() as sesion:
        importar_a_wishlist(sesion, parsear_moxfield(json.loads((MOXFIELD / "mazo_priest.json").read_text(encoding="utf-8"))),
                            dueno="Pepe")
    with _cliente(base, entorno) as cliente:
        mazos = {m["nombre"]: m["id"] for m in cliente.get("/api/mazos").json()["mazos"]}
        priest = cliente.post(f"/api/mazos/{mazos['Priest of Phyrexia | Phyrexian Themed (duplicated from fawk)']}/mejorar",
                              json={"cambios": 2, "bracket_objetivo": 3})
        _con_lista(base)
        sin_comandante = cliente.post(f"/api/mazos/{_id(cliente)}/mejorar", json={"cambios": 2})
        fuera_de_rango = cliente.post(f"/api/mazos/{_id(cliente)}/mejorar", json={"cambios": 99})

    assert priest.status_code == 200
    datos = priest.json()
    assert datos["ok"] and datos["modo"] == "coleccion" and "Command Zone" in datos["fuente_pisos"]
    # EDHREC del bracket objetivo, a la vista: cada carta que entra o sale trae su dato (o null).
    assert pedidos[0] == 3 and datos["edhrec"]["mazos"] == 1913
    assert datos["edhrec"]["enlace"].startswith("https://edhrec.com/commanders/")
    assert all("edhrec" in c for c in datos["entran"] + datos["salen"])
    assert sin_comandante.status_code == 422 and fuera_de_rango.status_code == 422


def test_armar_un_mazo_desde_la_api(base, entorno, catalogo, monkeypatch: pytest.MonkeyPatch) -> None:
    """El buscador de comandantes, la validación y lo que dice cuando la colección no alcanza
    (el catálogo de prueba trae pocas cartas). Sin red: EDHREC no responde."""
    from src import edhrec

    ATRAXA = "Atraxa, Praetors' Voice"
    monkeypatch.setattr(edhrec, "consultar", lambda comandantes, bracket, ahora=None, tema=None: None)
    with _cliente(base, entorno) as cliente:
        sugerencias = cliente.get("/api/mazos/comandantes", params={"q": "atra"}).json()["comandantes"]
        # Sin signos: "krrik" encuentra a K'rrik; acá, "praetorsvoice" a Atraxa, Praetors' Voice.
        sin_signos = cliente.get("/api/mazos/comandantes", params={"q": "praetorsvoice"}).json()["comandantes"]
        no_comandante = cliente.post("/api/mazos/armar", json={"comandante": "Sol Ring", "dueno": "Pepe"})
        corta = cliente.post("/api/mazos/armar", json={"comandante": ATRAXA, "dueno": "Pepe", "bracket_objetivo": 4})
        fuera_de_rango = cliente.post("/api/mazos/armar", json={"comandante": ATRAXA, "dueno": "Pepe", "bracket_objetivo": 9})
    assert ATRAXA in sugerencias and ATRAXA in sin_signos
    assert no_comandante.status_code == 422 and "no puede ser comandante" in no_comandante.json()["detail"]
    assert fuera_de_rango.status_code == 422
    datos = corta.json()
    assert corta.status_code == 200 and not datos["ok"] and "cartas jugables" in datos["motivo"]



def test_armar_un_cuatro_elige_el_regimen_por_edhtop16(base, entorno, catalogo, monkeypatch: pytest.MonkeyPatch) -> None:
    """Un 4 cuyo comandante se juega en cEDH (20+ entradas en EDHTop16) va al régimen casi cEDH;
    si EDHTop16 no responde, sale casual y lo dice (no se sabe si se juega en cEDH)."""
    from src import edhrec, edhtop16

    ATRAXA = "Atraxa, Praetors' Voice"
    monkeypatch.setattr(edhrec, "consultar", lambda comandantes, bracket, ahora=None, tema=None: None)
    pedido = {"comandante": ATRAXA, "dueno": "Pepe", "bracket_objetivo": 4, "presupuesto_clp": 1000000}
    with _cliente(base, entorno) as cliente:
        monkeypatch.setattr(edhtop16, "staples", lambda comandantes: {"entradas": 300, "cartas": {"Sol Ring": 0.9}})
        cedh = cliente.post("/api/mazos/armar", json=pedido).json()
        monkeypatch.setattr(edhtop16, "staples", lambda comandantes: None)
        sin_red = cliente.post("/api/mazos/armar", json=pedido).json()
    assert cedh["regimen"] == "cedh" and cedh["entradas_cedh"] == 300 and cedh["aviso_regimen"] is None
    assert sin_red["regimen"] is None and "no respondió" in sin_red["aviso_regimen"]


def test_armar_elige_el_arquetipo_del_comandante(base, entorno, catalogo, monkeypatch: pytest.MonkeyPatch) -> None:
    """El de más mazos por defecto; uno que no está en la lista se ignora; "ninguno" arma sin
    arquetipo; sin mazo promedio se avisa (y no se informa como aplicado)."""
    from src import edhrec

    ATRAXA = "Atraxa, Praetors' Voice"
    general = {"mazos": 900, "bracket": None, "cartas": {}, "slug": "atraxa-praetors-voice",
               "arquetipos": [{"slug": "superfriends", "nombre": "Superfriends", "mazos": 400},
                              {"slug": "counters", "nombre": "+1/+1 Counters", "mazos": 300}]}
    pedidos = []

    def consultar(comandantes, bracket, ahora=None, tema=None):
        pedidos.append(tema)
        return general if bracket is None and tema is None else None
    monkeypatch.setattr(edhrec, "consultar", consultar)
    monkeypatch.setattr(edhrec, "mazo_promedio", lambda comandantes, tema=None, bracket=None, ahora=None: None)
    pedido = {"comandante": ATRAXA, "dueno": "Pepe", "bracket_objetivo": 3}
    with _cliente(base, entorno) as cliente:
        auto = cliente.post("/api/mazos/armar", json=pedido).json()
        otro = cliente.post("/api/mazos/armar", json={**pedido, "arquetipo": "counters"}).json()
        raro = cliente.post("/api/mazos/armar", json={**pedido, "arquetipo": "no-existe"}).json()
        sin = cliente.post("/api/mazos/armar", json={**pedido, "arquetipo": "ninguno"}).json()
    assert [a["slug"] for a in auto["arquetipos"]] == ["superfriends", "counters"]
    assert auto["arquetipo"]["slug"] == "superfriends" and "mazo promedio" in auto["aviso_arquetipo"]
    assert otro["arquetipo"]["slug"] == "counters"
    assert raro["arquetipo"]["slug"] == "superfriends" and "no-existe" not in pedidos
    assert sin["arquetipo"] is None and sin["aviso_arquetipo"] is None
