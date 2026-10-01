"""Identificación de tokens contra Scryfall (`src/identidad_tokens.py`).

No sale a la red: se le inyecta una sesión falsa que responde con **fragmentos
reales** de la API, recortados de las respuestas del 2026-09-17. La
identificación de verdad se verificó a mano, como el resto de lo que toca la
red (`Dowsing Dagger`, `Ral, Crackling Wit`).
"""

import pytest

from src.identidad_tokens import (
    IdentidadToken,
    TokenNoIdentificado,
    _ficha,
    _parte_calza,
    identificar,
    nombres_generadores,
)

# --- Fragmentos reales de Scryfall -----------------------------------------

PARTE_TOKEN_PLANT = {
    "component": "token",
    "name": "Plant",
    "type_line": "Token Creature — Plant",
    "id": "642d1d93-22d0-43f9-8691-6790876185a0",
    "uri": "https://api.scryfall.com/cards/642d1d93-22d0-43f9-8691-6790876185a0",
}
# Ojo: Scryfall lista el emblema como `combo_piece`, igual que al propio
# planeswalker, y los dos se llaman casi igual.
PARTE_EMBLEMA_RAL = {
    "component": "combo_piece",
    "name": "Ral, Crackling Wit Emblem",
    "type_line": "Emblem",
    "uri": "https://api.scryfall.com/cards/emblema",
}
PARTE_PLANESWALKER_RAL = {
    "component": "combo_piece",
    "name": "Ral, Crackling Wit",
    "type_line": "Legendary Planeswalker — Ral",
    "uri": "https://api.scryfall.com/cards/planeswalker",
}
PARTE_TOKEN_OTTER = {
    "component": "token",
    "name": "Otter",
    "type_line": "Token Creature — Otter",
    "uri": "https://api.scryfall.com/cards/otter",
}

TOKEN_PLANT = {
    "name": "Plant", "power": "0", "toughness": "2",
    "type_line": "Token Creature — Plant",
    "oracle_id": "639d5f0d-d0ea-49bf-9075-12252315601e",
    "set": "txln", "set_name": "Ixalan Tokens", "collector_number": "6",
}


# --- Qué pieza de `all_parts` es el token buscado --------------------------

def test_un_token_se_reconoce_por_su_nombre_pelado():
    assert _parte_calza(PARTE_TOKEN_PLANT, "Plant Token")
    assert not _parte_calza(PARTE_TOKEN_OTTER, "Plant Token")


def test_un_emblema_no_calza_con_el_planeswalker_homonimo():
    """Regresión del error caro: el emblema de Ral vale US$4 y el planeswalker
    US$14. Scryfall lista a los dos como `combo_piece`, así que lo único que
    los separa es el `type_line`."""
    assert _parte_calza(PARTE_EMBLEMA_RAL, "Ral, Crackling Wit Emblem")
    assert not _parte_calza(PARTE_PLANESWALKER_RAL, "Ral, Crackling Wit Emblem")


def test_un_token_no_calza_con_una_pieza_que_no_es_token():
    """`all_parts` trae también la carta generadora y sus piezas de combo."""
    assert not _parte_calza(PARTE_PLANESWALKER_RAL, "Ral, Crackling Wit Token")


def test_la_ficha_dice_quien_es_el_token():
    assert _ficha(TOKEN_PLANT) == "Plant 0/2 · Token Creature — Plant"
    # Un emblema no tiene fuerza ni resistencia y no por eso deja de tener ficha.
    assert _ficha({"name": "Ral, Crackling Wit Emblem", "type_line": "Emblem"}) == (
        "Ral, Crackling Wit Emblem · Emblem"
    )


# --- `generado_por` es texto libre y la coma es ambigua ---------------------

def test_los_generadores_se_prueban_enteros_y_despues_por_coma():
    """"Ral, Crackling Wit" es UNA carta y "Spawnbed Protector, Warping Wail"
    son dos: solo Scryfall sabe cuál es, así que se ofrecen las dos lecturas."""
    assert nombres_generadores("Ral, Crackling Wit") == [
        "Ral, Crackling Wit", "Ral", "Crackling Wit",
    ]
    assert nombres_generadores("Swan Song") == ["Swan Song"]
    assert nombres_generadores("Dowsing Dagger; Khalni Garden") == [
        "Dowsing Dagger", "Khalni Garden",
    ]
    assert nombres_generadores(None) == []
    assert nombres_generadores("   ") == []


