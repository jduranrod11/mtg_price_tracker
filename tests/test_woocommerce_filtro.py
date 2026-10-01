"""Filtro estricto local del WooCommerceExtractor (CLAUDE.md #4).

WooCommerce devuelve los nombres con entidades HTML, así que el filtro solo es
correcto si el nombre se desescapa antes de comparar. Nombres reales de cardnexus.cl.
"""
import html
import pytest
from src.extractors.woocommerce import WooCommerceExtractor


def coincide(carta: str, nombre_api: str) -> bool:
    """Replica el pre-proceso que hace _fetch_single_card sobre 'name'."""
    return WooCommerceExtractor._nombre_coincide(carta, html.unescape(nombre_api))


@pytest.mark.parametrize("carta, nombre_api", [
    ("Defile", "Defile"),
    ("Inventors' Fair", "Inventors&#8217; Fair"),
    ("R&D's Secret Lair", "R&amp;D&#8217;s Secret Lair"),
    ("Delver of Secrets", "Delver of Secrets // Insectile Aberration"),
])
def test_acepta_la_carta_correcta(carta, nombre_api):
    assert coincide(carta, nombre_api) is True


@pytest.mark.parametrize("carta, nombre_api", [
    # Homónimos que devolvía el buscador de WooCommerce al pedir 'Defile'
    ("Defile", "Chaos Defiler"),
    ("Defile", "Defiler of Flesh"),
    ("Defile", "Defiler of Vigor"),
    ("Defile", "Defiler of Dreams"),
    ("Defile", "Defiler of Faith"),
    ("Defile", "Defiler of Instinct"),
    ("Inventors", "Inventors&#8217; Fair"),
])
def test_rechaza_homonimos_y_parciales(carta, nombre_api):
    assert coincide(carta, nombre_api) is False


# ---------- Cartas dobles: la segunda cara no valida ----------

@pytest.mark.parametrize("carta, nombre_api", [
    # Secrets of Strixhaven trae dobles cuya segunda cara se llama como un
    # clásico. cardnexus cargó el Emeritus a $13.990 y $16.490 como si fuera
    # el tutor (2026-09-22); el Studious First-Year es el mismo caso.
    ("Demonic Tutor", "Emeritus of Woe // Demonic Tutor"),
    ("Rampant Growth", "Studious First-Year // Rampant Growth"),
])
def test_rechaza_la_segunda_cara_homonima(carta, nombre_api):
    assert coincide(carta, nombre_api) is False


def test_acepta_la_primera_cara_y_el_nombre_completo():
    assert coincide("Emeritus of Woe", "Emeritus of Woe // Demonic Tutor") is True
    assert coincide("Emeritus of Woe // Demonic Tutor", "Emeritus of Woe // Demonic Tutor") is True


# ---------- cardnexus: ficha pública e hijo comprable ----------

import asyncio

