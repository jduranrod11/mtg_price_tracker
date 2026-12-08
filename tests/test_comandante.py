"""Cambiar el comandante de un mazo ya cargado (2026-12-07).

El mazo que Matías pegó no traía la línea «Commander»: sus 100 cartas quedaron en el principal y
el mazo, sin comandante. El usuario pidió poder elegirlo (o probar otro) **con cuidado**: los
avisos de un comandante ilegal o que no calza con el mazo. Las cartas de las reglas de compañeros
son filas reales del catálogo de Scryfall (2026-12-07), copiadas tal cual en lo que se usa.
"""
from typing import Optional

import pytest

from src.analytics import comandante as reglas
from src.db.modelos_catalogo import CartaOracle
from src.mazos import COMANDANTE, MAINBOARD, CartaImportada, importar_a_wishlist, parsear_texto, poner_comandantes
from tests.test_api import _cliente, base, entorno  # noqa: F401  (fixtures)
from tests.test_api_mazos import catalogo  # noqa: F401  (fixture: Ekthi, Damn, Sol Ring, Shadowspear...)

REGLA_PARTNER = "Partner (You can have two commanders if both have partner.)"
REALES = {
    "Thrasios, Triton Hero": ("Legendary Creature — Merfolk Wizard", REGLA_PARTNER, '["Partner", "Scry"]', "legal", "UG"),
    "Tymna the Weaver": ("Legendary Creature — Human Cleric", REGLA_PARTNER, '["Lifelink", "Partner"]', "legal", "WB"),
    "Pir, Imaginative Rascal": ("Legendary Creature — Human", "Partner with Toothy, Imaginary Friend (When this creature enters...)",
                                '["Partner with", "Partner"]', "legal", "G"),
    "Toothy, Imaginary Friend": ("Legendary Creature — Illusion", "Partner with Pir, Imaginative Rascal (When this creature enters...)",
                                 '["Partner with", "Partner"]', "legal", "U"),
    "Wilson, Refined Grizzly": ("Legendary Creature — Bear Warrior", "Choose a Background (You can have a Background as a second commander.)",
                                '["Reach", "Vigilance", "Choose a background", "Trample", "Ward"]', "legal", "G"),
    "Dungeon Delver": ("Legendary Enchantment — Background", "Commander creatures you own have ...", "[]", "legal", "U"),
    "Teferi, Temporal Archmage": ("Legendary Planeswalker — Teferi", "Teferi, Temporal Archmage can be your commander.", '[]', "legal", "U"),
    "Shadowspear": ("Legendary Artifact — Equipment", "Equipped creature gets +1/+1 and has trample and lifelink.", '["Equip"]', "legal", ""),
    "Golos, Tireless Pilgrim": ("Legendary Artifact Creature — Scout", "When Golos enters, ...", "[]", "banned", "WUBRG"),
    # Variantes de Partner: Scryfall las guarda todas como la palabra clave "Partner"; solo el texto
    # las distingue (lo encontró `revisor-reglas`: Ellie pasaba con Thrasios).
    "Ellie, Brick Master": ("Legendary Creature — Human Survivor", "Partner—Survivors (You can have two commanders if both have this ability.)",
                            '["Partner"]', "legal", "R"),
    "Joel, Resolute Survivor": ("Legendary Creature — Human Survivor", "Partner—Survivors (You can have two commanders if both have this ability.)",
                                '["Partner"]', "legal", "G"),
    "Sophina, Spearsage Deserter": ("Legendary Creature — Human Warrior", "Partner—Friends forever (You can have two commanders if both have this ability.)",
                                    '["Partner"]', "legal", "W"),
    "Sol Ring": ("Artifact", "{T}: Add {C}{C}.", "[]", "legal", ""),
}


def _carta(nombre: str) -> CartaOracle:
    tipo, texto, claves, legal, identidad = REALES[nombre]
    return CartaOracle(oracle_id=nombre, nombre=nombre, layout="normal", tipo=tipo, texto=texto,
                       palabras_clave=claves, legal_commander=legal, identidad_color=identidad)


