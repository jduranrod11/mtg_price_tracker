"""Parseo y filtro del marketplace de scry.cl.

El HTML es una reducción de las tarjetas `article.scry-search-listing` reales de
`/filtros?nombre_carta=` (formato vigente desde el 2026-09-18, medido el
2026-09-25): mismas clases, mismos textos y los `href` copiados tal cual.
"""
import asyncio

import pytest

from src.extractors.scry_marketplace import ScryMarketplaceExtractor
from src.utils.parsers import parsear_atributos_carta

extraer = ScryMarketplaceExtractor._extraer_filas
consulta = ScryMarketplaceExtractor._consulta_busqueda
coincide = ScryMarketplaceExtractor._nombre_coincide

TARJETA = """
<article class="scry-search-listing">
 <a aria-hidden="true" class="scry-search-listing-image" href="{href}" tabindex="-1">
  <img alt="" src="https://marketplace.scry.cl/img/scryfall-id/x/small"/>
 </a>
 <div class="scry-search-listing-info">
  <h2><a href="{href}">{nombre}</a></h2>
  <p>{impresion}</p>
  <p class="scry-search-listing-details">{detalle}</p>
  <a class="scry-search-listing-store" href="https://marketplace.scry.cl/x">{vendedor}</a>
 </div>
 <div class="scry-search-listing-purchase">
  <div>
   <strong>{precio} <small>CLP</small></strong>
   <span>{unidades}</span>
  </div>
  <a class="btn btn-primary" href="{href}">Ver publicación</a>
 </div>
</article>
"""

# Las dos primeras tarjetas reales de "Sol Ring" el 2026-09-25.
SOL_RING_GRAFITOS = {
    "href": "https://marketplace.scry.cl/grafitos/sol-ring#scry-card-image",
    "nombre": "Sol Ring", "impresion": "PIP · 239", "detalle": "NM · Normal · Inglés",
    "vendedor": "Grafitos", "precio": "$1.993", "unidades": "1 unidad publicada",
}
SOL_RING_POSADA = {
    "href": "https://marketplace.scry.cl/posada-canto-de-guerra/sol-ring-mic-162-en-nm#scry-card-image",
    "nombre": "Sol Ring", "impresion": "Midnight Hunt Commander · #162",
    "detalle": "NM · Normal · Inglés", "vendedor": "Posada Canto de Guerra",
    "precio": "$2.000", "unidades": "1 unidad publicada",
}


def _pagina(*tarjetas: dict, n: int = None) -> str:
    n = len(tarjetas) if n is None else n
    cuerpo = "".join(TARJETA.format(**t) for t in tarjetas)
    return f"<html><body><p>{n} publicaciones en esta página.</p>{cuerpo}</body></html>"


# --- Extracción de las tarjetas ---------------------------------------------

def test_extrae_los_campos_de_una_tarjeta_real():
    assert extraer(_pagina(SOL_RING_GRAFITOS)) == [{
        # El enlace a la ficha del vendedor es la única forma de llegar a la
        # publicación, y de él sale el vendedor (`vendedor_de_url`).
        "href": "https://marketplace.scry.cl/grafitos/sol-ring#scry-card-image",
        "nombre": "Sol Ring",
        "vendedor": "Grafitos",
        "estado": "NM",
        "acabado": "Normal",
        "idioma": "Inglés",
        "stock": 1,
        "precio": 1993,
        "edicion": "PIP",
    }]


def test_el_precio_va_en_pesos_no_en_centesimas():
    """"$38.242 CLP": el punto separa miles, y dividir por 100 daría $382."""
    tarjeta = {**SOL_RING_GRAFITOS, "precio": "$38.242"}
    assert extraer(_pagina(tarjeta))[0]["precio"] == 38242


@pytest.mark.parametrize("unidades, stock", [
    ("1 unidad publicada", 1), ("12 unidades publicadas", 12),
])
def test_lee_las_unidades_publicadas_como_stock(unidades, stock):
    assert extraer(_pagina({**SOL_RING_GRAFITOS, "unidades": unidades}))[0]["stock"] == stock


def test_una_busqueda_sin_publicaciones_no_es_un_cambio_de_formato():
    html = "<html><body><p>0 publicaciones en esta página.</p><p>No encontramos publicaciones</p></body></html>"
    assert extraer(html) == []


def test_sin_tarjetas_ni_contador_es_un_cambio_de_formato():
    """Regresión 2026-09-18: el sitio cambió la tabla por tarjetas y el
    extractor devolvió cero ofertas una semana sin un solo WARNING."""
    tabla_vieja = '<table id="edhTable"><tbody><tr data-name="sol ring"><td>Sol Ring</td></tr></tbody></table>'
    assert extraer(tabla_vieja) is None


# --- Edición ------------------------------------------------------------------

