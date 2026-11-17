"""El valor de la colección a precio de Card Kingdom (F2b de `coleccion-mazos.md`), sin red.

`tests/fixtures/manabox/ck_pricelist.json` son las líneas reales de `ck_pricelist_cache.json`
(2026-11-15) de las impresiones del fixture de ManaBox, más dos Damn de otras ediciones
para el respaldo por nombre.
"""
import json
from pathlib import Path

from src.analytics import valor_coleccion as vc
from src.coleccion import leer_csv_manabox

FIXTURES = Path(__file__).parent / "fixtures" / "manabox"
INDICE = vc.indexar(json.loads((FIXTURES / "ck_pricelist.json").read_text(encoding="utf-8")))
COPIAS = leer_csv_manabox((FIXTURES / "coleccion.csv").read_text(encoding="utf-8")).copias


def _copia(nombre: str, acabado: str) -> dict:
    return next(c for c in COPIAS if c["carta_nombre"] == nombre and c["acabado"] == acabado)


def test_el_etched_no_se_confunde_con_el_foil_de_la_misma_impresion() -> None:
    # Damn MH2 Retro Frame: foil US$4,99 y Foil Etched US$3,99, los dos con is_foil "true".
    damn = _copia("Damn", "etched")
    assert damn["scryfall_id"].startswith("23b95b26")
    assert vc.precio_usd(INDICE, damn["scryfall_id"], "Damn", "etched", "NM") == (3.99, "impresion")
    assert vc.precio_usd(INDICE, damn["scryfall_id"], "Damn", "foil", "NM") == (4.99, "impresion")


def test_el_precio_es_el_del_estado_de_la_copia() -> None:
    assert vc.precio_usd(INDICE, _copia("Damn", "etched")["scryfall_id"], "Damn", "nonfoil", "NM") == (5.49, "impresion")
    assert vc.precio_usd(INDICE, _copia("Damn", "etched")["scryfall_id"], "Damn", "nonfoil", "LP") == (4.39, "impresion")


def test_sin_la_impresion_se_usa_la_mas_barata_del_mismo_nombre_y_acabado() -> None:
    # Una impresión que el pricelist no trae: entre las Damn no foil, la de MH2 normal a 3,49.
    assert vc.precio_usd(INDICE, "no-esta", "Damn", "nonfoil", "NM") == (3.49, "nombre")
    assert vc.precio_usd(INDICE, "no-esta", "No Existe", "nonfoil", "NM") == (None, None)


def test_una_carta_de_dos_caras_se_busca_tambien_por_su_primera_cara() -> None:
    # Card Kingdom la llama "Zanarkand, Ancient Metropolis", sin la segunda cara.
    usd, origen = vc.precio_usd(INDICE, "no-esta", "Zanarkand, Ancient Metropolis // Lasting Fayth", "nonfoil", "NM")
    assert (usd, origen) == (0.49, "nombre")


def test_valorizar_multiplica_por_cantidad_y_tasa_y_un_proxy_no_vale() -> None:
    amalgam = _copia("Drownyard Amalgam", "foil")  # 3 copias en español, US$0,49 NM foil
    [valorizada] = vc.valorizar([amalgam], INDICE, 950.0)
    assert valorizada["valor_clp"] == round(0.49 * 3 * 950)
    [proxy] = vc.valorizar([{**amalgam, "proxy": True}], INDICE, 950.0)
    assert proxy["valor_clp"] is None and proxy["origen_precio"] is None


def test_toda_la_coleccion_del_fixture_tiene_precio_exacto() -> None:
    # Medido con la colección completa del usuario: 588 de 589 filas con impresión exacta.
    valorizadas = vc.valorizar(COPIAS, INDICE, 950.0)
    assert [c["origen_precio"] for c in valorizadas] == ["impresion"] * len(COPIAS)


def test_sin_pricelist_no_hay_indice(tmp_path: Path) -> None:
    assert vc.cargar_indice(tmp_path / "no-esta.json") is None
    ruta = tmp_path / "pricelist.json"
    ruta.write_text((FIXTURES / "ck_pricelist.json").read_text(encoding="utf-8"), encoding="utf-8")
    assert vc.cargar_indice(ruta).fecha == "2026-11-15 07:06:07"


def test_un_proxy_no_cuenta_ni_como_valor_ni_como_sin_precio() -> None:
    amalgam = _copia("Drownyard Amalgam", "foil")
    valorizadas = vc.valorizar([amalgam, {**amalgam, "proxy": True}], INDICE, 950.0)
    assert vc.resumir(valorizadas) == {"valor_clp": round(0.49 * 3 * 950), "copias_sin_precio": 0}


def test_un_pricelist_ilegible_es_sin_pricelist(tmp_path: Path) -> None:
    # Como el extractor: un caché a medio escribir no tumba la página de la colección.
    ruta = tmp_path / "pricelist.json"
    ruta.write_text('{"meta": {}, "data": [', encoding="utf-8")
    assert vc.cargar_indice(ruta) is None


def test_lo_no_legal_en_torneo_no_es_el_precio_por_nombre() -> None:
    """Chrome Mox de World Championships (US$59,99, "Not Tournament Legal") era el más barato por
    nombre; el de Mirrodin vale US$199,99. Recorte real del pricelist (2026-11-17)."""
    import json as _json
    from pathlib import Path as _Path

    from src.analytics.valor_coleccion import indexar
    from src.extractors.cardkingdom import CardKingdomExtractor, no_legal_en_torneo

    datos = _json.loads((_Path(__file__).parent / "fixtures" / "cardkingdom" / "chrome_mox.json").read_text(encoding="utf-8"))
    wc = next(i for i in datos["data"] if i["edition"] == "World Championships")
    assert no_legal_en_torneo(wc) and not any(no_legal_en_torneo(i) for i in datos["data"] if i is not wc)
    indice = indexar(datos)
    assert indice.por_nombre[("chrome mox", "nonfoil")] == 199.99
    assert (wc["scryfall_id"], "nonfoil") in indice.por_impresion   # la copia exacta conserva su precio
    extractor = CardKingdomExtractor.__new__(CardKingdomExtractor)
    extractor._normalizar_nombre = lambda s: s.lower()
    extractor._indexar_datos(datos)
    assert [i["edition"] for i in extractor.ck_data_index["chrome mox"]] == ["Mirrodin"]
