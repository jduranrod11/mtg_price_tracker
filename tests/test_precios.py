"""Normalización de precios a CLP reales.

La escala la declara cada API, nunca se infiere del valor: la heurística anterior
("divide por 100 si es >1.000 y múltiplo de 100") convertía un precio real de
$25.000 en $250 apenas una tienda cotizara en cifras redondas.
"""
import pytest
from src.extractors.base import BaseExtractor


@pytest.mark.parametrize("precio_api, unidad_menor, esperado", [
    # Shopify `.js`: siempre centésimas
    (2499000, 2, 24990.0),
    (3950000, 2, 39500.0),
    (898600, 2, 8986.0),
    (2500000, 2, 25000.0),
    # WooCommerce en CLP: currency_minor_unit = 0
    ("2690", 0, 2690.0),
    ("24990", 0, 24990.0),
    ("25000", 0, 25000.0),   # Antes se guardaba como $250
    ("1500", 0, 1500.0),     # Antes se guardaba como $15
])
def test_la_escala_viene_de_la_api_no_del_valor(precio_api, unidad_menor, esperado):
    assert BaseExtractor._normalizar_precio_clp(precio_api, unidad_menor) == esperado


def test_shopify_es_el_caso_por_defecto():
    assert BaseExtractor._normalizar_precio_clp(2499000) == 24990.0


# --- Benchmark de Card Kingdom por condición --------------------------------

def _item_ck(nm="10.00", ex="8.00", foil="false"):
    return {
        "name": "Sol Ring", "edition": "Commander 2019", "is_foil": foil,
        "price_retail": nm, "qty_retail": 7, "url": "mtg/commander-2019/sol-ring",
        "condition_values": {"nm_price": nm, "nm_qty": 2, "ex_price": ex, "ex_qty": 5},
    }


def _extraer_ck(item):
    import asyncio

    from src.extractors.cardkingdom import CardKingdomExtractor

    extractor = CardKingdomExtractor(delay_entre_peticiones=0, tasa_usd_clp=800.0)
    extractor._indexar_datos({"data": [item]})
    return asyncio.run(
        extractor._fetch_single_card(None, "https://www.cardkingdom.com", "Sol Ring")
    )


def test_card_kingdom_carga_una_fila_por_condicion():
    """Sin la fila LP, una copia local gastada no tenía contra qué compararse y
    se medía contra el precio NM: su Dólar Efectivo salía artificialmente bajo."""
    filas = _extraer_ck(_item_ck())

    assert len(filas) == 2
    nm = next(f for f in filas if " NM " in f["titulo_tienda"])
    lp = next(f for f in filas if " LP " in f["titulo_tienda"])
    assert nm["precio_clp"] == 8000.0   # 10.00 USD
    assert lp["precio_clp"] == 6400.0   # 8.00 USD


def test_cada_condicion_lleva_su_propia_cantidad():
    """`qty_retail` es el total; lo que importa por fila es el stock de esa
    condición."""
    filas = _extraer_ck(_item_ck())

    assert next(f for f in filas if " NM " in f["titulo_tienda"])["stock"] == 2
    assert next(f for f in filas if " LP " in f["titulo_tienda"])["stock"] == 5


def test_una_condicion_sin_precio_no_genera_fila():
    """Card Kingdom deja el precio en blanco cuando no cotiza esa condición."""
    filas = _extraer_ck(_item_ck(ex="0.00"))

    assert [f for f in filas if " LP " in f["titulo_tienda"]] == []
    assert len(filas) == 1


def test_el_precio_nm_cae_a_price_retail_si_falta_la_condicion():
    """`price_retail` es el campo que existía antes de leer las condiciones: se
    mantiene como respaldo para las impresiones que no las traen completas."""
    item = _item_ck()
    item["condition_values"] = {"ex_price": "8.00", "ex_qty": 5}

    filas = _extraer_ck(item)
    nm = next(f for f in filas if " NM " in f["titulo_tienda"])
    assert nm["precio_clp"] == 8000.0