def _codigos(*comandantes: str, mazo: Optional[list] = None) -> set:
    mazo = mazo if mazo is not None else [("Relleno", 100 - len(comandantes), None)]
    return {a["codigo"] for a in reglas.validar([(n, _carta(n)) for n in comandantes], mazo)}


@pytest.mark.parametrize("pareja", [("Thrasios, Triton Hero", "Tymna the Weaver"),
                                    ("Pir, Imaginative Rascal", "Toothy, Imaginary Friend"),
                                    ("Wilson, Refined Grizzly", "Dungeon Delver")])
def test_las_parejas_legales_no_avisan(pareja) -> None:
    assert _codigos(*pareja) == set()


def test_partner_with_solo_vale_con_el_nombrado() -> None:
    assert "pareja" in _codigos("Pir, Imaginative Rascal", "Thrasios, Triton Hero")


def test_cada_variante_de_partner_solo_con_la_misma() -> None:
    assert _codigos("Ellie, Brick Master", "Joel, Resolute Survivor") == set()
    assert "pareja" in _codigos("Ellie, Brick Master", "Thrasios, Triton Hero")
    assert "pareja" in _codigos("Sophina, Spearsage Deserter", "Ellie, Brick Master")


def test_un_background_sin_quien_lo_elija_no_es_comandante() -> None:
    assert "no_puede" in _codigos("Dungeon Delver")
    assert "pareja" in _codigos("Thrasios, Triton Hero", "Dungeon Delver")


def test_lo_que_no_puede_mandar() -> None:
    assert "no_puede" in _codigos("Sol Ring")                     # no es legendaria
    assert "no_puede" in _codigos("Shadowspear")                  # legendaria, pero no criatura
    assert _codigos("Teferi, Temporal Archmage") == set()         # su texto dice que puede
    assert "prohibida" in _codigos("Golos, Tireless Pilgrim")


def test_la_identidad_y_el_tamano_del_mazo() -> None:
    mazo = [("Sol Ring", 1, _carta("Sol Ring")), ("Thrasios, Triton Hero", 1, _carta("Thrasios, Triton Hero"))]
    avisos = reglas.validar([("Tymna the Weaver", _carta("Tymna the Weaver"))], mazo)
    identidad = next(a for a in avisos if a["codigo"] == "identidad")
    assert identidad["gravedad"] == "aviso" and identidad["cartas"] == ["Thrasios, Triton Hero"]
    assert "3 cartas" in next(a for a in avisos if a["codigo"] == "tamano")["mensaje"]


def test_poner_comandantes_mueve_una_copia_y_conserva_la_impresion() -> None:
    cartas = [CartaImportada("Viejo", 1, COMANDANTE), CartaImportada("Nuevo", 1, MAINBOARD, set_code="neo", numero="8"),
              CartaImportada("Otra", 2, MAINBOARD)]
    despues = poner_comandantes(cartas, ["Nuevo"])
    assert [(c.nombre, c.seccion, c.set_code) for c in despues] == [
        ("Viejo", MAINBOARD, None), ("Otra", MAINBOARD, None), ("Nuevo", COMANDANTE, "neo")]
    sin_viejo = poner_comandantes(cartas, ["Nuevo"], quitar=["Viejo"])
    assert "Viejo" not in [c.nombre for c in sin_viejo]
    nuevo_de_afuera = poner_comandantes(cartas, ["Afuera"])
    assert ("Afuera", COMANDANTE, 1) in [(c.nombre, c.seccion, c.cantidad) for c in nuevo_de_afuera]


def _mazo_sin_comandante(base) -> None:  # noqa: F811
    """Como el de Matías: pegado sin la línea «Commander»."""
    _, Sesion, _ = base
    with Sesion() as sesion:
        importar_a_wishlist(sesion, parsear_texto("1 Ekthi, Contaminator Priest\n1 Idyllic Tutor\n1 Damn\n1 Sol Ring\n96 Plains"),
                            nombre_mazo="Mazo pegado", dueno="Pepe")


def _id(cliente) -> int:
    return next(m["id"] for m in cliente.get("/api/mazos").json()["mazos"] if m["nombre"] == "Mazo pegado")


