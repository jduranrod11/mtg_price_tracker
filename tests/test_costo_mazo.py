import pytest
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


def _oferta(carta: str, tienda: str, precio: float, elegible: bool = True) -> dict:
    return {"Carta": carta, "Tienda": tienda, "Precio_CLP": precio, "Acabado": "nonfoil", "Estado": "NM",
            "Idioma": "EN", "Elegible": elegible, "URL_Oferta": f"https://{tienda}/x", "Costo_Entrega": 0.0}


def test_si_ninguna_oferta_local_es_elegible_cae_a_card_kingdom() -> None:
    # Lo destapó revisor-reglas: el benchmark volvía vacío y sin columnas, y el detalle daba 500.
    snapshot = pd.DataFrame([_oferta("Damn", "tienda.cl", 1000.0, elegible=False),
                             _oferta("Damn", "cardkingdom.com", 800.0)])
    costo = costo_de_completar([{"carta_nombre": "Damn", "cantidad": 1, "scryfall_id": None, "acabado": "nonfoil"}],
                               snapshot, 800.0, INDICE)
    assert costo["cartas"][0]["origen_precio"] == "card_kingdom" and costo["local_clp"] == 0


def test_el_pedido_local_lleva_cada_copia_que_falta() -> None:
    # Relentless Rats no tiene límite de copias: 20 a $1.000 son $20.000, no $1.000 (Reglas #7).
    snapshot = pd.DataFrame([_oferta("Relentless Rats", "tienda.cl", 1000.0)])
    costo = costo_de_completar([{"carta_nombre": "Relentless Rats", "cantidad": 20, "scryfall_id": None, "acabado": "nonfoil"}],
                               snapshot, 900.0, None)
    [pedido] = costo["pedidos"]
    assert pedido["Cartas"] == 20 and costo["local_clp"] == round(pedido["Total_CLP"]) >= 20000


def test_cada_carta_dice_en_que_pedido_cae() -> None:
    """«Dónde comprarlo» (Fase 3) muestra las cartas de cada pedido: en el marketplace el pedido
    es el vendedor, con la misma clave que `resumen_carrito`."""
    snapshot = pd.DataFrame([
        _oferta("Damn", "tienda.cl", 1000.0),
        {**_oferta("Sol Ring", "https://marketplace.scry.cl", 900.0),
         "URL_Oferta": "https://marketplace.scry.cl/cartas-del-sur/sol-ring"},
    ])
    faltantes = [{"carta_nombre": n, "cantidad": 1, "scryfall_id": None, "acabado": "nonfoil"} for n in ("Damn", "Sol Ring")]
    costo = costo_de_completar(faltantes, snapshot, 900.0, None)
    pedidos = {p["Tienda"] for p in costo["pedidos"]}
    por_carta = {c["carta_nombre"]: c["pedido"] for c in costo["cartas"]}
    assert set(por_carta.values()) == pedidos
    assert por_carta["Damn"] == "tienda.cl" and "cartas-del-sur" in por_carta["Sol Ring"]
    # Las cartas de un pedido suman su subtotal: el envío va una sola vez, en el pedido.
    for pedido in costo["pedidos"]:
        suyas = [c["subtotal_clp"] for c in costo["cartas"] if c["pedido"] == pedido["Tienda"]]
        assert sum(suyas) == pytest.approx(pedido["Subtotal_CLP"])
