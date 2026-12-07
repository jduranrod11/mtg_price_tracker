"""Cartas dobles nombradas por su cara de adelante (2026-12-07).

El mazo que Matías pegó como texto traía «Fell the Profane», «Kefka, Court Mage», «Malakir
Rebirth», «Sink into Stupor» y su comandante «Tergrid, God of Fright». Scryfall las nombra con sus
dos caras, y el análisis las dejaba «sin el catálogo de Scryfall»: el comandante, sin imagen ni
identidad. Los objetos de `tests/fixtures/cartas_dobles/` son los reales de la API de Scryfall,
recortados: Fell the Profane (modal_dfc), Kefka (transform) y la art series de Kefka, que se llama
«Kefka, Court Mage // Kefka, Court Mage».
"""
from pathlib import Path
from typing import Iterator

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from src import catalogo_scryfall as cs
from src.db import catalogo as db_catalogo
from src.mazos import parsear_texto
from tests.test_api import _cliente, base, entorno  # noqa: F401  (fixtures)

DOBLES = Path(__file__).parent / "fixtures" / "cartas_dobles"


@pytest.fixture
def catalogo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Session]:
    motor = create_engine(f"sqlite:///{(tmp_path / 'catalogo.db').as_posix()}")
    db_catalogo.asegurar_esquema(motor)
    with Session(motor) as s:
        cs.cargar_archivo(s, "oracle_cards", DOBLES / "oracle_cards.jsonl", "v1")
        cs.cargar_archivo(s, "default_cards", DOBLES / "default_cards.jsonl", "v1")
    monkeypatch.setattr(db_catalogo, "sesion_si_hay_catalogo", lambda: Session(motor))
    with Session(motor) as s:
        yield s


def test_la_cara_de_adelante_encuentra_la_carta(catalogo: Session) -> None:
    carta = db_catalogo.carta_por_nombre(catalogo, "Fell the Profane")
    assert carta is not None and carta.nombre == "Fell the Profane // Fell Mire"


def test_entre_la_carta_y_su_art_series_gana_la_carta(catalogo: Session) -> None:
    carta = db_catalogo.carta_por_nombre(catalogo, "Kefka, Court Mage")
    assert carta is not None and (carta.nombre, carta.layout) == ("Kefka, Court Mage // Kefka, Ruler of Ruin", "transform")


def test_la_cara_de_atras_no_encuentra_la_carta(catalogo: Session) -> None:
    """Como en el filtro de las tiendas: la segunda cara puede llamarse como otra carta."""
    assert db_catalogo.carta_por_nombre(catalogo, "Fell Mire") is None
    assert db_catalogo.carta_por_nombre(catalogo, "Fell the") is None   # ni un pedazo del nombre


def test_la_impresion_y_la_imagen_salen_por_la_cara_de_adelante(catalogo: Session) -> None:
    assert [i.set_code for i in db_catalogo.impresiones_de(catalogo, "Fell the Profane")]
    impresion, carta, como = db_catalogo.resolver_impresion(catalogo, "Kefka, Court Mage")
    assert como == "carta" and carta.layout == "transform" and impresion is not None


def test_la_lista_pegada_guarda_el_nombre_como_vino(catalogo: Session) -> None:
    """No se completa al importar: la wishlist y las marcas de «la tengo» ya tienen nombres cortos
    (13 pares medidos el 2026-12-07), y completarlos solo aquí los volvía «falta»."""
    assert [c.nombre for c in parsear_texto("1 Fell the Profane").cartas] == ["Fell the Profane"]


def test_entre_dos_dobles_con_la_misma_primera_cara_gana_la_que_se_juega(catalogo: Session) -> None:
    """«Start» es «Start // Finish» y también un playtest «Start // Fire» (no legal)."""
    from src.db.modelos_catalogo import CartaOracle

    for oracle, nombre, legal in (("o-fire", "Start // Fire", "not_legal"), ("o-finish", "Start // Finish", "legal")):
        catalogo.add(CartaOracle(oracle_id=oracle, nombre=nombre, layout="split", legal_commander=legal))
    catalogo.commit()
    assert db_catalogo.carta_por_nombre(catalogo, "Start").nombre == "Start // Finish"


def test_un_mazo_guardado_con_la_cara_de_adelante_se_analiza_entero(
        base, entorno, catalogo: Session, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    """El mazo de Matías ya está guardado con los nombres cortos: el análisis igual los encuentra,
    y el comandante doble da la identidad del mazo."""
    from src import spellbook
    from src.mazos import importar_a_wishlist

    monkeypatch.setattr(spellbook, "consultar", lambda comandantes, principal: None)
    _, Sesion, _ = base
    lista = parsear_texto("Commander\n1 Kefka, Court Mage\nDeck\n1 Fell the Profane")
    with Sesion() as sesion:
        importar_a_wishlist(sesion, lista, nombre_mazo="Mazo pegado", dueno="Pepe")
    with _cliente(base, entorno) as cliente:
        mazo_id = next(x["id"] for x in cliente.get("/api/mazos").json()["mazos"] if x["nombre"] == "Mazo pegado")
        analisis = cliente.get(f"/api/mazos/{mazo_id}/analisis").json()
    assert analisis["sin_catalogo"] == [] and analisis["identidad"] == "UBR"


def _card_kingdom(nombre: str) -> list:
    import asyncio
    import json

    from src.extractors.cardkingdom import CardKingdomExtractor

    extractor = CardKingdomExtractor(delay_entre_peticiones=0, tasa_usd_clp=1000.0)
    extractor._indexar_datos(json.loads((DOBLES / "ck_pricelist.json").read_text(encoding="utf-8")))
    return asyncio.run(extractor._fetch_single_card(None, "https://www.cardkingdom.com", nombre))


def test_card_kingdom_encuentra_la_doble_por_su_cara_de_adelante() -> None:
    """Publicaciones reales del pricelist: Card Kingdom la llama «Malakir Rebirth»; la wishlist,
    «Malakir Rebirth // Malakir Mire». Antes no tenía benchmark."""
    assert _card_kingdom("Malakir Rebirth // Malakir Mire")
    assert _card_kingdom("Fell the Profane // Fell Mire")
    assert _card_kingdom("Malakir Rebirth")            # la forma corta, como antes


def test_card_kingdom_no_cae_en_otra_carta_que_se_llama_como_la_primera_cara() -> None:
    """Publicaciones reales: «Bind // Liberate» está solo como "Not Tournament Legal" (fuera del
    índice) y «Bind» es otra carta, de Invasion. Sin benchmark antes que el de otra carta."""
    assert _card_kingdom("Bind")
    assert not _card_kingdom("Bind // Liberate")


def test_card_kingdom_no_confunde_por_la_cara_de_atras() -> None:
    assert _card_kingdom("Dusk // Dawn")               # split: con sus dos caras
    assert not _card_kingdom("Fell Mire")
    assert not _card_kingdom("Otra Carta // Malakir Rebirth")
