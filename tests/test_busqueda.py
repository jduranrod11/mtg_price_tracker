"""Búsqueda puntual de una carta (`src/busqueda.py`).

Los títulos, ediciones y URLs son reales: salen del sondeo del 2026-09-30 a
las once tiendas buscando "Dwight Schrute, Hay King", la Secret Lair #2165 de
`Heliod, Sun-Crowned`.
"""
import pandas as pd
import pytest

from src.analytics.dolar_efectivo import MOTIVO_IMPRESION, MOTIVO_SIN_EDICION
from src.busqueda import (
    MOTIVO_SIN_NUMERO,
    CartaResuelta,
    ImpresionBuscada,
    armar_ofertas,
    carta_desde_scryfall,
    clasificar_impresion,
    dolar_efectivo_por_oferta,
    marcar_impresion,
)
from src.extractors.shopify import ShopifyExtractor

# Lo que devuelve Scryfall: `/cards/named?fuzzy=` con el nombre alterno trae esa
# impresión con su `flavor_name`; con el de Oracle, otra cualquiera sin él.
DWIGHT = {
    "name": "Heliod, Sun-Crowned", "flavor_name": "Dwight Schrute, Hay King",
    "set": "sld", "set_name": "Secret Lair Drop", "collector_number": "2165",
}
HELIOD_CMM = {"name": "Heliod, Sun-Crowned", "set": "cmm", "set_name": "Commander Masters",
              "collector_number": "29"}
IMPRESIONES = [
    HELIOD_CMM,
    {"name": "Heliod, Sun-Crowned", "set": "thb", "collector_number": "18"},
    DWIGHT,
    {"name": "Heliod, Sun-Crowned", "set": "sld", "collector_number": "214"},
    {"name": "Heliod, Sun-Crowned", "set": "thb", "collector_number": "259"},
]


@pytest.fixture
def dwight() -> CartaResuelta:
    return carta_desde_scryfall("Dwight Schrute, Hay King", DWIGHT, IMPRESIONES)


# --- Resolución del nombre -----------------------------------------------------

def test_el_nombre_alterno_pide_esa_impresion(dwight):
    assert dwight.nombre == "Heliod, Sun-Crowned"
    assert dwight.impresion == ImpresionBuscada("sld", "Secret Lair Drop", "2165", "Dwight Schrute, Hay King")
    assert dwight.otros_numeros == ("214",)


def test_se_busca_con_los_dos_nombres(dwight):
    assert dwight.consultas == ["Heliod, Sun-Crowned", "Dwight Schrute, Hay King"]


def test_el_alterno_mal_tipeado_tambien_pide_la_impresion():
    carta = carta_desde_scryfall("dwight schrute hay kign", DWIGHT, IMPRESIONES)
    assert carta.impresion is not None


def test_el_nombre_de_oracle_es_cualquier_impresion_pero_busca_tambien_los_alternos():
    carta = carta_desde_scryfall("Heliod, Sun-Crowned", HELIOD_CMM, IMPRESIONES)
    assert carta.impresion is None
    assert carta.consultas == ["Heliod, Sun-Crowned", "Dwight Schrute, Hay King"]


def test_paytowin_solo_aparece_buscando_el_nombre_alterno():
    """Por qué hacen falta las dos consultas: el filtro de Shopify se queda con
    el primer segmento del título, y paytowin pone el alterno por delante."""
    titulo = "Dwight Schrute, Hay King - Heliod, Sun-Crowned [Secret Lair Drop Series]"
    assert ShopifyExtractor._titulo_coincide("Dwight Schrute, Hay King", titulo)
    assert not ShopifyExtractor._titulo_coincide("Heliod, Sun-Crowned", titulo)


# --- Qué impresión es cada oferta --------------------------------------------------

@pytest.mark.parametrize("titulo, edicion, url", [
    # catlotus: edición + número suelto.
    ("Heliod, Sun-Crowned [Secret Lair] - Inglés NM Foil #2165", "Secret Lair", None),
    # Card Kingdom: el título no trae la variation; la URL sí.
    ("Heliod, Sun-Crowned [Secret Lair] - EN NM No Foil", "Secret Lair",
     "https://www.cardkingdom.com/mtg/secret-lair/heliod-sun-crowned-2165-dwight-schrute-hay-king-non-foil"),
    # paytowin: el nombre alterno en el título.
    ("Dwight Schrute, Hay King - Heliod, Sun-Crowned [Secret Lair Drop Series] - Near Mint",
     "Secret Lair Drop Series", None),
    # Código de set pegado al número, sin edición parseada.
    ("Heliod, Sun-Crowned (SLD-2165) - Secret Lair: Foil - Near Mint", "", None),
])
def test_reconoce_la_impresion_buscada(dwight, titulo, edicion, url):
    assert clasificar_impresion(titulo, edicion, url, dwight) == ""


