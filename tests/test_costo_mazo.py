"""El costo de completar un mazo (F3 de `coleccion-mazos.md`): lo local sale del carrito
(se prueba por la API, `test_api_mazos.py`); acá, el respaldo de Card Kingdom × tasa con
las líneas reales del pricelist de la F2b."""
import json
from pathlib import Path

import pandas as pd

from src.analytics import valor_coleccion as vc
from src.analytics.costo_mazo import costo_de_completar

INDICE = vc.indexar(json.loads((Path(__file__).parent / "fixtures" / "manabox" / "ck_pricelist.json").read_text(encoding="utf-8")))


def test_sin_oferta_local_usa_card_kingdom_por_tasa_y_lo_marca() -> None:
    faltantes = [
        {"carta_nombre": "Damn", "cantidad": 1, "scryfall_id": None, "acabado": "nonfoil"},
        {"carta_nombre": "No Existe", "cantidad": 1, "scryfall_id": None, "acabado": "nonfoil"},
    ]
    costo = costo_de_completar(faltantes, pd.DataFrame(), 800.0, INDICE)
    damn, nada = costo["cartas"]
    # Sin la impresión, la Damn no foil más barata del pricelist: US$3,49.
    assert (damn["origen_precio"], damn["precio_clp"]) == ("card_kingdom", round(3.49 * 800))
    assert (nada["origen_precio"], nada["precio_clp"]) == ("sin_precio", None)
    assert costo["local_clp"] == 0 and costo["total_clp"] == costo["referencia_clp"] == round(3.49 * 800)


def test_sin_tasa_no_hay_precio() -> None:
    costo = costo_de_completar([{"carta_nombre": "Damn", "cantidad": 1, "scryfall_id": None, "acabado": "nonfoil"}],
                               pd.DataFrame(), None, INDICE)
    assert costo["total_clp"] == 0 and costo["cartas"][0]["origen_precio"] == "sin_precio"
