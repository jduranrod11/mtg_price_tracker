"""Extractor de TCGField (reino-eldrazi.cl desde el 2026-11-14).

Los fixtures de `tests/fixtures/tcgfield/` son HTML real de la tienda bajado ese
día, recortado a lo que el extractor lee (ver el docstring de `TCGFieldExtractor`).
Nada toca la red: `_get_with_retry` se reemplaza por un doble que sirve esos
archivos según la URL.
"""
import asyncio
from pathlib import Path

import pytest

from src.extractors.factory import ExtractorFactory
from src.extractors.tcgfield import TCGFieldExtractor
from src.utils.parsers import parsear_atributos_carta

FIXTURES = Path(__file__).parent / "fixtures" / "tcgfield"
BASE = "https://www.reino-eldrazi.cl"


def _html(nombre: str) -> str:
    return (FIXTURES / nombre).read_text(encoding="utf-8")


FICHAS = {
    "/cards/mtg/sld/teferi-s-protection/b7210c3a-bbd3-4f3a-933b-a5618a4f7a52": "ficha_teferis_protection_sld_1691.html",
    "/cards/mtg/2x2/teferi-s-protection/483fa1cb-1e35-44f2-a143-98c0f107f5ca": "ficha_teferis_protection_2x2_32.html",
    "/cards/mtg/2x2/teferi-s-protection/aab08707-1599-4b3f-9be1-363dfe4ecdbe": "ficha_teferis_protection_2x2_343.html",
    "/cards/mtg/mh3/indebted-spirit/bfdbef00-bc1b-4dd6-aef5-aeb5ce454344": "ficha_indebted_spirit_mh3_31.html",
}


# --- Listado ------------------------------------------------------------------

def test_el_listado_trae_nombre_ficha_y_stock_de_cada_impresion():
    tarjetas = TCGFieldExtractor._extraer_listado(_html("busqueda_teferis_protection.html"))
    assert [t["nombre"] for t in tarjetas] == [
        "Teferi's Protection", "Teferi's Protection", "Teferi's Protection",
        "Teferi's Reproach", "Teferi's Tutelage",
    ]
    assert tarjetas[1]["href"] == "/cards/mtg/2x2/teferi-s-protection/483fa1cb-1e35-44f2-a143-98c0f107f5ca"
    assert all(t["con_stock"] for t in tarjetas)


def test_una_busqueda_sin_resultados_no_es_un_cambio_de_formato():
    assert TCGFieldExtractor._extraer_listado(_html("busqueda_vacia.html")) == []


def test_sin_el_contenedor_del_listado_es_un_cambio_de_formato():
    """La página de Shopify (o cualquier otra) no tiene `data-listing-results`."""
    shopify = '<html><body><div class="predictive-search"><ul></ul></div></body></html>'
    assert TCGFieldExtractor._extraer_listado(shopify) is None


def test_el_listado_esconde_el_foil_por_eso_se_lee_la_ficha():
    """Regresión del 2026-11-14: la botonera del listado dice `nonfoil` siempre.

    Double Masters 2022 N.º 32 es foil (la ficha lo dice, misma variante
    `a99db0d1`), y el listado la mostraba como normal. Si el extractor leyera el
    listado, cargaría un foil de $54.720 como una copia normal.
    """
    from bs4 import BeautifulSoup

    sopa = BeautifulSoup(_html("busqueda_teferis_protection.html"), "html.parser")
    tarjeta = sopa.select("div.v-card-wrap[data-buybox]")[1]
    vendible = [b for b in tarjeta.select("[data-buy-row]") if b.get("data-sellable") == "1"]
    assert [(b["data-finish"], b["data-price-amount"]) for b in vendible] == [("nonfoil", "54720")]

    ficha = TCGFieldExtractor._extraer_ficha(_html("ficha_teferis_protection_2x2_32.html"))
    assert [(v["acabado"], v["precio"]) for v in ficha["variantes"]] == [("foil", 54720)]


