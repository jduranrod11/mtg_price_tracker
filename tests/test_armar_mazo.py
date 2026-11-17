"""Armar un mazo desde cero (F5, `armar_mazo.py`), sin red: con textos reales de Scryfall (K'rrik,
Teysa Karlov, Zulaport Cutthroat, tierras de verdad) y lo que destapó medirlo con la colección del
usuario el 2026-11-16."""
from src.analytics.analisis_mazo import Ficha
from src.analytics.armar_mazo import (
    RestriccionesArmado,
    armar,
    basicas,
    colores_que_da,
    entra_girada,
    restricciones_del_bracket,
    valor_de_tierra,
)
from src.analytics.constructor import Candidata, temas_del_mazo
from src.mazos import parsear_texto


def _ficha(nombre: str, tipo: str, mv: float = 0, coste: str = "", texto: str = "", colores: str = "",
           etiquetas: tuple = (), gc: bool = False, produce: str = "", seccion: str = "mainboard") -> Ficha:
    return Ficha(nombre=nombre, cantidad=1, seccion=seccion, tipo=tipo, valor_mana=mv, coste=coste, produce=produce,
                 texto=texto, game_changer=gc, etiquetas=set(etiquetas), colores=colores)


KRRIK = _ficha("K'rrik, Son of Yawgmoth", "Legendary Creature — Phyrexian Horror Minion", 7, "{4}{B/P}{B/P}{B/P}",
               "Lifelink\nFor each {B} in a cost, you may pay 2 life rather than pay that mana.\n"
               "Whenever you cast a black spell, put a +1/+1 counter on K'rrik, Son of Yawgmoth.", "B", seccion="comandante")
TEYSA = _ficha("Teysa Karlov", "Legendary Creature — Human Advisor", 4, "{2}{W}{B}",
               "If a creature dying causes a triggered ability of a permanent you control to trigger, that ability "
               "triggers an additional time.\nCreature tokens you control have vigilance and lifelink.", "WB", seccion="comandante")
ZULAPORT = _ficha("Zulaport Cutthroat", "Creature — Human Rogue Ally", 2, "{1}{B}",
                  "Whenever Zulaport Cutthroat or another creature you control dies, each opponent loses 1 life "
                  "and you gain 1 life.", "B")


def _relleno(i: int, mv: float = 2, coste: str = "{1}{B}", **extra) -> Ficha:
    return _ficha(f"Carta {i:02d}", "Creature — Zombie", mv, coste, "Black spells you cast cost less.", "B", **extra)


def test_teysa_reconoce_las_muertes_y_zulaport_las_toca() -> None:
    """Teysa no nombra "sacrifice": su tema son las muertes ("if a creature dying..."), y el
    paquete (Zulaport, Blood Artist) dice "whenever X or another creature dies"."""
    pesos = temas_del_mazo([TEYSA], [TEYSA])
    assert "sacrificio" in pesos and "fichas" in pesos
    from src.analytics.constructor import temas_de
    assert "sacrificio" in temas_de(ZULAPORT, pesos)


# Textos reales de Scryfall.
GODLESS = _ficha("Godless Shrine", "Land — Plains Swamp", produce="W,B",
                 texto="({T}: Add {W} or {B}.)\nAs Godless Shrine enters, you may pay 2 life. If you don't, it enters tapped.")
MARSH = _ficha("Marsh Flats", "Land", texto="{T}, Pay 1 life, Sacrifice Marsh Flats: Search your library for a "
                                            "Plains or Swamp card, put it onto the battlefield, then shuffle.")
WILDS = _ficha("Evolving Wilds", "Land", texto="{T}, Sacrifice Evolving Wilds: Search your library for a basic land "
                                               "card, put it onto the battlefield tapped, then shuffle.")
ORZHOV = _ficha("Orzhov Guildgate", "Land — Gate", produce="W,B", texto="This land enters tapped.\n{T}: Add {W} or {B}.")
CONCEALED = _ficha("Concealed Courtyard", "Land", produce="W,B",
                   texto="This land enters tapped unless you control two or fewer other lands.\n{T}: Add {W} or {B}.")
CITY = _ficha("City of Brass", "Land", produce="W,U,B,R,G",
              texto="Whenever City of Brass becomes tapped, it deals 1 damage to you.\n{T}: Add one mana of any color.")


def test_cuales_entran_giradas() -> None:
    """Las shock, las fast y las fetch pueden entrar enderezadas; la guildgate y la básica que
    trae Evolving Wilds, no (lo que no va en los brackets 4 y 5)."""
    assert entra_girada(ORZHOV) and entra_girada(WILDS)
    assert not entra_girada(GODLESS) and not entra_girada(CONCEALED) and not entra_girada(MARSH)


