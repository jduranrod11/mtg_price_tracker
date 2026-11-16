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


# --- Lo que destapó revisor-reglas -----------------------------------------------------------

def test_un_tutor_especifico_no_busca_todo_lo_de_su_tipo() -> None:
    # Stoneforge Mystic busca equipos: trae `tutor-artifact-equipment` y, por ancestro,
    # `tutor-artifact`; no puede buscar Isochron Scepter.
    stoneforge = _ficha("Stoneforge Mystic", "Creature — Kor Artificer", 2, "{1}{W}",
                        etiquetas=("tutor-artifact", "tutor-artifact-equipment", "tutor-to-hand"))
    scepter = _ficha("Isochron Scepter", "Artifact", 2, "{2}")
    combo = Combo(cartas=["Isochron Scepter", "Orcish Bowmasters"], produce=[], dos_cartas=True, relevante=True)
    con = probabilidades(_mazo(OTRO_COMANDANTE, BOWMASTERS, scepter, *[stoneforge] * 1), [combo])
    sin = probabilidades(_mazo(OTRO_COMANDANTE, BOWMASTERS, scepter), [combo])
    assert con == sin


def test_un_tutor_al_cementerio_no_arma_el_combo() -> None:
    entomb = _ficha("Entomb", "Instant", 1, "{B}", etiquetas=("tutor-card", "tutor-to-graveyard"))
    sin = probabilidades(_mazo(KRRIK, BOWMASTERS, PEER), [COMBO])
    con = probabilidades(_mazo(KRRIK, BOWMASTERS, PEER, entomb), [COMBO])
    assert con == sin


def test_los_tutores_se_reparten_bien_sin_importar_el_orden() -> None:
    # Combo [criatura, conjuro] con Demonic (cualquiera) y un tutor solo de criaturas: se
    # arma siempre; el reparto codicioso fallaba si Demonic salía primero y tomaba la criatura.
    from src.analytics.consistencia import _asignar, _carta

    worldly = _ficha("Worldly Tutor", "Instant", 1, "{G}", etiquetas=("tutor-creature", "tutor-to-top"))
    demonic = TUTORES[0]
    piezas = [_carta(BOWMASTERS), _carta(PEER)]
    assert _asignar(piezas, [_carta(demonic), _carta(worldly)])
    assert _asignar(piezas, [_carta(worldly), _carta(demonic)])


def test_k_rrik_solo_paga_con_vida_si_ya_esta_en_juego() -> None:
    # Al turno 4 K'rrik (4 de maná efectivo) recién se lanza: Peer todavía cuesta 7.
    p = probabilidades(_mazo(KRRIK, BOWMASTERS, PEER, *TUTORES), [COMBO])
    assert p[4] == 0.0 and p[6] > 0.1


def test_las_cartas_sin_ficha_ocupan_su_lugar_en_la_biblioteca() -> None:
    mazo = _mazo(KRRIK, BOWMASTERS, PEER, *TUTORES)
    chico = [f if f.nombre != "Swamp" else _ficha("Swamp", "Basic Land — Swamp", 0, cantidad=f.cantidad - 50)
             for f in mazo]
    assert probabilidades(chico, [COMBO], sin_ficha=50)[6] < probabilidades(chico, [COMBO])[6]


def test_el_phyrexiano_hibrido_se_paga_con_vida() -> None:
    from src.analytics.consistencia import _coste_efectivo

    tamiyo = _ficha("Tamiyo, Compleated Sage", "Legendary Planeswalker — Tamiyo", 4, "{2}{G}{G/U/P}{U}")
    assert _coste_efectivo(tamiyo, False) == 3
