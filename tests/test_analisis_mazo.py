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
from src.analytics.analisis_mazo import Combo, Ficha, analizar, colores, curva, estimar_bracket, plantilla, roles

SPELLBOOK = Path(__file__).parent / "fixtures" / "spellbook" / "estimate_bracket_atraxa.json"


def _ficha(nombre: str, tipo: str, mv: float, coste: str = "", produce: str = "", gc: bool = False,
           etiquetas: tuple = (), texto: str = "", cantidad: int = 1, seccion: str = "mainboard") -> Ficha:
    return Ficha(nombre=nombre, cantidad=cantidad, seccion=seccion, tipo=tipo, valor_mana=mv, coste=coste,
                 produce=produce, texto=texto, game_changer=gc, etiquetas=set(etiquetas))


SOL_RING = _ficha("Sol Ring", "Artifact", 1, "{1}", "C",
                  etiquetas=("adds-multiple-mana", "mana-producer", "mana-rock", "ramp"))
DARK_RITUAL = _ficha("Dark Ritual", "Instant", 1, "{B}", etiquetas=("adds-multiple-mana", "mana-source-type", "ramp", "ritual"))
CULTIVATE = _ficha("Cultivate", "Sorcery", 3, "{2}{G}", etiquetas=("land-ramp", "ramp", "tutor-land"),
                   texto="Search your library for up to two basic land cards, reveal those cards, put one onto the "
                         "battlefield tapped and the other into your hand, then shuffle.")
POLLUTED_DELTA = _ficha("Polluted Delta", "Land", 0,
                        texto="{T}, Pay 1 life, Sacrifice this land: Search your library for an Island or Swamp card, "
                              "put it onto the battlefield, then shuffle.")
AGADEEM = _ficha("Agadeem's Awakening // Agadeem, the Undercrypt", "Sorcery // Land", 3, "{X}{B}{B}{B}", "B")
BONECRUSHER = _ficha("Bonecrusher Giant // Stomp", "Creature — Giant // Instant — Adventure", 3, "{2}{R} // {1}{R}")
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
SWAMP = _ficha("Swamp", "Basic Land — Swamp", 0, produce="B")


def _relleno(fichas: list) -> list:
    """Completa el mazo a 99 con básicas: la simulación necesita una biblioteca de verdad."""
    faltan = 99 - sum(f.cantidad for f in fichas if f.seccion != "comandante")
    return [*fichas, _ficha("Swamp", "Basic Land — Swamp", 0, produce="B", cantidad=faltan)]


def _combos_atraxa():
    return spellbook.combos_de(spellbook.resumir(json.loads(SPELLBOOK.read_text(encoding="utf-8"))))


# --- Roles, curva y colores ---------------------------------------------------------------

def test_los_roles_bajan_por_la_jerarquia_y_no_cuentan_tierras() -> None:
    cuenta = {r["clave"]: r for r in roles([SOL_RING, FAREWELL, EVOLVING_WILDS, ONE_RING, FIERCE, DARK_RITUAL, CULTIVATE])}
    # mana-rock baja de mana-producer; un ritual es maná de una vez y no cuenta como ramp.
    assert cuenta["ramp"]["cartas"] == ["Cultivate", "Sol Ring"]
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


def test_una_fetchland_da_solo_los_colores_que_busca() -> None:
    # "Island" contiene "land": la primera versión daba los cuatro colores (lo encontró revisor-reglas).
    por_color = {c["color"]: c["fuentes"] for c in colores([POLLUTED_DELTA, CULTIVATE], "WUBG")}
    assert por_color == {"W": 1, "U": 2, "B": 2, "G": 1}  # Cultivate busca básicas: todos


def test_la_cara_de_tierra_es_fuente_y_el_coste_es_el_de_adelante() -> None:
    por_color = {c["color"]: c for c in colores([AGADEEM, BONECRUSHER], "BR")}
    assert por_color["B"]["fuentes"] == 1 and por_color["R"]["fuentes"] == 0
    assert por_color["R"]["simbolos"] == 1.0  # Stomp ({1}{R}) no suma: se lanza la cara de adelante


# --- Bracket ------------------------------------------------------------------------------

def test_atraxa_irl_tiene_combos_baratos_pero_no_los_encuentra_y_queda_en_3() -> None:
    # Pedido del usuario: sin tutores, Dramatic Reversal + Isochron Scepter rara vez está
    # armado antes del turno 6. Antes el mismo mazo salía 4 por el costo de las piezas.
    resultado = estimar_bracket(_relleno(ATRAXA), _combos_atraxa())
    assert (resultado["bracket"], resultado["nombre"], resultado["version"]) == (3, "Upgraded", "2026-02-09")
    combos = next(r for r in resultado["razones"] if r["motivo"].startswith("Combos de dos cartas"))
    assert "Dramatic Reversal + Isochron Scepter" in combos["motivo"] and "no es consistente" in combos["motivo"]
    assert resultado["consistencia"]["6"] < 0.25
    gcs = next(r for r in resultado["razones"] if "Game Changers" in r["motivo"])
    assert gcs["bracket"] == 3 and "3: 3" in gcs["motivo"]


def test_un_combo_que_se_arma_seguido_es_4() -> None:
    resultado = estimar_bracket(_relleno(ATRAXA), _combos_atraxa(), consistencia={4: 0.40, 6: 0.64})
    assert resultado["bracket"] == 4
    assert "64% de las partidas" in resultado["razones"][-1]["motivo"] and "es consistente" in resultado["razones"][-1]["motivo"]


