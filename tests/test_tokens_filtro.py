"""Tokens y emblemas: convención de nombres y filtro de coincidencia.

Los títulos son reales, copiados el 2026-09-15 de las respuestas de cada
tienda (`/search/suggest.json` de las Shopify, `/api/cards` de Cat Lotus, el
listado de magic4ever, la tabla del marketplace y el pricelist de Card
Kingdom). Lo que se fija es que un token de la wishlist —guardado con la marca,
"Bird Token"— calce con cada escritura que usan las tiendas, y que siga siendo
igualdad exacta: ni homónimos ni la carta de la que sale el emblema.
"""

import asyncio

import pytest

from src.extractors.base import BaseExtractor
from src.extractors.cardkingdom import CardKingdomExtractor
from src.extractors.jumpseller import JumpsellerExtractor
from src.extractors.scry_marketplace import ScryMarketplaceExtractor
from src.extractors.shopify import ShopifyExtractor
from src.utils.tokens import (
    caras_token,
    consulta_token,
    es_token,
    menciona_token,
    nombre_canonico_token,
)

coincide = BaseExtractor._nombre_coincide
normalizar = BaseExtractor._normalizar_nombre


# ---------- Convención de nombres ----------

@pytest.mark.parametrize("nombre, esperado", [
    ("Bird", "Bird Token"),
    ("bird token", "bird Token"),
    ("Elephant // Zombie", "Elephant Token // Zombie Token"),
    ("Elephant Token // Zombie", "Elephant Token // Zombie Token"),
    ("Ral, Crackling Wit Emblem", "Ral, Crackling Wit Emblem"),
    ("Eldrazi Scion", "Eldrazi Scion Token"),
])
def test_el_nombre_canonico_lleva_la_marca_en_cada_cara(nombre, esperado):
    assert nombre_canonico_token(nombre) == esperado


@pytest.mark.parametrize("nombre, esperado", [
    ("Bird Token", True),
    ("Ral, Crackling Wit Emblem", True),
    ("Elephant Token // Zombie Token", True),
    ("Sol Ring", False),
    ("Ral, Crackling Wit", False),
    ("Tokenless Wonder", False),     # "token" adentro de una palabra no es marca
])
def test_es_token_reconoce_la_marca(nombre, esperado):
    assert es_token(nombre) is esperado


@pytest.mark.parametrize("texto, esperado", [
    ("Zombie Token (03)", True),          # la marca no va al final
    ("Emblem - Soldier Token", True),
    ("Emblem (Nixilis) - Zombie (Black) Token", True),
    ("Bird", False),
    ("Sol Ring", False),
])
def test_menciona_token_mira_cualquier_posicion(texto, esperado):
    """Del lado de la tienda la marca puede ir en cualquier lugar; `es_token`
    solo juzga nombres de la wishlist, que la llevan al final."""
    assert menciona_token(texto) is esperado
    if esperado:
        assert not es_token(texto) or texto.lower().endswith(" token")


def test_leering_emblem_es_la_unica_carta_que_termina_en_emblem():
    """Medido contra Scryfall: ninguna carta termina en " Token" y solo
    `Leering Emblem` termina en " Emblem". Entra al filtro de tokens y, aun
    así, calza consigo misma y con nada más."""
    assert es_token("Leering Emblem")
    assert coincide("Leering Emblem", "Leering Emblem")
    assert coincide("Leering Emblem", "Leering Emblem [Eventide]") is False  # Shopify va por su helper
    assert not coincide("Leering Emblem", "Leering")


@pytest.mark.parametrize("nombre, esperado", [
    ("Bird Token", "Bird"),
    ("Ral, Crackling Wit Emblem", "Ral, Crackling Wit"),
    ("Elephant Token // Zombie Token", "Elephant"),
])
def test_la_consulta_va_pelada(nombre, esperado):
    assert consulta_token(nombre) == esperado


# ---------- Descomposición en caras ----------

@pytest.mark.parametrize("texto, esperado", [
    ("Bird Token", [("bird", "token")]),
    ("Bird", [("bird", None)]),
    ("Copy Token // Otter Token", [("copy", "token"), ("otter", "token")]),
    ("Human Token - Wolf Token", [("human", "token"), ("wolf", "token")]),
    ("Wolf // Bird Double-sided Token", [("wolf", "token"), ("bird", "token")]),
    ("Zombie Token (03)", [("zombie", "token")]),
    ("Elemental Token (Red)", [("elemental", "token")]),
    ("Emblem - Ral, Izzet Viceroy", [("ral, izzet viceroy", "emblem")]),
    ("Emblem (Nixilis) - Zombie (Black) Token", [("zombie", "token")]),
    ("Ral, Crackling Wit Emblem", [("ral, crackling wit", "emblem")]),
    ("Bird Token Foil", [("bird", "token")]),
    (
        "Bird (003) // Serra the Benevolent Emblem Double-Sided Token",
        [("bird", "token"), ("serra the benevolent", "emblem")],
    ),
])
def test_caras_de_las_escrituras_reales(texto, esperado):
    assert caras_token(texto, normalizar) == esperado


