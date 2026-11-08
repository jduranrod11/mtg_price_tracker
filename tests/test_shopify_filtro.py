"""Filtro estricto local del ShopifyExtractor (CLAUDE.md #4).

Los títulos usados son ejemplos reales de reino-eldrazi.cl, oasisgames.cl y
paytowin.cl, que son las tiendas atendidas por este extractor.
"""
import pytest
from src.extractors.shopify import ShopifyExtractor

coincide = ShopifyExtractor._titulo_coincide


@pytest.mark.parametrize("carta, titulo", [
    # Formato reino-eldrazi: Nombre (SET-###) - Edición [Foil]
    ("Defile", "Defile (DKA-063) - Dark Ascension"),
    ("Defile", "Defile (DKA-063) - Dark Ascension Foil"),
    # Formato oasisgames / paytowin: Nombre [Edición]
    ("Defile", "Defile [Dark Ascension]"),
    ("Sol Ring", "Sol Ring [Commander 2021]"),
    # Tratamientos entre paréntesis antes de la edición
    ("Sol Ring", "Sol Ring (Borderless Alternate Art) [Commander Masters]"),
    ("Ulamog, the Defiler", "Ulamog, the Defiler (Borderless) (MH3-383) - Modern Horizons 3 (Borderless) Foil"),
    # Insensible a mayúsculas (la tienda tiene el typo "Sol RIng")
    ("Sol Ring", "Sol RIng [Foundations]"),
    # Apóstrofes tipográficos y acentos
    ("Inventors' Fair", "Inventors’ Fair [Kaladesh]"),
    ("Lim-Dul's Vault", "Lim-Dûl’s Vault [Alliances]"),
    # Cartas split/dobles: el nombre completo o la primera cara
    ("Defiled Crypt", "Defiled Crypt // Cadaver Lab (DSK-091) - Duskmourn: House of Horror"),
    ("Fire // Ice", "Fire // Ice [Apocalypse]"),
    # Acabado pegado al nombre sin separador
    ("Defile", "Defile Foil"),
    ("Defile", "Defile"),
    # Nombres con puntuación interna
    ("H.E.R.B.I.E., Lovable Robot", "H.E.R.B.I.E., Lovable Robot (Extended Art) [Marvel]"),
])
def test_acepta_la_carta_correcta(carta, titulo):
    assert coincide(carta, titulo) is True


@pytest.mark.parametrize("carta, titulo", [
    # El bug original: subcadenas de nombres cortos
    ("Defile", "Defiler of Flesh (DMU-090) - Dominaria United"),
    ("Defile", "Defiler of Flesh (Promo Pack) [Dominaria United Promos]"),
    ("Defile", "Depth Defiler (MH3-058) - Modern Horizons 3: (devoid) Foil"),
    ("Defile", "Ulamog, the Defiler (Borderless) (MH3-383) - Modern Horizons 3 (Borderless) Foil"),
    ("Defile", "Defiled Crypt // Cadaver Lab (DSK-091) - Duskmourn: House of Horror"),
    ("Defile", "Defiling Daemogoth (Extended Art) (SOC-075) - Commander: Secrets of Strixhaven"),
    ("Defile", "Niko Defies Destiny (KHM-226) - Kaldheim"),
    ("Defile", "Balthor the Defiled [Judgment]"),
    ("Fire", "Battle of Frost and Fire (KHM-204) - Kaldheim"),
    ("Fire", "Fire Giant's Fury (KHM-389) - Kaldheim"),
    ("Ulamog", "Spawnsire of Ulamog (ROE-011) - Rise of the Eldrazi"),
    ("Ulamog", "Ulamog, the Ceaseless Hunger (SLD-1122) - Secret Lair Drop (Borderless)"),
    # La segunda cara no valida: puede llamarse igual que otra carta
    ("Cadaver Lab", "Defiled Crypt // Cadaver Lab (DSK-091) - Duskmourn: House of Horror Foil"),
    # Hay ediciones que se llaman igual que una carta: solo vale el nombre
    # declarado al inicio del título, no los segmentos de edición.
    ("Apocalypse", "Fire // Ice [Apocalypse]"),
    ("Modern Horizons 3", "Depth Defiler (MH3-058) - Modern Horizons 3: (devoid) Foil"),
    # No debe calzar contra la edición ni el código de set
    ("Kaldheim", "Fire Sages (TLA-136) - Avatar: The Last Airbender"),
    # Nombre más largo que el título
    ("Sol Ring of Doom", "Sol Ring [Fallout]"),
    # Bordes
    ("", "Defile [Dark Ascension]"),
    ("Defile", ""),
])
def test_rechaza_homonimos_y_parciales(carta, titulo):
    assert coincide(carta, titulo) is False