def test_un_mazo_sin_comandante_lo_dice_y_ofrece_los_suyos(base, entorno, catalogo) -> None:  # noqa: F811
    _mazo_sin_comandante(base)
    with _cliente(base, entorno) as cliente:
        detalle = cliente.get(f"/api/mazos/{_id(cliente)}").json()
    assert [a["codigo"] for a in detalle["avisos_comandante"]] == ["sin_comandante"]
    assert detalle["posibles_comandantes"] == ["Ekthi, Contaminator Priest"]


def test_elegir_el_comandante_con_vista_previa_y_avisos(base, entorno, catalogo) -> None:  # noqa: F811
    _mazo_sin_comandante(base)
    with _cliente(base, entorno) as cliente:
        mazo_id = _id(cliente)
        previa = cliente.post(f"/api/mazos/{mazo_id}/comandante", json={"comandantes": ["ekthi, contaminator priest"]})
        # Damn (WB) no calza con Ekthi (W): aviso, y la vista previa no guardó nada.
        assert previa.status_code == 200 and previa.json()["guardado"] is False
        assert previa.json()["comandantes"] == ["Ekthi, Contaminator Priest"]
        assert [(a["codigo"], a["cartas"]) for a in previa.json()["avisos"]] == [("identidad", ["Damn"])]
        assert cliente.get(f"/api/mazos/{mazo_id}").json()["comandantes"] == []
        sin_aceptar = cliente.post(f"/api/mazos/{mazo_id}/comandante",
                                   json={"comandantes": ["Ekthi, Contaminator Priest"], "guardar": True})
        assert sin_aceptar.status_code == 409
        hecho = cliente.post(f"/api/mazos/{mazo_id}/comandante",
                             json={"comandantes": ["Ekthi, Contaminator Priest"], "guardar": True, "aceptar_avisos": True})
        assert hecho.status_code == 200 and hecho.json()["guardado"] is True
        detalle = cliente.get(f"/api/mazos/{mazo_id}").json()
    assert detalle["comandantes"] == ["Ekthi, Contaminator Priest"] and detalle["identidad"] == "W"
    assert detalle["cartas"] == 100   # se movió desde el principal: no entra una copia más
    assert [a["codigo"] for a in detalle["avisos_comandante"]] == ["identidad"]


def test_una_carta_que_no_puede_ser_comandante_es_un_error(base, entorno, catalogo) -> None:  # noqa: F811
    _mazo_sin_comandante(base)
    with _cliente(base, entorno) as cliente:
        previa = cliente.post(f"/api/mazos/{_id(cliente)}/comandante", json={"comandantes": ["Sol Ring"]}).json()
    assert {(a["codigo"], a["gravedad"]) for a in previa["avisos"]} >= {("no_puede", "error")}


def test_volver_a_importar_respeta_el_comandante_elegido(base, entorno, catalogo) -> None:  # noqa: F811
    _mazo_sin_comandante(base)
    with _cliente(base, entorno) as cliente:
        mazo_id = _id(cliente)
        cliente.post(f"/api/mazos/{mazo_id}/comandante", json={"comandantes": ["Ekthi, Contaminator Priest"],
                                                               "guardar": True, "aceptar_avisos": True})
        _mazo_sin_comandante(base)   # la misma lista otra vez, todavía sin «Commander»
        detalle = cliente.get(f"/api/mazos/{mazo_id}").json()
    assert detalle["comandantes"] == ["Ekthi, Contaminator Priest"] and detalle["cartas"] == 100


def test_cambiar_el_comandante_no_saca_lo_agregado_desde_la_wishlist(base, entorno, catalogo) -> None:  # noqa: F811
    """Una carta agregada al mazo desde la wishlist no tiene entrada en la lista: la sincronización
    completa la daba por salida del mazo (lo encontró `revisor-reglas`)."""
    _mazo_sin_comandante(base)
    with _cliente(base, entorno) as cliente:
        mazo_id = _id(cliente)
        assert cliente.post("/api/ajustes/wishlist", json={"nombre": "Shadowspear", "mazo": "Mazo pegado"}).status_code == 201
        antes = {e["carta_nombre"] for e in cliente.get(f"/api/mazos/{mazo_id}").json()["entradas"]}
        cliente.post(f"/api/mazos/{mazo_id}/comandante", json={"comandantes": ["Ekthi, Contaminator Priest"],
                                                               "guardar": True, "aceptar_avisos": True})
        detalle = cliente.get(f"/api/mazos/{mazo_id}").json()
    _, Sesion, _ = base
    from src.db.models import MazoCarta
    with Sesion() as sesion:
        fila = sesion.query(MazoCarta).filter(MazoCarta.mazo_id == mazo_id, MazoCarta.carta_nombre == "Shadowspear").one()
        assert fila.en_mazo is True
        ekthi = sesion.query(MazoCarta).filter(MazoCarta.mazo_id == mazo_id,
                                               MazoCarta.carta_nombre == "Ekthi, Contaminator Priest").one()
        assert ekthi.seccion == COMANDANTE and ekthi.en_mazo is True
    assert {e["carta_nombre"] for e in detalle["entradas"]} == antes


