"""
De DataFrame a JSON.

La analítica habla pandas y el front habla JSON: acá se hace la traducción una
sola vez, con las tres trampas que pandas deja en el camino:

* un NULL de la base llega como `NaN` (float), que `json` serializa como `NaN`
  —JSON inválido— y que para Python es verdadero;
* los enteros y flotantes de numpy no son serializables tal cual;
* las marcas de tiempo salen como `Timestamp`, y el front las quiere ISO 8601
  con su zona (las de la base son UTC con zona explícita).
"""

import math
from datetime import date, datetime
from typing import Any, Dict, Iterable, List, Mapping, Optional

import numpy as np
import pandas as pd


def valor_json(valor: Any) -> Any:
    """Un escalar de pandas/numpy convertido a algo que `json` acepte."""
    if valor is None or valor is pd.NaT:
        return None
    if isinstance(valor, (np.bool_, bool)):
        return bool(valor)
    if isinstance(valor, np.integer):
        return int(valor)
    if isinstance(valor, (np.floating, float)):
        flotante = float(valor)
        return None if math.isnan(flotante) or math.isinf(flotante) else flotante
    if isinstance(valor, pd.Timestamp):
        return valor.isoformat()
    if isinstance(valor, (datetime, date)):
        return valor.isoformat()
    try:
        if pd.isna(valor):
            return None
    except (TypeError, ValueError):
        pass
    return valor


def registros(
    df: pd.DataFrame, columnas: Mapping[str, str], extra: Optional[Iterable[str]] = None
) -> List[Dict[str, Any]]:
    """Filas del DataFrame como diccionarios, con las columnas renombradas.

    `columnas` va de la columna de pandas a la clave del JSON y fija también el
    orden. Una columna que el DataFrame no trae sale como `None`: el contrato
    con el front no depende de qué ramas de la analítica corrieron.
    """
    if df is None or df.empty:
        return []
    salida = []
    presentes = [c for c in columnas if c in df.columns]
    for fila in df[presentes].itertuples(index=False, name=None):
        valores = dict(zip(presentes, fila))
        salida.append({clave: valor_json(valores.get(col)) for col, clave in columnas.items()})
    if extra:
        for registro, (_, fila) in zip(salida, df.iterrows()):
            for col in extra:
                registro[col] = valor_json(fila.get(col))
    return salida
