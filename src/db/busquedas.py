"""
Historial de búsquedas puntuales (`fact_busqueda`).

Solo lectura y escritura de filas: qué se guarda y cómo se vuelve a medir lo
decide `src/busqueda.py` (`registrar_busqueda`, `restaurar_busqueda`), que es
donde vive la lógica de la búsqueda.
"""

from typing import Any, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Busqueda

# Cuántas filas devuelve el historial si nadie pide otra cosa.
LIMITE_HISTORIAL = 50


def guardar_busqueda(session: Session, **campos: Any) -> Busqueda:
    """Inserta (o reemplaza, si ya existía ese id) una búsqueda terminada."""
    fila = session.get(Busqueda, campos["id"])
    if fila is None:
        fila = Busqueda(**campos)
        session.add(fila)
    else:
        for clave, valor in campos.items():
            setattr(fila, clave, valor)
    session.commit()
    return fila


def obtener_busqueda(session: Session, id_busqueda: str) -> Optional[Busqueda]:
    return session.get(Busqueda, id_busqueda)


def listar_busquedas(
    session: Session,
    limite: int = LIMITE_HISTORIAL,
    carta_nombre: Optional[str] = None,
    set_code: Optional[str] = None,
    numero: Optional[str] = None,
    misma_impresion: bool = False,
) -> List[Busqueda]:
    """Las búsquedas más recientes primero.

    Con `misma_impresion` filtra por la carta **y** la impresión pedida (con
    `set_code`/`numero` None = "cualquier impresión"): es lo que se compara
    entre sí, porque "Dwight Schrute" y "cualquier Heliod" no son la misma
    pregunta aunque compartan nombre de Oracle.
    """
    consulta = select(Busqueda).order_by(Busqueda.creada_utc.desc())
    if carta_nombre is not None:
        consulta = consulta.where(Busqueda.carta_nombre == carta_nombre)
    if misma_impresion:
        consulta = consulta.where(
            Busqueda.set_code.is_(None) if set_code is None else Busqueda.set_code == set_code,
            Busqueda.numero.is_(None) if numero is None else Busqueda.numero == numero,
        )
    return list(session.execute(consulta.limit(limite)).scalars().all())
