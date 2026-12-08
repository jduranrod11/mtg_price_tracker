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
    """El texto se lee tal como vino; el nombre oficial se pone al guardar (`src/nombres.py`): la
    cara de adelante, que es además lo que ya tenían la wishlist y las marcas de «la tengo»."""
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


# --- Nombre oficial (2026-12-08) -------------------------------------------------------------
# La base guardaba lo que trajera la fuente: 14 cartas estaban con los dos nombres y el completo
# perdía tiendas (Shopify busca cada palabra en el título; tiendalacomarca publica solo la cara de
# adelante). Ahora todo entra con el nombre oficial: la cara de adelante, salvo las split.

def test_el_nombre_oficial_sale_del_layout() -> None:
    from src.nombres import nombre_oficial

    assert nombre_oficial("Fell the Profane // Fell Mire", "modal_dfc") == "Fell the Profane"
    assert nombre_oficial("Kefka, Court Mage // Kefka, Ruler of Ruin", "transform") == "Kefka, Court Mage"
    assert nombre_oficial("Studious First-Year // Rampant Growth", "prepare") == "Studious First-Year"
    assert nombre_oficial("Bonecrusher Giant // Stomp", "adventure") == "Bonecrusher Giant"
    assert nombre_oficial("Fire // Ice", "split") == "Fire // Ice"      # una split se llama con las dos
    assert nombre_oficial("Fire // Ice", None) == "Fire // Ice"          # sin layout no se adivina


def test_sin_catalogo_o_sin_conocerla_el_nombre_queda_como_vino(catalogo: Session) -> None:
    from src.db.modelos_catalogo import CartaOracle
    from src.nombres import oficiales

    catalogo.add(CartaOracle(oracle_id="o-fi", nombre="Fire // Ice", layout="split", legal_commander="legal"))
    catalogo.commit()
    assert oficiales(["Fell the Profane // Fell Mire", "Kefka, Court Mage // Kefka, Ruler of Ruin",
                      "Kefka, Court Mage // Kefka, Court Mage", "Fire // Ice", "No Existe // Tampoco", "Sol Ring"]) == {
        "Fell the Profane // Fell Mire": "Fell the Profane",
        "Kefka, Court Mage // Kefka, Ruler of Ruin": "Kefka, Court Mage",
        "Kefka, Court Mage // Kefka, Court Mage": "Kefka, Court Mage // Kefka, Court Mage",  # una art series no decide
        "Fire // Ice": "Fire // Ice", "No Existe // Tampoco": "No Existe // Tampoco", "Sol Ring": "Sol Ring",
    }


def test_un_mazo_de_moxfield_entra_con_la_cara_de_adelante_y_lo_cubre_la_marca_corta(
        base, catalogo: Session) -> None:  # noqa: F811
    """El caso real: Pepe tenía «Fell the Profane» marcada como «la tengo», y un mazo de Moxfield
    que la pide como «Fell the Profane // Fell Mire» la daba por faltante."""
    from sqlalchemy import select

    from src.db.models import MazoCarta, MazoEntrada, Wishlist
    from src.db.wishlist import agregar_a_wishlist, marcar_en_coleccion, membresias
    from src.mazos import importar_a_wishlist

    _, Sesion, _ = base
    with Sesion() as sesion:
        agregar_a_wishlist(sesion, "Fell the Profane", "Viejo", dueno="Pepe")
        marcar_en_coleccion(sesion, "Pepe", "Fell the Profane", True)
        lista = parsear_texto("Commander\n1 Kefka, Court Mage // Kefka, Ruler of Ruin\n"
                              "Deck\n1 Fell the Profane // Fell Mire")
        importar_a_wishlist(sesion, lista, nombre_mazo="Kefka", dueno="Pepe")
        assert set(sesion.scalars(select(Wishlist.carta_nombre))) == {"Fell the Profane", "Kefka, Court Mage"}
        assert set(sesion.scalars(select(MazoCarta.carta_nombre))) == {"Fell the Profane", "Kefka, Court Mage"}
        assert set(sesion.scalars(select(MazoEntrada.carta_nombre))) == {"Fell the Profane", "Kefka, Court Mage"}
        fell = [m for m in membresias(sesion)["Fell the Profane"] if m.mazo == "Kefka"]
        assert fell and not fell[0].pendiente
        # Marcar con el nombre completo también calza (antes: «no está en la wishlist»).
        marcar_en_coleccion(sesion, "Pepe", "Kefka, Court Mage // Kefka, Ruler of Ruin", True)