@pytest.mark.parametrize("impresion, href, esperado", [
    # El vendedor declara el código: se usa tal cual.
    ("PIP · 239", "https://marketplace.scry.cl/grafitos/sol-ring", "PIP"),
    ("C14 · #270", "https://marketplace.scry.cl/x/sol-ring", "C14"),
    # Declara el nombre del set, pero el slug trae el código: se prefiere el código.
    ("Midnight Hunt Commander · #162",
     "https://marketplace.scry.cl/posada-canto-de-guerra/sol-ring-mic-162-en-nm#scry-card-image", "MIC"),
    ("Double Masters · #331", "https://marketplace.scry.cl/mana-surge/urza-s-tower-2xm-331-en-nm-f", "2XM"),
    # Sin código en ningún lado: queda el nombre del set.
    ("Dominaria United · #9", "https://marketplace.scry.cl/x/sol-ring", "Dominaria United"),
    ("", "https://marketplace.scry.cl/nyangang/fire-ice", ""),
])
def test_edicion_prefiere_el_codigo(impresion, href, esperado):
    assert ScryMarketplaceExtractor._edicion(impresion, href) == esperado


# --- Consulta de Búsqueda Amplia -------------------------------------------

@pytest.mark.parametrize("carta, esperado", [
    # El apóstrofe devuelve cero resultados; cambiado por espacio calza con las
    # dos escrituras de los vendedores ("Akroma's" y "Akroma S").
    ("Akroma's Memorial", "Akroma s Memorial"),
    ("Druid's Call", "Druid s Call"),
    # El segmento "Champion" pasaba 10 páginas sin llegar a la carta.
    ("Champion's Helm", "Champion s Helm"),
    ("Akroma’s Memorial", "Akroma s Memorial"),  # apóstrofe tipográfico
    # La coma y la doble barra las procesa bien el buscador.
    ("Sol Ring", "Sol Ring"),
    ("Akroma, Angel of Fury", "Akroma, Angel of Fury"),
    ("Fire // Ice", "Fire // Ice"),
])
def test_consulta_cambia_el_apostrofe_por_espacio(carta, esperado):
    assert consulta(carta) == esperado


# --- Filtro estricto local --------------------------------------------------

def test_acepta_el_nombre_con_el_apostrofe_reemplazado_por_espacio():
    """Regresión: CAMPIMANA publica "Akroma S Memorial" y el resto "Akroma's ...".

    Sin normalizar el apóstrofe a espacio esa impresión no calzaba nunca.
    """
    assert coincide("Akroma's Memorial", "Akroma S Memorial")
    assert coincide("Akroma's Memorial", "Akroma's Memorial")
    assert coincide("Urza's Cave", "urza's cave")


def test_rechaza_los_homonimos_que_trae_la_busqueda_por_subcadena():
    """El buscador matchea subcadena en cualquier posición, incluso traducciones."""
    for impostor in [
        "Tannuk, Memorial Ensign",
        "Avacyn's Memorial",         # sale al consultar "s Memorial"
        "Avacyn S Memorial",
        "Akroma's Vengeance",
        "Monumento al Ingenio",
    ]:
        assert not coincide("Akroma's Memorial", impostor), impostor
    assert not coincide("Akroma, Angel of Fury", "Akroma, ángel de furia")


def test_acepta_la_primera_cara_de_una_carta_doble():
    assert coincide("Agadeem's Awakening", "agadeem's awakening // agadeem, the undercrypt")
    assert coincide("Fire // Ice", "Fire // Ice")
    assert not coincide("Agadeem's Awakening", "agadeem occultist")


# --- Título canónico --------------------------------------------------------

def test_arma_el_titulo_con_edicion_idioma_estado_y_acabado():
    oferta = {"nombre": "Urza's Tower", "edicion": "2XM", "idioma": "Inglés",
              "estado": "NM", "acabado": "Foil"}
    assert ScryMarketplaceExtractor._armar_titulo(oferta) == "Urza's Tower [2XM] - Inglés NM Foil"


def test_sin_edicion_el_titulo_no_deja_corchetes_vacios():
    oferta = {"nombre": "Sol Ring", "edicion": "", "idioma": "Español",
              "estado": "NM", "acabado": "Normal"}
    assert ScryMarketplaceExtractor._armar_titulo(oferta) == "Sol Ring - Español NM No Foil"


def test_atributos_desconocidos_no_se_asumen_ingles_nm():
    base = {"nombre": "Sol Ring", "edicion": "C15", "acabado": "Normal"}
    assert ScryMarketplaceExtractor._armar_titulo({**base, "idioma": "Klingon", "estado": "NM"}) is None
    assert ScryMarketplaceExtractor._armar_titulo({**base, "idioma": "Inglés", "estado": "XX"}) is None


