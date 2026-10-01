"""Pruebas de la importación de mazos (`src.mazos`).

Los parseos se prueban con fragmentos **reales** de las dos APIs (copiados el
2026-09-15: `Fun With Fungus` de Archidekt y `Frodo and Sam` de Moxfield) y con
una lista pegada en el formato de exportación de Moxfield/Arena. El alta en la
wishlist se prueba contra una base en memoria. La suite no toca la red.
"""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.db import agregar_a_wishlist, listar_wishlist
from src.db.models import Base
from src.mazos import (
    COMANDANTE,
    CONSIDERANDO,
    MAINBOARD,
    SIDEBOARD,
    MazoImportado,
    MazoNoDisponible,
    CartaImportada,
    detectar_fuente,
    importar_a_wishlist,
    parsear_archidekt,
    parsear_moxfield,
    parsear_texto,
)


def test_detectar_fuente():
    assert detectar_fuente("https://moxfield.com/decks/Q0kBs-NM7UK5k5yYHQauJw") == ("moxfield", "Q0kBs-NM7UK5k5yYHQauJw")
    assert detectar_fuente("https://www.moxfield.com/decks/Q0kBs-NM7UK5k5yYHQauJw/primer") == ("moxfield", "Q0kBs-NM7UK5k5yYHQauJw")
    assert detectar_fuente("https://archidekt.com/decks/1/fun_with_fungus") == ("archidekt", "1")
    assert detectar_fuente("https://archidekt.com/api/decks/1/") == ("archidekt", "1")
    assert detectar_fuente("https://scryfall.com/card/x") is None


MOXFIELD = {
    "name": "Frodo and Sam",
    "boards": {
        "commanders": {"count": 2, "cards": {
            "a": {"quantity": 1, "card": {"name": "Frodo, Adventurous Hobbit"}},
            "b": {"quantity": 1, "card": {"name": "Sam, Loyal Attendant"}},
        }},
        "mainboard": {"count": 3, "cards": {
            "c": {"quantity": 1, "card": {"name": "Assassin's Trophy"}},
            "d": {"quantity": 1, "card": {"name": "Westvale Abbey // Ormendahl, Profane Prince"}},
            "e": {"quantity": 10, "card": {"name": "Forest"}},
        }},
        "sideboard": {"count": 1, "cards": {"f": {"quantity": 1, "card": {"name": "Agent of the Iron Throne"}}}},
        "maybeboard": {"count": 1, "cards": {"g": {"quantity": 1, "card": {"name": "Archangel of Thune"}}}},
        "tokens": {"count": 0, "cards": {}},
    },
}


def test_parsear_moxfield_separa_las_secciones():
    mazo = parsear_moxfield(MOXFIELD)
    assert mazo.nombre == "Frodo and Sam" and mazo.fuente == "moxfield"
    por_seccion = {s: [c.nombre for c in cs] for s, cs in mazo.por_seccion().items()}
    assert por_seccion[COMANDANTE] == ["Frodo, Adventurous Hobbit", "Sam, Loyal Attendant"]
    assert por_seccion[MAINBOARD] == ["Assassin's Trophy", "Westvale Abbey // Ormendahl, Profane Prince", "Forest"]
    assert por_seccion[SIDEBOARD] == ["Agent of the Iron Throne"]
    assert por_seccion[CONSIDERANDO] == ["Archangel of Thune"]


def test_un_mazo_de_moxfield_sin_cartas_levanta():
    with pytest.raises(MazoNoDisponible):
        parsear_moxfield({"name": "Privado", "boards": {}})


ARCHIDEKT = {
    "name": "Fun With Fungus",
    "categories": [
        {"name": "Commander", "includedInDeck": True},
        {"name": "Sideboard", "includedInDeck": False},
        {"name": "Ideas", "includedInDeck": False},
    ],
    "cards": [
        {"quantity": 1, "categories": ["Commander"], "card": {"oracleCard": {"name": "Thelon of Havenwood"}}},
        {"quantity": 1, "categories": None, "card": {"oracleCard": {"name": "Sporesower Thallid"}}},
        {"quantity": 1, "categories": [], "card": {"oracleCard": {"name": "Westvale Abbey // Ormendahl, Profane Prince"}}},
        {"quantity": 1, "categories": ["Sideboard"], "card": {"oracleCard": {"name": "Naturalize"}}},
        {"quantity": 1, "categories": ["Maybeboard"], "card": {"oracleCard": {"name": "Doubling Season"}}},
        {"quantity": 1, "categories": ["Ideas"], "card": {"oracleCard": {"name": "Parallel Lives"}}},
        {"quantity": 1, "categories": ["Ramp"], "card": {"oracleCard": {"name": "Cultivate"}}},
    ],
}