def test_tierras_valen_por_sobre_una_basica() -> None:
    """Con dos colores, las de dos colores valen; en monocolor, City of Brass no vale nada (era
    una de las siete de cualquier color del mazo de Chandler). La girada pesa menos en el 3 y no
    puede ir en el 4."""
    assert colores_que_da(MARSH, "WB") == {"W", "B"}
    r3, r4 = RestriccionesArmado(bracket=3), RestriccionesArmado(bracket=4)
    assert valor_de_tierra(Candidata(GODLESS, True), "WB", {}, r3) > 0
    # La guildgate en dos colores vale menos que una básica (la guía de EDHREC 2026 las deja
    # fuera); una de tres colores girada sí vale en el 3, y en el 4 ninguna girada.
    triome = _ficha("Zagoth Triome", "Land — Swamp Forest Island", produce="B,G,U",
                    texto="({T}: Add {B}, {G}, or {U}.)\nThis land enters tapped.\nCycling {3}")
    assert valor_de_tierra(Candidata(ORZHOV, True), "WB", {}, r3) is None
    assert valor_de_tierra(Candidata(triome, True), "BGU", {}, r3) > 0
    assert valor_de_tierra(Candidata(triome, True), "BGU", {}, r4) is None
    assert valor_de_tierra(Candidata(WILDS, True), "B", {}, r4) is None
    assert valor_de_tierra(Candidata(CITY, True), "R", {}, r4) is None
    # Con señal de juego, la de cualquier color sí puede valer en monocolor.
    assert valor_de_tierra(Candidata(CITY, True), "R", {}, RestriccionesArmado(bracket=4, juego={"City of Brass": 3.0})) > 0


def test_tierras_en_el_modelo_compran_y_respetan_colores() -> None:
    """Con presupuesto, la no básica que vale se compra; la ajena a la identidad no se ofrece (no
    viene en las candidatas) y las básicas completan."""
    candidatas = [Candidata(_relleno(i, coste="{W}{B}"), propia=True) for i in range(20)]
    tierras = [Candidata(GODLESS, False), Candidata(ORZHOV, True), Candidata(MARSH, False)]

    def tasar(nombres: list) -> dict:
        return {n: {"precio_clp": 1000.0, "origen_precio": "local"} for n in nombres}
    r = RestriccionesArmado(tierras=79, pisos={}, promedios={}, presupuesto_clp=100000.0, bracket=4)
    mazo = armar([TEYSA], "WB", candidatas, tierras, r, tasar)
    nombres = {t["nombre"] for t in mazo["tierras"]}
    assert mazo["ok"] and mazo["cartas"] == 100
    assert {"Godless Shrine", "Marsh Flats"} <= nombres and "Orzhov Guildgate" not in nombres
    assert next(t for t in mazo["tierras"] if t["nombre"] == "Godless Shrine")["propia"] is False
    assert mazo["costo_clp"] == 2000


def test_la_plantilla_cambia_con_el_bracket() -> None:
    """Medida el 2026-11-17 con 343 listas de videos (medianas por bracket declarado)."""
    r2, r3, r5 = restricciones_del_bracket(2), restricciones_del_bracket(3), restricciones_del_bracket(5)
    assert r3.tierras == 35 and r5.tierras == 27
    assert r5.promedios["ramp"] > r3.promedios["ramp"] and r5.pisos["barridas"] == 0
    # En el 1-3 el removal y las barridas bajan (la plantilla general la cumplía un tercio de las listas).
    assert r2.pisos["removal"] == 6 and r2.promedios["barridas"] == 2 and r3.promedios["barridas"] == 3
    assert r5.techos["robo"] == (16, 18) and r5.techos["removal"] == (17, 20)


def test_un_cuatro_que_se_juega_en_cedh_arma_casi_como_cedh() -> None:
    from src.analytics.armar_mazo import REGIMEN_CEDH, regimen_de

    assert regimen_de(4, 19) == 4 and regimen_de(4, 20) == REGIMEN_CEDH and regimen_de(5, 500) == 5
    casual, cedh = restricciones_del_bracket(4, entradas_cedh=3), restricciones_del_bracket(4, entradas_cedh=300)
    assert casual.tierras == 34 and cedh.tierras == 28
    assert cedh.pisos["tutores"] == 5 and "tutores" not in casual.pisos
    assert cedh.tope_valor_mana == 2.5 and casual.tope_valor_mana == 2.9