# --- Storefront API (desde el 2026-11-08) ------------------------------------

import asyncio  # noqa: E402

import httpx  # noqa: E402


def _variante(id_, titulo, disponible, precio, moneda="CLP"):
    return {
        "id": f"gid://shopify/ProductVariant/{id_}", "title": titulo,
        "availableForSale": disponible, "price": {"amount": precio, "currencyCode": moneda},
    }


# Productos reales de oasisgames.cl para `title:Fog` (2026-11-08): la carta y
# dos homónimos que la consulta por palabras trae y el filtro estricto descarta.
PRODUCTOS_FOG = [
    {"handle": "mtg-fogseventh-edition", "title": "Fog [Seventh Edition]", "variants": {"nodes": [
        _variante(30996895203414, "Near Mint", False, "500.0"),
        _variante(30996895367254, "Lightly Played", True, "450.0"),
        _variante(30996895924310, "Near Mint Foil Spanish", True, "48940.0"),
    ]}},
    {"handle": "fog-of-war-the-brothers-war", "title": "Fog of War [The Brothers' War]", "variants": {"nodes": [
        _variante(40124616671318, "Near Mint", True, "500.0"),
    ]}},
    {"handle": "mtg-fog-patchnemesis", "title": "Fog Patch [Nemesis]", "variants": {"nodes": [
        _variante(30987997413462, "Lightly Played", True, "450.0"),
    ]}},
]


def _pagina(productos, siguiente=None):
    return {"data": {"products": {
        "pageInfo": {"hasNextPage": siguiente is not None, "endCursor": siguiente},
        "nodes": productos,
    }}}


class ClienteStorefront:
    """Responde las páginas en orden; `None` en la lista es un 429."""

    def __init__(self, paginas):
        self.paginas = list(paginas)
        self.cuerpos = []

    async def post(self, url, json=None, headers=None):
        self.cuerpos.append(json)
        pagina = self.paginas.pop(0)
        peticion = httpx.Request("POST", url)
        if pagina is None:
            return httpx.Response(429, request=peticion)
        return httpx.Response(200, json=pagina, request=peticion)


@pytest.fixture
def sin_esperas(monkeypatch):
    async def nada(*args, **kwargs):
        return None
    monkeypatch.setattr(asyncio, "sleep", nada)


def _buscar(cliente, carta="Fog", tienda="https://www.oasisgames.cl"):
    return asyncio.run(ShopifyExtractor(0)._fetch_single_card(cliente, tienda, carta))


def test_una_oferta_por_variante_con_stock_y_sin_homonimos(sin_esperas):
    cliente = ClienteStorefront([_pagina(PRODUCTOS_FOG)])

    filas = _buscar(cliente)

    assert [(f["titulo_tienda"], f["precio_clp"]) for f in filas] == [
        ("Fog [Seventh Edition] - Lightly Played", 450.0),
        ("Fog [Seventh Edition] - Near Mint Foil Spanish", 48940.0),
    ]
    # Pesos, no centésimas como la ficha `.js`; enlace a la variante exacta.
    assert filas[0]["url_oferta"] == "https://www.oasisgames.cl/products/mtg-fogseventh-edition?variant=30996895367254"
    assert filas[0]["stock"] is None
    assert cliente.cuerpos[0]["variables"]["consulta"] == "title:Fog AND available_for_sale:true"
    assert cliente.cuerpos[0]["query"].count("first: 100") == 2