# --- Identificación completa, con una sesión de mentira --------------------

class RespuestaFalsa:
    def __init__(self, datos, status_code=200):
        self._datos, self.status_code = datos, status_code

    def json(self):
        return self._datos

    def raise_for_status(self):
        if self.status_code >= 400:
            raise AssertionError(f"status {self.status_code}")


class SesionFalsa:
    """Responde con fragmentos reales según la URL y los parámetros pedidos."""

    def __init__(self, cartas, tokens, prints, homonimas=None):
        self.cartas, self.tokens, self.prints = cartas, tokens, prints
        # Respuesta a `!"<nombre>" -t:token`: sin cartas homónimas, Scryfall da 404.
        self.homonimas = homonimas
        self.pedidos = []

    def get(self, url, params=None, timeout=None):
        self.pedidos.append((url, params))
        if url.endswith("/cards/named"):
            nombre = (params or {}).get("exact")
            if nombre not in self.cartas:
                return RespuestaFalsa({"object": "error"}, status_code=404)
            return RespuestaFalsa(self.cartas[nombre])
        if url.endswith("/cards/search"):
            if (params or {}).get("q", "").startswith("oracleid:"):
                return RespuestaFalsa(self.prints)
            if not self.homonimas:
                return RespuestaFalsa({"object": "error"}, status_code=404)
            return RespuestaFalsa(self.homonimas)
        return RespuestaFalsa(self.tokens[url])


SETS = {
    "txln": {"code": "txln", "name": "Ixalan Tokens", "parent_set_code": "xln"},
    "xln": {"code": "xln", "name": "Ixalan"},
    "plst": {"code": "plst", "name": "The List"},
}


def _sesion_dowsing():
    return SesionFalsa(
        cartas={
            "Dowsing Dagger": {
                "name": "Dowsing Dagger // Lost Vale",
                "all_parts": [
                    {"component": "combo_piece", "name": "Ixalan Checklist Card",
                     "type_line": "Card", "uri": "x"},
                    PARTE_TOKEN_PLANT,
                ],
            }
        },
        tokens={PARTE_TOKEN_PLANT["uri"]: TOKEN_PLANT},
        prints={"data": [
            {"set": "txln", "set_name": "Ixalan Tokens", "collector_number": "6"},
            {"set": "plst", "set_name": "The List", "collector_number": "TXLN-6"},
        ]},
    )


def test_identificar_llega_al_token_y_a_todas_sus_impresiones():
    identidad = identificar(
        "Plant Token", "Dowsing Dagger", sesion=_sesion_dowsing(), sets=SETS
    )

    assert isinstance(identidad, IdentidadToken)
    assert identidad.ficha == "Plant 0/2 · Token Creature — Plant"
    assert identidad.oracle_id == "639d5f0d-d0ea-49bf-9075-12252315601e"
    assert [(i.set_code, i.padre_code) for i in identidad.impresiones] == [
        ("TXLN", "XLN"), ("PLST", None),
    ]
    # El alias que usa Card Kingdom sale del set padre, no de una tabla a mano.
    assert identidad.impresiones[0].padre_nombre == "Ixalan"


def test_sin_generado_por_no_hay_por_donde_empezar():
    with pytest.raises(TokenNoIdentificado, match="no dice qué carta lo genera"):
        identificar("Plant Token", None, sesion=_sesion_dowsing(), sets=SETS)


def test_una_carta_que_scryfall_no_conoce_lo_dice():
    with pytest.raises(TokenNoIdentificado, match="no conoce"):
        identificar("Plant Token", "Dowsin Daguer", sesion=_sesion_dowsing(), sets=SETS)


def test_una_carta_que_no_genera_ese_token_lo_dice():
    """El motivo importa: no es lo mismo un nombre mal escrito que una carta
    que existe pero genera otra cosa, y se arreglan distinto."""
    with pytest.raises(TokenNoIdentificado, match="no genera ningún token"):
        identificar("Bird Token", "Dowsing Dagger", sesion=_sesion_dowsing(), sets=SETS)


