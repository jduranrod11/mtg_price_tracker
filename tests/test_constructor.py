"""Mejorar un mazo (F5 de `coleccion-mazos.md`), sin red: con textos y datos reales del
catálogo de Scryfall (K'rrik, Atraxa, Sol Ring, Jet Medallion, Gray Merchant...) y lo que
destapó probarlo con los mazos del usuario (2026-11-16)."""
from src.analytics.analisis_mazo import Ficha
from src.analytics.constructor import Candidata, Restricciones, mejorar, puntaje, temas_del_mazo


def _ficha(nombre: str, tipo: str, mv: float, coste: str = "", texto: str = "", colores: str = "",
           etiquetas: tuple = (), gc: bool = False, seccion: str = "mainboard", cantidad: int = 1) -> Ficha:
    return Ficha(nombre=nombre, cantidad=cantidad, seccion=seccion, tipo=tipo, valor_mana=mv, coste=coste, produce="",
                 texto=texto, game_changer=gc, etiquetas=set(etiquetas), colores=colores)


KRRIK = _ficha("K'rrik, Son of Yawgmoth", "Legendary Creature — Phyrexian Horror Minion", 7, "{4}{B/P}{B/P}{B/P}",
               "Lifelink\nFor each {B} in a cost, you may pay 2 life rather than pay that mana.\n"
               "Whenever you cast a black spell, put a +1/+1 counter on K'rrik, Son of Yawgmoth.", "B", seccion="comandante")
ATRAXA = _ficha("Atraxa, Praetors' Voice", "Legendary Creature — Phyrexian Angel Horror", 4, "{G}{W}{U}{B}",
                "Flying, vigilance, deathtouch, lifelink\nAt the beginning of your end step, proliferate.", "WUBG",
                seccion="comandante")
SOL_RING = _ficha("Sol Ring", "Artifact", 1, "{1}", "{T}: Add {C}{C}.", etiquetas=("mana-producer", "mana-rock", "ramp"))
JET = _ficha("Jet Medallion", "Artifact", 2, "{2}", "Black spells you cast cost {1} less to cast.")
GRAY = _ficha("Gray Merchant of Asphodel", "Creature — Zombie", 5, "{3}{B}{B}",
              "When this creature enters, each opponent loses X life, where X is your devotion to black. "
              "You gain life equal to the life lost this way.", "B")
NECRO = _ficha("Necropotence", "Enchantment", 3, "{B}{B}{B}", "Skip your draw step.", "B",
               etiquetas=("card-advantage", "draw"), gc=True)
SWAMP = _ficha("Swamp", "Basic Land — Swamp", 0, cantidad=96)


def test_k_rrik_pide_hechizos_negros_y_contadores() -> None:
    pesos = temas_del_mazo([KRRIK], [KRRIK])
    assert pesos["color:B"] == 3.0 and pesos["contadores"] == 3.0
    assert "vida" not in pesos      # lifelink no hace de la vida un tema


def test_lifelink_de_atraxa_no_es_tema_de_vida_y_proliferar_es_contadores() -> None:
    pesos = temas_del_mazo([ATRAXA], [ATRAXA])
    assert "vida" not in pesos and "contadores" in pesos


def test_sol_ring_vale_por_rol_y_eficiencia_aunque_no_toque_temas() -> None:
    pesos = temas_del_mazo([KRRIK], [KRRIK])
    assert puntaje(SOL_RING, pesos)[0] > puntaje(JET, pesos)[0] == 0.0


def _mazo(*cartas: Ficha) -> list:
    return [KRRIK, *cartas, SWAMP]


