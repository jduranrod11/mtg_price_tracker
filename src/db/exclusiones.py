"""Ofertas rechazadas a mano (`dim_oferta_excluida`).

La válvula de escape de lo que ninguna regla cubre: un título que el parser
leyó mal, un vendedor que publica cualquier cosa, una impresión etiquetada con
el set equivocado. El filtro de impresiones (`src/db/impresiones.py`) resuelve
el caso general de los tokens; esto resuelve el caso suelto, y sirve igual para
cartas.

La **clave** de una oferta es su URL cuando la tienda la publica, y su edición
cuando no (catlotus no publica enlace). El precio queda fuera a propósito:
cambia solo, y un rechazo que se cae en la corrida siguiente no sirve de nada,
porque la corrida siguiente es justo cuando tiene que seguir puesto.

Como el resto de la configuración, re-evalúa también las corridas ya cargadas.
"""

from typing import Dict, List, Optional, Set, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.utils.logger import get_logger

from .models import OfertaExcluida
from .wishlist import DUENO_POR_DEFECTO

logger = get_logger(__name__)

# Motivo por defecto, que es el del botón del tablero.
MOTIVO_NO_ES_ESTA = "no es esta"


def clave_oferta(url_oferta, edicion) -> str:
    """Con qué se identifica una oferta entre corridas.

    La URL es la identidad fuerte: apunta a la publicación exacta. Cuando la
    tienda no publica enlace queda la edición, que es lo más específico que hay
    en la fila y alcanza para el caso que importa (descartar *esa* impresión de
    *esa* tienda).
    """
    if isinstance(url_oferta, str) and url_oferta.strip():
        return url_oferta.strip()
    return f"edicion:{str(edicion or '').strip()}"


def excluir_oferta(
    session: Session,
    carta_nombre: str,
    tienda: str,
    clave: str,
    etiqueta: Optional[str] = None,
    motivo: str = MOTIVO_NO_ES_ESTA,
    persona: str = DUENO_POR_DEFECTO,
) -> OfertaExcluida:
    """Rechaza una oferta **para esta persona**, o reactiva su rechazo si ya existía.

    Desde el 2026-12-07 el rechazo es de quien lo hace (decisión del usuario: «corresponde que
    cada uno decida»): saca la oferta de su ranking, no del de los demás.

    Idempotente a propósito: rechazar dos veces la misma oferta no es un error
    ni deja dos filas, y volver a rechazar una que se había reactivado
    simplemente la vuelve a apagar.
    """
    fila = session.execute(
        select(OfertaExcluida).where(
            OfertaExcluida.persona == persona,
            OfertaExcluida.carta_nombre == carta_nombre,
            OfertaExcluida.tienda == tienda,
            OfertaExcluida.clave == clave,
        )
    ).scalar_one_or_none()

    if fila is None:
        fila = OfertaExcluida(
            carta_nombre=carta_nombre, tienda=tienda, clave=clave,
            etiqueta=etiqueta, motivo=motivo, persona=persona,
        )
        session.add(fila)
    else:
        fila.activa = True
        fila.motivo = motivo
        if etiqueta:
            fila.etiqueta = etiqueta

    session.commit()
    logger.info(f"Oferta rechazada por {persona}: {carta_nombre} en {tienda} ({clave}).")
    return fila


def reactivar_oferta(session: Session, persona: str, carta_nombre: str, tienda: str, clave: str) -> bool:
    """Deshace el rechazo de esta persona (la fila queda, inactiva: como `aplicar_cambios_exclusiones`).
    Devuelve si había uno vigente."""
    fila = session.execute(
        select(OfertaExcluida).where(
            OfertaExcluida.persona == persona,
            OfertaExcluida.carta_nombre == carta_nombre,
            OfertaExcluida.tienda == tienda,
            OfertaExcluida.clave == clave,
            OfertaExcluida.activa.is_(True),
        )
    ).scalar_one_or_none()
    if fila is None:
        return False
    fila.activa = False
    session.commit()
    logger.info(f"Rechazo deshecho por {persona}: {carta_nombre} en {tienda} ({clave}).")
    return True


def listar_exclusiones(
    session: Session, solo_activas: bool = False, persona: Optional[str] = None
) -> List[OfertaExcluida]:
    """Los rechazos, del más nuevo al más viejo; con `persona`, solo los suyos."""
    consulta = select(OfertaExcluida)
    if persona is not None:
        consulta = consulta.where(OfertaExcluida.persona == persona)
    if solo_activas:
        consulta = consulta.where(OfertaExcluida.activa.is_(True))
    return list(
        session.execute(consulta.order_by(OfertaExcluida.id.desc())).scalars().all()
    )


def aplicar_cambios_exclusiones(
    session: Session, cambios: Dict[int, dict], filas: List[dict]
) -> Tuple[List[str], List[str]]:
    """Persiste los toggles de la grilla. Devuelve `(reactivadas, rechazadas)`.

    El id sale de `filas` y no de la posición editada, como en el resto de las
    grillas: `st.data_editor` entrega la posición y desactivar la fila de al
    lado sería invisible hasta la próxima corrida.
    """
    reactivadas, rechazadas = [], []
    for posicion, cambio in cambios.items():
        if 'activa' not in cambio or posicion >= len(filas):
            continue
        fila = session.get(OfertaExcluida, filas[posicion]['id'])
        if fila is None:
            continue
        fila.activa = bool(cambio['activa'])
        etiqueta = f"{fila.carta_nombre} en {fila.tienda}"
        (rechazadas if fila.activa else reactivadas).append(etiqueta)

    if reactivadas or rechazadas:
        session.commit()
    return reactivadas, rechazadas


def claves_excluidas(session: Session, persona: Optional[str] = None) -> Set[Tuple[str, str, str]]:
    """`(carta, tienda, clave)` de los rechazos vigentes de una persona (por defecto, el
    administrador), para filtrar el snapshot que ve ella."""
    return {
        (fila.carta_nombre, fila.tienda, fila.clave)
        for fila in listar_exclusiones(session, solo_activas=True, persona=persona or DUENO_POR_DEFECTO)
    }
