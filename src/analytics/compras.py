"""Estadísticas de las compras registradas (`compras.md`, 2026-11-21).

Suma lo que guardó cada compra el día que se hizo (no lo recalcula con los precios de hoy):
cuánto se gastó, cuánto habría costado en Card Kingdom a la tasa de ese día, el ahorro y el
Dólar Efectivo de lo pagado, por persona, por tienda y por mes. El Dólar Efectivo de un grupo es
lo pagado sobre los dólares de valor de mercado del grupo (`dolar_efectivo_de`), no el promedio
de los de cada compra: una carta de US$0,25 no pesa lo mismo que una de US$40.
"""
from collections import defaultdict
from datetime import datetime
from typing import Callable, Dict, Iterable, List, Optional

from src.analytics.dolar_efectivo import dolar_efectivo_de


def _metricas(compras: List[dict]) -> dict:
    gastado = sum(c["pagado"] * c["cantidad"] for c in compras)
    con_ref = [c for c in compras if c.get("ck_usd")]
    pagado_con_ref = sum(c["pagado"] * c["cantidad"] for c in con_ref)
    valor_ck = sum((c.get("precio_ck_clp") or 0.0) * c["cantidad"] for c in con_ref)
    dolares = sum(c["ck_usd"] * c["cantidad"] for c in con_ref)
    return {
        "compras": len(compras),
        "cartas": sum(c["cantidad"] for c in compras),
        "gastado": gastado,
        # Solo sobre las que tenían referencia: sin ella no se sabe cuánto habría costado.
        "valor_ck": valor_ck,
        "ahorro": valor_ck - pagado_con_ref,
        "sin_referencia": len(compras) - len(con_ref),
        "dolar_efectivo": dolar_efectivo_de(pagado_con_ref, dolares) if dolares else None,
    }


def _por(compras: List[dict], clave: Callable[[dict], str]) -> List[dict]:
    grupos: Dict[str, List[dict]] = defaultdict(list)
    for c in compras:
        grupos[clave(c)].append(c)
    return [{"clave": k, **_metricas(v)} for k, v in grupos.items()]


def mes_local(comprada: str) -> str:
    """`YYYY-MM` de una compra en la hora del equipo: una del 31 a las 22:00 de Chile es de ese
    mes, aunque en UTC ya sea el siguiente (las marcas se guardan en UTC, Base de datos)."""
    return datetime.fromisoformat(str(comprada)).astimezone().strftime("%Y-%m")


def resumen(compras: Iterable[dict]) -> dict:
    """`{totales, por_persona, por_tienda, por_mes}` de las compras vigentes (las anuladas no
    cuentan). Cada compra trae `persona`, `tienda`, `comprada` (ISO con zona), `cantidad`, `pagado`,
    `precio_ck_clp` y `ck_usd`. Las tiendas, de más gasto a menos; los meses (en hora local), del
    más reciente. El marketplace cuenta como una tienda: "dónde compro mejor" es una pregunta por
    tienda, aunque cada vendedor sea su propio pedido (Reglas #7)."""
    vigentes = [c for c in compras if not c.get("anulada")]
    por_tienda = sorted(_por(vigentes, lambda c: c["tienda"]), key=lambda g: -g["gastado"])
    por_mes = sorted(_por(vigentes, lambda c: mes_local(c["comprada"])), key=lambda g: g["clave"], reverse=True)
    por_persona = sorted(_por(vigentes, lambda c: c["persona"]), key=lambda g: -g["gastado"])
    return {"totales": _metricas(vigentes), "por_persona": por_persona, "por_tienda": por_tienda, "por_mes": por_mes}


def mejor_tienda(por_tienda: List[dict], minimo_compras: int = 3) -> Optional[str]:
    """La tienda donde se compra más barato contra el mercado (menor Dólar Efectivo), entre las
    que tienen al menos `minimo_compras`: con una sola compra el número es anécdota."""
    candidatas = [g for g in por_tienda if g["compras"] >= minimo_compras and g["dolar_efectivo"] is not None]
    return min(candidatas, key=lambda g: g["dolar_efectivo"])["clave"] if candidatas else None
