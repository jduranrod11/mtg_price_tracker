"""`parsear_atributos_carta` con títulos reales de las tiendas.

Lo que importa acá es el idioma: el pipeline solo acepta EN y ES, así que un
idioma que el parser no reconoce cae a EN y entra al ranking como si fuera una
copia inglesa. Los títulos están copiados tal cual de cada tienda.
"""
import pytest

from src.utils.parsers import parsear_atributos_carta


@pytest.mark.parametrize("titulo, idioma", [
    # Game of Magic (2026-10-06): declara el idioma en inglés al final.
    ("Sol Ring [FINAL FANTASY Commander] - NM Italian", "IT"),
    ("Rhystic Study [Prophecy] - Lightly Played Chinese", "CN"),
    ("Rhystic Study [Prophecy] - Lightly Played Japanese", "JP"),
    # cardnexus (2026-09-22): el Demonic Tutor de Revised que entraba como EN/NM.
    ("Demonic Tutor [Revised Edition] - Italiano NM", "IT"),
    # cartasmagicsur arma el título con el nombre del idioma en español.
    ("Counterspell [MH2] - Portugués NM No Foil", "PT"),
    ("Counterspell [MH2] - Alemán NM No Foil", "DE"),
    ("Counterspell [MH2] - Francés NM No Foil", "FR"),
    ("Counterspell [MH2] - Ruso NM No Foil", "RU"),
    ("Counterspell [MH2] - Coreano NM No Foil", "KO"),
])
def test_un_idioma_que_el_pipeline_no_acepta_no_cae_a_ingles(titulo, idioma):
    assert parsear_atributos_carta(titulo)["idioma"] == idioma


@pytest.mark.parametrize("titulo", [
    # "Phyrexian" es parte del nombre de muchas cartas: no es un idioma acá.
    "Phyrexian Arena [Ravnica Remastered] - Near Mint",
    "Elesh Norn, Mother of Machines [ONE] - Inglés NM No Foil",
    # "JP Alternate Art" es una ilustración, la carta es inglesa.
    "Cultivate (JP Alternate Art) (Foil Etched) [STA - 114] - Near Mint / English / Foil",
])
def test_lo_que_no_es_un_idioma_sigue_siendo_ingles(titulo):
    assert parsear_atributos_carta(titulo)["idioma"] == "EN"


@pytest.mark.parametrize("titulo, esperado", [
    # Game of Magic (Shopify): "Near Mint Foil", el idioma solo si no es inglés.
    ("Sol Ring [Fallout] - Near Mint Foil",
     {"edicion": "Fallout", "idioma": "EN", "acabado": "Foil", "estado": "NM"}),
    ("Sol Ring [The Lost Caverns of Ixalan Commander] - Near Mint Español",
     {"edicion": "The Lost Caverns of Ixalan Commander", "idioma": "ES", "acabado": "Normal", "estado": "NM"}),
    ("Swords to Plowshares [Bloomburrow Commander] - NM Regular (Español)",
     {"edicion": "Bloomburrow Commander", "idioma": "ES", "acabado": "Normal", "estado": "NM"}),
    # La Comarca (Shopify): "estado / idioma / acabado" en la variante.
    ("Rhystic Study [PCY - 45] - Moderately Played / Spanish / Normal",
     {"edicion": "PCY - 45", "idioma": "ES", "acabado": "Normal", "estado": "MP"}),
    ("Sol Ring (Borderless) [CMM - 703] - Near Mint / English / Foil",
     {"edicion": "CMM - 703", "idioma": "EN", "acabado": "Foil", "estado": "NM"}),
    # Cartas La Fortaleza (Jumpseller): ya llega con el título canónico del extractor.
    ("Sol Ring [C17] - Español NM No Foil",
     {"edicion": "C17", "idioma": "ES", "acabado": "Normal", "estado": "NM"}),
    # La Cripta (WooCommerce): no publica la edición.
    ("Cultivate - Español NM",
     {"edicion": "", "idioma": "ES", "acabado": "Normal", "estado": "NM"}),
])
def test_titulos_de_las_tiendas_agregadas_el_2026_10_06(titulo, esperado):
    atributos = parsear_atributos_carta(titulo)
    assert {clave: atributos[clave] for clave in esperado} == esperado


# --- Título canónico: el contrato entre los extractores y la carga ------------
#
# Los extractores que reciben los atributos como datos los escriben como título
# (`titulo_canonico`) y la carga los vuelve a leer (`parsear_atributos_carta`).
# Este ida y vuelta es el contrato: si alguien toca uno de los dos lados, esta
# prueba dice qué combinación dejó de volver igual.

import itertools

from src.utils.parsers import ESTADOS_TITULO, IDIOMAS_TITULO, titulo_canonico


@pytest.mark.parametrize(
    "idioma, estado, foil",
    list(itertools.product(sorted(IDIOMAS_TITULO), ESTADOS_TITULO, (False, True))),
)
def test_el_titulo_canonico_vuelve_igual_por_el_parser(idioma, estado, foil):
    titulo = titulo_canonico("Teferi's Protection", idioma, estado, foil, edicion="2X2", numero="32")
    atributos = parsear_atributos_carta(titulo)
    assert (atributos["idioma"], atributos["estado"], atributos["acabado"]) == (
        idioma, estado, "Foil" if foil else "Normal",
    )
    assert atributos["edicion"] == "2X2"
    assert "#32" in atributos["variantes"]


@pytest.mark.parametrize("edicion", [
    # Ediciones reales con palabras que el parser podría leer como atributos.
    "Mystery Booster Retail Edition Foils", "Japanese Promo Tokens", "March of the Machine",
    "Modern Horizons - Retro Frames", "Double Masters 2022",
])
def test_el_nombre_del_set_no_pisa_lo_que_declara_el_titulo(edicion):
    atributos = parsear_atributos_carta(titulo_canonico("Sol Ring", "ES", "LP", False, edicion=edicion))
    assert (atributos["idioma"], atributos["estado"], atributos["edicion"]) == ("ES", "LP", edicion)


@pytest.mark.parametrize("idioma, estado", [("XX", "NM"), ("EN", "ALT"), ("Inglés", "NM")])
def test_el_titulo_canonico_no_acepta_codigos_sin_traducir(idioma, estado):
    """Cada extractor decide qué hace con un código que no conoce; nunca cae a EN/NM."""
    with pytest.raises(ValueError):
        titulo_canonico("Sol Ring", idioma, estado, False)