def test_un_cambio_tiene_que_superar_lo_que_ya_esta() -> None:
    # Gray Merchant solo toca "hechizos negros" (1,5): no le gana al punto de Jet Medallion por
    # estar en el mazo. Kalitas, negro y con contadores +1/+1 (lo que pide K'rrik), sí.
    kalitas = _ficha("Kalitas, Traitor of Ghet", "Legendary Creature — Vampire Warrior", 4, "{2}{B}{B}",
                     "Lifelink\n{2}{B}, Sacrifice another Vampire or Zombie: Put two +1/+1 counters on Kalitas, Traitor of Ghet.", "B")
    solo_gray = mejorar(_mazo(SOL_RING, JET), [Candidata(GRAY, propia=True)], Restricciones(cambios=1))
    con_kalitas = mejorar(_mazo(SOL_RING, JET), [Candidata(GRAY, propia=True), Candidata(kalitas, propia=True),
                                                 Candidata(NECRO, propia=False, precio_clp=1000)], Restricciones(cambios=1))
    assert solo_gray["entran"] == []
    assert [s["nombre"] for s in con_kalitas["salen"]] == ["Jet Medallion"]
    assert [e["nombre"] for e in con_kalitas["entran"]] == ["Kalitas, Traitor of Ghet"]   # Necro no es propia
    assert con_kalitas["costo_clp"] == 0


def test_con_presupuesto_compra_y_respeta_el_tope_de_game_changers() -> None:
    candidatas = [Candidata(NECRO, propia=False, precio_clp=40000)]
    con_plata = mejorar(_mazo(SOL_RING, JET), candidatas, Restricciones(cambios=1, presupuesto_clp=50000))
    sin_plata = mejorar(_mazo(SOL_RING, JET), candidatas, Restricciones(cambios=1, presupuesto_clp=10000))
    bracket_2 = mejorar(_mazo(SOL_RING, JET), candidatas, Restricciones(cambios=1, presupuesto_clp=50000, tope_game_changers=0))
    assert [e["nombre"] for e in con_plata["entran"]] == ["Necropotence"] and con_plata["costo_clp"] == 40000
    assert sin_plata["entran"] == [] and bracket_2["entran"] == []


def test_lo_fijo_y_lo_excluido_no_se_toca() -> None:
    candidatas = [Candidata(GRAY, propia=True)]
    fijo = mejorar(_mazo(SOL_RING, JET), candidatas, Restricciones(cambios=1, protegidas={"Jet Medallion"}))
    excluido = mejorar(_mazo(SOL_RING, JET), candidatas, Restricciones(cambios=1), excluidas={"Gray Merchant of Asphodel"})
    assert "Jet Medallion" not in [s["nombre"] for s in fijo["salen"]]
    assert excluido["entran"] == []


def test_un_rol_bajo_su_piso_se_cubre() -> None:
    robo = _ficha("Night's Whisper", "Sorcery", 2, "{1}{B}", "You draw two cards and you lose 2 life.", "B",
                  etiquetas=("card-advantage", "draw"))
    resultado = mejorar(_mazo(SOL_RING, JET), [Candidata(robo, propia=True), Candidata(GRAY, propia=True)],
                        Restricciones(cambios=1, pisos={"robo": 1}))
    assert [e["nombre"] for e in resultado["entran"]] == ["Night's Whisper"]
    assert "cubre lo que falta: robo" in resultado["entran"][0]["motivo"]
    assert resultado["roles"] == [{"rol": "robo", "piso": 1, "promedio": 1, "antes": 0, "despues": 1}]


# --- Lo que destapó revisor-reglas -----------------------------------------------------------

def test_bajar_de_bracket_con_un_game_changer_fijo_lo_dice_en_castellano() -> None:
    resultado = mejorar(_mazo(SOL_RING, NECRO), [], Restricciones(cambios=2, tope_game_changers=0,
                                                                  protegidas={"Necropotence"}))
    assert resultado["ok"] is False and "Necropotence" in resultado["motivo"] and "admite 0" in resultado["motivo"]


