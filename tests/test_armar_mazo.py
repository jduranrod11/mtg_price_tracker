"""Armar un mazo desde cero (F5, `armar_mazo.py`), sin red: con textos reales de Scryfall (K'rrik,
Teysa Karlov, Zulaport Cutthroat, tierras de verdad) y lo que destapó medirlo con la colección del
usuario el 2026-11-16."""
from src.analytics.analisis_mazo import Ficha
from src.analytics.armar_mazo import RestriccionesArmado, armar, basicas, colores_que_da, elegir_tierras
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


def test_tierras_por_colores_que_dan_y_solo_las_propias() -> None:
    godless = _ficha("Godless Shrine", "Land — Plains Swamp", produce="W,B")
    marsh = _ficha("Marsh Flats", "Land", texto="{T}, Pay 1 life, Sacrifice Marsh Flats: Search your library for a "
                                                "Plains or Swamp card, put it onto the battlefield.")
    bog = _ficha("Bojuka Bog", "Land", produce="B", texto="When Bojuka Bog enters, exile target player's graveyard.")
    vault = _ficha("Volcanic Island", "Land — Island Mountain", produce="U,R")
    assert colores_que_da(marsh, "WB") == {"W", "B"}
    elegidas, _ = elegir_tierras([Candidata(godless, True), Candidata(marsh, True), Candidata(bog, True),
                                  Candidata(vault, True), Candidata(_ficha("Scrubland", "Land", produce="W,B"), False)],
                                 "WB", 36, None)
    nombres = [f.nombre for f in elegidas]
    # Las de dos colores antes que la de uno; la ajena a la identidad no; la que no se tiene, tampoco.
    assert nombres[:2] == ["Godless Shrine", "Marsh Flats"] and "Bojuka Bog" in nombres
    assert "Volcanic Island" not in nombres and "Scrubland" not in nombres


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
    assert "las tierras se eligen aparte" in fuera["Command Tower"]


def test_las_tierras_con_rol_descuentan_de_su_cuota() -> None:
    """Cabal Coffers es ramp: con el piso de ramp en 1, ningún hechizo tiene que serlo."""
    coffers = _ficha("Cabal Coffers", "Land", produce="B", texto="{2}, {T}: Add {B} for each Swamp you control.",
                     etiquetas=("mana-producer",))
    rocas = [Candidata(_ficha(f"Roca {i}", "Artifact", 1, "{1}", "{T}: Add {C}.", etiquetas=("mana-producer",)), True)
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
