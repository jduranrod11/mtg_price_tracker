"""Parseo y filtro estricto del JumpsellerExtractor (CLAUDE.md #6).

Los títulos, SKUs y bloques HTML son ejemplos reales de magic4ever.cl y gamequest.cl,
las dos tiendas Jumpseller del sistema.
"""
import pytest
from src.extractors.jumpseller import JumpsellerExtractor

descomponer = JumpsellerExtractor._descomponer_titulo
coincide = JumpsellerExtractor._nombre_coincide


# ---------- Precios ----------

@pytest.mark.parametrize("texto, esperado", [
    ("$2.000", 2000.0),
    ("$600", 600.0),
    ("$138.000", 138000.0),
    ("desde", None),
    ("", None),
])
def test_parseo_de_precio_en_formato_chileno(texto, esperado):
    assert JumpsellerExtractor._parsear_precio(texto) == esperado


# ---------- Descomposición del título ----------

def test_titulo_de_gamequest_con_atributos_en_pipes():
    info = descomponer("Sol Ring | Inglés | NM | 40K", "40K250NENNM")
    assert info == {
        "nombre": "Sol Ring", "idioma": "Inglés", "estado": "NM",
        "edicion": "40K", "acabado": "No Foil", "variante": "",
        "atributos_declarados": True,
    }


def test_titulo_de_gamequest_con_tratamiento_y_foil():
    info = descomponer("Sol Ring (Borderless foil) | Inglés | NM | PIP", "PIP359FENNM")
    assert info["nombre"] == "Sol Ring"
    assert info["acabado"] == "Foil"
    assert info["variante"] == "Borderless"
    assert info["edicion"] == "PIP"


def test_titulo_de_magic4ever_toma_la_edicion_del_sku():
    info = descomponer("Sol Ring", "M-C19-0221")
    assert info["nombre"] == "Sol Ring"
    assert info["edicion"] == "C19"
    assert info["idioma"] == "Inglés"   # magic4ever no declara idioma: se asume inglés
    assert info["estado"] == "NM"


@pytest.mark.parametrize("sku, edicion", [
    ("M-C19-0221", "C19"),
    ("M-40K-0249★", "40K"),        # Tratamiento especial marcado con estrella
    ("M-STX-0246PP", "STX"),       # Promo Pack
    ("M-DTK-0001TL", "DTK"),       # The List
    ("M-BFZ-0087PR", "BFZ"),       # Prerelease
    ("SIN-FORMATO", ""),
])
def test_edicion_desde_el_sku_admite_sufijos_de_tratamiento(sku, edicion):
    assert descomponer("Sol Ring", sku)["edicion"] == edicion


@pytest.mark.parametrize("estado_tienda, esperado", [
    ("NM", "NM"), ("EX", "LP"), ("VG", "MP"), ("HP", "HP"),
])
def test_escala_de_condicion_se_traduce_a_la_del_proyecto(estado_tienda, esperado):
    assert descomponer(f"Fog | Inglés | {estado_tienda} | M12", "")["estado"] == esperado


@pytest.mark.parametrize("idioma_tienda, esperado", [
    ("Inglés", "Inglés"), ("Español", "Español"), ("Japonés", "Japonés"),
])
def test_idioma_se_emite_como_palabra_para_que_lo_lea_el_parser(idioma_tienda, esperado):
    assert descomponer(f"Fog | {idioma_tienda} | NM | M12", "")["idioma"] == esperado


def test_titulo_armado_es_compatible_con_el_parser_del_pipeline():
    from src.utils.parsers import parsear_atributos_carta

    info = descomponer("Sol Ring (Borderless foil) | Español | EX | PIP", "PIP359FESNM")
    atributos = parsear_atributos_carta(JumpsellerExtractor._armar_titulo(info))

    assert atributos["edicion"] == "PIP"
    assert atributos["idioma"] == "ES"
    assert atributos["estado"] == "LP"
    assert atributos["acabado"] == "Foil"
    assert "Borderless" in atributos["variantes"]


# ---------- Filtro estricto ----------