@pytest.mark.parametrize("titulo, edicion, url, motivo", [
    # Otra Secret Lair de Heliod: el marketplace declara el número en la URL...
    ("Heliod, Sun-Crowned [SLD] - Inglés NM No Foil", "SLD",
     "https://marketplace.scry.cl/ineko-card-shop/heliod-sun-crowned-sld-214-en-nm", MOTIVO_IMPRESION),
    # ...y Card Kingdom también.
    ("Heliod, Sun-Crowned [Secret Lair] - EN NM No Foil", "Secret Lair",
     "https://www.cardkingdom.com/mtg/secret-lair/heliod-sun-crowned-214-non-foil", MOTIVO_IMPRESION),
    # Otro set.
    ("Heliod, Sun-Crowned [THB] - Inglés NM No Foil", "THB",
     "https://marketplace.scry.cl/mox-mana/heliod-sun-crowned-thb-259-en-nm", MOTIVO_IMPRESION),
    ("Heliod, Sun-Crowned [Mystery Booster/The List] - Inglés NM No Foil", "Mystery Booster/The List",
     None, MOTIVO_IMPRESION),
    # Secret Lair sin número: puede ser la #214 o la #2165.
    ("Heliod, Sun-Crowned [Secret Lair Drop Series] - Near Mint", "Secret Lair Drop Series",
     "https://www.paytowin.cl/products/heliod-sun-crowned-secret-lair-drop-series?variant=39313125114029",
     MOTIVO_SIN_NUMERO),
    ("Heliod, Sun-Crowned [Secret Lair Drop] - Inglés NM No Foil", "Secret Lair Drop",
     "https://cardnexus.cl/product/heliod-sun-crowned-5/", MOTIVO_SIN_NUMERO),
    # Sin edición que leer.
    ("Heliod, Sun-Crowned - Near Mint", "", None, MOTIVO_SIN_EDICION),
])
def test_descarta_lo_que_no_es_la_impresion(dwight, titulo, edicion, url, motivo):
    assert clasificar_impresion(titulo, edicion, url, dwight) == motivo


def test_sin_impresion_pedida_todo_compite():
    carta = carta_desde_scryfall("Heliod, Sun-Crowned", HELIOD_CMM, IMPRESIONES)
    assert clasificar_impresion("Heliod, Sun-Crowned [THB] - Inglés NM", "THB", None, carta) == ""


# --- Armado y medida ------------------------------------------------------------

CONDICIONES = pd.DataFrame([
    {"Tienda": "catlotus.cl", "_url": "https://www.catlotus.cl", "Comision_Pct": 0, "Costo_Entrega": 0.0},
    {"Tienda": "paytowin.cl", "_url": "https://www.paytowin.cl", "Comision_Pct": 0, "Costo_Entrega": 0.0},
    {"Tienda": "cardkingdom.com", "_url": "https://www.cardkingdom.com", "Comision_Pct": 0, "Costo_Entrega": 0.0},
])


def _registro(tienda, consulta, titulo, precio, url=None):
    return {"tienda_url": tienda, "carta_nombre": consulta, "titulo_tienda": titulo,
            "precio_clp": precio, "stock": None, "url_oferta": url}


def test_armar_junta_duplicados_y_aplica_el_filtro_de_la_carga(dwight):
    titulo = "Heliod, Sun-Crowned [Secret Lair] - Inglés NM Foil #2165"
    registros = [
        _registro("https://www.catlotus.cl", "Heliod, Sun-Crowned", titulo, 41400),
        _registro("https://www.catlotus.cl", "Dwight Schrute, Hay King", titulo, 41400),
        _registro("https://www.catlotus.cl", "Heliod, Sun-Crowned",
                  "Heliod, Sun-Crowned [Secret Lair] - Japanese NM", 30000),
    ]
    df, descartadas = armar_ofertas(registros, dwight, CONDICIONES)
    assert len(df) == 1 and descartadas == 1
    assert df.iloc[0]["Tienda"] == "catlotus.cl"
    assert df.iloc[0]["Carta"] == "Heliod, Sun-Crowned"


def test_el_dolar_efectivo_se_mide_contra_la_misma_impresion_en_card_kingdom(dwight):
    """El Heliod #214 de CK es más barato; medir contra él inflaba el DE."""
    tasa = 800.0
    registros = [
        _registro("https://www.catlotus.cl", "Heliod, Sun-Crowned",
                  "Heliod, Sun-Crowned [Secret Lair] - Inglés NM No Foil #2165", 35850),
        _registro("https://www.catlotus.cl", "Heliod, Sun-Crowned",
                  "Heliod, Sun-Crowned [Mystery Booster/The List] - Inglés NM No Foil", 23750),
        _registro("https://www.cardkingdom.com", "Heliod, Sun-Crowned",
                  "Heliod, Sun-Crowned [Secret Lair] - EN NM No Foil", 34.99 * tasa,
                  "https://www.cardkingdom.com/mtg/secret-lair/heliod-sun-crowned-2165-dwight-schrute-hay-king-non-foil"),
        _registro("https://www.cardkingdom.com", "Heliod, Sun-Crowned",
                  "Heliod, Sun-Crowned [Secret Lair] - EN NM No Foil", 27.99 * tasa,
                  "https://www.cardkingdom.com/mtg/secret-lair/heliod-sun-crowned-214-non-foil"),
    ]
    df, _ = armar_ofertas(registros, dwight, CONDICIONES)
    df["Elegible"] = True
    df["Motivo_Descarte"] = ""
    df = dolar_efectivo_por_oferta(marcar_impresion(df, dwight), tasa, canasta=6, tolerancia=0.15)

    sld = df[df["Edicion"] == "Secret Lair"].query("Tienda == 'catlotus.cl'").iloc[0]
    assert sld["Dolar_Efectivo"] == pytest.approx(35850 / 34.99)

    lista = df[df["Edicion"] == "Mystery Booster/The List"].iloc[0]
    assert not lista["Elegible"] and lista["Motivo_Descarte"] == MOTIVO_IMPRESION
    assert pd.isna(lista["Dolar_Efectivo"])
