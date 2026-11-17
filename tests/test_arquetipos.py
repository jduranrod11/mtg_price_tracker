"""Arquetipos y tribus (`src/analytics/arquetipos.py`), sin red: con textos y tipos reales."""
from src import edhrec
from src.analytics import arquetipos as arq
from src.analytics.analisis_mazo import Ficha


def _f(nombre: str, tipo: str, texto: str = "", cantidad: int = 1, etiquetas: tuple = (), mv: float = 2) -> Ficha:
    return Ficha(nombre=nombre, cantidad=cantidad, seccion="mainboard", tipo=tipo, valor_mana=mv, coste="", produce="",
                 texto=texto, game_changer=False, etiquetas=set(etiquetas), colores="W")


PROMEDIO_EKTHI = [
    _f("Skrelv, Defector Mite", "Legendary Artifact Creature — Phyrexian Mite", "Toxic 1"),
    _f("Mite Overseer", "Creature — Phyrexian Soldier"),
    _f("Blade Splicer", "Creature — Human Artificer", "create a 3/3 colorless Phyrexian Golem artifact creature token"),
    _f("Puresteel Paladin", "Creature — Human Knight", etiquetas=("draw",)),
    _f("Mondrak, Glory Dominus", "Legendary Artifact Creature — Phyrexian Horror"),
    _f("Batterskull", "Artifact — Equipment", "Living weapon"),
    _f("Swords to Plowshares", "Instant", etiquetas=("spot-removal",)),
    _f("Teferi's Protection", "Instant", etiquetas=("protection",)),
    _f("Plains", "Basic Land — Plains", cantidad=25),
]


def test_una_tribu_se_mide_con_las_criaturas_del_promedio() -> None:
    assert arq.tribu_de("phyrexians", PROMEDIO_EKTHI) == "Phyrexian"   # 3 de 5 criaturas
    assert arq.tribu_de("equipment", PROMEDIO_EKTHI) is None and arq.tribu_de(None, PROMEDIO_EKTHI) is None
    elfos = [_f("Llanowar Elves", "Creature — Elf Druid"), _f("Elvish Mystic", "Creature — Elf Druid")]
    assert arq.tribu_de("elves", elfos) == "Elf"


def test_la_plantilla_cuenta_roles_tipos_y_tribu() -> None:
    p = arq.plantilla(PROMEDIO_EKTHI, "Phyrexian")
    assert p["roles"]["proteccion"] == 1 and p["roles"]["removal"] == 1 and p["roles"]["robo"] == 1
    assert p["tipos"]["Creature"] == 5 and p["tierras"] == 25 and p["de_tribu"] == 3
    # Un changeling cuenta para cualquier tribu.
    assert arq.es_de_tribu(_f("Realmwalker", "Creature — Shapeshifter", "Changeling"), "Phyrexian")
    # Una que solo crea fichas changeling no es de la tribu (Maskwood Nexus, texto real).
    assert not arq.es_de_tribu(_f("Maskwood Nexus", "Artifact", "Creatures you control are every creature type. "
                                  "{3}, {T}: Create a 2/2 blue Shapeshifter creature token with changeling."), "Phyrexian")


def test_las_cuotas_del_arquetipo() -> None:
    """Tsagan aggro (EDHREC, 197 mazos): 34 criaturas y 0 de ramp contados en su mazo promedio."""
    p = {"roles": {"ramp": 0, "robo": 5, "proteccion": 6}, "tipos": {"Creature": 34, "Artifact": 4},
         "tierras": 36, "tribu": None, "de_tribu": 0}
    pisos, promedios, techos = arq.cuotas(p, {"robo": (19.0, 24.0)})
    assert promedios["ramp"] == 0 and pisos["ramp"] == 0 and promedios["proteccion"] == 6 and pisos["proteccion"] == 4
    assert pisos["tipo:Creature"] == 27 and promedios["tipo:Creature"] == 34 and techos["tipo:Creature"] == (42, 50)
    assert "tipo:Artifact" not in pisos   # menos de 8: no define la forma
    # Techo propio del rol, sin pasar el del bracket: robo 5 → (8, 11); protección 6 → (9, 12).
    assert techos["robo"] == (8, 11) and techos["proteccion"] == (9, 12) and techos["ramp"] == (3, 6)
    assert arq.tierras_de({"tierras": 45}) == 38 and arq.tierras_de({"tierras": 34}) == 34


def test_edhrec_lee_los_arquetipos_y_el_mazo_promedio() -> None:
    """La forma real de las páginas de EDHREC (2026-11-17), recortada."""
    pagina = {"creature": 16, "artifact": 33, "land": 34, "basic": 25, "panels": {"taglinks": [
        {"count": 159, "slug": "tokens", "value": "Tokens"}, {"count": 366, "slug": "equipment", "value": "Equipment"}]}}
    assert edhrec.arquetipos_de(pagina)[0] == {"slug": "equipment", "nombre": "Equipment", "mazos": 366}
    assert edhrec.composicion_de(pagina) == {"creature": 16.0, "artifact": 33.0, "land": 34.0, "basic": 25.0}
    promedio = {"deck": {"commander": ["Ekthi, Contaminator Priest"],
                         "cards": {"Artifact": [["Sol Ring", 1]], "Basic Land": [["Plains", 25]]}}}
    assert edhrec.leer_mazo_promedio(promedio) == [("Sol Ring", 1), ("Plains", 25)]


def test_al_mejorar_se_elige_el_arquetipo_que_mas_se_parece_al_mazo() -> None:
    """atraxa irl se mejoraba como "infect" (el más jugado de Atraxa) sin serlo."""
    paginas = {"infect": {"cartas": {"Blighted Agent": {"inclusion": 0.9}, "Sol Ring": {"inclusion": 0.9}}},
               "planeswalkers": {"cartas": {"Doubling Season": {"inclusion": 0.8}, "Oko, Thief of Crowns": {"inclusion": 0.5},
                                            "Sol Ring": {"inclusion": 0.9}}},
               "proliferate": None}
    mazo = {"Sol Ring", "Doubling Season", "Oko, Thief of Crowns"}
    assert arq.mas_parecido(["infect", "planeswalkers", "proliferate"], mazo, paginas) == "planeswalkers"
    assert arq.mas_parecido(["proliferate"], mazo, paginas) is None   # sin páginas no se elige