def test_una_carta_fuera_del_catalogo_no_se_acepta_nunca(base, entorno, catalogo) -> None:  # noqa: F811
    _mazo_sin_comandante(base)
    with _cliente(base, entorno) as cliente:
        r = cliente.post(f"/api/mazos/{_id(cliente)}/comandante",
                         json={"comandantes": ["Ekthy Contaminatr"], "guardar": True, "aceptar_avisos": True})
    assert r.status_code == 422


def test_una_lista_pegada_con_commander_manda_sobre_la_eleccion(base, entorno, catalogo) -> None:  # noqa: F811
    """2026-12-08 (deuda de `coleccion-mazos.md`): la elección quedaba pegada. Una lista pegada que
    declara su comandante lo está eligiendo: manda ella y la elección se olvida."""
    _mazo_sin_comandante(base)
    _, Sesion, _ = base
    with _cliente(base, entorno) as cliente:
        mazo_id = _id(cliente)
        cliente.post(f"/api/mazos/{mazo_id}/comandante", json={"comandantes": ["Ekthi, Contaminator Priest"],
                                                               "guardar": True, "aceptar_avisos": True})
        assert cliente.get(f"/api/mazos/{mazo_id}").json()["comandante_elegido"] is True
        with Sesion() as sesion:
            importar_a_wishlist(sesion, parsear_texto("Commander\n1 Damn\nDeck\n1 Ekthi, Contaminator Priest\n1 Sol Ring"),
                                nombre_mazo="Mazo pegado", dueno="Pepe")
        detalle = cliente.get(f"/api/mazos/{mazo_id}").json()
    assert detalle["comandantes"] == ["Damn"] and detalle["comandante_elegido"] is False


def test_volver_al_comandante_de_la_fuente(base, entorno, catalogo, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    from src.api.rutas import mazos as ruta_mazos
    from src.db.models import Mazo

    fuente = parsear_texto("Commander\n1 Ekthi, Contaminator Priest\nDeck\n1 Idyllic Tutor\n1 Damn\n1 Sol Ring\n96 Plains")
    fuente.url = "https://moxfield.com/decks/de-prueba"
    monkeypatch.setattr(ruta_mazos, "descargar_mazo", lambda url: fuente)
    _mazo_sin_comandante(base)
    _, Sesion, _ = base
    with _cliente(base, entorno) as cliente:
        mazo_id = _id(cliente)
        assert cliente.post(f"/api/mazos/{mazo_id}/comandante/fuente").status_code == 422   # sin fuente
        with Sesion() as sesion:
            sesion.get(Mazo, mazo_id).fuente_url = fuente.url
            sesion.commit()
        cliente.post(f"/api/mazos/{mazo_id}/comandante", json={"comandantes": ["Sol Ring"], "guardar": True,
                                                               "aceptar_avisos": True})
        cliente.post(f"/api/mazos/{mazo_id}/reimportar")     # Moxfield trae el suyo, pero manda la elección
        assert cliente.get(f"/api/mazos/{mazo_id}").json()["comandantes"] == ["Sol Ring"]
        assert cliente.post(f"/api/mazos/{mazo_id}/comandante/fuente").status_code == 200
        detalle = cliente.get(f"/api/mazos/{mazo_id}").json()
    assert detalle["comandantes"] == ["Ekthi, Contaminator Priest"] and detalle["comandante_elegido"] is False