def test_los_techos_frenan_el_rol_que_sobra() -> None:
    """Chandler en el 5 salía con 47 de removal: quemas baratas que entraban por eficiencia. Con
    techo, pasado el duro una carta de removal vale menos que una sin rol del tema."""
    quemas = [Candidata(_ficha(f"Quema {i}", "Instant", 1, "{R}", "Deal 2 damage to any target.", "R",
                               etiquetas=("spot-removal",)), True) for i in range(30)]
    # 10 del tema y 20 sin rol ni tema (valen 0): sin techo las quemas (eficiencia) les ganan.
    tema = [Candidata(_relleno(i, mv=2, coste="{1}{R}"), True) for i in range(10)]
    tema += [Candidata(_ficha(f"Simple {i}", "Creature — Ogre", 3, "{2}{R}", "", "R"), True) for i in range(20)]
    sin_techo = RestriccionesArmado(tierras=70, pisos={"removal": 0.0}, promedios={"removal": 0.0})
    con_techo = RestriccionesArmado(tierras=70, pisos={"removal": 0.0}, promedios={"removal": 0.0},
                                    techos={"removal": (3.0, 5.0)})
    cuenta = lambda m: sum(1 for h in m["hechizos"] if h["nombre"].startswith("Quema"))
    assert cuenta(armar([KRRIK], "R", quemas + tema, [], sin_techo)) > 5
    mazo = armar([KRRIK], "R", quemas + tema, [], con_techo)
    assert mazo["ok"] and cuenta(mazo) <= 5


def test_la_senal_de_juego_elige_y_el_promedio_de_maná_tiene_tope() -> None:
    """En el bracket 5 la señal manda (Chandler: sin temas, el puntaje era solo eficiencia) y el
    promedio del valor de maná de los hechizos queda bajo el tope del bracket."""
    caras = [Candidata(_ficha(f"Cara {i}", "Sorcery", 6, "{5}{B}", "Draw two cards.", "B"), True) for i in range(5)]
    baratas = [Candidata(_relleno(i, mv=1, coste="{B}"), True) for i in range(20)]
    r = RestriccionesArmado(tierras=79, pisos={}, promedios={}, bracket=5, juego={"Cara 0": 8.0, "Cara 1": 8.0})
    mazo = armar([KRRIK], "B", caras + baratas, [], r)
    nombres = {h["nombre"] for h in mazo["hechizos"]}
    assert mazo["ok"] and {"Cara 0", "Cara 1"} <= nombres
    assert mazo["curva_promedio"] <= 2.3
    assert "se juega mucho" in next(h for h in mazo["hechizos"] if h["nombre"] == "Cara 0")["motivo"]


def test_las_basicas_siguen_a_los_simbolos_y_la_incolora_es_wastes() -> None:
    hechizos = [_ficha("A", "Instant", 2, "{W}{W}"), _ficha("B", "Instant", 2, "{B}"), _ficha("C", "Instant", 2, "{W/B}")]
    reparto = basicas(hechizos, "WB", 10)
    # W pide 2,5 y B 1,5: 10 básicas, más Plains que Swamp.
    assert sum(reparto.values()) == 10 and reparto["Plains"] > reparto["Swamp"] >= 1
    assert basicas([], "", 30) == {"Wastes": 30}
    assert basicas(hechizos, "WB", 0) == {}


def test_arma_cien_con_las_pedidas_y_respeta_el_bracket() -> None:
    necro = _ficha("Necropotence", "Enchantment", 3, "{B}{B}{B}", "Skip your draw step.", "B",
                   etiquetas=("card-advantage", "draw"), gc=True)
    armageddon = _ficha("Armageddon", "Sorcery", 4, "{3}{W}", "Destroy all lands.", "W", etiquetas=("mass-land-denial",))
    candidatas = [Candidata(_relleno(i), propia=True) for i in range(10)]
    candidatas += [Candidata(necro, True), Candidata(armageddon, True), Candidata(ZULAPORT, True)]
    r = RestriccionesArmado(tierras=92, tope_game_changers=0, admite_tierras_masivas=False, fijas={"Zulaport Cutthroat"},
                            pisos={}, promedios={})
    mazo = armar([KRRIK], "B", candidatas, [], r)
    nombres = {h["nombre"] for h in mazo["hechizos"]}
    assert mazo["ok"] and mazo["cartas"] == 100 and len(mazo["hechizos"]) == 7
    assert mazo["curva_promedio"] == round(sum(h["valor_mana"] for h in mazo["hechizos"]) / 7, 2)
    assert "Zulaport Cutthroat" in nombres                          # la pedida entra
    assert "Necropotence" not in nombres and "Armageddon" not in nombres  # bracket 1-2: sin GC ni MLD
    assert mazo["tierras"] == [{"nombre": "Swamp", "cantidad": 92, "propia": True, "basica": True, "da": "B", "motivo": "básica"}]
    assert next(h for h in mazo["hechizos"] if h["nombre"] == "Zulaport Cutthroat")["pips"] == 1
    # El texto se importa como cualquier lista pegada: comandante y 99.
    importado = parsear_texto(mazo["texto"])
    assert sum(c.cantidad for c in importado.cartas) == 100
    assert [c.nombre for c in importado.cartas if c.seccion == "comandante"] == ["K'rrik, Son of Yawgmoth"]


