"""Cuánto cuesta completar un mazo (F3 de `coleccion-mazos.md`).

Decisión del usuario (2026-11-15): **el mejor precio local vigente** y, para lo que no
tiene oferta en Chile, **Card Kingdom × tasa como referencia marcada**. Una cifra
completa que dice cuánto es real y cuánto estimado.

Lo local no se recalcula acá (Reglas #4): las cartas que faltan pasan por las mismas
funciones que arman el carrito, `calcular_benchmark_dolar_efectivo` (la oferta que gana
cada carta, con preferencia y tolerancia) y `resumen_carrito` (lo que cuestan los
pedidos de verdad, con la entrega una vez por pedido y cada copia que falte). Este módulo solo filtra el
snapshot a las cartas que faltan y suma la referencia de Card Kingdom de las demás.
"""
from collections import Counter
from typing import Dict, List, Optional

import pandas as pd

from src.analytics.dolar_efectivo import (
    CANASTA_CARTAS,
    TOLERANCIA_PREFERENCIA,
    calcular_benchmark_dolar_efectivo,
    resumen_carrito,
    unidad_de_pedido,
)
from src.analytics.valor_coleccion import IndiceCK, precio_usd


def _subtotal(oferta: dict) -> float:
    """Lo que la oferta suma al subtotal de su pedido, como `resumen_carrito`."""
    def numero(clave: str) -> float:
        valor = oferta.get(clave)
        return 0.0 if valor is None or valor != valor else float(valor)
    return numero("Precio_CLP") - numero("Descuento_CLP") + numero("Comision_CLP")


def costo_de_completar(
    faltantes: List[dict],
    snapshot: pd.DataFrame,
    tasa: Optional[float],
    indice: Optional[IndiceCK],
    canasta: int = CANASTA_CARTAS,
    tolerancia: float = TOLERANCIA_PREFERENCIA,
) -> Dict:
    """El costo de las cartas que faltan. Cada faltante: `carta_nombre`, `cantidad`,
    `scryfall_id` y `acabado` (la impresión del mazo, para la referencia de Card Kingdom).

    Devuelve `local_clp` (los pedidos reales, con entrega), `referencia_clp` (Card Kingdom
    × tasa de lo que no tiene oferta local), `total_clp` (la suma), `pedidos` y, por carta,
    de dónde salió su precio (`local`, `card_kingdom` o `sin_precio`).
    """
    # Las copias que faltan por carta: el mazo puede pedir varias (Relentless Rats) o la
    # misma carta en dos impresiones, y el pedido local las compra todas.
    copias = Counter()
    for f in faltantes:
        copias[f["carta_nombre"]] += f["cantidad"]
    nombres = set(copias)
    bench = pd.DataFrame()
    if tasa and not snapshot.empty and nombres:
        locales = snapshot[snapshot["Carta"].isin(nombres)
                           & ~snapshot["Tienda"].str.contains("cardkingdom", case=False)]
        # Card Kingdom va en el snapshot como benchmark; acá cuenta solo lo que se compra en Chile.
        con_ck = snapshot[snapshot["Carta"].isin(nombres)]
        if not locales.empty:
            # Si ninguna oferta local es elegible (rechazada a mano, otra impresión del token),
            # vuelve vacío y sin columnas: esas cartas caen a la referencia de Card Kingdom.
            bench = calcular_benchmark_dolar_efectivo(con_ck, tasa_ref=tasa, canasta=canasta, tolerancia=tolerancia)
    ganadoras = {}
    pedido_de: Dict[str, str] = {}
    pedidos: List[dict] = []
    local_clp = 0.0
    if not bench.empty:
        ganadoras = {fila["Carta"]: fila for fila in bench.to_dict("records")}
        # El pedido de cada carta, con la misma clave que `resumen_carrito` (en el marketplace,
        # el vendedor): «Dónde comprarlo» muestra las cartas de cada pedido (Fase 3, 2026-12-08).
        pedido_de = dict(zip(bench["Carta"], unidad_de_pedido(bench)))
        # Reglas #7: el pedido lleva cada copia, y el umbral de envío gratis ve ese subtotal.
        pedido = bench.loc[bench.index.repeat(bench["Carta"].map(copias).fillna(1).astype(int))].reset_index(drop=True)
        resumen = resumen_carrito(pedido)
        total = resumen[resumen["Tienda"] == "TOTAL"]
        local_clp = float(total["Total_CLP"].iloc[0]) if not total.empty else 0.0
        pedidos = resumen[resumen["Tienda"] != "TOTAL"].to_dict("records")

    cartas = []
    referencia_clp = 0.0
    for faltante in faltantes:
        nombre = faltante["carta_nombre"]
        ganadora = ganadoras.get(nombre)
        if ganadora is not None:
            cartas.append({**faltante, "origen_precio": "local", "tienda": ganadora["Tienda"],
                           "pedido": pedido_de.get(nombre, ganadora["Tienda"]),
                           "precio_clp": float(ganadora["Precio_Total_CLP"]),
                           # Su parte del subtotal del pedido, sin el envío prorrateado: la tarjeta
                           # del pedido ya suma el envío una vez (Reglas #7, el carrito no prorratea).
                           "subtotal_clp": _subtotal(ganadora)})
            continue
        usd, _ = (precio_usd(indice, faltante.get("scryfall_id") or "", nombre, faltante.get("acabado") or "nonfoil", "NM")
                  if indice is not None and tasa else (None, None))
        if usd is not None:
            precio = round(usd * tasa)
            referencia_clp += precio * faltante["cantidad"]
            cartas.append({**faltante, "origen_precio": "card_kingdom", "tienda": None, "precio_clp": precio})
        else:
            cartas.append({**faltante, "origen_precio": "sin_precio", "tienda": None, "precio_clp": None})
    return {
        "local_clp": round(local_clp),
        "referencia_clp": round(referencia_clp),
        "total_clp": round(local_clp + referencia_clp),
        "pedidos": pedidos,
        "cartas": cartas,
    }