@pytest.mark.parametrize("carta, titulo, sku", [
    ("Sol Ring", "Sol Ring", "M-C19-0221"),
    ("Sol Ring", "Sol Ring | Inglés | NM | 40K", "40K250NENNM"),
    ("Sol Ring", "Sol Ring (Borderless foil) | Inglés | NM | PIP", "PIP359FENNM"),
    ("Fog", "Fog | Inglés | NM | M12", "M12173NENNM"),
    ("Fog", "Fog", "M-M14-0171"),
])
def test_acepta_la_carta_correcta(carta, titulo, sku):
    assert coincide(carta, descomponer(titulo, sku)["nombre"]) is True


@pytest.mark.parametrize("carta, titulo, sku", [
    # El buscador de Jumpseller hace OR entre palabras y devuelve homónimos
    ("Fog", "Fogwalker", "M-EMN-0060"),
    ("Fog", "Fogwell's Gym", "M-MSC-0754"),
    ("Fog", "Foggy Bottom Swamp | Inglés | NM | TLA", "TLA269NENNM"),
    ("Greed", "Greedy Freebooter", "M-LCI-0109"),
    ("Greed", "Devouring Greed", "M-MM2-0078"),
    ("Greed", "Treacherous Greed | Inglés | NM | MKM", ""),
    ("Sol Ring", "Barbarian Ring", "M-JUD-0135"),
    ("Sol Ring", "The Ten Rings", "M-MSC-0001"),
    ("Ugin", "Sanctum of Ugin | Español | NM | BFZ", ""),
    ("Ugin", "Ugin, the Ineffable", "M-WAR-0002"),
    # La edición del título no debe validar la carta
    ("PIP", "Sol Ring (Borderless foil) | Inglés | NM | PIP", "PIP359FENNM"),
])
def test_rechaza_homonimos_y_parciales(carta, titulo, sku):
    assert coincide(carta, descomponer(titulo, sku)["nombre"]) is False


# ---------- Parseo del listado HTML ----------

HTML_LISTADO = """
<article class="theme-block product-block">
  <div class="product-block__labels">
    <div class="product-block__label product-block__label--status">Agotado</div>
  </div>
  <span class="product-block__sku">M-C19-0221</span>
  <h2 class="product-block__title">
    <a href="/sol-ring-25" class="product-block__name">Sol Ring</a>
  </h2>
  <div class="product-block__pricing">
    <div class="product-block__price">$2.000</div>
  </div>
</article>
<article class="theme-block product-block">
  <span class="product-block__sku">M-M14-0171</span>
  <a href="/fog" class="product-block__name">Fog</a>
  <div class="product-block__pricing">
    <div class="product-block__price-wrapper">
      <div class="product-block__price product-block__price--text">desde</div>
      <div class="product-block__price">$450</div>
    </div>
    <div class="product-block__price-wrapper">
      <div class="product-block__price product-block__price--text">hasta</div>
      <div class="product-block__price">$550</div>
    </div>
  </div>
</article>
"""


def test_extrae_los_bloques_del_listado():
    bloques = JumpsellerExtractor._extraer_bloques(HTML_LISTADO)
    assert len(bloques) == 2

    agotado, con_variantes = bloques
    assert agotado["titulo"] == "Sol Ring"
    assert agotado["precio"] == 2000.0
    assert agotado["sku"] == "M-C19-0221"
    assert agotado["etiqueta_estado"] == "Agotado"

    # Con variantes toma el precio mínimo ("desde"), nunca la palabra "desde"
    assert con_variantes["titulo"] == "Fog"
    assert con_variantes["precio"] == 450.0
    assert con_variantes["etiqueta_estado"] == ""


# ---------- Variantes de la ficha (magic4ever) ----------
#
# JSON real de `<script class="product-json">` de
# https://www.magic4ever.cl/rhystic-study-retro-frame (2026-09-15), recortado
# a los campos que se leen. El listado decía "desde $60.000" y se cargaba como
# Inglés NM: esa era la copia en español MP; la inglesa LP valía $67.500.