def test_sin_cartas_suficientes_en_la_coleccion_lo_dice() -> None:
    r = RestriccionesArmado(tierras=36)
    mazo = armar([KRRIK], "B", [Candidata(_relleno(i), propia=True) for i in range(5)], [], r)
    assert not mazo["ok"] and "5 cartas jugables" in mazo["motivo"] and "presupuesto" in mazo["motivo"]


def test_con_presupuesto_compra_lo_que_falta_dentro_del_tope() -> None:
    propias = [Candidata(_relleno(i), propia=True) for i in range(3)]
    ajenas = [Candidata(_relleno(10 + i), propia=False) for i in range(5)]
    precios = {c.ficha.nombre: {"precio_clp": 1000.0 * (i + 1), "origen_precio": "local", "tienda": "x"}
               for i, c in enumerate(ajenas)}
    r = RestriccionesArmado(tierras=94, presupuesto_clp=3500, pisos={}, promedios={})
    mazo = armar([KRRIK], "B", propias + ajenas, [], r, tasar=lambda nombres: {n: precios[n] for n in nombres})
    compradas = [h for h in mazo["hechizos"] if not h["propia"]]
    assert mazo["ok"] and len(mazo["hechizos"]) == 5 and len(compradas) == 2
    assert sum(h["precio_clp"] for h in compradas) <= 3500   # las dos más baratas: 1.000 + 2.000


def test_una_pedida_que_no_puede_entrar_se_dice_y_el_nombre_no_distingue_mayusculas() -> None:
    necro = _ficha("Necropotence", "Enchantment", 3, "{B}{B}{B}", "Skip your draw step.", "B", gc=True)
    candidatas = [Candidata(_relleno(i), propia=True) for i in range(10)]
    candidatas += [Candidata(necro, True), Candidata(ZULAPORT, True)]
    r = RestriccionesArmado(tierras=93, tope_game_changers=0, pisos={}, promedios={},
                            fijas={"zulaport cutthroat", "Necropotence", "Command Tower"})
    mazo = armar([KRRIK], "B", candidatas, [], r)
    assert "Zulaport Cutthroat" in {h["nombre"] for h in mazo["hechizos"]}
    fuera = {f["nombre"]: f["motivo"] for f in mazo["fijas_fuera"]}
    assert "Game Changer" in fuera["Necropotence"]
    assert "no es una carta legal" in fuera["Command Tower"]   # sin tierras candidatas: no la hay


def test_las_tierras_con_rol_descuentan_de_su_cuota() -> None:
    """Cabal Coffers es ramp: con el piso de ramp en 1, ningún hechizo tiene que serlo.

    Cambió el 2026-11-16 (las no básicas compiten con las básicas dentro del modelo): sin señal ni
    tema, Coffers vale -1 frente a una básica y un hechizo barato con el mismo rol le gana. Antes
    las rocas eran de valor 1 (eficiencia 1) y ahora de 3: con las de 1 entra una roca y no Coffers
    (caso de abajo), que es lo esperado sin datos de juego."""
    coffers = _ficha("Cabal Coffers", "Land", produce="B", texto="{2}, {T}: Add {B} for each Swamp you control.",
                     etiquetas=("mana-producer",))
    rocas = [Candidata(_ficha(f"Roca {i}", "Artifact", 3, "{3}", "{T}: Add {C}.", etiquetas=("mana-producer",)), True)
             for i in range(3)]
    candidatas = rocas + [Candidata(_relleno(10 + i, mv=1), True) for i in range(5)]
    r = RestriccionesArmado(tierras=94, pisos={"ramp": 1.0}, promedios={"ramp": 1.0})
    mazo = armar([KRRIK], "B", candidatas, [Candidata(coffers, True)], r)
    assert mazo["ok"] and any(t["nombre"] == "Cabal Coffers" for t in mazo["tierras"])
    # Las rocas no suman nada más allá del rol, que ya cubre la tierra: entran las de tema.
    assert not any(h["nombre"].startswith("Roca") for h in mazo["hechizos"])


def test_simbolos_de_color_del_plano() -> None:
    from src.analytics.analisis_mazo import simbolos_de_color

    assert simbolos_de_color("{B}{B}{B}") == 3             # Necropotence
    assert simbolos_de_color("{4}{B/P}{B/P}{B/P}") == 3    # K'rrik: phyrexiano cuenta
    assert simbolos_de_color("{2}{W/U}{W/U}") == 2         # híbrido, uno por símbolo
    assert simbolos_de_color("{X}{1}") == 0 and simbolos_de_color("") == 0
    assert simbolos_de_color("{1}{G} // {3}{G}{G}") == 1   # solo la cara de adelante