def test_el_acabado_viaja_en_el_titulo_de_cada_condicion():
    """El emparejamiento del benchmark es por acabado y estado: los dos tienen
    que sobrevivir al parseo del título."""
    from src.utils.parsers import parsear_atributos_carta

    filas = _extraer_ck(_item_ck(foil="true"))
    atributos = [parsear_atributos_carta(f["titulo_tienda"]) for f in filas]

    assert {a["acabado"] for a in atributos} == {"Foil"}
    assert {a["estado"] for a in atributos} == {"NM", "LP"}


# --- Caché de Card Kingdom (Regla de Negocio #1) ----------------------------

def _extractor_con_cache(tmp_path, contenido, antiguedad_horas):
    import json
    import os
    import time

    from src.extractors.cardkingdom import CardKingdomExtractor

    archivo = tmp_path / "ck_pricelist_cache.json"
    archivo.write_text(json.dumps(contenido), encoding="utf-8")
    viejo = time.time() - antiguedad_horas * 3600
    os.utime(archivo, (viejo, viejo))

    extractor = CardKingdomExtractor(delay_entre_peticiones=0, tasa_usd_clp=800.0)
    extractor.cache_file = str(archivo)
    return extractor


def test_un_cache_reciente_no_sale_a_la_red(tmp_path, monkeypatch):
    import asyncio

    extractor = _extractor_con_cache(tmp_path, {"data": [_item_ck()]}, antiguedad_horas=2)

    def no_deberia_descargar(*args, **kwargs):
        raise AssertionError("con caché fresco no debe consultarse la API")

    monkeypatch.setattr(
        "src.extractors.cardkingdom.CardKingdomExtractor._descargar_pricelist",
        no_deberia_descargar,
    )
    asyncio.run(extractor._descargar_base_datos())

    assert len(extractor.ck_data_index) == 1


def test_un_cache_viejo_se_usa_igual_si_la_descarga_falla(tmp_path, monkeypatch):
    """El 403 de Card Kingdom es frecuente. Un caché de ayer es mucho mejor que
    ninguno: sin esto se descartaba un pricelist perfectamente utilizable y el
    día entero quedaba en "⚪ Sin Ref."."""
    import asyncio

    from src.extractors import cardkingdom

    extractor = _extractor_con_cache(tmp_path, {"data": [_item_ck()]}, antiguedad_horas=30)

    def falla(*args, **kwargs):
        raise RuntimeError("403 Forbidden")

    monkeypatch.setattr(
        "src.extractors.cardkingdom.leer_pase",
        lambda *a, **k: cardkingdom.PaseCloudflare("cookie", "ua"),
    )
    monkeypatch.setattr(
        "src.extractors.cardkingdom.CardKingdomExtractor._descargar_pricelist", falla
    )
    asyncio.run(extractor._descargar_base_datos())

    assert len(extractor.ck_data_index) == 1


def test_sin_indice_la_corrida_aborta_ruidosamente(tmp_path, monkeypatch):
    """Regla de Negocio #1: nunca escribir un día entero sin benchmark con el
    run marcado como exitoso."""
    import asyncio

    from src.extractors import cardkingdom
    from src.extractors.cardkingdom import BenchmarkNoDisponible

    extractor = _extractor_con_cache(tmp_path, {"data": []}, antiguedad_horas=30)

    def falla(*args, **kwargs):
        raise RuntimeError("403 Forbidden")

    monkeypatch.setattr(
        "src.extractors.cardkingdom.leer_pase",
        lambda *a, **k: cardkingdom.PaseCloudflare("cookie", "ua"),
    )
    monkeypatch.setattr(
        "src.extractors.cardkingdom.CardKingdomExtractor._descargar_pricelist", falla
    )

    with pytest.raises(BenchmarkNoDisponible):
        asyncio.run(
            extractor.extraer_precios_batch(["https://www.cardkingdom.com"], ["Sol Ring"])
        )
