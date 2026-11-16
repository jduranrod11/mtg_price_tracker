"""La simulación de qué tan seguido un mazo arma sus combos (F4.1 de `coleccion-mazos.md`).

Con cartas reales del catálogo de Scryfall y el combo real que Commander Spellbook dio para
"k'rrik irl" (Orcish Bowmasters + Peer into the Abyss).
"""
from src.analytics.analisis_mazo import Combo, Ficha
from src.analytics.consistencia import probabilidades


def _ficha(nombre: str, tipo: str, mv: float, coste: str = "", etiquetas: tuple = (), texto: str = "",
           cantidad: int = 1, seccion: str = "mainboard") -> Ficha:
    return Ficha(nombre=nombre, cantidad=cantidad, seccion=seccion, tipo=tipo, valor_mana=mv, coste=coste,
                 produce="", texto=texto, game_changer=False, etiquetas=set(etiquetas))


KRRIK = _ficha("K'rrik, Son of Yawgmoth", "Legendary Creature — Phyrexian Horror Minion", 7, "{4}{B/P}{B/P}{B/P}",
               texto="For each {B} in a cost, you may pay 2 life rather than pay that mana.", seccion="comandante")
OTRO_COMANDANTE = _ficha("Sheoldred, the Apocalypse", "Legendary Creature — Phyrexian Praetor", 4, "{2}{B}{B}",
                         seccion="comandante")
BOWMASTERS = _ficha("Orcish Bowmasters", "Creature — Orc Archer", 2, "{1}{B}")
PEER = _ficha("Peer into the Abyss", "Sorcery", 7, "{4}{B}{B}{B}")
TUTORES = [_ficha(n, t, mv, c, etiquetas=("tutor-card", "tutor-to-hand"))
           for n, t, mv, c in [("Demonic Tutor", "Sorcery", 2, "{1}{B}"), ("Vampiric Tutor", "Instant", 1, "{B}"),
                               ("Diabolic Intent", "Sorcery", 2, "{1}{B}"), ("Grim Tutor", "Sorcery", 3, "{1}{B}{B}"),
                               ("Gamble", "Sorcery", 1, "{R}")]]
COMBO = Combo(cartas=["Orcish Bowmasters", "Peer into the Abyss"], produce=["Win the game"], dos_cartas=True, relevante=True)


def _mazo(comandante: Ficha, *cartas: Ficha) -> list:
    faltan = 99 - sum(c.cantidad for c in cartas)
    return [comandante, *cartas, _ficha("Swamp", "Basic Land — Swamp", 0, cantidad=faltan)]


def test_sin_tutores_un_combo_de_dos_cartas_rara_vez_esta_armado() -> None:
    p = probabilidades(_mazo(KRRIK, BOWMASTERS, PEER), [COMBO])
    assert p[6] < 0.05


def test_los_tutores_lo_hacen_consistente() -> None:
    sin = probabilidades(_mazo(KRRIK, BOWMASTERS, PEER), [COMBO])
    con = probabilidades(_mazo(KRRIK, BOWMASTERS, PEER, *TUTORES), [COMBO])
    assert con[6] > 4 * sin[6] and con[6] >= 0.15


def test_k_rrik_paga_el_negro_con_vida_y_baja_el_costo_de_peer() -> None:
    # Peer cuesta 7: con 6 tierras al turno 6 no se lanza, salvo con K'rrik (paga {B}{B}{B} con vida).
    con_krrik = probabilidades(_mazo(KRRIK, BOWMASTERS, PEER, *TUTORES), [COMBO])
    con_sheoldred = probabilidades(_mazo(OTRO_COMANDANTE, BOWMASTERS, PEER, *TUTORES), [COMBO])
    assert con_krrik[6] > 0.15 and con_sheoldred[6] == 0.0


def test_misma_semilla_mismo_numero() -> None:
    mazo = _mazo(KRRIK, BOWMASTERS, PEER, *TUTORES)
    assert probabilidades(mazo, [COMBO]) == probabilidades(mazo, [COMBO])


def test_el_comandante_cuenta_como_pieza_siempre_disponible() -> None:
    combo = Combo(cartas=["K'rrik, Son of Yawgmoth", "Orcish Bowmasters"], produce=[], dos_cartas=True, relevante=True)
    # K'rrik cuesta 7 (3 negros con vida: 4): al turno 6 alcanza; solo falta ver Bowmasters.
    p = probabilidades(_mazo(KRRIK, BOWMASTERS), [combo])
    assert 0.08 < p[6] < 0.2