def test_sin_reemplazos_para_lo_que_tiene_que_salir_lo_dice() -> None:
    # Bracket 2 (0 Game Changers) y nada propio con qué reemplazar a Necropotence.
    resultado = mejorar(_mazo(SOL_RING, NECRO), [], Restricciones(cambios=2, tope_game_changers=0))
    assert resultado["ok"] is False and "faltan reemplazos" in resultado["motivo"]


def test_lo_que_commander_salt_ve_en_el_mazo_lo_protege() -> None:
    # Lotus Petal no tiene etiqueta de rol ni tema: sin el valor de "maná rápido" sale por Kalitas.
    petal = _ficha("Lotus Petal", "Artifact", 0, "{0}", "{T}, Sacrifice Lotus Petal: Add one mana of any color.")
    kalitas = _ficha("Kalitas, Traitor of Ghet", "Legendary Creature — Vampire Warrior", 4, "{2}{B}{B}",
                     "{2}{B}, Sacrifice another Vampire or Zombie: Put two +1/+1 counters on Kalitas, Traitor of Ghet.", "B")
    sin = mejorar(_mazo(SOL_RING, petal), [Candidata(kalitas, propia=True)], Restricciones(cambios=1))
    con = mejorar(_mazo(SOL_RING, petal), [Candidata(kalitas, propia=True)], Restricciones(cambios=1),
                  extra_mazo={"Lotus Petal": 3.0})
    assert [s["nombre"] for s in sin["salen"]] == ["Lotus Petal"] and con["salen"] == []


def test_nada_que_optimizar_no_revienta() -> None:
    assert mejorar([KRRIK, SWAMP], [], Restricciones())["entran"] == []


def test_edhrec_amplia_las_candidatas_pero_no_cambia_el_puntaje() -> None:
    """Las de mayor synergy en EDHREC entran al grupo que el modelo mira aunque su puntaje no
    alcance; el puntaje es el mismo (EDHREC nunca entra al puntaje, `coleccion-mazos.md`)."""
    from src.analytics.constructor import preseleccionar

    # Karn no toca ningún tema de K'rrik: por texto no entra al grupo.
    karn = _ficha("Karn, the Great Creator", "Legendary Planeswalker — Karn", 4, "{4}",
                  "Activated abilities of artifacts your opponents control can't be activated.")
    pesos = temas_del_mazo([KRRIK], [KRRIK, SOL_RING, JET])
    candidatas = [Candidata(GRAY, propia=True), Candidata(karn, propia=True)]
    sin = preseleccionar(candidatas, pesos, set(), maximo=1)
    con = preseleccionar(candidatas, pesos, set(), maximo=1, aseguradas={"Karn, the Great Creator"})
    assert [c.ficha.nombre for c in sin] == ["Gray Merchant of Asphodel"]
    assert [c.ficha.nombre for c in con] == ["Gray Merchant of Asphodel", "Karn, the Great Creator"]
    # Una de dos caras se asegura también por su primera cara (como puede nombrarla EDHREC).
    tergrid = _ficha("Tergrid, God of Fright // Tergrid's Lantern", "Legendary Creature — God", 5, "{3}{B}{B}",
                     "Menace", "B")
    con_caras = preseleccionar(candidatas + [Candidata(tergrid, propia=True)], pesos, set(), maximo=1,
                               aseguradas={"Tergrid, God of Fright"})
    assert "Tergrid, God of Fright // Tergrid's Lantern" in [c.ficha.nombre for c in con_caras]