# /wp-json/wc/store/products?search=Demonic%20Tutor (cardnexus.cl, 2026-09-22),
# recortado a los campos que se leen. Cada impresión viene dos veces: la ficha
# no comprable, con la edición y la página pública, y el hijo comprable por
# idioma/estado, cuyo permalink `cn-child-...` responde 404.
_CARDNEXUS_DEMONIC_TUTOR = [
    {"id": 93138, "name": "Emeritus of Woe // Demonic Tutor", "sku": "SOS 80 Inglés NM",
     "is_purchasable": True, "is_in_stock": True,
     "prices": {"price": "13990", "currency_minor_unit": 0},
     "permalink": "https://cardnexus.cl/product/cn-child-6d84137604e0061b8830cfea40c920379332b359/",
     "attributes": [{"name": "idioma", "terms": [{"name": "Inglés"}]},
                    {"name": "pa_condicion", "terms": [{"name": "NM"}]},
                    {"name": "Foil", "terms": [{"name": "No Foil"}]}]},
    {"id": 76790, "name": "Emeritus of Woe // Demonic Tutor", "sku": "SOS 80",
     "is_purchasable": False, "is_in_stock": False,
     "prices": {"price": "0", "currency_minor_unit": 0},
     "permalink": "https://cardnexus.cl/product/emeritus-of-woe-demonic-tutor/",
     "attributes": [{"name": "Edición Magic", "terms": [{"name": "Secrets of Strixhaven"}]},
                    {"name": "Numero", "terms": [{"name": "80"}]}]},
    {"id": 10029, "name": "Demonic Tutor", "sku": "STA 27 Inglés NM",
     "is_purchasable": True, "is_in_stock": True,
     "prices": {"price": "90990", "currency_minor_unit": 0},
     "permalink": "https://cardnexus.cl/product/cn-child-c75763d3c9063eff608f014f87be3b703f5446bd/",
     "attributes": [{"name": "idioma", "terms": [{"name": "Inglés"}]},
                    {"name": "pa_condicion", "terms": [{"name": "NM"}]},
                    {"name": "Foil", "terms": [{"name": "No Foil"}]}]},
    {"id": 10026, "name": "Demonic Tutor", "sku": "PLST DDC-49 Inglés NM",
     "is_purchasable": True, "is_in_stock": True,
     "prices": {"price": "62990", "currency_minor_unit": 0},
     "permalink": "https://cardnexus.cl/product/cn-child-29f5d76d652f530ec8020c390951cad7a1f99af3/",
     "attributes": [{"name": "idioma", "terms": [{"name": "Inglés"}]}]},
    {"id": 8790, "name": "Demonic Tutor", "sku": "STA 27",
     "is_purchasable": False, "is_in_stock": True,
     "prices": {"price": "90990", "currency_minor_unit": 0},
     "permalink": "https://cardnexus.cl/product/demonic-tutor-5/",
     "attributes": [{"name": "Edición Magic", "terms": [{"name": "Strixhaven Mystical Archive"}]},
                    {"name": "idioma", "terms": [{"name": "Inglés"}]},
                    {"name": "pa_condicion", "terms": [{"name": "NM"}]}]},
    {"id": 8784, "name": "Demonic Tutor", "sku": "PLST DDC-49",
     "is_purchasable": False, "is_in_stock": False,
     "prices": {"price": "0", "currency_minor_unit": 0},
     "permalink": "https://cardnexus.cl/product/demonic-tutor-2/",
     "attributes": [{"name": "Edición Magic", "terms": [{"name": "The List"}]}]},
]


class _RespuestaFalsa:
    status_code = 200

    def __init__(self, datos):
        self._datos = datos

    def json(self):
        return self._datos


def _extraer(productos, carta="Demonic Tutor"):
    extractor = WooCommerceExtractor()

    async def _get(client, url):
        return _RespuestaFalsa(productos)

    extractor._get_with_retry = _get
    return asyncio.run(extractor._fetch_single_card(None, "https://cardnexus.cl", carta))


def test_cardnexus_enlaza_a_la_ficha_y_toma_su_edicion():
    filas = {f["precio_clp"]: f for f in _extraer(_CARDNEXUS_DEMONIC_TUTOR)}

    # El Emeritus ya no entra, y la ficha no comprable no es una oferta
    assert sorted(filas) == [62990.0, 90990.0]

    assert filas[90990.0]["url_oferta"] == "https://cardnexus.cl/product/demonic-tutor-5/"
    assert "[Strixhaven Mystical Archive]" in filas[90990.0]["titulo_tienda"]
    assert filas[62990.0]["url_oferta"] == "https://cardnexus.cl/product/demonic-tutor-2/"
    assert "[The List]" in filas[62990.0]["titulo_tienda"]


def test_sin_ficha_en_la_respuesta_conserva_el_permalink_propio():
    hijo = _CARDNEXUS_DEMONIC_TUTOR[2]
    [fila] = _extraer([hijo])
    assert fila["url_oferta"] == hijo["permalink"]


def test_la_ficha_es_el_prefijo_mas_largo_y_por_palabra_entera():
    fichas = {"SOS 8": {"permalink": "a"}, "SOS 80": {"permalink": "b"}}
    assert WooCommerceExtractor._ficha_de({"sku": "SOS 80 Inglés NM"}, fichas)["permalink"] == "b"
    assert WooCommerceExtractor._ficha_de({"sku": "SOS 8 Inglés NM"}, fichas)["permalink"] == "a"
    assert WooCommerceExtractor._ficha_de({"sku": "SOS 800 Inglés NM"}, fichas) is None
