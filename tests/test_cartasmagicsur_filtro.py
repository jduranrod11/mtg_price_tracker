"""Parseo del catálogo de cartasmagicsur.cl.

El listado `/catalogo?q=` trae las impresiones serializadas en el flujo RSC de Next.js
(`self.__next_f.push([1, "..."])`), cada una con sus variantes de idioma y condición.
Las impresiones de las pruebas están copiadas de ese payload (2026-09-25), recortadas
a los campos que el extractor usa.
"""
import asyncio
import json

import pytest
from src.extractors.cartasmagicsur import CartasMagicsurExtractor

impresiones = CartasMagicsurExtractor._extraer_impresiones
ofertas = CartasMagicsurExtractor._ofertas_de


# El caso que destapó el bug: la tarjeta decía "EN · LP desde $6.900", pero $6.900 era
# la española MP agotada; la inglesa LP disponible costaba $10.490.
MYSTIC_REMORA_ICE = {
    "printing_id": "ICE_87", "slug": "ice-87-mystic-remora", "finish": "Non-Foil",
    "card_name": "Mystic Remora", "set_code": "ICE", "price_from": 6900, "total_stock": 2,
    "languages": ["EN", "SP"],
    "conditions": [
        {"stock": 2, "sku_id": "52fe987d-9034-4580-94c9-082587daba7f", "language": "EN", "condition": "LP", "price_clp": 10490},
        {"stock": 0, "sku_id": "eae61b8d-4569-409c-b6b4-7555fec44dd7", "language": "SP", "condition": "MP", "price_clp": 6900},
    ],
}

ENLIGHTENED_TUTOR_6ED = {
    "printing_id": "6ED_19", "slug": "6ed-19-enlightened-tutor", "finish": "Non-Foil",
    "card_name": "Enlightened Tutor", "set_code": "6ED", "price_from": 30650, "total_stock": 2,
    "conditions": [
        {"stock": 1, "sku_id": "82a28060-4e63-49cd-ae8d-0a43d17a88db", "language": "EN", "condition": "NM", "price_clp": 38690},
        {"stock": 1, "sku_id": "289be871-0c8c-4169-87b7-51c4c74e9b4b", "language": "EN", "condition": "LP", "price_clp": 34050},
        {"stock": 0, "sku_id": "2093c7d5-543f-4eb0-afc3-e56347e11b04", "language": "SP", "condition": "LP", "price_clp": 30650},
    ],
}

REPRIEVE_HOC_FOIL = {
    "printing_id": "HOC_17", "slug": "hoc-17-reprieve", "finish": "Foil",
    "card_name": "Reprieve", "set_code": "HOC", "price_from": 7540, "total_stock": 1,
    "conditions": [
        {"stock": 0, "sku_id": "d0c37adb-c244-4355-9223-abe583bb14ec", "language": "EN", "condition": "NM", "price_clp": 8370},
        {"stock": 1, "sku_id": "aac6a505-0858-426f-87c9-33e7130a88e4", "language": "SP", "condition": "NM", "price_clp": 7540},
    ],
}

# Con "Tutor" la página trae 12 impresiones dibujadas y esta en `deferredCards`.
VAMPIRIC_TUTOR_J18 = {
    "printing_id": "J18_2", "slug": "j18-2-vampiric-tutor", "finish": "Foil",
    "card_name": "Vampiric Tutor", "set_code": "J18", "price_from": 198890, "total_stock": 1,
    "conditions": [
        {"stock": 1, "sku_id": "37540f8c-01e6-4406-9fba-286dd6c4e05c", "language": "EN", "condition": "NM", "price_clp": 198890},
    ],
}


def _pagina(iniciales: list, diferidas: list = ()) -> str:
    """Una página del listado con el payload repartido en dos trozos del flujo RSC."""
    flujo = (
        '3:["$","div",null,{"children":["$","$L7",null,{"initialCards":'
        + json.dumps(iniciales) + ',"deferredCards":' + json.dumps(list(diferidas)) + '}]}]\n'
    )
    mitad = len(flujo) // 2
    scripts = "".join(
        f"<script>self.__next_f.push({json.dumps([1, trozo])})</script>"
        for trozo in (flujo[:mitad], flujo[mitad:])
    )
    return f'<html><body><script>self.__next_f.push([0])</script>{scripts}</body></html>'


PAGINA_VACIA = (
    '<html><body><script>self.__next_f.push([1,"4:[\\"$\\",\\"div\\",null,{\\"className\\":'
    '\\"CatalogoPage-module__ggqZXW__emptyState\\",\\"children\\":\\"No hay cartas con stock '
    'para esta búsqueda\\"}]\\n"])</script></body></html>'
)