def test_parsear_archidekt_usa_las_categorias():
    mazo = parsear_archidekt(ARCHIDEKT)
    por_seccion = {s: [c.nombre for c in cs] for s, cs in mazo.por_seccion().items()}
    assert por_seccion[COMANDANTE] == ["Thelon of Havenwood"]
    # Sin categoría, o con una categoría del mazo (Ramp), es mazo principal.
    assert por_seccion[MAINBOARD] == ["Sporesower Thallid", "Westvale Abbey // Ormendahl, Profane Prince", "Cultivate"]
    assert por_seccion[SIDEBOARD] == ["Naturalize"]
    # "Ideas" es una categoría propia con includedInDeck=False: considerando.
    assert por_seccion[CONSIDERANDO] == ["Doubling Season", "Parallel Lives"]


def test_parsear_texto_con_encabezados_y_ediciones():
    texto = """
    Commander
    1 Frodo, Adventurous Hobbit (LTC) 4
    Deck
    1 Sol Ring (CMM) 379 *F*
    4x Lightning Bolt
    1 Westvale Abbey // Ormendahl, Profane Prince (SOI) 281
    basura sin cantidad

    // Sideboard
    1 Naturalize
    Maybeboard:
    1 Doubling Season
    """
    mazo = parsear_texto(texto, nombre="Mi mazo")
    assert mazo.nombre == "Mi mazo" and mazo.fuente == "texto"
    assert mazo.cartas == [
        CartaImportada("Frodo, Adventurous Hobbit", 1, COMANDANTE),
        CartaImportada("Sol Ring", 1, MAINBOARD),
        CartaImportada("Lightning Bolt", 4, MAINBOARD),
        CartaImportada("Westvale Abbey // Ormendahl, Profane Prince", 1, MAINBOARD),
        CartaImportada("Naturalize", 1, SIDEBOARD),
        CartaImportada("Doubling Season", 1, CONSIDERANDO),
    ]


def test_parsear_texto_sin_cartas_levanta():
    with pytest.raises(MazoNoDisponible):
        parsear_texto("hola\nesto no es una lista")


# --- Alta en la wishlist ----------------------------------------------------

@pytest.fixture
def session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    sesion = sessionmaker(bind=engine)()
    yield sesion
    sesion.close()


def test_importar_solo_las_secciones_elegidas_y_sin_basicas(session):
    mazo = parsear_moxfield(MOXFIELD)
    resultado = importar_a_wishlist(session, mazo, secciones=[COMANDANTE, MAINBOARD])

    assert resultado.agregadas == [
        "Frodo, Adventurous Hobbit", "Sam, Loyal Attendant",
        "Assassin's Trophy", "Westvale Abbey // Ormendahl, Profane Prince",
    ]
    assert resultado.omitidas == ["Forest"]
    en_base = {w.carta_nombre: w for w in listar_wishlist(session)}
    assert set(en_base) == set(resultado.agregadas)
    assert all(w.mazo == "Frodo and Sam" and w.activa for w in en_base.values())


def test_importar_sideboard_y_considerando_con_otro_nombre_de_mazo(session):
    mazo = parsear_moxfield(MOXFIELD)
    resultado = importar_a_wishlist(session, mazo, secciones=[SIDEBOARD, CONSIDERANDO], nombre_mazo="Frodo (extras)")
    assert resultado.agregadas == ["Agent of the Iron Throne", "Archangel of Thune"]
    assert {w.mazo for w in listar_wishlist(session)} == {"Frodo (extras)"}


def test_una_carta_que_ya_estaba_conserva_su_mazo(session):
    """Importar un segundo mazo que comparte cartas con el primero no se las roba."""
    agregar_a_wishlist(session, "Assassin's Trophy", mazo="Otro mazo", activa=False)
    resultado = importar_a_wishlist(session, parsear_moxfield(MOXFIELD))

    assert "Assassin's Trophy" in resultado.ya_estaban
    assert "Assassin's Trophy" not in resultado.agregadas
    fila = next(w for w in listar_wishlist(session) if w.carta_nombre == "Assassin's Trophy")
    assert fila.mazo == "Otro mazo" and fila.activa is False


def test_una_carta_repetida_en_el_mazo_entra_una_vez(session):
    mazo = MazoImportado(nombre="Burn", fuente="texto", cartas=[
        CartaImportada("Lightning Bolt", 4, MAINBOARD),
        CartaImportada("Lightning Bolt", 1, SIDEBOARD),
    ])
    resultado = importar_a_wishlist(session, mazo, secciones=[MAINBOARD, SIDEBOARD])
    assert resultado.agregadas == ["Lightning Bolt"]
    assert len(listar_wishlist(session)) == 1
