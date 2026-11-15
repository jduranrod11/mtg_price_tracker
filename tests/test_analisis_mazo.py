"""Análisis de un mazo y bracket estimado (F4 de `coleccion-mazos.md`), sin red.

Las fichas llevan los datos reales del catálogo de Scryfall del 2026-11-15 (tipo, valor de
maná, coste, maná que produce, Game Changer y las etiquetas con sus ancestros, como las
devuelve `etiquetas_con_ancestros`). Los combos son los que Commander Spellbook dio para el
mazo real "atraxa irl" del usuario (`tests/fixtures/spellbook/`).
"""
import json
from pathlib import Path

import pytest

from src import spellbook
from src.analytics.analisis_mazo import Combo, Ficha, analizar, colores, curva, estimar_bracket, roles

SPELLBOOK = Path(__file__).parent / "fixtures" / "spellbook" / "estimate_bracket_atraxa.json"


def _ficha(nombre: str, tipo: str, mv: float, coste: str = "", produce: str = "", gc: bool = False,
           etiquetas: tuple = (), texto: str = "", cantidad: int = 1, seccion: str = "mainboard") -> Ficha:
    return Ficha(nombre=nombre, cantidad=cantidad, seccion=seccion, tipo=tipo, valor_mana=mv, coste=coste,
                 produce=produce, texto=texto, game_changer=gc, etiquetas=set(etiquetas))


SOL_RING = _ficha("Sol Ring", "Artifact", 1, "{1}", "C", etiquetas=("mana-rock", "ramp"))
COMMAND_TOWER = _ficha("Command Tower", "Land", 0, produce="B,G,R,U,W")
EVOLVING_WILDS = _ficha("Evolving Wilds", "Land", 0, etiquetas=("tutor",),
                        texto="{T}, Sacrifice this land: Search your library for a basic land card, put it onto the battlefield tapped")
FAREWELL = _ficha("Farewell", "Sorcery", 6, "{4}{W}{W}", gc=True, etiquetas=("removal", "sweeper"))
KITCHEN_FINKS = _ficha("Kitchen Finks", "Creature — Ouphe", 3, "{1}{G/W}{G/W}")
DRAMATIC_REVERSAL = _ficha("Dramatic Reversal", "Instant", 2, "{1}{U}")
ISOCHRON_SCEPTER = _ficha("Isochron Scepter", "Artifact", 2, "{2}")
TEFERI_SUNSET = _ficha("Teferi, Who Slows the Sunset", "Legendary Planeswalker — Teferi", 4, "{2}{W}{U}",
                       etiquetas=("card-advantage", "draw", "ramp"))
CHAIN_VEIL = _ficha("The Chain Veil", "Legendary Artifact", 4, "{4}")
FIERCE = _ficha("Fierce Guardianship", "Instant", 3, "{2}{U}", gc=True, etiquetas=("counterspell",))
NARSET = _ficha("Narset, Parter of Veils", "Legendary Planeswalker — Narset", 3, "{1}{U}{U}", gc=True,
                etiquetas=("card-advantage",))
ONE_RING = _ficha("The One Ring", "Legendary Artifact", 4, "{4}", gc=True, etiquetas=("card-advantage", "draw", "protection"))
TEFERI_MASTER = _ficha("Teferi, Master of Time", "Legendary Planeswalker — Teferi", 4, "{2}{U}{U}",
                       etiquetas=("card-advantage", "draw", "extra-turn"))
ARMAGEDDON = _ficha("Armageddon", "Sorcery", 4, "{3}{W}", etiquetas=("mass-land-denial", "removal", "sweeper"))

ATRAXA = [FIERCE, NARSET, ONE_RING, TEFERI_MASTER, DRAMATIC_REVERSAL, ISOCHRON_SCEPTER, TEFERI_SUNSET, CHAIN_VEIL]


def _combos_atraxa():
    return spellbook.combos_de(spellbook.resumir(json.loads(SPELLBOOK.read_text(encoding="utf-8"))))


# --- Roles, curva y colores ---------------------------------------------------------------

def test_los_roles_bajan_por_la_jerarquia_y_no_cuentan_tierras() -> None:
    cuenta = {r["clave"]: r for r in roles([SOL_RING, FAREWELL, EVOLVING_WILDS, ONE_RING, FIERCE])}
    assert cuenta["ramp"]["cartas"] == ["Sol Ring"]           # mana-rock es hija de ramp
    assert cuenta["barridas"]["cartas"] == ["Farewell"]
    assert cuenta["removal"]["cartas"] == ["Fierce Guardianship"]  # un counter es removal puntual
    assert cuenta["tutores"]["cuenta"] == 0                   # Evolving Wilds es tierra: no cuenta
    assert cuenta["robo"]["estado"] == "bajo" and cuenta["robo"]["rango"] == "10–14"


def test_la_curva_junta_lo_de_7_o_mas_y_no_cuenta_tierras() -> None:
    eldrazi = _ficha("Ulamog, the Ceaseless Hunger", "Legendary Creature — Eldrazi", 10, "{10}")
    resultado = curva([SOL_RING, FAREWELL, eldrazi, COMMAND_TOWER])
    assert resultado["barras"][7]["cartas"] == 1 and resultado["barras"][6]["cartas"] == 1
    assert resultado["tierras"] == 1 and resultado["promedio"] == round((1 + 6 + 10) / 3, 2)