# ---------- Payload ----------

def test_lee_las_impresiones_dibujadas_y_las_diferidas():
    html = _pagina([MYSTIC_REMORA_ICE, ENLIGHTENED_TUTOR_6ED], [VAMPIRIC_TUTOR_J18])
    assert [i["card_name"] for i in impresiones(html)] == [
        "Mystic Remora", "Enlightened Tutor", "Vampiric Tutor",
    ]


def test_busqueda_sin_resultados_no_es_un_cambio_de_formato():
    assert impresiones(PAGINA_VACIA) == []


def test_sin_payload_ni_marca_de_vacio_es_un_cambio_de_formato():
    # El HTML viejo de tarjetas, sin datos serializados: no hay de dónde leer precios.
    html = '<a href="/carta/x"><img alt="Sol Ring (C19)"/><span>EN · NM</span><span>$500</span></a>'
    assert impresiones(html) is None


# ---------- Variantes ----------

def test_el_precio_desde_de_la_tarjeta_no_es_una_oferta():
    """Regresión Mystic Remora: solo la variante con stock, con su propio precio."""
    assert ofertas(MYSTIC_REMORA_ICE) == [{
        "href": "/carta/ice-87-mystic-remora?finish=Non-Foil",
        "nombre": "Mystic Remora", "edicion": "ICE", "acabado": "No Foil",
        "idioma": "Inglés", "estado": "LP", "precio": 10490.0, "stock": 2,
    }]


def test_carga_una_oferta_por_cada_variante_con_stock():
    assert [(o["idioma"], o["estado"], o["precio"]) for o in ofertas(ENLIGHTENED_TUTOR_6ED)] == [
        ("Inglés", "NM", 38690.0), ("Inglés", "LP", 34050.0),
    ]


def test_el_espanol_viene_como_sp_y_el_acabado_de_la_impresion():
    [oferta] = ofertas(REPRIEVE_HOC_FOIL)
    assert (oferta["idioma"], oferta["estado"], oferta["acabado"], oferta["precio"]) == (
        "Español", "NM", "Foil", 7540.0,
    )
    assert oferta["href"] == "/carta/hoc-17-reprieve?finish=Foil"


@pytest.mark.parametrize("condicion, estado", [("NM", "NM"), ("LP", "LP"), ("MP", "MP"), ("HP", "HP")])
def test_escala_de_condicion_se_traduce_a_la_del_proyecto(condicion, estado):
    impresion = {**VAMPIRIC_TUTOR_J18, "conditions": [
        {"stock": 1, "language": "EN", "condition": condicion, "price_clp": 1000},
    ]}
    assert ofertas(impresion)[0]["estado"] == estado


def test_un_codigo_desconocido_no_se_asume_ingles_nm():
    impresion = {**VAMPIRIC_TUTOR_J18, "conditions": [
        {"stock": 1, "language": "XX", "condition": "NM", "price_clp": 1000},
        {"stock": 1, "language": "EN", "condition": "ZZ", "price_clp": 1000},
    ]}
    assert ofertas(impresion) == []


def test_titulo_armado_es_compatible_con_el_parser_del_pipeline():
    from src.utils.parsers import parsear_atributos_carta

    [oferta] = ofertas(REPRIEVE_HOC_FOIL)
    atributos = parsear_atributos_carta(CartasMagicsurExtractor._armar_titulo(oferta))

    assert atributos["edicion"] == "HOC"
    assert atributos["idioma"] == "ES"
    assert atributos["estado"] == "NM"
    assert atributos["acabado"] == "Foil"


# ---------- Extracción completa ----------

class _Respuesta:
    def __init__(self, text: str):
        self.text = text


def _extraer(paginas: dict, carta: str, monkeypatch) -> tuple:
    pedidas = []

    async def _get_falso(self, client, url, max_retries=None):
        pedidas.append(url)
        pagina = int(url.rsplit("page=", 1)[1])
        return _Respuesta(paginas.get(pagina, PAGINA_VACIA))

    async def _sin_pausa(*args, **kwargs):
        return None

    monkeypatch.setattr(CartasMagicsurExtractor, "_get_with_retry", _get_falso)
    monkeypatch.setattr(asyncio, "sleep", _sin_pausa)
    extractor = CartasMagicsurExtractor(delay_entre_peticiones=0)
    filas = asyncio.run(extractor._fetch_single_card(None, "https://cartasmagicsur.cl", carta))
    return filas, pedidas