def test_sin_senal_una_roca_barata_le_gana_a_cabal_coffers() -> None:
    """El caso viejo con el resultado nuevo: rocas de valor 1 (eficiencia) contra Coffers (-1)."""
    coffers = _ficha("Cabal Coffers", "Land", produce="B", texto="{2}, {T}: Add {B} for each Swamp you control.",
                     etiquetas=("mana-producer",))
    rocas = [Candidata(_ficha(f"Roca {i}", "Artifact", 1, "{1}", "{T}: Add {C}.", etiquetas=("mana-producer",)), True)
             for i in range(3)]
    candidatas = rocas + [Candidata(_relleno(10 + i, mv=1), True) for i in range(5)]
    r = RestriccionesArmado(tierras=94, pisos={"ramp": 1.0}, promedios={"ramp": 1.0})
    mazo = armar([KRRIK], "B", candidatas, [Candidata(coffers, True)], r)
    assert mazo["ok"] and not any(t["nombre"] == "Cabal Coffers" for t in mazo["tierras"])
    # Con señal de juego (la juegan sus mazos), Coffers sí entra.
    r = RestriccionesArmado(tierras=94, pisos={"ramp": 1.0}, promedios={"ramp": 1.0}, juego={"Cabal Coffers": 4.0})
    assert any(t["nombre"] == "Cabal Coffers" for t in armar([KRRIK], "B", candidatas, [Candidata(coffers, True)], r)["tierras"])


def test_una_tierra_pedida_entra_aunque_no_le_gane_a_una_basica() -> None:
    """¿Falta alguna? también pide tierras: la guildgate entra en el 3 (vale menos que una básica)
    y en el 4 se dice por qué no (entra girada)."""
    candidatas = [Candidata(_relleno(i, coste="{W}{B}"), propia=True) for i in range(20)]
    r3 = RestriccionesArmado(tierras=79, pisos={}, promedios={}, bracket=3, fijas={"orzhov guildgate"})
    mazo = armar([TEYSA], "WB", candidatas, [Candidata(ORZHOV, True)], r3)
    assert any(t["nombre"] == "Orzhov Guildgate" for t in mazo["tierras"]) and mazo["fijas_fuera"] == []
    r4 = RestriccionesArmado(tierras=79, pisos={}, promedios={}, bracket=4, fijas={"Orzhov Guildgate"})
    mazo = armar([TEYSA], "WB", candidatas, [Candidata(ORZHOV, True)], r4)
    assert mazo["fijas_fuera"] == [{"nombre": "Orzhov Guildgate", "motivo": "entra girada, y en este bracket no va ninguna"}]



def test_con_techos_el_grupo_trae_cartas_sin_ese_rol() -> None:
    """Con más candidatas que el grupo (300), casi todas con el rol en déficit, la preselección
    solo traía esas: el modelo no tenía con qué reemplazarlas y el techo no mordía (Chandler en el
    5, 38 de robo y 44 de removal). Las del tema, sin rol, entran por el grupo sin techo."""
    quemas = [Candidata(_ficha(f"Quema {i:03d}", "Instant", 1, "{R}", "Deal 2 damage to any target.", "R",
                               etiquetas=("spot-removal",)), True) for i in range(400)]
    tema = [Candidata(_relleno(i, mv=2, coste="{1}{R}"), True) for i in range(40)]
    r = RestriccionesArmado(tierras=70, pisos={"removal": 0.0}, promedios={"removal": 0.0}, techos={"removal": (3.0, 5.0)})
    mazo = armar([KRRIK], "R", quemas + tema, [], r)
    assert mazo["ok"] and sum(1 for h in mazo["hechizos"] if h["nombre"].startswith("Quema")) <= 5
    # Y la salida muestra el rol con su techo.
    assert {"rol": "removal", "piso": 0.0, "promedio": 0.0, "techo": 3.0, "techo_duro": 5.0,
            "cuenta": sum(1 for h in mazo["hechizos"] if h["nombre"].startswith("Quema"))} in mazo["roles"]