def test_las_reglas_son_datos_una_version_nueva_cambia_el_estimado(monkeypatch: pytest.MonkeyPatch) -> None:
    # Si Wizards subiera el tope del 3 a 4 Game Changers, el mismo mazo bajaría al 3 sin tocar el código.
    from dataclasses import replace

    from src.analytics import brackets

    vigente = brackets.VERSIONES[brackets.VIGENTE]
    monkeypatch.setitem(brackets.VERSIONES, "prueba", {**vigente, 3: replace(vigente[3], max_game_changers=4)})
    cuatro = [FIERCE, NARSET, ONE_RING, FAREWELL]
    assert estimar_bracket(cuatro, [])["bracket"] == 4
    assert estimar_bracket(cuatro, [], version="prueba")["bracket"] == 3


def test_un_combo_con_una_pieza_sin_catalogo_se_asume_temprano_y_lo_dice() -> None:
    # Lo conservador (declarado en brackets.py): no se puede simular, mejor un bracket de más.
    combo = Combo(cartas=["Isochron Scepter", "Carta Que No Está"], produce=[], dos_cartas=True, relevante=True)
    resultado = estimar_bracket(_relleno([ISOCHRON_SCEPTER]), [combo])
    assert resultado["bracket"] == 4 and "se asumen tempranos" in resultado["razones"][-1]["motivo"]


def test_cuatro_game_changers_es_4_y_ninguno_es_2() -> None:
    assert estimar_bracket([FIERCE, NARSET, ONE_RING, FAREWELL], [])["bracket"] == 4
    limpio = estimar_bracket([SOL_RING, KITCHEN_FINKS], [])
    assert limpio["bracket"] == 2 and "intención" in limpio["nota"] and "también cumple las reglas del 1" in limpio["nota"]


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
    # Vilis cuesta 8: una pieza de más de 5, el combo no es temprano.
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
    monkeypatch.setattr(spellbook, "_ultimo_fallo", [float("-inf")])
    vencida = spellbook.consultar(*mazo, ahora=1000.0 + spellbook.SEGUNDOS_CACHE + 1)
    assert vencida == primera                     # uno viejo es mejor que nada
    assert spellbook.consultar([("Otra", 1)], [], ahora=1000.0 + spellbook.SEGUNDOS_CACHE + 2) is None


def test_spellbook_caido_no_se_vuelve_a_preguntar_en_cada_apertura(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(spellbook, "ARCHIVO_CACHE", tmp_path / "cache_spellbook.json")
    monkeypatch.setattr(spellbook, "_ultimo_fallo", [float("-inf")])
    intentos = []

    def sin_red(*a: object, **k: object) -> None:
        intentos.append(1)
        raise spellbook.requests.ConnectionError("sin red")

    monkeypatch.setattr(spellbook.requests, "post", sin_red)
    assert spellbook.consultar([("A", 1)], [], ahora=10_000.0) is None
    assert spellbook.consultar([("A", 1)], [], ahora=10_060.0) is None
    assert len(intentos) == 1


def test_un_cache_roto_no_tumba_la_consulta(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    archivo = tmp_path / "cache_spellbook.json"
    archivo.write_text('["no es un objeto"]', encoding="utf-8")
    monkeypatch.setattr(spellbook, "ARCHIVO_CACHE", archivo)
    monkeypatch.setattr(spellbook, "_ultimo_fallo", [float("-inf")])
    datos = json.loads(SPELLBOOK.read_text(encoding="utf-8"))
    monkeypatch.setattr(spellbook.requests, "post", lambda *a, **k: _Respuesta(datos))
    assert spellbook.consultar([("A", 1)], [], ahora=1.0)["nombre"] == "Spicy"


# --- Contra qué se comparan los roles (`plantilla`) --------------------------------------------

def _propio() -> dict:
    return analizar(_relleno([SOL_RING, FAREWELL]), "W", [])


def test_sin_commander_salt_la_plantilla_trae_tierras_y_roles_informativos() -> None:
    p = plantilla(_propio(), None, None, "Atraxa, Praetors' Voice", {})
    claves = [f["clave"] for f in p["filas"]]
    assert p["fuente"] == "command_zone" and p["detalle"] == "plantilla de The Command Zone (2023)"
    assert "tierras" in claves and "tutores" in claves


def test_la_plantilla_dice_por_que_no_compara_con_el_comandante() -> None:
    salt = {"categorias": {}}
    no_respondio = plantilla(_propio(), salt, None, "Atraxa, Praetors' Voice", {})
    pocos = plantilla(_propio(), salt, {"elegible": False, "bracket": 2, "mazos": 30}, "Atraxa, Praetors' Voice", {})
    assert "no respondió" in no_respondio["detalle"]
    assert "pocos mazos de Atraxa, Praetors' Voice en bracket 2" in pocos["detalle"]


def test_un_4xx_de_spellbook_no_lo_apaga_para_los_demas(monkeypatch, tmp_path) -> None:
    """Un pedido de más de 600 cartas responde 400 (es del pedido, no una caída): no marca el fallo."""
    from src import spellbook

    class _R400:
        status_code = 400
        text = '{"main":["Ensure this field has no more than 600 elements."]}'

        def raise_for_status(self) -> None:
            raise spellbook.requests.HTTPError("400", response=self)
    monkeypatch.setattr(spellbook, "ARCHIVO_CACHE", tmp_path / "cache_spellbook.json")
    monkeypatch.setattr(spellbook, "_ultimo_fallo", [float("-inf")])
    monkeypatch.setattr(spellbook.requests, "post", lambda url, json, headers, timeout: _R400())
    assert spellbook.consultar([("K'rrik, Son of Yawgmoth", 1)], [("Sol Ring", 1)], ahora=1000.0) is None
    assert spellbook._ultimo_fallo[0] == float("-inf")
