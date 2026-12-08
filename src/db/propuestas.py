"""Lo que un amigo le propone al dueño de un mazo compartido (2026-12-08, `cuentas.md`).

Dos tipos, una tabla (`dim_propuesta_mazo`): **«yo la tengo»** (una carta que le falta al dueño y
el amigo tiene, para prestarla, cambiarla o venderla; solo si el dueño lo pidió, `pide_ofertas`) y
**un cambio** («saca esta, pon esta»). El dueño acepta o descarta; nada se borra, para que quien
propuso vea qué pasó. Validar qué se puede proponer es de quien llama (la ruta: el catálogo, la
identidad del mazo, la colección de cada uno); aquí, que no se repita ni se acumule.
"""
from datetime import datetime, timezone
from typing import Dict, Iterable, List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from src.db.models import PropuestaMazo
from src.utils.logger import get_logger

logger = get_logger(__name__)

TENGO, CAMBIO = "tengo", "cambio"
PENDIENTE, ACEPTADA, DESCARTADA = "pendiente", "aceptada", "descartada"
# Cuántas puede tener pendientes una persona en un mazo: un amigo no llena la lista del dueño.
MAX_PENDIENTES = 20
NOTA_MAX = 280


def crear_propuesta(session: Session, mazo_id: int, autor: str, tipo: str, pon: Optional[str],
                    saca: Optional[str], nota: Optional[str]) -> PropuestaMazo:
    """Guarda la propuesta, con commit. ValueError si ya la hizo (pendiente) o si tiene demasiadas."""
    if tipo not in (TENGO, CAMBIO):
        raise ValueError(f"Tipo de propuesta desconocido: {tipo}.")
    if not pon and not saca:
        raise ValueError("Di qué carta sacar, qué carta poner, o las dos.")
    nota = (nota or "").strip()[:NOTA_MAX] or None
    pendientes = [p for p in de_mazo(session, mazo_id, autor) if p.estado == PENDIENTE]
    if any((p.tipo, p.pon, p.saca) == (tipo, pon, saca) for p in pendientes):
        raise ValueError("Ya se lo propusiste: está esperando su respuesta.")
    if len(pendientes) >= MAX_PENDIENTES:
        raise ValueError(f"Tienes {MAX_PENDIENTES} propuestas esperando en este mazo: espera a que responda.")
    propuesta = PropuestaMazo(mazo_id=mazo_id, autor=autor, tipo=tipo, pon=pon, saca=saca, nota=nota)
    session.add(propuesta)
    session.commit()
    logger.info(f"Propuesta en el mazo {mazo_id} de {autor}: {tipo} pon={pon} saca={saca}.")
    return propuesta


def de_mazo(session: Session, mazo_id: int, autor: Optional[str] = None) -> List[PropuestaMazo]:
    """Las del mazo (o las de una persona), las pendientes primero y las más nuevas arriba."""
    consulta = select(PropuestaMazo).where(PropuestaMazo.mazo_id == mazo_id)
    if autor is not None:
        consulta = consulta.where(PropuestaMazo.autor == autor)
    filas = list(session.scalars(consulta.order_by(PropuestaMazo.creada_utc.desc(), PropuestaMazo.id.desc())))
    return sorted(filas, key=lambda p: p.estado != PENDIENTE)


def pendientes_por_mazo(session: Session, mazo_ids: Iterable[int]) -> Dict[int, int]:
    ids = list(mazo_ids)
    if not ids:
        return {}
    return dict(session.execute(
        select(PropuestaMazo.mazo_id, func.count()).where(PropuestaMazo.mazo_id.in_(ids), PropuestaMazo.estado == PENDIENTE)
        .group_by(PropuestaMazo.mazo_id)).all())


def obtener_pendiente(session: Session, mazo_id: int, propuesta_id: int) -> PropuestaMazo:
    propuesta = session.get(PropuestaMazo, propuesta_id)
    if propuesta is None or propuesta.mazo_id != mazo_id:
        raise ValueError("Esa propuesta no es de este mazo.")
    if propuesta.estado != PENDIENTE:
        raise ValueError(f"Esa propuesta ya fue {propuesta.estado}.")
    return propuesta


def resolver(session: Session, propuesta: PropuestaMazo, estado: str) -> None:
    """Aceptada o descartada, con commit."""
    if estado not in (ACEPTADA, DESCARTADA):
        raise ValueError(f"Estado desconocido: {estado}.")
    propuesta.estado, propuesta.resuelta_utc = estado, datetime.now(timezone.utc)
    session.commit()