def test_las_fuentes_de_color_respetan_la_identidad_y_los_hibridos_piden_medio() -> None:
    por_color = {c["color"]: c for c in colores([COMMAND_TOWER, EVOLVING_WILDS, KITCHEN_FINKS, SOL_RING], "WG")}
    # Command Tower da solo los colores del comandante; Evolving Wilds busca cualquier básica.
    assert (por_color["W"]["fuentes"], por_color["G"]["fuentes"]) == (2, 2)
    assert (por_color["W"]["simbolos"], por_color["G"]["simbolos"]) == (1.0, 1.0)
    assert set(por_color) == {"W", "G"}  # Sol Ring da incoloro: no es fuente de color


# --- Bracket ------------------------------------------------------------------------------

def test_atraxa_irl_sube_al_4_por_un_combo_de_dos_cartas_temprano() -> None:
    resultado = estimar_bracket(ATRAXA, _combos_atraxa())
    assert (resultado["bracket"], resultado["nombre"], resultado["version"]) == (4, "Optimized", "2026-02-09")
    motivos = " ".join(r["motivo"] for r in resultado["razones"])
    assert "3 Game Changers" in motivos and "Dramatic Reversal + Isochron Scepter" in motivos
    # Teferi + The Chain Veil suman 8 de maná: de dos cartas, pero no temprano.
    assert "Teferi, Who Slows the Sunset + The Chain Veil): el 3 lo admite" in motivos


def test_cuatro_game_changers_es_4_y_ninguno_es_2() -> None:
    assert estimar_bracket([FIERCE, NARSET, ONE_RING, FAREWELL], [])["bracket"] == 4
    limpio = estimar_bracket([SOL_RING, KITCHEN_FINKS], [])
    assert limpio["bracket"] == 2 and "intención" in limpio["nota"]


def test_destruccion_masiva_de_tierras_es_4() -> None:
    resultado = estimar_bracket([ARMAGEDDON], [])
    assert resultado["bracket"] == 4 and "Armageddon" in resultado["razones"][0]["motivo"]


def test_sin_spellbook_el_estimado_lo_dice() -> None:
    resultado = estimar_bracket([SOL_RING], None)
    assert resultado["combos_revisados"] is False
    assert any("Spellbook" in r["motivo"] for r in resultado["razones"])


def test_un_combo_con_el_comandante_lo_nombra() -> None:
    # K'rrik irl: Spellbook cuenta "de dos cartas" este de tres porque el comandante siempre está.
    krrik = _ficha("K'rrik, Son of Yawgmoth", "Legendary Creature — Phyrexian Horror Minion", 7, "{4}{B/P}{B/P}{B/P}",
                   seccion="comandante")
    sheoldred = _ficha("Sheoldred, the Apocalypse", "Legendary Creature — Phyrexian Praetor", 4, "{2}{B}{B}")
    vilis = _ficha("Vilis, Broker of Blood", "Legendary Creature — Demon", 8, "{5}{B}{B}{B}")
    combo = Combo(cartas=[sheoldred.nombre, vilis.nombre, krrik.nombre], produce=[], dos_cartas=True, relevante=True)
    resultado = estimar_bracket([krrik, sheoldred, vilis], [combo])
    assert resultado["bracket"] == 3 and "con el comandante" in resultado["razones"][-1]["motivo"]


def test_analizar_junta_todo() -> None:
    resultado = analizar([*ATRAXA, COMMAND_TOWER], "WUBG", _combos_atraxa())
    assert set(resultado) == {"roles", "tierras", "curva", "colores", "bracket"}
    assert resultado["tierras"]["cuenta"] == 1 and [c["color"] for c in resultado["colores"]] == ["W", "U", "B", "G"]


# --- Commander Spellbook ------------------------------------------------------------------

def test_spellbook_resume_la_respuesta_real() -> None:
    resumen = spellbook.resumir(json.loads(SPELLBOOK.read_text(encoding="utf-8")))
    assert (resumen["etiqueta"], resumen["nombre"]) == ("S", "Spicy")
    assert resumen["game_changers"] == ["Fierce Guardianship", "Narset, Parter of Veils", "The One Ring"]
    reversal = next(c for c in resumen["combos"] if "Dramatic Reversal" in c["cartas"])
    assert reversal["dos_cartas"] and reversal["relevante"] and reversal["id"] == "4821-5261"
    assert spellbook.combos_de(resumen)[0].enlace.startswith("https://commanderspellbook.com/combo/")


class _Respuesta:
    def __init__(self, datos: dict) -> None:
        self._datos = datos

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return self._datos


def test_spellbook_usa_su_cache_y_sin_red_devuelve_lo_ultimo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(spellbook, "ARCHIVO_CACHE", tmp_path / "cache_spellbook.json")
    pedidos = []
    datos = json.loads(SPELLBOOK.read_text(encoding="utf-8"))
    monkeypatch.setattr(spellbook.requests, "post", lambda *a, **k: pedidos.append(k["json"]) or _Respuesta(datos))
    mazo = ([("Atraxa, Praetors' Voice", 1)], [("Sol Ring", 1), ("Dramatic Reversal", 1)])

    primera = spellbook.consultar(*mazo, ahora=1000.0)
    segunda = spellbook.consultar(mazo[0], list(reversed(mazo[1])), ahora=2000.0)  # otro orden, misma clave
    assert len(pedidos) == 1 and primera == segunda
    assert pedidos[0]["commanders"] == [{"card": "Atraxa, Praetors' Voice", "quantity": 1}]

    def sin_red(*a: object, **k: object) -> None:
        raise spellbook.requests.ConnectionError("sin red")

    monkeypatch.setattr(spellbook.requests, "post", sin_red)
    vencida = spellbook.consultar(*mazo, ahora=1000.0 + spellbook.SEGUNDOS_CACHE + 1)
    assert vencida == primera                     # uno viejo es mejor que nada
    assert spellbook.consultar([("Otra", 1)], [], ahora=0.0) is None
