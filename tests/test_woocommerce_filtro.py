"""Filtro estricto local del WooCommerceExtractor (CLAUDE.md #4).

WooCommerce devuelve los nombres con entidades HTML, así que el filtro solo es
correcto si el nombre se desescapa antes de comparar. Nombres reales de cardnexus.cl.
"""
import copy
import html
import json
from pathlib import Path
from typing import Dict, List

import pytest
from src.extractors.woocommerce import WooCommerceExtractor
from src.utils.parsers import parsear_atributos_carta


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


# ---------- cardnexus: edición partida en la coma ----------

# /wp-json/wc/store/products?search=Sol%20Ring (cardnexus.cl, 2026-11-15), recortado a
# los campos que se leen. Las dos impresiones de Sol Ring de Warhammer 40,000 Commander:
# en `sol-ring-16` la edición vino entera ("40.000", con punto); en `sol-ring-28` la tienda
# la cargó con coma, quedó partida en dos términos y la API los devuelve en orden
# alfabético. El extractor cargaba esa oferta con la edición "000 Commander".
_CARDNEXUS_SOL_RING_40K = [
    {"id": 102457, "name": "Sol Ring", "sku": "40K 251 Inglés NM Foil",
     "is_purchasable": True, "is_in_stock": True,
     "prices": {"price": "13990", "currency_minor_unit": 0},
     "permalink": "https://cardnexus.cl/product/cn-child-d0a97eef6cf37ef77e54b12b9733b9849d879d5f/",
     "attributes": [{"name": "idioma", "terms": [{"name": "Inglés"}]},
                    {"name": "pa_condicion", "terms": [{"name": "NM"}]},
                    {"name": "Foil", "terms": [{"name": "Foil"}]}]},
    {"id": 8056, "name": "Sol Ring", "sku": "40K 251",
     "is_purchasable": False, "is_in_stock": True,
     "prices": {"price": "13990", "currency_minor_unit": 0},
     "permalink": "https://cardnexus.cl/product/sol-ring-16/",
     "attributes": [{"name": "Edición Magic", "terms": [{"name": "Warhammer 40.000 Commander"}]},
                    {"name": "idioma", "terms": [{"name": "Inglés"}]},
                    {"name": "Foil", "terms": [{"name": "Foil"}]},
                    {"name": "pa_condicion", "terms": [{"name": "NM"}]}]},
    {"id": 87702, "name": "Sol Ring", "sku": "40K 250 Inglés NM Foil",
     "is_purchasable": True, "is_in_stock": True,
     "prices": {"price": "13990", "currency_minor_unit": 0},
     "permalink": "https://cardnexus.cl/product/cn-child-9973b25b3204e7a1db068762fbe6a223cf0032e3/",
     "attributes": [{"name": "idioma", "terms": [{"name": "Inglés"}]},
                    {"name": "pa_condicion", "terms": [{"name": "NM"}]},
                    {"name": "Foil", "terms": [{"name": "Foil"}]}]},
    {"id": 87701, "name": "Sol Ring", "sku": "40K 250",
     "is_purchasable": False, "is_in_stock": True,
     "prices": {"price": "13990", "currency_minor_unit": 0},
     "permalink": "https://cardnexus.cl/product/sol-ring-28/",
     "attributes": [{"name": "Edición Magic", "terms": [{"name": "000 Commander"}, {"name": "Warhammer 40"}]},
                    {"name": "Numero", "terms": [{"name": "250"}]},
                    {"name": "idioma", "terms": [{"name": "Inglés"}]},
                    {"name": "Foil", "terms": [{"name": "Foil"}]},
                    {"name": "pa_condicion", "terms": [{"name": "NM"}]}]},
]


def test_cardnexus_reconstruye_la_edicion_partida_en_la_coma():
    from src.utils.parsers import normalizar_edicion, parsear_atributos_carta

    filas = {f["url_oferta"]: f for f in _extraer(_CARDNEXUS_SOL_RING_40K, carta="Sol Ring")}
    entera = parsear_atributos_carta(filas["https://cardnexus.cl/product/sol-ring-16/"]["titulo_tienda"])
    partida = parsear_atributos_carta(filas["https://cardnexus.cl/product/sol-ring-28/"]["titulo_tienda"])

    assert entera["edicion"] == "Warhammer 40.000 Commander"
    assert partida["edicion"] == "Warhammer 40,000 Commander"
    # Las dos impresiones calzan igual con el set de Scryfall, "Warhammer 40,000 Commander"
    # (`_edicion_calza` de src/busqueda.py). Con Card Kingdom no se cruza la edición.
    assert normalizar_edicion(partida["edicion"]) == normalizar_edicion(entera["edicion"]) == "warhammer40000commander"
    assert (partida["idioma"], partida["estado"], partida["acabado"]) == ("EN", "NM", "Foil")