def test_el_techo_de_no_basicas_depende_del_bracket_y_los_colores() -> None:
    """Teysa en el 2 con presupuesto compraba 36 no básicas; las listas de dos colores del 2 juegan
    15 (P75 18, P90 20,5). Cada dual vale 0,5 sobre una básica: pasado el techo blando (19) ya no."""
    candidatas = [Candidata(_relleno(i, coste="{W}{B}"), propia=True) for i in range(70)]
    duales = [Candidata(_ficha(f"Dual {i:02d}", "Land", produce="W,B", texto="{T}: Add {W} or {B}."), False) for i in range(40)]

    def tasar(nombres: list) -> dict:
        return {n: {"precio_clp": 100.0, "origen_precio": "local"} for n in nombres}
    r = RestriccionesArmado(tierras=36, pisos={}, promedios={}, presupuesto_clp=1_000_000.0, bracket=2)
    mazo = armar([TEYSA], "WB", candidatas, duales, r, tasar)
    no_basicas = sum(t["cantidad"] for t in mazo["tierras"] if not t["basica"])
    assert mazo["ok"] and no_basicas == 19
    # En el 5 (grupo cEDH) un mazo de un color admite hasta 20 (blando): las listas juegan 17.
    mono = [Candidata(_relleno(i, coste="{B}"), propia=True) for i in range(80)]
    utiles = [Candidata(_ficha(f"Util {i:02d}", "Land", produce="B", texto="{T}: Add {B}."), False) for i in range(40)]
    r5 = RestriccionesArmado(tierras=27, pisos={}, promedios={}, presupuesto_clp=1_000_000.0, bracket=5,
                             juego={f"Util {i:02d}": 3.0 for i in range(40)})
    mazo5 = armar([KRRIK], "B", mono, utiles, r5, tasar)
    assert mazo5["ok"] and sum(t["cantidad"] for t in mazo5["tierras"] if not t["basica"]) == 20


def test_las_que_traen_una_basica_girada_no_van_en_ningun_bracket() -> None:
    """Pedido del usuario (2026-11-17): Evolving Wilds y Terramorphic "son simplemente malas"; armar
    nunca arma un precon. Fabled Passage sí puede ir: se endereza con cuatro tierras. Textos reales."""
    from src.analytics.armar_mazo import trae_basica_girada

    wilds = _ficha("Evolving Wilds", "Land", texto="{T}, Sacrifice this land: Search your library for a basic land card, "
                                                    "put it onto the battlefield tapped, then shuffle.")
    myriad = _ficha("Myriad Landscape", "Land", texto="This land enters tapped.\n{T}: Add {C}.\n{2}, {T}, Sacrifice this land: "
                    "Search your library for up to two basic land cards that share a land type, put them onto the battlefield "
                    "tapped, then shuffle.")
    fabled = _ficha("Fabled Passage", "Land", texto="{T}, Sacrifice this land: Search your library for a basic land card, put "
                    "it onto the battlefield tapped, then shuffle. Then if you control four or more lands, untap that land.")
    panorama = _ficha("Grixis Panorama", "Land", texto="{T}: Add {C}.\n{1}, {T}, Sacrifice this land: Search your library "
                      "for a basic Island, Swamp, or Mountain card, put it onto the battlefield tapped, then shuffle.")
    assert trae_basica_girada(wilds) and trae_basica_girada(myriad) and trae_basica_girada(panorama)
    assert not trae_basica_girada(fabled)
    for b in (1, 2, 3):
        assert valor_de_tierra(Candidata(wilds, True), "WBR", {}, RestriccionesArmado(bracket=b)) is None
    assert valor_de_tierra(Candidata(fabled, True), "WBR", {}, RestriccionesArmado(bracket=3)) is not None



def test_una_evolving_wilds_pedida_entra() -> None:
    """Fuera por defecto, pero si el usuario la pide en ¿Falta alguna? entra (en el 3)."""
    wilds = _ficha("Evolving Wilds", "Land", texto="{T}, Sacrifice this land: Search your library for a basic land card, "
                                                    "put it onto the battlefield tapped, then shuffle.")
    candidatas = [Candidata(_relleno(i, coste="{W}{B}"), propia=True) for i in range(70)]
    r = RestriccionesArmado(tierras=36, pisos={}, promedios={}, bracket=3, fijas={"Evolving Wilds"})
    mazo = armar([TEYSA], "WB", candidatas, [Candidata(wilds, True)], r)
    assert any(t["nombre"] == "Evolving Wilds" for t in mazo["tierras"]) and mazo["fijas_fuera"] == []


def test_una_cuota_de_tipo_del_arquetipo_se_cumple() -> None:
    """Tsagan aggro pide criaturas (34 en su mazo promedio): con 25 de piso entran aunque las otras
    puntúen más. Las criaturas llegan al grupo por su cuota."""
    tema = [Candidata(_ficha(f"Encanto {i:02d}", "Enchantment", 2, "{1}{B}", "Black spells you cast cost less.", "B"), True)
            for i in range(60)]
    criaturas = [Candidata(_ficha(f"Bicho {i:02d}", "Creature — Human Warrior", 2, "{1}{B}", "", "B"), True) for i in range(40)]
    r = RestriccionesArmado(tierras=64, pisos={"tipo:Creature": 25.0}, promedios={"tipo:Creature": 30.0})
    mazo = armar([KRRIK], "B", tema + criaturas, [], r)
    assert mazo["ok"] and sum(1 for h in mazo["hechizos"] if h["nombre"].startswith("Bicho")) >= 25
    assert next(x for x in mazo["roles"] if x["rol"] == "tipo:Creature")["cuenta"] >= 25


