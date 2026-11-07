"""Sondeo de un set entero (`src/sondeo_set.py`).

Los títulos y los fragmentos de tcgmatch son reales: salen de los sondeos de
Mystery Booster Commander (`mbc`) del 2026-11-01 y 2026-11-02.
"""
import json

import pandas as pd

from src.busqueda import MOTIVO_SIN_NUMERO
from src.sondeo_set import (
    CartaDelSet,
    carta_del_titulo,
    cartas_desde_scryfall,
    comparar,
    ficha_tcgmatch,
    ids_por_sondear,
    indice_nombres,
    leer_meta,
    listado_tcgmatch,
    motivo_no_es_del_set,
    nombres_fuentes,
    ofertas_de_extractores,
)

SET, SET_NOMBRE = "mbc", "Mystery Booster Commander Edition"

EKTHI = CartaDelSet("Ekthi, Contaminator Priest", "1", "rare", reimpresion=False, usd=44.31)
BOSS = CartaDelSet("Boss Uramon, Shadow's Reach", "13", "rare", reimpresion=False)
# Nombre que existe solo en este set en papel... salvo por Mystery Booster 2:
# Scryfall lo marca `reprint`, y eso es lo que evita el falso positivo.
ORACLE = CartaDelSet("Oracle of the Alpha", "64", "uncommon", reimpresion=True)
MIND_STONE = CartaDelSet("Mind Stone", "76", "uncommon", reimpresion=True)
CHAOS_WARP = CartaDelSet("Chaos Warp", "72", "rare", reimpresion=True)
CARTAS = [EKTHI, BOSS, ORACLE, MIND_STONE, CHAOS_WARP]
INDICE = indice_nombres(CARTAS)


def test_reimpresion_sale_del_flag_de_scryfall():
    datos = [
        {"name": "Oracle of the Alpha", "collector_number": "64", "rarity": "uncommon", "reprint": True,
         "prices": {"usd": None, "usd_foil": None}},
        {"name": "Ruby Collector", "collector_number": "61", "rarity": "uncommon", "reprint": False,
         "prices": {"usd": None, "usd_foil": None}},
        {"name": "Ekthi, Contaminator Priest", "collector_number": "1", "rarity": "rare", "reprint": False,
         "prices": {"usd": "44.31", "usd_foil": "187.19"}},
    ]
    cartas = {c.nombre: c for c in cartas_desde_scryfall(datos)}
    assert cartas["Oracle of the Alpha"].reimpresion
    # Antes solo existía en Alchemy (digital): para el papel es nueva.
    assert not cartas["Ruby Collector"].reimpresion
    assert cartas["Ekthi, Contaminator Priest"].usd_foil == 187.19


def test_titulo_empieza_con_el_nombre_como_palabra_entera():
    assert carta_del_titulo("Chaos Warp (Extended Art) [Fallout] - Near Mint", INDICE) is CHAOS_WARP
    assert carta_del_titulo("Boss Uramon, Shadow’s Reach", INDICE) is BOSS
    assert carta_del_titulo("Mind Stones of the Ancients", INDICE) is None
    assert carta_del_titulo("Mystery Booster Commander Edition - Booster Pack", INDICE) is None


def test_carta_nueva_se_reconoce_por_el_nombre():
    assert motivo_no_es_del_set("Ekthi, Contaminator Priest - Near Mint", None, EKTHI, SET, SET_NOMBRE) == ""


def test_reimpresion_de_otro_set_no_es_del_set():
    """El falso positivo del primer sondeo: las tres copias eran de Mystery Booster 2."""
    titulo = "Oracle of the Alpha [Mystery Booster 2] - Near Mint Foil"
    url = "https://www.oasisgames.cl/products/oracle-of-the-alpha-mystery-booster-2?variant=48967616889127"
    assert motivo_no_es_del_set(titulo, url, ORACLE, SET, SET_NOMBRE) != ""


def test_mystery_booster_sin_numero_queda_dudosa():
    """paytowin rotula el Mystery Booster de 2019 como "[Mystery Booster]", que es
    prefijo del nombre del set: sin número no se puede saber cuál es."""
    titulo = "Mind Stone [Mystery Booster] - Near Mint"
    url = "https://www.paytowin.cl/products/mind-stone-mystery-booster?variant=39306571808941"
    assert motivo_no_es_del_set(titulo, url, MIND_STONE, SET, SET_NOMBRE) == MOTIVO_SIN_NUMERO


def test_ofertas_de_extractores_marcan_si_son_del_set():
    registros = [
        {"tienda_url": "https://cardnexus.cl", "carta_nombre": "Chaos Warp",
         "titulo_tienda": "Chaos Warp [MBC 72] - Inglés NM", "precio_clp": 1990, "url_oferta": None},
        {"tienda_url": "https://metagame.cl", "carta_nombre": "Mind Stone",
         "titulo_tienda": "Mind Stone [BLC] - ESPAÑOL INGLÉS NM Artefacto 2.0 Incoloro Infrecuente Piedra mental 280 280",
         "precio_clp": 800, "url_oferta": "https://metagame.cl/producto/mind-stone-3/"},
    ]
    filas = ofertas_de_extractores(registros, INDICE, False, SET, SET_NOMBRE)
    assert [f["Del_Set"] for f in filas] == [True, False]
    assert filas[1]["Fuente"] == "metagame.cl"


