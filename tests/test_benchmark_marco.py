"""El benchmark por marco (Reglas #4, autorizado por el usuario el 2026-12-07).

Lo destapó un amigo en *Buscar carta*: una Icetill Explorer Showcase foil salía con un Dólar
Efectivo de sobreprecio porque se medía contra la normal foil de Card Kingdom (US$34,99), cuando
la Japan Showcase foil vale US$149,99 ahí mismo. Las publicaciones de Card Kingdom son las reales
del pricelist de ese día (`tests/fixtures/benchmark_marco/ck_icetill.json`).
"""
import asyncio
import json
from pathlib import Path

import pandas as pd

from src.analytics.dolar_efectivo import calcular_benchmark_dolar_efectivo
from src.extractors.cardkingdom import CardKingdomExtractor
from src.utils.parsers import marco_de, marcos_en_texto, parsear_atributos_carta

FIXTURE = Path(__file__).parent / "fixtures" / "benchmark_marco" / "ck_icetill.json"
TASA = 1000.0


def _ofertas_ck() -> list:
    extractor = CardKingdomExtractor(delay_entre_peticiones=0, tasa_usd_clp=TASA)
    extractor._indexar_datos(json.loads(FIXTURE.read_text(encoding="utf-8")))
    return asyncio.run(extractor._fetch_single_card(None, "https://www.cardkingdom.com", "Icetill Explorer"))


def test_card_kingdom_declara_el_marco_sin_leer_la_variation_entera() -> None:
    atributos = [parsear_atributos_carta(o["titulo_tienda"]) for o in _ofertas_ck()]
    showcase = [a for a in atributos if marco_de(a["variantes"]) == "Showcase"]
    # Las dos Japan Showcase foil (la normal y la Fracture), en NM y LP; y ninguna leída como japonesa.
    assert len(showcase) == 4 and {a["acabado"] for a in showcase} == {"Foil"}
    assert all(a["idioma"] == "EN" for a in atributos)
    assert sum(marco_de(a["variantes"]) == "Extended Art" for a in atributos) == 4
    assert marcos_en_texto("Foil Etched Retro Frame") == ["Retro"] and marcos_en_texto("Promo Pack") == []


def _fila(tienda: str, precio: float, variantes: str, acabado: str = "Foil", estado: str = "NM") -> dict:
    return {"Carta": "Icetill Explorer", "Mazo": "Mazo", "Tienda": tienda, "Edicion": "EOE", "Acabado": acabado,
            "Idioma": "EN", "Estado": estado, "Variantes": variantes, "Precio_CLP": precio, "Comision_Pct": 0.0,
            "Costo_Entrega": 0.0, "Entrega_Gratis_Desde": None}


def _ck() -> list:
    filas = []
    for o in _ofertas_ck():
        a = parsear_atributos_carta(o["titulo_tienda"])
        filas.append(_fila("cardkingdom.com", o["precio_clp"], a["variantes"], a["acabado"], a["estado"]))
    return filas


def _medir(local: dict) -> pd.Series:
    return calcular_benchmark_dolar_efectivo(pd.DataFrame([local, *_ck()]), tasa_ref=TASA).iloc[0]


def test_una_showcase_se_mide_contra_la_showcase() -> None:
    medida = _medir(_fila("paytowin.cl", 150_000, "Showcase"))
    assert medida["CK_USD"] == 149.99 and medida["Comparabilidad"] == "exacta"
    assert round(medida["Dolar_Efectivo"]) == 1000


def test_sin_marco_declarado_se_mide_como_siempre() -> None:
    assert _medir(_fila("paytowin.cl", 40_000, "Normal"))["CK_USD"] == 34.99


def test_un_marco_que_card_kingdom_no_tiene_se_mide_como_siempre_y_lo_declara() -> None:
    """La primera versión la dejaba sin referencia: `revisor-reglas` midió 5 ganadoras que salían del
    ranking porque Card Kingdom tiene la carta pero no escribe el marco."""
    medida = _medir(_fila("paytowin.cl", 60_000, "Borderless"))
    assert medida["CK_USD"] == 34.99 and medida["Comparabilidad"] == "sin marco equivalente"


def test_mox_diamond_retro_de_stronghold_no_pierde_su_referencia() -> None:
    # magic4ever la publica "Retro" (es el marco antiguo de Stronghold); Card Kingdom, Stronghold a secas.
    ck = {"Carta": "Mox Diamond", "Mazo": "Mazo", "Tienda": "cardkingdom.com", "Edicion": "Stronghold",
          "Acabado": "Normal", "Idioma": "EN", "Estado": "NM", "Variantes": "Normal", "Precio_CLP": 1_599_990.0,
          "Comision_Pct": 0.0, "Costo_Entrega": 0.0, "Entrega_Gratis_Desde": None}
    local = {**ck, "Tienda": "magic4ever.cl", "Edicion": "STH", "Variantes": "Retro", "Precio_CLP": 1_253_000.0}
    medida = calcular_benchmark_dolar_efectivo(pd.DataFrame([local, ck]), tasa_ref=TASA).iloc[0]
    assert medida["CK_USD"] == 1599.99 and medida["Comparabilidad"] == "sin marco equivalente"


def test_el_marco_compuesto_y_retro_como_palabra() -> None:
    assert marco_de("Promo, Borderless, Showcase") == "Borderless + Showcase"
    assert parsear_atributos_carta("Retrofitter Foundry [Mirrodin Besieged] - EN NM")["variantes"] == "Normal"
    assert parsear_atributos_carta("Damn [Modern Horizons 2] - EN NM Foil Retro")["variantes"] == "Retro"


def test_el_marco_tambien_manda_en_el_respaldo() -> None:
    # Una Showcase no foil: Card Kingdom solo la tiene foil. El respaldo es otra Showcase, no la normal.
    medida = _medir(_fila("paytowin.cl", 120_000, "Showcase", acabado="Normal"))
    assert medida["CK_USD"] == 119.99 and medida["Comparabilidad"] == "sin impresión equivalente"
