"""
Evolución: el ranking en el tiempo y la salud de las tiendas.

Contexto, no otro semáforo (Reglas #4): cada punto es el ranking de ese día con
los mismos parámetros que la portada (`src/analytics/historico.py`), así que la
curva termina en el número que muestra el carrito.
"""

from typing import List, Optional

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Query

from src.analytics import (
    CANASTA_CARTAS,
    DIAGNOSTICO_CAIDA,
    DIAGNOSTICO_EN_BAJA,
    TOLERANCIA_PREFERENCIA,
    UMBRAL_CONVENIENTE,
    UMBRAL_MOVIMIENTO,
    cobertura_por_dia,
    evaluar_salud,
    movimientos,
)
from src.analytics.dolar_efectivo import UMBRAL_COBERTURA, VENTANA_COBERTURA
from src.api.cache import CacheDatos
from src.api.dependencias import obtener_cache
from src.api.rutas.mercado import CODIGO_EVALUACION, _tasa_o_409
from src.api.serializar import registros, valor_json

router = APIRouter(prefix="/api", tags=["evolucion"])

# Cuántas cartas se grafican sin elegir: las de mejor Dólar Efectivo hoy.
CARTAS_POR_DEFECTO = 5

COLUMNAS_RESUMEN = {
    "Carta": "carta",
    "Mazo": "mazo",
    "Tipo": "tipo",
    "Tienda": "tienda",
    "Fecha": "fecha",
    "Vigente": "vigente",
    "Precio_Total_CLP": "precio_total",
    "Dolar_Efectivo": "dolar_efectivo",
    "Evaluacion": "evaluacion",
    "Min_Periodo": "minimo",
    "Fecha_Min": "fecha_minimo",
    "Tienda_Min": "tienda_minimo",
    "Mediana_Periodo": "mediana",
    "Max_Periodo": "maximo",
    "Vs_Minimo_Pct": "vs_minimo",
    "Variacion_Pct": "variacion_7d",
    "Dolar_Efectivo_Min": "mejor_dolar_efectivo",
    "Dias": "dias",
}

COLUMNAS_MOVIMIENTO = {
    "Carta": "carta",
    "Tipo_Movimiento": "tipo",
    "Tienda_Anterior": "tienda_anterior",
    "Tienda": "tienda",
    "Precio_Anterior": "precio_anterior",
    "Precio_Total_CLP": "precio_total",
    "Variacion_Pct": "variacion",
    "Dolar_Efectivo": "dolar_efectivo",
    "Evaluacion": "evaluacion",
    "URL_Oferta": "url",
}

COLUMNAS_PUNTO = {
    "Fecha": "fecha",
    "Tienda": "tienda",
    "Edicion": "edicion",
    "Idioma": "idioma",
    "Estado": "estado",
    "Acabado": "acabado",
    "Precio_CLP": "precio",
    "Precio_Total_CLP": "precio_total",
    "Precio_CK_CLP": "precio_ck_clp",
    "CK_USD": "ck_usd",
    "Dolar_Efectivo": "dolar_efectivo",
    "Evaluacion": "evaluacion",
    "Comparabilidad": "comparabilidad",
    "URL_Oferta": "url",
}