def test_buscar_carta_y_el_sondeo_usan_el_nombre_oficial() -> None:
    from src.busqueda import carta_desde_scryfall
    from src.sondeo_set import cartas_desde_scryfall

    carta = {"name": "Malakir Rebirth // Malakir Mire", "layout": "modal_dfc"}
    assert carta_desde_scryfall("malakir rebirth", carta, []).nombre == "Malakir Rebirth"
    assert [c.nombre for c in cartas_desde_scryfall([
        {**carta, "collector_number": "111"}, {"name": "Fire // Ice", "layout": "split", "collector_number": "1"}])] == [
        "Malakir Rebirth", "Fire // Ice"]


def test_unificar_junta_las_dos_filas_de_la_misma_carta(base) -> None:  # noqa: F811
    """Lo que hace `scripts/unificar_nombres.py` con los 13 pares de producción: una sola fila de
    wishlist, de marca y de historial; las ofertas repetidas en la misma corrida, una vez."""
    from sqlalchemy import select, text

    from src.db.models import Carta, Coleccion, MazoCarta, Wishlist
    from src.db.nombres import unificar_nombre
    from src.db.wishlist import agregar_a_wishlist, marcar_en_coleccion
    from tests.test_api import _sembrar

    _, Sesion, _ = base
    _sembrar(Sesion)  # «Defile» con sus ofertas en una corrida
    with Sesion() as sesion:
        agregar_a_wishlist(sesion, "Defile // Otra Cara", "De Mari", dueno="Mari")  # sin catálogo: queda así
        marcar_en_coleccion(sesion, "Mari", "Defile // Otra Cara", True)
        marcar_en_coleccion(sesion, "Pepe", "Defile // Otra Cara", True)
        marcar_en_coleccion(sesion, "Pepe", "Defile", True)
        vieja = Carta(nombre="Defile // Otra Cara", mazo="De Mari", tipo="carta")
        sesion.add(vieja)
        sesion.flush()
        id_defile = sesion.scalar(select(Carta.id).where(Carta.nombre == "Defile"))
        antes = sesion.execute(text("SELECT count(*) FROM fact_precios WHERE carta_id = :i"), {"i": id_defile}).scalar()
        # Las mismas ofertas con el otro nombre (repetidas) y una distinta.
        sesion.execute(text("""INSERT INTO fact_precios (ejecucion_id, carta_id, tienda_id, edicion, idioma, acabado,
                                   estado, variantes, precio_clp, fecha_extraccion, stock)
                               SELECT ejecucion_id, :v, tienda_id, edicion, idioma, acabado, estado, variantes,
                                   precio_clp, fecha_extraccion, stock FROM fact_precios WHERE carta_id = :d"""),
                       {"v": vieja.id, "d": id_defile})
        sesion.execute(text("""INSERT INTO fact_precios (ejecucion_id, carta_id, tienda_id, edicion, idioma, acabado,
                                   estado, variantes, precio_clp, fecha_extraccion, stock)
                               SELECT ejecucion_id, :v, tienda_id, edicion, idioma, acabado, estado, variantes,
                                   precio_clp + 1, fecha_extraccion, stock FROM fact_precios WHERE carta_id = :d LIMIT 1"""),
                       {"v": vieja.id, "d": id_defile})
        sesion.commit()

        unificar_nombre(sesion, "Defile // Otra Cara", "Defile")
        sesion.commit()

        assert sesion.scalar(select(Wishlist).where(Wishlist.carta_nombre == "Defile // Otra Cara")) is None
        assert sesion.scalar(select(Carta).where(Carta.nombre == "Defile // Otra Cara")) is None
        assert sorted(sesion.execute(select(Coleccion.dueno).where(Coleccion.carta_nombre == "Defile")).scalars()) == [
            "Mari", "Pepe"]
        assert {m.carta_nombre for m in sesion.scalars(select(MazoCarta))} >= {"Defile"}
        assert sesion.execute(text("SELECT count(*) FROM fact_precios WHERE carta_id = :i"),
                              {"i": id_defile}).scalar() == antes + 1
        assert sesion.execute(text("PRAGMA foreign_key_check")).all() == []
