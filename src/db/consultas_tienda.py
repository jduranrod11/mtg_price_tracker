"""
Memoria de la búsqueda puntual por carta y tienda (`cache_consulta_tienda`).

Solo lectura y escritura de filas: cuándo una fila sirve y qué se guarda lo decide
`src/busqueda.py` (`extraer_con_cache`), que es donde vive la lógica de la búsqueda.
"""

import json
from datetime import datetime, timezone
from typing import Dict, Iterable, List, Tuple

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .models import ConsultaTienda


def _con_zona(marca: datetime) -> datetime:
    """SQLite devuelve la marca sin zona aunque se haya guardado en UTC."""
    return marca if marca.tzinfo is not None else marca.replace(tzinfo=timezone.utc)


def consultas_vigentes(
    session: Session, carta_nombre: str, consultas: List[str], tiendas: Iterable[str], desde: datetime,
) -> Dict[str, Tuple[datetime, List[dict]]]:
    """Por tienda (URL normalizada): cuándo se consultó y qué trajo, si es de `desde` en adelante
    y se le preguntó con los mismos nombres."""
    filas = session.execute(
        select(ConsultaTienda).where(
            ConsultaTienda.carta_nombre == carta_nombre,
            ConsultaTienda.tienda_url.in_(list(tiendas)),
        )
    ).scalars()
    vigentes = {}
    for fila in filas:
        consultada = _con_zona(fila.consultada_utc)
        if consultada >= desde and json.loads(fila.consultas) == list(consultas):
            vigentes[fila.tienda_url] = (consultada, json.loads(fila.registros_json))
    return vigentes


def guardar_consultas(
    session: Session, carta_nombre: str, consultas: List[str], por_tienda: Dict[str, List[dict]],
    consultada: datetime, purgar_antes: datetime,
) -> None:
    """Reemplaza la fila de cada tienda y borra las que ya no sirven a nadie."""
    for tienda_url, registros in por_tienda.items():
        session.merge(ConsultaTienda(
            carta_nombre=carta_nombre, tienda_url=tienda_url,
            consultas=json.dumps(list(consultas), ensure_ascii=False),
            registros_json=json.dumps(registros, ensure_ascii=False, default=str),
            consultada_utc=consultada,
        ))
    session.execute(delete(ConsultaTienda).where(ConsultaTienda.consultada_utc < purgar_antes))
    session.commit()