# ---------- Filtro estricto: Cat Lotus y Card Kingdom (nombre limpio) ----------

@pytest.mark.parametrize("nombre_tienda", [
    "Bird Token",                          # Cat Lotus, Card Kingdom
    "Bird",                                # magic4ever, marketplace
    "Bird Token (Mohrbacher) - Ogre Token",  # Card Kingdom, doble cara con ilustrador
    "Bird // Kobolds of Kher Keep Token",  # Card Kingdom
    "Copy Token // Bird Token",            # Card Kingdom, la cara pedida va segunda
    "Angel // Bird",                       # magic4ever
])
def test_bird_token_calza_con_todas_las_escrituras(nombre_tienda):
    assert coincide("Bird Token", nombre_tienda)


@pytest.mark.parametrize("nombre_tienda", [
    "Bird Soldier Token",   # otro token, con el nombre pedido adentro
    "Elemental Bird Token",
    "Bird Maiden",          # cartas con "Bird" adentro
    "Birds of Paradise",
    "Bird Illusion",
    "Storm Crow Token",
])
def test_bird_token_rechaza_homonimos_parciales(nombre_tienda):
    assert not coincide("Bird Token", nombre_tienda)


def test_eldrazi_scion_no_es_eldrazi_spawn():
    assert coincide("Eldrazi Scion Token", "Eldrazi Scion Token")
    assert not coincide("Eldrazi Scion Token", "Eldrazi Spawn Token")
    # Los dos vienen juntos en la de doble cara de Modern Horizons 3.
    assert coincide("Eldrazi Scion Token", "Eldrazi Scion Token // Eldrazi Spawn Token")
    assert coincide("Eldrazi Spawn Token", "Eldrazi Scion Token // Eldrazi Spawn Token")


def test_un_token_de_doble_cara_exige_las_dos_caras_sin_importar_el_orden():
    """Card Kingdom escribe el mismo producto de tres formas."""
    for escritura in [
        "Elephant Token // Zombie Token",
        "Zombie Token // Elephant Token",
        "Zombie Token - Elephant Token",
    ]:
        assert coincide("Elephant Token // Zombie Token", escritura)

    assert not coincide("Elephant Token // Zombie Token", "Elephant Token")
    assert not coincide("Elephant Token // Zombie Token", "Zombie Token")


def test_el_emblema_no_calza_con_el_planeswalker():
    """`Ral, Crackling Wit` vale US$14; su emblema, US$4. Un emblema exige que
    la tienda lo llame emblema."""
    assert coincide("Ral, Crackling Wit Emblem", "Ral, Crackling Wit Emblem")
    assert not coincide("Ral, Crackling Wit Emblem", "Ral, Crackling Wit")
    # ...y al revés: la carta de la wishlist no calza con su emblema.
    assert not coincide("Ral, Crackling Wit", "Ral, Crackling Wit Emblem")


def test_una_carta_de_la_wishlist_no_calza_con_el_token_homonimo():
    """La marca la pone la wishlist: sin ella, la comparación es la exacta de
    siempre y "Bird Token" de la tienda no es la carta "Bird"."""
    assert not coincide("Bird", "Bird Token")


# ---------- Shopify: títulos completos con edición ----------

titulo_coincide = ShopifyExtractor._titulo_coincide


@pytest.mark.parametrize("titulo", [
    "Bird Token [Theros Tokens]",                                          # paytowin
    "Bird Token (002) [Iconic Masters Tokens]",                            # oasisgames
    "Bird Token (Invasion) [Magic Player Rewards 2001]",
    "Wolf // Bird Double-sided Token [Innistrad: Midnight Hunt Tokens]",
    "Bird // Food (0012) Double-Sided Token [Wilds of Eldraine Tokens]",
    "Spirit (006) // Bird (002) Double-Sided Token [Commander 2016 Tokens]",
    "Bird (003) // Serra the Benevolent Emblem Double-Sided Token [Modern Horizons Tokens]",
])
def test_shopify_bird_token_en_sus_titulos_reales(titulo):
    assert titulo_coincide("Bird Token", titulo)


@pytest.mark.parametrize("titulo", [
    "Bird Soldier // Axe Double-Sided Token (HOB-1 // 10) - The Hobbit",   # reino-eldrazi
    "Bird Soldier // Axe Double-Sided Token (HOB-1 // 10) - The Hobbit Foil",
    "Elemental Bird Token [Core Set 2020 Tokens]",
    "Rukh Token [Magic Player Rewards 2003]",
    "Knight of Doves (WOE-019) - Wilds of Eldraine",
    "Falcon, Winged Wonder (MSH-052) - Marvel Super Heroes",
])
def test_shopify_rechaza_lo_que_no_es_el_token(titulo):
    assert not titulo_coincide("Bird Token", titulo)


