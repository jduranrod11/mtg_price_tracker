"""
Reporte Diario de Oportunidades - Dólar Efectivo.

Script independiente que se ejecuta al final del pipeline (`main.py`) para
destacar el Top N de mejores oportunidades de compra del día: cartas cuyo
precio local (CLP) implica el tipo de cambio más conveniente frente al
benchmark de Card Kingdom (USD).

También puede ejecutarse de forma manual en cualquier momento:
    uv run reporte_oportunidades.py
"""
from datetime import datetime
from pathlib import Path
from typing import Optional

import pandas as pd
from sqlalchemy.engine import Engine

from src.db import SessionLocal, obtener_tasa_vigente
from src.db import engine as engine_default
from src.analytics import (
    CANASTA_CARTAS,
    cargar_precios_vigentes,
    calcular_benchmark_dolar_efectivo,
    solo_activas,
    top_oportunidades,
)
from src.utils.logger import get_logger

logger = get_logger(__name__)


def _formatear_clp(valor: float) -> str:
    return f"${int(round(valor)):,}".replace(',', '.')


def _formatear_enlace(url: Optional[str]) -> str:
    """Enlace Markdown a la oferta, o un guion si la tienda no publica ninguno.

    Sin esto el reporte decía a qué precio estaba la carta pero no dónde
    comprarla, y en el marketplace —donde cada fila es de un vendedor distinto—
    no había forma de reconstruir la publicación desde el nombre de la tienda.
    """
    return f"[comprar]({url})" if isinstance(url, str) and url else "-"


def _formatear_stock(stock) -> str:
    """Copias disponibles. Vacío cuando la tienda no publica la cantidad: es
    "no lo sabemos", que no es lo mismo que cero."""
    return str(int(stock)) if pd.notna(stock) else "-"


def _generar_markdown(df_top: pd.DataFrame, generado_en: datetime, tasa_ref: float) -> str:
    lineas = [
        "# 🏆 Reporte de Oportunidades del Día — Dólar Efectivo",
        "",
        f"Generado: {generado_en.strftime('%Y-%m-%d %H:%M:%S')}",
        f"Tasa de referencia CLP/USD utilizada: {tasa_ref}",
        "",
        "Ranking de las mejores oportunidades de compra: menor **Dólar Efectivo** "
        "implica que la carta se está pagando, en pesos, a un tipo de cambio más "
        "barato que el de referencia frente al benchmark de Card Kingdom.",
        "",
        f"El **Costo Real** suma la comisión de la tienda y su despacho repartido entre "
        f"{CANASTA_CARTAS} cartas por pedido; es la cifra sobre la que se calcula el indicador.",
        "",
        "El **CK (USD)** es el precio de Card Kingdom de la misma impresión —igual acabado "
        "e igual estado— que la copia local. La columna **Comparación** avisa cuando eso no "
        "se pudo cumplir del todo: el pricelist de Card Kingdom es solo en inglés.",
        "",
        "| # | Carta | Mazo / Generado por | Tienda | Edición | Precio Local | Costo Real | CK (USD) | Dólar Efectivo | Ahorro vs. Ref. | Evaluación | Comparación | Stock | Oferta |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]

    for rank, (_, row) in enumerate(df_top.iterrows(), start=1):
        ahorro_pct = (tasa_ref - row['Dolar_Efectivo']) / tasa_ref * 100
        # Un token no tiene mazo: en su lugar se dice qué cartas lo generan.
        grupo = row.get('Mazo') or row.get('Generado_Por') or '-'
        lineas.append(
            f"| {rank} | {row['Carta']} | {grupo} | {row['Tienda']} | "
            f"{row.get('Edicion') or '-'} | {_formatear_clp(row['Precio_CLP'])} | "
            f"{_formatear_clp(row['Precio_Total_CLP'])} | "
            f"${row['CK_USD']:.2f} | {_formatear_clp(row['Dolar_Efectivo'])} | "
            f"{ahorro_pct:+.1f}% | {row['Evaluación']} | {row.get('Comparabilidad') or '-'} | "
            f"{_formatear_stock(row.get('Stock'))} | {_formatear_enlace(row.get('URL_Oferta'))} |"
        )

    lineas.append("")
    return "\n".join(lineas)


def generar_reporte(
    engine: Engine = engine_default,
    top_n: int = 5,
    output_dir: str = "reportes",
) -> Optional[Path]:
    """Calcula el Top N de oportunidades del día y lo guarda como Markdown.

    Devuelve el path del reporte generado, o None si no había datos suficientes
    (ej. base de datos vacía o sin benchmark de Card Kingdom todavía).
    """
    logger.info(f"Generando reporte de oportunidades (Top {top_n})...")

    # Una carta desactivada ya se compró o ya no se busca: no se recomienda.
    df = solo_activas(cargar_precios_vigentes(engine))
    if df.empty:
        logger.warning("No hay precios vigentes en la base de datos. Se omite el reporte.")
        return None

    # La tasa contra la que se compara sale de `dim_tasa_cambio`, la misma que
    # usó el pipeline al convertir el benchmark de CK (CLAUDE.md #3).
    with SessionLocal() as session:
        tasa_ref = obtener_tasa_vigente(session)

    df_benchmark = calcular_benchmark_dolar_efectivo(df, tasa_ref=tasa_ref)
    if df_benchmark.empty:
        logger.warning("No hay precios locales para comparar contra el benchmark. Se omite el reporte.")
        return None

    df_top = top_oportunidades(df_benchmark, n=top_n)
    if df_top.empty:
        logger.warning("Ninguna carta tiene referencia de Card Kingdom válida hoy. Se omite el reporte.")
        return None

    generado_en = datetime.now()
    contenido = _generar_markdown(df_top, generado_en, tasa_ref)

    destino = Path(output_dir)
    destino.mkdir(parents=True, exist_ok=True)
    archivo_reporte = destino / f"oportunidades_{generado_en.strftime('%Y-%m-%d')}.md"
    archivo_reporte.write_text(contenido, encoding="utf-8")

    logger.info(f"Reporte generado: {archivo_reporte}")
    logger.info(f"--- TOP {len(df_top)} OPORTUNIDADES DEL DÍA ---")
    for rank, (_, row) in enumerate(df_top.iterrows(), start=1):
        logger.info(
            f"{rank}. {row['Carta']} [{row.get('Edicion') or '-'}] en {row['Tienda']}: "
            f"{_formatear_clp(row['Precio_CLP'])} (Dólar Efectivo: {_formatear_clp(row['Dolar_Efectivo'])} - {row['Evaluación']}) "
            f"{row.get('URL_Oferta') or ''}".rstrip()
        )

    return archivo_reporte


if __name__ == "__main__":
    generar_reporte()