@pytest.mark.parametrize("terminos, edicion", [
    (["Warhammer 40.000 Commander"], "Warhammer 40.000 Commander"),
    (["000 Commander", "Warhammer 40"], "Warhammer 40,000 Commander"),  # orden real de la API
    (["Warhammer 40", "000 Commander"], "Warhammer 40,000 Commander"),
    ([], ""),
    (["", "  "], ""),
    # Sin un número partido no hay cómo saber el orden: va completa, en el de la API.
    (["Commander Legends", "Battle for Baldur's Gate"], "Commander Legends, Battle for Baldur's Gate"),
    # Dígitos que no son un grupo de miles no se pegan como un número partido.
    (["2X2", "Double Masters 2022"], "2X2, Double Masters 2022"),
])
def test_unir_terminos_edicion(terminos, edicion):
    assert WooCommerceExtractor._unir_terminos_edicion(terminos) == edicion


def test_el_hijo_comprable_con_la_edicion_partida_sale_igual_que_desde_la_ficha():
    # Antes el bucle del hijo tomaba el último término ("Warhammer 40") y la ficha el primero.
    hijo = {**_CARDNEXUS_SOL_RING_40K[2], "attributes": _CARDNEXUS_SOL_RING_40K[3]["attributes"]}
    [fila] = _extraer([hijo], carta="Sol Ring")
    assert "[Warhammer 40,000 Commander]" in fila["titulo_tienda"]
    assert "Warhammer 40 " not in fila["titulo_tienda"].replace("[Warhammer 40,000 Commander]", "")


# ---------- huntercardtcg (2026-12-07): variantes en el título y edición en la categoría ----------

_HUNTERCARD = json.loads((Path(__file__).parent / "fixtures" / "woocommerce" / "huntercard_2026-12-07.json")
                         .read_text(encoding="utf-8"))


def _extraer_hunter(productos: List[Dict], carta: str, tienda: str = "https://www.huntercardtcg.com") -> List[Dict]:
    extractor = WooCommerceExtractor()

    async def _get(client, url):
        return _RespuestaFalsa(productos)

    extractor._get_with_retry = _get
    return asyncio.run(extractor._fetch_single_card(None, tienda, carta))


@pytest.mark.parametrize("carta", ["Dwarven Warriors", "Lake-town Toymaker", "Elrond, Moon-Reader"])
def test_huntercard_calza_el_nombre_aunque_traiga_variantes_entre_parentesis(carta):
    """Volvió con singles el 2026-12-07 y salía en 0: "Lake-town Toymaker (Foil) – #19 – ..."
    no calzaba con el filtro exacto. El nombre se compara sin las variantes conocidas."""
    filas = _extraer_hunter(_HUNTERCARD["en_stock"], carta)
    assert len(filas) == 1
    atributos = parsear_atributos_carta(filas[0]["titulo_tienda"])
    # La edición sale de la categoría (la tienda no publica atributos) y el resto, del título.
    assert atributos["edicion"] == "The Hobbit"
    assert atributos["acabado"] == "Foil" and atributos["idioma"] == "EN"


def test_huntercard_toma_el_numero_y_la_variante_del_titulo():
    fila = _extraer_hunter(_HUNTERCARD["en_stock"], "Dwarven Warriors")[0]
    assert fila["titulo_tienda"] == "Dwarven Warriors [The Hobbit] - (Borderless) (Dwarvish) (Foil) #93 Mythic Inglés"
    assert fila["precio_clp"] == 24990
    assert fila["url_oferta"].startswith("https://www.huntercardtcg.com/producto/dwarven-warriors-")


def test_huntercard_sin_variantes_es_normal():
    fila = _extraer_hunter(_HUNTERCARD["no_foil"], "Roll-Roll-Roll-Roll")[0]
    atributos = parsear_atributos_carta(fila["titulo_tienda"])
    assert atributos["acabado"] == "Normal" and atributos["idioma"] == "EN"
    assert atributos["edicion"] == "The Hobbit"