# --- Ficha --------------------------------------------------------------------

def test_la_ficha_trae_cada_variante_que_el_listado_suma():
    """`Indebted Spirit` decía "9 en stock, NM normal EN" en el listado: eran tres variantes."""
    ficha = TCGFieldExtractor._extraer_ficha(_html("ficha_indebted_spirit_mh3_31.html"))
    assert ficha["nombre"] == "Indebted Spirit"
    assert ficha["numero"] == "31"
    assert [(v["estado"], v["acabado"], v["idioma"], v["precio"], v["unidades"]) for v in ficha["variantes"]] == [
        ("NM", "foil", "en", 490, 2),
        ("NM", "nonfoil", "en", 490, 6),
        ("NM", "nonfoil", "es", 490, 1),
    ]


def test_la_ficha_ignora_las_tarjetas_recomendadas():
    """Las recomendadas del pie traen su propia botonera vendible: no son ofertas de esta carta."""
    html = _html("ficha_teferis_protection_2x2_343.html")
    assert html.count("data-buy-row") > 5  # el fixture conserva una recomendada
    ficha = TCGFieldExtractor._extraer_ficha(html)
    assert [(v["precio"], v["unidades"]) for v in ficha["variantes"]] == [(54990, 2)]


def test_una_ficha_sin_bloque_de_compra_es_un_cambio_de_formato():
    assert TCGFieldExtractor._extraer_ficha("<html><body><h1>Teferi's Protection</h1></body></html>") is None


@pytest.mark.parametrize("href, edicion", [
    ("/cards/mtg/2x2/teferi-s-protection/483fa1cb-1e35-44f2-a143-98c0f107f5ca", "2X2"),
    ("https://www.reino-eldrazi.cl/cards/mtg/sld/teferi-s-protection/b7210c3a", "SLD"),
    ("/otra/ruta", ""),
])
def test_la_edicion_sale_de_la_ruta_de_la_ficha(href, edicion):
    assert TCGFieldExtractor._edicion_de(href) == edicion


@pytest.mark.parametrize("variante", [
    {"estado": "NM", "acabado": "nonfoil", "idioma": "", "precio": 1, "moneda": "CLP", "unidades": 1},
    {"estado": "NM", "acabado": "nonfoil", "idioma": "xx", "precio": 1, "moneda": "CLP", "unidades": 1},
    {"estado": "ALT", "acabado": "nonfoil", "idioma": "en", "precio": 1, "moneda": "CLP", "unidades": 1},
    {"estado": "NM", "acabado": "galaxy", "idioma": "en", "precio": 1, "moneda": "CLP", "unidades": 1},
])
def test_un_codigo_desconocido_no_se_asume(variante):
    """Caer a EN/NM/normal cargaría otra copia como si fuera la buscada."""
    assert TCGFieldExtractor._titulo_variante("Sol Ring", "C21", "263", variante) is None


def test_dmg_es_el_dm_del_proyecto():
    variante = {"estado": "DMG", "acabado": "foil", "idioma": "es"}
    titulo = TCGFieldExtractor._titulo_variante("Sol Ring", "C21", "263", variante)
    atributos = parsear_atributos_carta(titulo)
    assert (atributos["estado"], atributos["idioma"], atributos["acabado"]) == ("DM", "ES", "Foil")


# --- Consulta -----------------------------------------------------------------

@pytest.mark.parametrize("carta, consulta", [
    ("Bolas's Citadel", "Bolas's Citadel"),  # el apóstrofe funciona: sale primera
    ("Jace, Reality Sculptor", "Jace, Reality Sculptor"),
    ("Malakir Rebirth // Malakir Mire", "Malakir Rebirth"),
    ("Spirit Token", "Spirit"),
])
def test_consulta(carta, consulta):
    assert TCGFieldExtractor._consulta_busqueda(carta) == consulta