@pytest.mark.parametrize("estado_tienda, idioma_tienda, acabado_tienda, estado, idioma, acabado", [
    ("NM", "Inglés", "Normal", "NM", "EN", "Normal"),
    ("EX", "Español", "Foil", "LP", "ES", "Foil"),     # EX (Excellent) es LP acá
    ("VG", "Inglés", "Normal", "MP", "EN", "Normal"),  # VG (Very Good) es MP
    ("G", "Inglés", "Foil", "MP", "EN", "Foil"),       # G (Good) también
    ("NM", "Japonés", "Foil Etched", "NM", "JP", "Foil"),
])
def test_el_titulo_lo_lee_bien_el_parser_del_pipeline(
    estado_tienda, idioma_tienda, acabado_tienda, estado, idioma, acabado
):
    """El pipeline filtra por estado e idioma leyendo el título, no la tarjeta."""
    titulo = ScryMarketplaceExtractor._armar_titulo({
        "nombre": "Sol Ring", "edicion": "C15", "idioma": idioma_tienda,
        "estado": estado_tienda, "acabado": acabado_tienda,
    })
    atributos = parsear_atributos_carta(titulo)
    assert atributos["edicion"] == "C15"
    assert atributos["estado"] == estado
    assert atributos["idioma"] == idioma
    assert atributos["acabado"] == acabado


def test_un_set_con_machine_en_el_nombre_sigue_siendo_ingles():
    """`CHIN` como subcadena calzaba con "Machine": la oferta quedaba CN y la
    carga la descartaba en silencio."""
    titulo = ScryMarketplaceExtractor._armar_titulo({
        "nombre": "Sol Ring", "edicion": "March of the Machine Commander",
        "idioma": "Inglés", "estado": "NM", "acabado": "Normal",
    })
    assert parsear_atributos_carta(titulo)["idioma"] == "EN"
    assert parsear_atributos_carta("Sol Ring [C15] - Chino NM No Foil")["idioma"] == "CN"
    assert parsear_atributos_carta("Sol Ring (Chinese) [C15]")["idioma"] == "CN"


# --- Extracción completa ----------------------------------------------------

class _Respuesta:
    def __init__(self, text: str):
        self.text = text


def _extraer(paginas: dict, carta: str, monkeypatch) -> tuple:
    pedidas = []

    async def _get_falso(self, client, url, max_retries=None):
        pedidas.append(url)
        pagina = int(url.rsplit("pagina=", 1)[1])
        # Sin resultados el sitio responde 404, y la base devuelve None.
        return _Respuesta(paginas[pagina]) if pagina in paginas else None

    async def _sin_pausa(*args, **kwargs):
        return None

    monkeypatch.setattr(ScryMarketplaceExtractor, "_get_with_retry", _get_falso)
    monkeypatch.setattr(asyncio, "sleep", _sin_pausa)
    extractor = ScryMarketplaceExtractor(delay_entre_peticiones=0)
    filas = asyncio.run(extractor._fetch_single_card(None, "https://marketplace.scry.cl", carta))
    return filas, pedidas


def test_pagina_de_a_30_y_carga_una_oferta_por_vendedor(monkeypatch):
    otra = {**SOL_RING_GRAFITOS, "nombre": "Sol Ring Imitation"}
    paginas = {
        1: _pagina(*([SOL_RING_GRAFITOS] + [otra] * 29)),  # 30 justas: hay más
        2: _pagina(SOL_RING_POSADA),
    }
    filas, pedidas = _extraer(paginas, "Sol Ring", monkeypatch)

    assert pedidas == [
        "https://marketplace.scry.cl/filtros?nombre_carta=Sol%20Ring&pagina=1",
        "https://marketplace.scry.cl/filtros?nombre_carta=Sol%20Ring&pagina=2",
    ]
    assert [(f["titulo_tienda"], f["precio_clp"], f["stock"], f["url_oferta"]) for f in filas] == [
        ("Sol Ring [PIP] - Inglés NM No Foil", 1993.0, 1, "https://marketplace.scry.cl/grafitos/sol-ring"),
        ("Sol Ring [MIC] - Inglés NM No Foil", 2000.0, 1,
         "https://marketplace.scry.cl/posada-canto-de-guerra/sol-ring-mic-162-en-nm"),
    ]


def test_sin_resultados_no_hay_ofertas_ni_mas_paginas(monkeypatch):
    filas, pedidas = _extraer({}, "Druid's Call", monkeypatch)
    assert filas == []
    assert pedidas == ["https://marketplace.scry.cl/filtros?nombre_carta=Druid%20s%20Call&pagina=1"]


def test_un_cambio_de_formato_se_avisa_con_warning(monkeypatch, caplog):
    import logging

    caplog.set_level(logging.WARNING)
    filas, _ = _extraer({1: "<html><body><table id='edhTable'></table></body></html>"}, "Sol Ring", monkeypatch)

    assert filas == []
    assert any("cambió de formato" in r.getMessage() for r in caplog.records)