def test_edhrec_no_cambia_lo_que_propone_el_modelo_ni_sus_puntajes() -> None:
    """Si las aseguradas ya estaban en el grupo por puntaje, la propuesta es idéntica; y una
    asegurada que entra trae el puntaje de siempre (EDHREC no suma nada)."""
    kalitas = _ficha("Kalitas, Traitor of Ghet", "Legendary Creature — Vampire Warrior", 4, "{2}{B}{B}",
                     "Lifelink\nIf a nontoken creature an opponent controls would die, exile that card instead.", "B")
    candidatas = [Candidata(GRAY, propia=True), Candidata(kalitas, propia=True)]
    sin = mejorar(_mazo(SOL_RING, JET), candidatas, Restricciones(cambios=1))
    con = mejorar(_mazo(SOL_RING, JET), candidatas, Restricciones(cambios=1),
                  aseguradas={"Gray Merchant of Asphodel", "Kalitas, Traitor of Ghet"})
    assert con["entran"] == sin["entran"] and con["salen"] == sin["salen"]
    pesos = temas_del_mazo([KRRIK], _mazo(SOL_RING, JET))
    for e in con["entran"]:
        ficha = {"Gray Merchant of Asphodel": GRAY, "Kalitas, Traitor of Ghet": kalitas}[e["nombre"]]
        assert e["puntaje"] == puntaje(ficha, pesos)[0]


def test_los_temas_de_tsagan_y_ekthi() -> None:
    """Las listas de referencia del usuario (2026-11-17) viven de dañar primero/doble daño y
    velocidad (Tsagan) y de equipos con germen y fichas pirexianas (Ekthi); el texto solo leía
    "combate" en Tsagan. Textos reales de Scryfall."""
    from src.analytics.analisis_mazo import Ficha
    from src.analytics.constructor import temas_de, temas_del_mazo

    def ficha(nombre: str, tipo: str, texto: str, seccion: str = "mainboard") -> Ficha:
        return Ficha(nombre=nombre, cantidad=1, seccion=seccion, tipo=tipo, valor_mana=3, coste="", produce="",
                     texto=texto, game_changer=False, etiquetas=set(), colores="")
    tsagan = ficha("Tsagan, Raider Warlord", "Legendary Creature — Dinosaur Berserker",
                   "Double strike\nStart your engines! (If you have no speed, it starts at 1. It increases once on each of "
                   "your turns when an opponent loses life. Max speed is 4.)\nWhenever Tsagan attacks, creatures you control "
                   "get +1/+0 until end of turn for each creature you control with first strike or double strike.\nMax speed "
                   "— Tsagan has deathtouch and other creatures you control have first strike.", "comandante")
    pesos = temas_del_mazo([tsagan], [tsagan])
    assert {"golpe_primero", "velocidad"} <= set(pesos)
    kari = ficha("Kari Zev, Skyship Raider", "Legendary Creature — Human Pirate", "First strike, menace\nWhenever Kari Zev "
                 "attacks, create Ragavan, a legendary 2/1 red Monkey creature token.")
    guzzler = ficha("Gas Guzzler", "Creature — Vampire Rogue", "Start your engines! (If you have no speed, it starts at 1.)\n"
                    "Max speed — {B}, Sacrifice another creature or Vehicle: Draw a card.")
    assert "golpe_primero" in temas_de(kari, pesos) and "velocidad" in temas_de(guzzler, pesos)

    ekthi = ficha("Ekthi, Contaminator Priest", "Legendary Creature — Phyrexian Cleric", "Other Phyrexians you control get "
                  "+1/+1.\nEach Equipment you control has living weapon. (Whenever an Equipment you control enters, create a "
                  "0/0 black Phyrexian Germ creature token, then attach that Equipment to it.)", "comandante")
    pesos_e = temas_del_mazo([ekthi], [ekthi])
    assert {"living_weapon", "tipo:Phyrexian", "equipos"} <= set(pesos_e)
    splicer = ficha("Blade Splicer", "Creature — Human Artificer", "When this creature enters, create a 3/3 colorless "
                    "Phyrexian Golem artifact creature token.\nGolems you control have first strike.")
    batterskull = ficha("Batterskull", "Artifact — Equipment", "Living weapon (When this Equipment enters, create a 0/0 black "
                        "Phyrexian Germ creature token, then attach this to it.)\nEquipped creature gets +4/+4.")
    assert "tipo:Phyrexian" in temas_de(splicer, pesos_e)   # crea una ficha pirexiana aunque no lo sea
    # La ficha que se le da al rival no cuenta (Beast Within, texto real): no es de la tribu del mazo.
    beast = ficha("Beast Within", "Instant", "Destroy target permanent. Its controller creates a 3/3 green Beast creature token.")
    assert not __import__("src.analytics.constructor", fromlist=["_crea_fichas_de"])._crea_fichas_de("Beast", beast.texto.lower())
    assert {"living_weapon", "tipo:Phyrexian", "equipos"} <= set(temas_de(batterskull, pesos_e))