FICHA_EKTHI = (
    '<script type="application/ld+json">{"@context":"https://schema.org","@type":"Product",'
    '"name":"Ekthi, Contaminator Priest R 1 — Mystery Booster Commander Edition · Magic TCG",'
    '"description":"Ekthi, Contaminator Priest — Mystery Booster Commander Edition — R — 1.",'
    '"sku":"309398","brand":{"@type":"Brand","name":"Magic"},"offers":{"@type":"Offer",'
    '"priceCurrency":"CLP","price":39033,"availability":"https://schema.org/OutOfStock",'
    '"url":"https://tcgmatch.cl/producto/catalogo/309398"}}</script>'
)


def test_ficha_tcgmatch_sin_stock():
    ficha = ficha_tcgmatch(FICHA_EKTHI, SET_NOMBRE)
    assert ficha["numero"] == "1" and ficha["nombre"] == "Ekthi, Contaminator Priest"
    # El precio está aun sin stock: es la referencia, no una oferta.
    assert ficha["precio_ref"] == 39033 and ficha["publicaciones"] == 0 and ficha["menor_precio"] is None


def test_ficha_tcgmatch_de_otro_set_se_ignora():
    assert ficha_tcgmatch(FICHA_EKTHI.replace("Mystery Booster Commander Edition", "Mystery Booster 2"),
                          SET_NOMBRE) is None


def test_listado_tcgmatch():
    datos = {"props": {"pageProps": {"singles": {"total": 80, "items": [
        {"id": 307409, "name": "Tolabow, Loch Rascal", "setName": SET_NOMBRE, "type": "card",
         "cardCode": "12", "lowestPrice": None, "marketPrice": 9306, "listingsCount": 0},
    ]}}}}
    texto = f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(datos)}</script>'
    total, fichas = listado_tcgmatch(texto)
    assert total == 80
    assert fichas == [{"id": 307409, "nombre": "Tolabow, Loch Rascal", "numero": "12",
                       "precio_ref": 9306, "menor_precio": None, "publicaciones": 0}]


def test_ids_por_sondear_completa_los_grupos():
    """El caso medido: 2 cartas adelantadas en 307409-307410 y el resto desde 309398."""
    vistos = [307409, 307410, 309398, 309405, 309473]
    ids = ids_por_sondear(vistos, total=80)
    assert 307411 not in ids and 309399 in ids and 309472 in ids
    assert not set(vistos) & set(ids)
    # 2 + 76 del rango no alcanzan 80: sigue hacia arriba con margen.
    assert 309475 in ids and max(ids) == 309473 + 2 + 10


def test_comparar_detecta_oferta_nueva_y_cambio_de_referencia():
    ref_antes = pd.DataFrame({"N": ["1"], "Carta": [EKTHI.nombre], "tcgmatch_Ref_CLP": [39033]})
    ref_ahora = pd.DataFrame({"N": ["1"], "Carta": [EKTHI.nombre], "tcgmatch_Ref_CLP": [38034]})
    vacia = pd.DataFrame(columns=["Fuente", "URL", "Titulo", "Del_Set"])
    ahora = pd.DataFrame({"Fuente": ["catlotus.cl"], "URL": [None], "Del_Set": [True],
                          "Titulo": ["Ekthi, Contaminator Priest [MBC] - Inglés NM No Foil"]})
    cambios = comparar(ref_antes, vacia, ref_ahora, ahora)
    assert len(cambios["nuevas"]) == 1 and len(cambios["idas"]) == 0
    assert round(cambios["mediana_cambio_pct"], 1) == -2.6


def test_nombres_fuentes_son_los_del_tablero():
    """Las tarjetas en espera tienen que llamarse como las líneas de avance, y el
    benchmark no se sondea."""
    nombres = nombres_fuentes(["https://www.catlotus.cl", "https://www.cardkingdom.com"])
    assert "catlotus.cl" in nombres and "afkstore.cl" in nombres and "chronomagic.cl" in nombres
    assert "tcgmatch.cl" in nombres and not any("cardkingdom" in n for n in nombres)
    assert nombres_fuentes(["https://www.catlotus.cl"], externas=False) == ["catlotus.cl"]


def test_sondeo_sin_meta_se_lee_igual(tmp_path):
    """Los primeros sondeos no guardaban el nombre del set ni los avisos."""
    assert leer_meta(tmp_path) == {"set_nombre": None, "avisos": []}



def test_afkstore_comparte_la_instancia_shopify_del_sistema(monkeypatch):
    """El límite de Shopify es de la plataforma (2026-11-07): afkstore tiene que
    compartir la pausa ante un 429 con las Shopify del sistema, o un bloqueo no
    la frena a ella ni ella a las otras."""
    import asyncio

    import src.sondeo_set as sondeo
    from src.extractors.shopify import ShopifyExtractor

    llamadas = []

    async def correr_falso(motores, nombres):
        llamadas.append(motores)
        return []

    async def tcgmatch_falso(cliente, set_nombre):
        return [], None

    async def zendicard_falso(cliente, cartas, set_code, set_nombre):
        return []

    monkeypatch.setattr(sondeo, "_correr_motores", correr_falso)
    monkeypatch.setattr(sondeo, "_tcgmatch", tcgmatch_falso)
    monkeypatch.setattr(sondeo, "_zendicard", zendicard_falso)

    asyncio.run(sondeo._sondear([CHAOS_WARP], ["https://www.paytowin.cl"], 800.0, SET, SET_NOMBRE, True))

    shopify = [m for motores in llamadas for m, urls in motores if isinstance(m, ShopifyExtractor)]
    urls = [u for motores in llamadas for m, us in motores if isinstance(m, ShopifyExtractor) for u in us]
    assert len({id(m) for m in shopify}) == 1
    assert "https://www.paytowin.cl" in urls and "https://www.afkstore.cl" in urls