_PRODUCT_JSON_RHYSTIC = """
[{"variant":{"id":121504807,"price":67500.0,"sku":"M-PCY-0045-EN-NF-LP","stock":1,"stock_unlimited":false},
  "price":67500.0,"status":"available",
  "values":[{"value":{"id":5621780,"name":"Inglés"}},{"value":{"id":5621781,"name":"No Foil"}},{"value":{"id":5962229,"name":"LP"}}]},
 {"variant":{"id":121504809,"price":73000.0,"sku":"_AUTO-121504809","stock":0,"stock_unlimited":false},
  "price":73000.0,"status":"available",
  "values":[{"value":{"id":5946472,"name":"MP"}},{"value":{"id":5621780,"name":"Inglés"}},{"value":{"id":5621781,"name":"No Foil"}}]},
 {"variant":{"id":121504808,"price":73000.0,"sku":"_AUTO-121504808","stock":0,"stock_unlimited":false},
  "price":73000.0,"status":"available",
  "values":[{"value":{"id":5946400,"name":"Español"}},{"value":{"id":5621781,"name":"No Foil"}},{"value":{"id":5962229,"name":"LP"}}]},
 {"variant":{"id":121504810,"price":60000.0,"sku":"M-PCY-0045-ES-NF-MP","stock":1,"stock_unlimited":false},
  "price":60000.0,"status":"available",
  "values":[{"value":{"id":5946472,"name":"MP"}},{"value":{"id":5946400,"name":"Español"}},{"value":{"id":5621781,"name":"No Foil"}}]}]
"""

FICHA_RHYSTIC = f'<html><body><script type="application/json" class="product-json" data-productid="36636900">{_PRODUCT_JSON_RHYSTIC}</script></body></html>'

LISTADO_RHYSTIC = """
<article class="product-block">
  <span class="product-block__sku">M-PCY-0045</span>
  <h2><a class="product-block__name" href="/rhystic-study-retro-frame">Rhystic Study (Retro Frame)</a></h2>
  <div class="product-block__price product-block__price--text">desde</div>
  <div class="product-block__price">$60.000</div>
  <div class="product-block__price product-block__price--text">hasta</div>
  <div class="product-block__price">$73.000</div>
</article>
"""


def test_la_ficha_trae_una_variante_por_idioma_acabado_y_condicion():
    variantes = JumpsellerExtractor._extraer_variantes(FICHA_RHYSTIC)

    assert [(v["precio"], v["stock"], v["valores"]) for v in variantes] == [
        (67500.0, 1, ["Inglés", "No Foil", "LP"]),
        (73000.0, 0, ["MP", "Inglés", "No Foil"]),
        (73000.0, 0, ["Español", "No Foil", "LP"]),
        (60000.0, 1, ["MP", "Español", "No Foil"]),
    ]


def test_una_variante_con_stock_cero_sigue_disponible_y_hay_que_descartarla():
    """`status: available` es del producto; el stock real va por variante."""
    variantes = JumpsellerExtractor._extraer_variantes(FICHA_RHYSTIC)
    assert [JumpsellerExtractor._variante_en_stock(v) for v in variantes] == [True, False, False, True]


def test_los_valores_de_la_variante_se_reconocen_sin_orden_fijo():
    info = descomponer("Rhystic Study (Retro Frame)", "M-PCY-0045")
    assert info["atributos_declarados"] is False

    es_mp = JumpsellerExtractor._aplicar_variante(info, {"valores": ["MP", "Español", "No Foil"]})
    en_lp = JumpsellerExtractor._aplicar_variante(info, {"valores": ["Inglés", "Foil", "LP"]})

    assert (es_mp["idioma"], es_mp["estado"], es_mp["acabado"]) == ("Español", "MP", "No Foil")
    assert (en_lp["idioma"], en_lp["estado"], en_lp["acabado"]) == ("Inglés", "LP", "Foil")
    assert en_lp["variante"] == "Retro Frame"  # lo que la variante no declara se hereda


def test_gamequest_declara_los_atributos_en_el_titulo_y_no_necesita_ficha():
    assert descomponer("Rhystic Study (Retro Frame) | Español | LP | PCY", "")["atributos_declarados"] is True
    assert JumpsellerExtractor._extraer_variantes("<html><body>sin product-json</body></html>") == []