def test_shopify_emblemas_en_sus_dos_escrituras():
    assert titulo_coincide("Ral, Izzet Viceroy Emblem", "Emblem - Ral, Izzet Viceroy [Guilds of Ravnica Tokens]")
    assert titulo_coincide("Teferi's Talent Emblem", "Teferi's Talent Emblem [March of the Machine Commander Tokens]")
    assert titulo_coincide(
        "Chandra, Spark Hunter Emblem",
        "Emblem - Chandra, Spark Hunter // Vehicle Double-Sided Token [Aetherdrift Tokens]",
    )
    assert titulo_coincide(
        "Vehicle Token",
        "Emblem - Chandra, Spark Hunter // Vehicle Double-Sided Token [Aetherdrift Tokens]",
    )
    assert not titulo_coincide("Ral, Izzet Viceroy Emblem", "Ral, Izzet Viceroy (GRN-195) - Guilds of Ravnica")


def test_shopify_la_segunda_cara_sobrevive_al_parentesis():
    """Con los separadores de cartas el primer segmento de este título es
    "Bird" a secas y la cara del emblema se perdía."""
    assert titulo_coincide(
        "Serra the Benevolent Emblem",
        "Bird (003) // Serra the Benevolent Emblem Double-Sided Token [Modern Horizons Tokens]",
    )


# ---------- Jumpseller: nombre pelado + SKU de set de tokens ----------

def test_jumpseller_magic4ever_publica_el_token_pelado():
    info = JumpsellerExtractor._descomponer_titulo("Bird", "M-TZEN-0002")
    assert JumpsellerExtractor._nombre_coincide("Bird Token", info["nombre"])
    assert info["edicion"] == "TZEN"

    doble = JumpsellerExtractor._descomponer_titulo("Angel // Bird", "M-TDMC-01x02")
    assert JumpsellerExtractor._nombre_coincide("Bird Token", doble["nombre"])
    assert not JumpsellerExtractor._nombre_coincide("Bird Token", "Bird Soldier")


# ---------- Marketplace: consulta pelada y vendedores sin la palabra ----------

def test_el_marketplace_consulta_sin_la_palabra_token():
    """`Bird Token` devuelve cero filas; `Bird` trae 162 con el token adentro."""
    assert ScryMarketplaceExtractor._consulta_busqueda("Bird Token") == "Bird"
    assert ScryMarketplaceExtractor._consulta_busqueda("Ral, Crackling Wit Emblem") == "Ral, Crackling Wit"
    # Una carta sigue con la regla del apóstrofe cambiado por espacio.
    assert ScryMarketplaceExtractor._consulta_busqueda("Druid's Call") == "Druid s Call"


def test_el_marketplace_calza_el_token_pelado_con_su_normalizador():
    assert ScryMarketplaceExtractor._nombre_coincide("Bird Token", "bird")
    assert ScryMarketplaceExtractor._nombre_coincide("Teferi's Talent Emblem", "Teferi S Talent Emblem")
    assert not ScryMarketplaceExtractor._nombre_coincide("Bird Token", "birds of paradise")


# ---------- Card Kingdom: índice por cara ----------

def _item_ck(nombre, edicion="Bloomburrow", nm="0.49"):
    return {
        "name": nombre, "edition": edicion, "is_foil": "false",
        "price_retail": nm, "qty_retail": 3, "url": "mtg/x/y",
        "condition_values": {"nm_price": nm, "nm_qty": 3, "ex_price": "", "ex_qty": 0},
    }


PRICELIST_CK = [
    _item_ck("Otter Token"),
    _item_ck("Copy Token // Otter Token", "Bloomburrow Commander Decks"),
    _item_ck("Ral, Crackling Wit Emblem"),
    _item_ck("Ral, Crackling Wit", nm="13.99"),
    _item_ck("Zombie Token (03)", "Innistrad: Crimson Vow"),
    _item_ck("Zombie Token - Elephant Token", "Modern Horizons 3"),
    _item_ck("Elemental Token (Red)", "Zendikar Rising"),
    _item_ck("Sol Ring", "Commander 2019", nm="1.99"),
]


def _extraer_ck(nombre):
    extractor = CardKingdomExtractor(delay_entre_peticiones=0, tasa_usd_clp=1000.0)
    extractor._indexar_datos({"data": PRICELIST_CK})
    filas = asyncio.run(extractor._fetch_single_card(None, "https://www.cardkingdom.com", nombre))
    return sorted({f["titulo_tienda"].split(" [")[0] for f in filas})


def test_card_kingdom_resuelve_el_token_por_cara():
    assert _extraer_ck("Otter Token") == ["Copy Token // Otter Token", "Otter Token"]
    assert _extraer_ck("Zombie Token") == ["Zombie Token (03)", "Zombie Token - Elephant Token"]
    assert _extraer_ck("Elephant Token // Zombie Token") == ["Zombie Token - Elephant Token"]
    assert _extraer_ck("Elemental Token") == ["Elemental Token (Red)"]


def test_card_kingdom_separa_el_emblema_del_planeswalker():
    assert _extraer_ck("Ral, Crackling Wit Emblem") == ["Ral, Crackling Wit Emblem"]
    assert _extraer_ck("Ral, Crackling Wit") == ["Ral, Crackling Wit"]


def test_card_kingdom_las_cartas_siguen_por_el_indice_exacto():
    assert _extraer_ck("Sol Ring") == ["Sol Ring"]
    assert _extraer_ck("Sol Ring Token") == []