# --- Varias ilustraciones en un mismo set (Hero de Final Fantasy) ----------

PARTE_TOKEN_HERO = {
    "component": "token",
    "name": "Hero",
    "type_line": "Token Creature — Hero",
    "uri": "https://api.scryfall.com/cards/hero",
}
SETS_FIN = {
    "tfin": {"code": "tfin", "name": "Final Fantasy Tokens", "parent_set_code": "fin"},
    "fin": {"code": "fin", "name": "Final Fantasy"},
}


def test_varias_ilustraciones_del_mismo_set_son_una_sola_impresion():
    """El Hero de Zanarkand son 16 impresiones, todas en `TFIN`. Guardarlas por
    separado violaba `uq_token_impresion` y la tanda de "Identificar los 9 que
    faltan" se caía entera con IntegrityError (2026-09-26)."""
    numeros = ["2", "3", "4", "5", "6", "7", "8", "9",
               "26", "27", "28", "29", "30", "31", "32", "33"]
    sesion = SesionFalsa(
        cartas={"Zanarkand, Ancient Metropolis": {
            "name": "Zanarkand, Ancient Metropolis // Lasting Fayth",
            "all_parts": [PARTE_TOKEN_HERO],
        }},
        tokens={PARTE_TOKEN_HERO["uri"]: {
            "name": "Hero", "power": "1", "toughness": "1",
            "type_line": "Token Creature — Hero", "oracle_id": "hero-oracle",
        }},
        prints={"data": [
            {"set": "tfin", "set_name": "Final Fantasy Tokens", "collector_number": n}
            for n in numeros
        ]},
    )

    identidad = identificar("Hero Token", "Zanarkand, Ancient Metropolis",
                            sesion=sesion, sets=SETS_FIN)

    assert [(i.set_code, i.padre_code) for i in identidad.impresiones] == [("TFIN", "FIN")]
    assert identidad.impresiones[0].numero == ", ".join(numeros)
    assert not identidad.homonima


# --- Token que se llama igual que una carta (Coruscation Mage) -------------

PARTE_TOKEN_CORUSCATION = {
    "component": "token",
    "name": "Coruscation Mage",
    "type_line": "Token Creature — Otter Wizard",
    "uri": "https://api.scryfall.com/cards/coruscation-token",
}


def _sesion_coruscation():
    return SesionFalsa(
        cartas={"Coruscation Mage": {
            "name": "Coruscation Mage",
            "all_parts": [PARTE_TOKEN_CORUSCATION],
        }},
        tokens={PARTE_TOKEN_CORUSCATION["uri"]: {
            "name": "Coruscation Mage", "power": "1", "toughness": "1",
            "type_line": "Token Creature — Otter Wizard",
            "oracle_id": "49371b7f-2e7a-427d-9d63-392bd3a19aec",
        }},
        prints={"data": [
            {"set": "tblb", "set_name": "Bloomburrow Tokens", "collector_number": "17"},
        ]},
        # `!"Coruscation Mage" -t:token -t:emblem`: la carta, en BLB y en The List.
        homonimas={"data": [
            {"name": "Coruscation Mage", "set": "blb", "layout": "normal"},
        ]},
    )


def test_un_token_que_copia_a_su_carta_queda_marcado_como_homonimo():
    """El Offspring de Coruscation Mage es un token "Coruscation Mage" de TBLB,
    y su set padre (BLB) es el de la carta: la analítica necesita saberlo."""
    sets = {
        "tblb": {"code": "tblb", "name": "Bloomburrow Tokens", "parent_set_code": "blb"},
        "blb": {"code": "blb", "name": "Bloomburrow"},
    }
    identidad = identificar("Coruscation Mage Token", "Coruscation Mage",
                            sesion=_sesion_coruscation(), sets=sets)

    assert identidad.homonima
    assert [(i.set_code, i.padre_code) for i in identidad.impresiones] == [("TBLB", "BLB")]


def test_un_token_sin_carta_homonima_no_se_marca():
    identidad = identificar("Plant Token", "Dowsing Dagger", sesion=_sesion_dowsing(), sets=SETS)
    assert not identidad.homonima