def test_magic4ever_carga_una_oferta_por_variante_con_stock(monkeypatch):
    """El caso que destapó el bug: "desde $60.000" no era la inglesa NM."""
    import asyncio

    class Respuesta:
        def __init__(self, text):
            self.text = text

    async def _get_falso(self, client, url, max_retries=None):
        return Respuesta(FICHA_RHYSTIC if "rhystic-study-retro-frame" in url else LISTADO_RHYSTIC)

    async def _sin_pausa(*args, **kwargs):
        return None

    monkeypatch.setattr(JumpsellerExtractor, "_get_with_retry", _get_falso)
    monkeypatch.setattr(asyncio, "sleep", _sin_pausa)

    extractor = JumpsellerExtractor(delay_entre_peticiones=0)
    filas = asyncio.run(extractor._fetch_single_card(None, "https://www.magic4ever.cl", "Rhystic Study"))

    assert [(f["titulo_tienda"], f["precio_clp"], f["stock"]) for f in filas] == [
        ("Rhystic Study [PCY] - Inglés LP No Foil Retro Frame", 67500.0, 1),
        ("Rhystic Study [PCY] - Español MP No Foil Retro Frame", 60000.0, 1),
    ]
    assert all(f["url_oferta"] == "https://www.magic4ever.cl/rhystic-study-retro-frame" for f in filas)


# ---------- Consulta al buscador ----------

@pytest.mark.parametrize("carta, consulta", [
    # Medido el 2026-10-02 en magic4ever: "Sign in Blood" 32 s de servidor,
    # "Sign Blood" 0,7 s, con las mismas coincidencias arriba.
    ("Sign in Blood", "Sign Blood"),
    ("Sword of Hearth and Home", "Sword Hearth Home"),
    ("The One Ring", "One Ring"),
    ("Mox Opal", "Mox Opal"),
    # La raíz se corta antes de quitar palabras (Búsqueda Amplia, CLAUDE.md #6).
    ("Akroma's Memorial", "Akroma"),
    ("Teferi, Hero of Dominaria", "Teferi"),
    # Un token va pelado y también sin palabras vacías.
    ("On an Adventure Token", "Adventure"),
    ("Bird Token", "Bird"),
])
def test_la_consulta_saca_las_palabras_que_calzan_con_todo_el_catalogo(carta, consulta):
    assert JumpsellerExtractor._consulta_busqueda(carta) == consulta


def test_un_nombre_hecho_solo_de_palabras_vacias_se_busca_tal_cual():
    assert JumpsellerExtractor._consulta_busqueda("The") == "The"


# ---------- Paginación ----------

def _listado(nombres):
    """Una página del listado de gamequest (títulos con atributos: sin ficha)."""
    return "".join(
        f'<article><a href="/p{i}"></a><div class="product-block__name">{n}</div>'
        f'<div class="product-block__price">$1.000</div></article>'
        for i, n in enumerate(nombres)
    )


def _paginas_pedidas(monkeypatch, pagina_1):
    import asyncio

    pedidas = []

    class Respuesta:
        def __init__(self, text):
            self.text = text

    async def _get_falso(self, client, url, max_retries=None):
        pedidas.append(url)
        return Respuesta(pagina_1 if url.endswith("page=1") else _listado(["Otra Cosa"] * 40))

    async def _sin_pausa(*args, **kwargs):
        return None

    monkeypatch.setattr(JumpsellerExtractor, "_get_with_retry", _get_falso)
    monkeypatch.setattr(asyncio, "sleep", _sin_pausa)
    asyncio.run(JumpsellerExtractor(delay_entre_peticiones=0)._fetch_single_card(None, "https://gamequest.cl", "Sol Ring"))
    return len(pedidas)


def test_no_pide_la_pagina_siguiente_si_las_coincidencias_terminan_antes_de_la_cola(monkeypatch):
    # Como "Spirit Token" en magic4ever: salteadas, pero la última en la 24 de 40.
    nombres = ["Otra Cosa"] * 40
    nombres[1] = nombres[24] = "Sol Ring | Inglés | NM | PIP"
    assert _paginas_pedidas(monkeypatch, _listado(nombres)) == 1


def test_pide_la_pagina_siguiente_si_hay_coincidencias_en_la_cola(monkeypatch):
    nombres = ["Otra Cosa"] * 40
    nombres[35] = "Sol Ring | Inglés | NM | PIP"
    assert _paginas_pedidas(monkeypatch, _listado(nombres)) == 2