def test_mystic_remora_se_carga_con_el_precio_de_la_copia_disponible(monkeypatch):
    filas, _ = _extraer({1: _pagina([MYSTIC_REMORA_ICE])}, "Mystic Remora", monkeypatch)
    assert [(f["titulo_tienda"], f["precio_clp"], f["stock"], f["url_oferta"]) for f in filas] == [(
        "Mystic Remora [ICE] - Inglés LP No Foil", 10490.0, 2,
        "https://cartasmagicsur.cl/carta/ice-87-mystic-remora?finish=Non-Foil",
    )]


def test_pagina_de_a_30_impresiones_y_lee_las_diferidas(monkeypatch):
    relleno = [{**ENLIGHTENED_TUTOR_6ED, "card_name": "Worldly Tutor"}] * 29
    paginas = {
        1: _pagina(relleno[:12], relleno[12:] + [VAMPIRIC_TUTOR_J18]),  # 30 justas: hay más
        2: _pagina([{**VAMPIRIC_TUTOR_J18, "set_code": "SLD"}]),
    }
    filas, pedidas = _extraer(paginas, "Vampiric Tutor", monkeypatch)

    assert [f["titulo_tienda"] for f in filas] == [
        "Vampiric Tutor [J18] - Inglés NM Foil", "Vampiric Tutor [SLD] - Inglés NM Foil",
    ]
    assert len(pedidas) == 2  # la página 2 trae menos de 30: no se pide la 3


GAEAS_CRADLE_USG = {
    "printing_id": "USG_321", "slug": "usg-321-gaeas-cradle", "finish": "Non-Foil",
    "card_name": "Gaea's Cradle", "set_code": "USG",
    "conditions": [{"stock": 1, "language": "EN", "condition": "LP", "price_clp": 900000}],
}


@pytest.mark.parametrize("carta, consulta", [
    # El buscador tolera el apóstrofe y la coma: se consulta el nombre entero, no la raíz
    # ("Gaea" trae 13 impresiones; "Wizard", de Wizard's Staff, llenaba el tope de páginas).
    ("Gaea's Cradle", "Gaea%27s%20Cradle"),
    ("Teferi, Hero of Dominaria", "Teferi%2C%20Hero%20of%20Dominaria"),
    # Una carta doble se consulta por su primera cara.
    ("Kellan, the Fae-Blooded // Birthright Boon", "Kellan%2C%20the%20Fae-Blooded"),
])
def test_consulta_el_nombre_completo_sin_cortar_por_apostrofe_ni_coma(carta, consulta, monkeypatch):
    _, pedidas = _extraer({}, carta, monkeypatch)
    assert pedidas == [f"https://cartasmagicsur.cl/catalogo?q={consulta}&page=1"]


def test_carta_con_apostrofe_se_encuentra_con_la_consulta_completa(monkeypatch):
    filas, _ = _extraer({1: _pagina([GAEAS_CRADLE_USG])}, "Gaea's Cradle", monkeypatch)
    assert [f["titulo_tienda"] for f in filas] == ["Gaea's Cradle [USG] - Inglés LP No Foil"]


# ---------- Filtro estricto ----------

@pytest.mark.parametrize("carta, publicado, esperado", [
    ("Defile", "Defile", True),
    ("Defiled Crypt", "Defiled Crypt // Cadaver Lab", True),   # Vale la primera cara
    ("Cadaver Lab", "Defiled Crypt // Cadaver Lab", False),    # La segunda no
    ("Solemn Simulacrum", "Solemn Simulacrum", True),
    # El buscador filtra por subcadena, así que devuelve homónimos
    ("Defile", "Defiled Crypt // Cadaver Lab", False),
    ("Solemn Simulacrum", "Simulacrum Synthesizer", False),
    ("Solemn Simulacrum", "Solemn Offering", False),
    ("Sol Ring", "Sol'Kanar the Tainted", False),
    ("Ugin", "Sanctum of Ugin", False),
    ("Ugin", "Eye of Ugin", False),
    ("Wastes", "Reclaim the Wastes", False),
    ("Wastes", "Encroaching Wastes", False),
    # Con "Tutor" el buscador devuelve también `Combat Tutorial`
    ("Mystical Tutor", "Combat Tutorial", False),
])
def test_solo_acepta_coincidencias_exactas(carta, publicado, esperado):
    assert CartasMagicsurExtractor._nombre_coincide(carta, publicado) is esperado