def test_un_changeling_es_de_la_tribu_del_comandante() -> None:
    """Edgar Markov ("another Vampire spell"): un changeling toca el tema de la tribu. Maskwood Nexus
    (todos tus bichos son de todo tipo) no es changeling ella. Textos reales."""
    from src.analytics.analisis_mazo import Ficha
    from src.analytics.constructor import es_changeling, temas_de, temas_del_mazo

    def ficha(nombre: str, tipo: str, texto: str, seccion: str = "mainboard") -> Ficha:
        return Ficha(nombre=nombre, cantidad=1, seccion=seccion, tipo=tipo, valor_mana=3, coste="", produce="",
                     texto=texto, game_changer=False, etiquetas=set(), colores="")
    edgar = ficha("Edgar Markov", "Legendary Creature — Vampire Knight", "Eminence — Whenever you cast another Vampire "
                  "spell, if Edgar Markov is in the command zone or on the battlefield, create a 1/1 black Vampire creature "
                  "token.\nFirst strike, haste", "comandante")
    pesos = temas_del_mazo([edgar], [edgar])
    entity = ficha("Mirror Entity", "Creature — Shapeshifter", "Changeling (This card is every creature type.)\n{X}: Until "
                   "end of turn, creatures you control have base power and toughness X/X.")
    nexus = ficha("Maskwood Nexus", "Artifact", "Creatures you control are every creature type.")
    assert es_changeling(entity) and not es_changeling(nexus)
    assert "tipo:Vampire" in temas_de(entity, pesos)


def test_mejorar_respeta_un_techo_y_una_cuota_de_tipo() -> None:
    """Los techos llegan a *mejorar* (como al armar): con 8 removal y techo (3, 5), salen removal;
    y una cuota de criaturas en déficit trae candidatas que la cumplen."""
    from src.analytics.analisis_mazo import Ficha
    from src.analytics.constructor import Candidata, Restricciones, mejorar

    def ficha(nombre: str, tipo: str, texto: str = "", etiquetas: tuple = (), seccion: str = "mainboard") -> Ficha:
        return Ficha(nombre=nombre, cantidad=1, seccion=seccion, tipo=tipo, valor_mana=2, coste="{1}{B}", produce="",
                     texto=texto, game_changer=False, etiquetas=set(etiquetas), colores="B")
    comandante = ficha("Kardur", "Legendary Creature — Demon", seccion="comandante")
    quemas = [ficha(f"Quema {i}", "Instant", "Destroy target creature.", ("spot-removal",)) for i in range(8)]
    otras = [ficha(f"Otra {i}", "Sorcery") for i in range(4)]
    candidatas = [Candidata(ficha(f"Bicho {i}", "Creature — Demon"), propia=True) for i in range(10)]
    r = Restricciones(cambios=6, pisos={"tipo:Creature": 4.0}, promedios={"tipo:Creature": 4.0},
                      techos={"removal": (3.0, 5.0)})
    resultado = mejorar([comandante, *quemas, *otras], candidatas, r)
    salen = {s["nombre"] for s in resultado["salen"]}
    assert resultado["ok"] and sum(1 for n in salen if n.startswith("Quema")) >= 3
    assert sum(1 for e in resultado["entran"] if e["nombre"].startswith("Bicho")) >= 4
    assert any("Creature" in e["motivo"] for e in resultado["entran"])   # cubre lo que falta: Creature