def _combo(cartas: list, dos_cartas: bool = True, relevante: bool = True):
    from src.analytics.analisis_mazo import Combo
    return Combo(cartas=cartas, produce=["Infinite damage"], dos_cartas=dos_cartas, relevante=relevante)


def test_los_combos_son_paquetes_segun_el_bracket() -> None:
    """Commander Spellbook busca los combos entre las candidatas. Un combo de dos cartas no se
    completa en el 2 aunque sus piezas puntúen; en el 4 completarlo suma aunque cada pieza sola no
    entraría. Las piezas: Exquisite Blood + Sanguine Bond (texto real abreviado)."""
    blood = _ficha("Exquisite Blood", "Enchantment", 5, "{4}{B}", "Whenever an opponent loses life, you gain that much life.", "B")
    bond = _ficha("Sanguine Bond", "Enchantment", 5, "{3}{B}{B}", "Whenever you gain life, target opponent loses that much life.", "B")
    tema = [Candidata(_relleno(i, mv=2), True) for i in range(40)]
    buscar = lambda nombres: [_combo(["Exquisite Blood", "Sanguine Bond"])]
    candidatas = tema + [Candidata(blood, True), Candidata(bond, True)]
    r2 = RestriccionesArmado(tierras=60, pisos={}, promedios={}, bracket=2, fijas={"Exquisite Blood", "Sanguine Bond"})
    mazo2 = armar([KRRIK], "B", candidatas, [], r2, buscar_combos=buscar)
    elegidas2 = {h["nombre"] for h in mazo2["hechizos"]}
    assert not {"Exquisite Blood", "Sanguine Bond"} <= elegidas2 and mazo2["combos_evitados"] == 1 and mazo2["combos"] == []
    r4 = RestriccionesArmado(tierras=60, pisos={}, promedios={}, bracket=4)
    mazo4 = armar([KRRIK], "B", candidatas, [], r4, buscar_combos=buscar)
    assert {"Exquisite Blood", "Sanguine Bond"} <= {h["nombre"] for h in mazo4["hechizos"]}
    assert mazo4["combos"][0]["cartas"] == ["Exquisite Blood", "Sanguine Bond"]


def test_un_remate_cuenta_por_su_texto_o_sus_etiquetas() -> None:
    from src.analytics.constructor import cumple

    overrun = _ficha("Overrun", "Sorcery", 5, "{2}{G}{G}{G}", "Creatures you control get +3/+3 and gain trample until end "
                     "of turn.", "G", etiquetas=("overrun",))
    drenaje = _ficha("Exsanguinate", "Sorcery", 2, "{X}{B}{B}", "Each opponent loses X life. You gain life equal to the "
                     "life lost this way.", "B")
    assert cumple("remate", overrun, set()) and cumple("remate", drenaje, set())
    assert not cumple("remate", ZULAPORT, set())   # 1 de vida por muerte: un motor, no un remate
    assert restricciones_del_bracket(2).pisos.get("remate") is None and restricciones_del_bracket(4).pisos["remate"] == 2



def test_ajustes_de_la_plantilla_y_efectos_que_no_se_acumulan() -> None:
    """Tutores en el 5 (las listas cEDH juegan 9), 35 tierras en el 3 (como sus listas), la triome
    castiga la mitad y una segunda fuente de "sin máximo de mano" no entra (texto real)."""
    from src.analytics.constructor import cumple

    assert restricciones_del_bracket(5).pisos["tutores"] == 6 and restricciones_del_bracket(3).tierras == 35
    triome = _ficha("Zagoth Triome", "Land — Swamp Forest Island", produce="B,G,U",
                    texto="({T}: Add {B}, {G}, or {U}.)\nThis land enters tapped.\nCycling {3}")
    assert valor_de_tierra(Candidata(triome, True), "BGU", {}, RestriccionesArmado(bracket=3)) == 2.5   # 2 × 2,5 − 2 − 0,5
    torre = _ficha("Reliquary Tower", "Land", texto="You have no maximum hand size.\n{T}: Add {C}.")
    vasija = _ficha("Thought Vessel", "Artifact", 2, "{2}", "You have no maximum hand size.\n{T}: Add {C}.")
    assert cumple("efecto:sin_maximo_mano", torre, set()) and cumple("efecto:sin_maximo_mano", vasija, set())
    r = restricciones_del_bracket(3)
    assert r.techos["efecto:sin_maximo_mano"] == (1.0, 1.0)
    vasijas = [Candidata(_ficha(f"Vasija {i}", "Artifact", 2, "{2}", "You have no maximum hand size.", "B"), True)
               for i in range(5)]
    relleno = [Candidata(_ficha(f"Simple {i}", "Creature — Ogre", 3, "{2}{B}", "", "B"), True) for i in range(40)]
    r2 = RestriccionesArmado(tierras=70, pisos={}, promedios={}, techos={"efecto:sin_maximo_mano": (1.0, 1.0)})
    mazo = armar([KRRIK], "B", vasijas + relleno, [], r2)
    assert sum(1 for h in mazo["hechizos"] if h["nombre"].startswith("Vasija")) <= 1