def _con_codigo(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty or "Evaluación" not in df.columns:
        return df
    return df.assign(Evaluacion=df["Evaluación"].map(CODIGO_EVALUACION))


def _dias(dias: int) -> Optional[int]:
    """0 es "toda la historia" (`None` para la analítica)."""
    return None if dias == 0 else dias


@router.get("/evolucion")
def evolucion(
    dias: int = Query(30, ge=0, le=3650),
    canasta: int = Query(CANASTA_CARTAS, ge=1, le=50),
    tolerancia: float = Query(TOLERANCIA_PREFERENCIA, ge=0, le=1),
    umbral: float = Query(UMBRAL_MOVIMIENTO, ge=0.01, le=1),
    cache: CacheDatos = Depends(obtener_cache),
) -> dict:
    """Movimientos desde el snapshot anterior y el resumen del período por carta."""
    tasa = _tasa_o_409(cache)
    ventana = _dias(dias)
    serie = cache.serie(ventana, tasa, canasta, tolerancia)
    if serie.empty:
        return {"fechas": [], "movimientos": [], "resumen": [], "por_defecto": [], "umbral": umbral,
                "umbral_conveniente": UMBRAL_CONVENIENTE}
    resumen = _con_codigo(cache.resumen(ventana, tasa, canasta, tolerancia))
    fechas = sorted(serie["Fecha"].unique())
    vigentes = resumen[resumen["Vigente"]].sort_values("Dolar_Efectivo", na_position="last")
    return {
        "fechas": [valor_json(f) for f in fechas],
        "movimientos": registros(_con_codigo(movimientos(serie, umbral=umbral)), COLUMNAS_MOVIMIENTO),
        "resumen": registros(resumen.sort_values(["Vs_Minimo_Pct", "Dolar_Efectivo"]), COLUMNAS_RESUMEN),
        "por_defecto": list(vigentes["Carta"].head(CARTAS_POR_DEFECTO)),
        "umbral": umbral,
        "umbral_conveniente": UMBRAL_CONVENIENTE,
    }


@router.get("/evolucion/series")
def series(
    carta: List[str] = Query(default_factory=list),
    dias: int = Query(30, ge=0, le=3650),
    canasta: int = Query(CANASTA_CARTAS, ge=1, le=50),
    tolerancia: float = Query(TOLERANCIA_PREFERENCIA, ge=0, le=1),
    cache: CacheDatos = Depends(obtener_cache),
) -> dict:
    """La curva diaria de cada carta pedida: costo real ganador, Card Kingdom y Dólar Efectivo."""
    tasa = _tasa_o_409(cache)
    serie = cache.serie(_dias(dias), tasa, canasta, tolerancia)
    if not carta:
        return {"series": {}}
    elegidas = _con_codigo(serie[serie["Carta"].isin(carta)].sort_values("Fecha")) if not serie.empty else serie
    salida = {}
    for nombre in carta:
        puntos = elegidas[elegidas["Carta"] == nombre] if not elegidas.empty else elegidas
        salida[nombre] = registros(puntos, COLUMNAS_PUNTO)
    return {"series": salida}


@router.get("/evolucion/cartas/{nombre}")
def detalle(
    nombre: str,
    dias: int = Query(30, ge=0, le=3650),
    canasta: int = Query(CANASTA_CARTAS, ge=1, le=50),
    tolerancia: float = Query(TOLERANCIA_PREFERENCIA, ge=0, le=1),
    cache: CacheDatos = Depends(obtener_cache),
) -> dict:
    tasa = _tasa_o_409(cache)
    ventana = _dias(dias)
    resumen = _con_codigo(cache.resumen(ventana, tasa, canasta, tolerancia))
    fila = resumen[resumen["Carta"] == nombre] if not resumen.empty else resumen
    if fila.empty:
        raise HTTPException(404, f"'{nombre}' no tiene historia en ese período.")
    serie = cache.serie(ventana, tasa, canasta, tolerancia)
    puntos = _con_codigo(serie[serie["Carta"] == nombre].sort_values("Fecha"))
    return {
        "resumen": registros(fila, COLUMNAS_RESUMEN)[0],
        "puntos": registros(puntos, COLUMNAS_PUNTO),
    }


@router.get("/salud")
def salud(dias: int = Query(30, ge=0, le=3650), cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """Cobertura de cada tienda en el tiempo: ver venir la que se está rompiendo (Reglas #2)."""
    cobertura = cache.cobertura(_dias(dias))
    if cobertura.empty:
        return {"tiendas": [], "por_dia": [], "umbral_cobertura": UMBRAL_COBERTURA}
    diagnostico = evaluar_salud(cobertura)
    ancho = cobertura_por_dia(cobertura)
    por_dia = [
        {"fecha": valor_json(fecha.date()), **{t: valor_json(v) for t, v in fila.items()}}
        for fecha, fila in ancho.iterrows()
    ]
    return {
        "tiendas": registros(diagnostico, {
            "Tienda": "tienda",
            "Ultima_Corrida": "ultima_corrida",
            "Cobertura_Actual": "cobertura_actual",
            "Mejor_Cobertura": "mejor_cobertura",
            "Mediana_Cobertura": "mediana_cobertura",
            "Referencia_Cobertura": "referencia_cobertura",
            "Margen": "margen",
            "Tendencia_Pct": "tendencia",
            "Corridas": "corridas",
            "Descartadas": "descartadas",
            "Diagnostico": "diagnostico",
        }),
        "por_dia": por_dia,
        "tiendas_grafico": list(ancho.columns),
        "umbral_cobertura": UMBRAL_COBERTURA,
        "ventana_cobertura": VENTANA_COBERTURA,
        "diagnosticos": {"caida": DIAGNOSTICO_CAIDA, "en_baja": DIAGNOSTICO_EN_BAJA},
    }