def test_huntercard_lo_agotado_no_es_oferta():
    assert _extraer_hunter(_HUNTERCARD["sol_ring_agotado"], "Sol Ring") == []
    # Sin paréntesis el filtro sigue siendo exacto: "Dwarven Warriors" no es "Dwarven".
    assert _extraer_hunter(_HUNTERCARD["en_stock"], "Dwarven") == []


@pytest.mark.parametrize("titulo, limpio", [
    ("Sol Ring (Foil)", "Sol Ring"),
    ("Dwarven Warriors (Borderless) (Dwarvish) (Foil)", "Dwarven Warriors"),
    ("Shang-Chi, Master of Kung Fu (Borderless)  (Foil)", "Shang-Chi, Master of Kung Fu"),
    ("Sol Ring — Near Mint · Spanish", "Sol Ring"),
    # Lo que no es una variante conocida no se recorta (cartas reales de Scryfall):
    ("Unearth (Theme)", "Unearth (Theme)"),
    ("Erase (Not the Urza's Legacy One)", "Erase (Not the Urza's Legacy One)"),
    ("B.F.M. (Big Furry Monster)", "B.F.M. (Big Furry Monster)"),
    ("Sol Ring (Etched)", "Sol Ring (Etched)"),
])
def test_limpiar_nombre_recorta_solo_variantes_conocidas(titulo, limpio):
    assert WooCommerceExtractor._limpiar_nombre(titulo) == limpio


@pytest.mark.parametrize("carta, nombre_api", [
    ("Unearth", "Unearth (Theme)"),
    ("Erase", "Erase (Not the Urza&#8217;s Legacy One)"),
    ("Need for Speed", "Need for Speed (Not the Odyssey One)"),
])
def test_un_parentesis_que_no_es_variante_no_hace_calzar_otra_carta(carta, nombre_api):
    """Lo encontró `revisor-reglas`: recortar cualquier paréntesis hacía calzar estas cartas."""
    nombre = WooCommerceExtractor._limpiar_nombre(html.unescape(nombre_api))
    assert WooCommerceExtractor._nombre_coincide(carta, nombre) is False


def test_huntercard_una_subcategoria_que_no_es_edicion_queda_sin_edicion():
    producto = copy.deepcopy(_HUNTERCARD["en_stock"][1])
    for categoria in producto["categories"]:
        if "/mtg-singles/the-hobbit/" in categoria["link"]:
            categoria["link"] = categoria["link"].replace("the-hobbit", "otras-ediciones-mtg")
            categoria["name"] = "Otras ediciones"
    fila = _extraer_hunter([producto], "Lake-town Toymaker")[0]
    assert parsear_atributos_carta(fila["titulo_tienda"])["edicion"] in ("", None)


def test_cardnexus_con_categorias_conserva_la_edicion_de_la_ficha():
    """La categoría es el último recurso: no tapa la edición de la ficha."""
    productos = copy.deepcopy(_CARDNEXUS_DEMONIC_TUTOR)
    productos[2]["categories"] = [{"name": "Otra cosa", "link": "https://cardnexus.cl/categoria-producto/mtg/mtg-singles/otra-cosa/"}]
    filas = {f["precio_clp"]: f for f in _extraer(productos)}
    assert "[Strixhaven Mystical Archive]" in filas[90990.0]["titulo_tienda"]


def test_con_atributos_el_foil_del_nombre_llega_al_titulo():
    """Si una tienda con atributos pone "(Foil)" en el nombre y sus atributos no lo dicen, el
    acabado no se pierde: se compararía contra el benchmark Normal (Reglas #4)."""
    producto = {
        "id": 1, "name": "Sol Ring (Foil) &#8212; Near Mint &#183; Spanish", "sku": "",
        "is_purchasable": True, "is_in_stock": True,
        "prices": {"price": "3990", "currency_minor_unit": 0},
        "permalink": "https://rhysticbazaar.cl/producto/sol-ring-foil/",
        "attributes": [{"name": "Idioma", "terms": [{"name": "Spanish"}]},
                       {"name": "Condición", "terms": [{"name": "Near Mint"}]}],
    }
    fila = _extraer_hunter([producto], "Sol Ring", tienda="https://rhysticbazaar.cl")[0]
    atributos = parsear_atributos_carta(fila["titulo_tienda"])
    assert atributos["acabado"] == "Foil" and atributos["idioma"] == "ES"