def test_la_pagina_va_al_final_como_pide_robots_txt():
    """`robots.txt` solo permite `/*page=2$` ... `/*page=10$`: con `page` al medio no calza."""
    assert TCGFieldExtractor._url_busqueda(BASE, "Sol Ring", 1) == (
        f"{BASE}/search?gameKey=mtg&inStock=1&q=Sol+Ring"
    )
    assert TCGFieldExtractor._url_busqueda(BASE, "Sol Ring", 2).endswith("&page=2")


# --- Extracción completa ------------------------------------------------------

class _Respuesta:
    def __init__(self, text: str):
        self.text = text


def _preparar(listados: dict, monkeypatch, fichas: dict = FICHAS) -> tuple:
    """Un extractor que sirve fixtures en vez de ir a la red.

    `listados` es {página: HTML del listado}; `fichas`, {ruta: archivo o None}
    (None = la ficha se perdió). Devuelve el extractor y la lista de URLs pedidas.
    """
    pedidas = []

    async def _get_falso(self, client, url, max_retries=None, cuerpo_json=None):
        pedidas.append(url)
        ruta = url.replace(BASE, "")
        if ruta.startswith("/search"):
            pagina = int(ruta.rsplit("&page=", 1)[1]) if "&page=" in ruta else 1
            return _Respuesta(listados[pagina]) if pagina in listados else None
        return _Respuesta(_html(fichas[ruta])) if fichas.get(ruta) else None

    async def _sin_pausa(*args, **kwargs):
        return None

    monkeypatch.setattr(TCGFieldExtractor, "_get_with_retry", _get_falso)
    monkeypatch.setattr(asyncio, "sleep", _sin_pausa)
    return TCGFieldExtractor(delay_entre_peticiones=0), pedidas


def _extraer(carta: str, listados: dict, monkeypatch, fichas: dict = FICHAS) -> tuple:
    """Corre `_fetch_single_card` una vez. `listados` es {página: archivo de fixture}."""
    extractor, pedidas = _preparar({p: _html(a) for p, a in listados.items()}, monkeypatch, fichas)
    filas = asyncio.run(extractor._fetch_single_card(None, BASE, carta))
    return filas, pedidas, extractor


def _resumen(filas):
    salida = []
    for f in filas:
        a = parsear_atributos_carta(f["titulo_tienda"])
        salida.append((a["edicion"], a["variantes"], a["idioma"], a["estado"], a["acabado"], f["precio_clp"], f["stock"]))
    return salida


def test_teferis_protection_completa(monkeypatch):
    """Las tres impresiones con sus variantes reales, desde las fichas.

    El listado decía: SLD "3 normales a $48.440", 2X2 N.º 32 "1 normal a
    $54.720" y 2X2 N.º 343 "2 normales a $54.990". Lo que hay es esto.
    """
    filas, pedidas, _ = _extraer("Teferi's Protection", {1: "busqueda_teferis_protection.html"}, monkeypatch)

    assert _resumen(filas) == [
        ("SLD", "#1691", "EN", "NM", "Foil", 50453.0, 2),
        ("SLD", "#1691", "EN", "NM", "Normal", 48440.0, 1),
        ("2X2", "#32", "EN", "NM", "Foil", 54720.0, 1),
        ("2X2", "#343", "EN", "NM", "Normal", 54990.0, 2),
    ]
    assert filas[0]["url_oferta"] == f"{BASE}/cards/mtg/sld/teferi-s-protection/b7210c3a-bbd3-4f3a-933b-a5618a4f7a52"
    assert filas[0]["tienda_url"] == BASE
    # Una página de listado (5 tarjetas, menos de 24) y una ficha por impresión
    # que calza; ni `Teferi's Reproach` ni `Teferi's Tutelage` piden ficha.
    assert len(pedidas) == 4