def test_pide_la_pagina_siguiente_con_el_cursor(sin_esperas):
    cliente = ClienteStorefront([_pagina(PRODUCTOS_FOG[1:], siguiente="cursor-1"), _pagina(PRODUCTOS_FOG[:1])])

    filas = _buscar(cliente)

    assert len(filas) == 2
    assert [c["variables"]["despues"] for c in cliente.cuerpos] == [None, "cursor-1"]


def test_una_carta_a_medias_no_se_carga(sin_esperas, monkeypatch):
    """Punto 3 del 2026-11-08: si se pierde una página se descartan también las
    anteriores. Una carta a medias puede perder justo la oferta más barata."""
    monkeypatch.setattr(ShopifyExtractor, "MAX_REINTENTOS", 1)
    cliente = ClienteStorefront([_pagina(PRODUCTOS_FOG, siguiente="cursor-1"), None])

    assert _buscar(cliente) == []


def test_un_precio_que_no_viene_en_pesos_se_descarta(sin_esperas):
    producto = {"handle": "x", "title": "Fog [Seventh Edition]", "variants": {"nodes": [
        _variante(1, "Near Mint", True, "4.99", moneda="USD"),
        _variante(2, "Lightly Played", True, "450.0"),
    ]}}
    filas = _buscar(ClienteStorefront([_pagina([producto])]))
    assert [f["precio_clp"] for f in filas] == [450.0]


@pytest.mark.parametrize("carta, consulta", [
    ("Bolas's Citadel", "title:Bolas's AND title:Citadel AND available_for_sale:true"),
    ("Orcrist, Goblin-cleaver", "title:Orcrist AND title:Goblin-cleaver AND available_for_sale:true"),
    ("Fire // Ice", "title:Fire AND title:Ice AND available_for_sale:true"),
    # Los tokens van sin su marca: `Spirit (002/016) [Ultimate Masters Tokens]`
    # no dice "Token" y con `title:Token` se perdía (oasisgames, 2026-11-08).
    ("Spirit Token", "title:Spirit AND available_for_sale:true"),
    ("Elephant Token // Zombie Token", "title:Elephant AND available_for_sale:true"),
    # Lo que la sintaxis de Shopify lee como operador no viaja.
    ('Kongming, "Sleeping Dragon"', "title:Kongming AND title:Sleeping AND title:Dragon AND available_for_sale:true"),
    ("-Altar (Test)", "title:Altar AND title:Test AND available_for_sale:true"),
])
def test_la_consulta_pide_cada_palabra_en_el_titulo(carta, consulta):
    assert ShopifyExtractor._consulta_titulo(carta) == consulta


def _respuesta(cuerpo):
    return httpx.Response(200, json=cuerpo, request=httpx.Request("POST", "https://x.cl/api/2026-10/graphql.json"))


def test_throttled_en_el_cuerpo_es_un_bloqueo():
    ext = ShopifyExtractor()
    frenada = _respuesta({"errors": [{"message": "Throttled", "extensions": {"code": "THROTTLED"}}]})
    assert ext._bloqueo_en_el_cuerpo(frenada)
    assert not ext._bloqueo_en_el_cuerpo(_respuesta(_pagina(PRODUCTOS_FOG)))


def test_otro_error_de_graphql_es_un_fallo_definitivo():
    """Respuesta real de reino-eldrazi.cl al pedir `quantityAvailable` sin el
    permiso de inventario (2026-11-08): trae datos a medias junto con el error."""
    ext = ShopifyExtractor()
    sin_permiso = _respuesta({"errors": [{
        "message": "Access denied for quantityAvailable field. Required access: "
                   "`unauthenticated_read_product_inventory` access scope.",
        "extensions": {"code": "ACCESS_DENIED"},
    }], "data": _pagina(PRODUCTOS_FOG)["data"]})
    assert "Access denied" in ext._error_en_el_cuerpo(sin_permiso)
    assert not ext._bloqueo_en_el_cuerpo(sin_permiso)
    assert ext._error_en_el_cuerpo(_respuesta({"data": None})) == "respuesta sin `data.products`"
    assert ext._error_en_el_cuerpo(_respuesta(_pagina(PRODUCTOS_FOG))) is None