def test_en_el_3_un_combo_de_dos_se_decide_por_consistencia(monkeypatch) -> None:
    """Como el bracket estimado de la F4 (decisión del usuario: consistencia, no costo): si el mazo
    armado tiene el combo armado al turno 6 en el 25 % o más de las partidas, se bloquea y se arma
    de nuevo; si no, queda (Edgar: Vito + Bloodthirsty Conqueror, 8 de maná, sin tutores)."""
    import src.analytics.armar_mazo as am

    blood = _ficha("Exquisite Blood", "Enchantment", 5, "{4}{B}", "Whenever an opponent loses life, you gain that much life.", "B")
    bond = _ficha("Sanguine Bond", "Enchantment", 5, "{3}{B}{B}", "Whenever you gain life, target opponent loses that much life.", "B")
    tema = [Candidata(_relleno(i, mv=2), True) for i in range(40)]
    candidatas = tema + [Candidata(blood, True), Candidata(bond, True)]
    buscar = lambda nombres: [_combo(["Exquisite Blood", "Sanguine Bond"])]
    r3 = RestriccionesArmado(tierras=60, pisos={"remate": 1.0}, promedios={"remate": 1.0}, bracket=3)
    monkeypatch.setattr(am, "probabilidades", lambda fichas, combos: {4: 0.1, 6: 0.9})
    temprano = armar([KRRIK], "B", candidatas, [], r3, buscar_combos=buscar)
    assert not {"Exquisite Blood", "Sanguine Bond"} <= {h["nombre"] for h in temprano["hechizos"]}
    assert temprano["combos_evitados"] == 1
    monkeypatch.setattr(am, "probabilidades", lambda fichas, combos: {4: 0.0, 6: 0.01})
    tarde = armar([KRRIK], "B", candidatas, [], r3, buscar_combos=buscar)
    assert {"Exquisite Blood", "Sanguine Bond"} <= {h["nombre"] for h in tarde["hechizos"]} and tarde["combos_evitados"] == 0
    # El combo completo vale por dos remates en la salida (piso 1 en el 3).
    assert next(x for x in tarde["roles"] if x["rol"] == "remate")["cuenta"] >= 2


def test_un_combo_con_el_comandante_y_el_corte_de_spellbook() -> None:
    """En el 2, un combo de dos cartas con el comandante deja fuera la otra pieza. Y Spellbook
    recibe a lo más 600 cartas, las tierras primero (el grupo de K'rrik pasaba y respondía 400)."""
    pieza = _ficha("Pieza", "Creature — Horror", 2, "{1}{B}", "Black spells you cast cost less.", "B")
    tema = [Candidata(_relleno(i, mv=2), True) for i in range(40)]
    r2 = RestriccionesArmado(tierras=60, pisos={}, promedios={}, bracket=2)
    mazo = armar([KRRIK], "B", tema + [Candidata(pieza, True)], [], r2,
                 buscar_combos=lambda nombres: [_combo(["K'rrik, Son of Yawgmoth", "Pieza"])])
    assert "Pieza" not in {h["nombre"] for h in mazo["hechizos"]} and mazo["combos_evitados"] == 1
    vistos = []
    muchos = [Candidata(_relleno(i, mv=2), True) for i in range(700)]
    tierra = Candidata(_ficha("Cabal Coffers", "Land", produce="B", texto="{2}, {T}: Add {B} for each Swamp you control.",
                              etiquetas=("mana-producer",)), True)
    armar([KRRIK], "B", muchos, [tierra], RestriccionesArmado(tierras=36, pisos={}, promedios={}, bracket=4),
          buscar_combos=lambda nombres: vistos.append(list(nombres)) or [])
    assert len(vistos[0]) <= 600 and vistos[0][0] == "Cabal Coffers"