def test_indebted_spirit_trae_el_foil_y_la_espanola_que_el_listado_escondia(monkeypatch):
    filas, _, _ = _extraer("Indebted Spirit", {1: "busqueda_spirit.html"}, monkeypatch)
    assert _resumen(filas) == [
        ("MH3", "#31", "EN", "NM", "Foil", 490.0, 2),
        ("MH3", "#31", "EN", "NM", "Normal", 490.0, 6),
        ("MH3", "#31", "ES", "NM", "Normal", 490.0, 1),
    ]


def test_si_se_pierde_una_ficha_la_carta_no_se_carga_a_medias(monkeypatch, caplog):
    """Sin la ficha de la 2X2 N.º 32, la carta entera queda fuera de esta corrida."""
    import logging

    caplog.set_level(logging.WARNING)
    fichas = {**FICHAS, "/cards/mtg/2x2/teferi-s-protection/483fa1cb-1e35-44f2-a143-98c0f107f5ca": None}
    filas, _, _ = _extraer("Teferi's Protection", {1: "busqueda_teferis_protection.html"}, monkeypatch, fichas)
    assert filas == []
    assert any("para no cargarla a medias" in r.getMessage() for r in caplog.records)


def test_un_listado_irreconocible_suma_a_la_racha_de_formato(monkeypatch):
    """Una tienda que cambió de diseño se abandona en vez de quedar en cero callada.

    Cada página llega con 200, que reinicia la racha de su familia; por eso el
    formato lleva una racha propia.
    """
    otra_plataforma = '<html><body><div class="predictive-search"></div></body></html>'
    extractor, _ = _preparar({1: otra_plataforma}, monkeypatch)

    for _ in range(TCGFieldExtractor.FALLOS_PARA_ABANDONAR - 1):
        assert asyncio.run(extractor._fetch_single_card(None, BASE, "Sol Ring")) == []
    assert not extractor._tienda_caida(BASE)

    asyncio.run(extractor._fetch_single_card(None, BASE, "Sol Ring"))
    assert extractor._tienda_caida(BASE)
    assert "formato esperado" in extractor._motivo_caida(BASE)


def _pagina_de(tarjetas) -> str:
    return (
        '<html><body><div data-listing-results="">'
        + "".join(str(t) for t in tarjetas)
        + "</div></body></html>"
    )


def test_pagina_solo_si_las_coincidencias_llegan_a_la_cola(monkeypatch):
    """Por relevancia: si las coincidencias terminan antes de la cola, la página 2 sobra."""
    from bs4 import BeautifulSoup

    sopa = BeautifulSoup(_html("busqueda_teferis_protection.html"), "html.parser")
    tarjetas = sopa.select("div.v-card-wrap[data-buybox]")
    coincidencia, ruido = tarjetas[0], tarjetas[-1]  # Teferi's Protection / Teferi's Tutelage
    relleno = [ruido] * (TCGFieldExtractor.POR_PAGINA - 1)
    vacia = _html("busqueda_vacia.html")

    # Coincidencia arriba y 23 de ruido: una página llena, pero no sigue.
    extractor, pedidas = _preparar({1: _pagina_de([coincidencia] + relleno), 2: vacia}, monkeypatch)
    asyncio.run(extractor._fetch_single_card(None, BASE, "Teferi's Protection"))
    assert not any(u.endswith("&page=2") for u in pedidas)

    # Coincidencia en la última posición: el grupo puede seguir en la página 2.
    extractor, pedidas = _preparar({1: _pagina_de(relleno + [coincidencia]), 2: vacia}, monkeypatch)
    asyncio.run(extractor._fetch_single_card(None, BASE, "Teferi's Protection"))
    assert any(u.endswith("&page=2") for u in pedidas)


def test_el_factory_manda_reino_eldrazi_a_tcgfield():
    """Regresión del 2026-11-14: seguía en la lista de Shopify y cayó 0/158."""
    extractor = ExtractorFactory.obtener_extractor("https://www.reino-eldrazi.cl", 950.0)
    assert isinstance(extractor, TCGFieldExtractor)
