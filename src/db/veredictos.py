"""Si una publicación es o no una impresión concreta (`dim_oferta_impresion`).

La búsqueda puntual clasifica sola lo que la tienda deja ver —el nombre
alternativo, el número de coleccionista—, pero cuando solo publica la edición
("Heliod [Secret Lair Drop]", y Heliod tiene dos Secret Lair) la respuesta está
del otro lado del enlace. Lo que el usuario responde al abrirlo se guarda acá y
manda sobre la clasificación automática, en las dos direcciones.

Volver a "automático" borra la fila: a diferencia de un rechazo, un veredicto no
es una decisión que convenga conservar desactivada, es un dato sobre la
publicación, y sin él la clasificación vuelve a ser la de siempre.
"""

import urllib.parse
from typing import Dict, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.utils.logger import get_logger

from .models import OfertaImpresion
from .wishlist import DUENO_POR_DEFECTO

logger = get_logger(__name__)


def clave_publicacion(url_oferta, titulo) -> str:
    """Con qué se identifica una publicación entre búsquedas.

    La URL sin query ni fragmento: en Shopify las variantes NM y foil son
    `?variant=` del mismo producto, y un producto es una sola impresión. Sin
    URL (catlotus) queda el título: la edición sola no distingue la #214 de la
    #2165, que es justamente lo que se está decidiendo.
    """
    if isinstance(url_oferta, str) and url_oferta.strip():
        partes = urllib.parse.urlsplit(url_oferta.strip())
        return urllib.parse.urlunsplit((partes.scheme, partes.netloc, partes.path, "", ""))
    return f"titulo:{str(titulo or '').strip()}"


def _buscar(
    session: Session, carta_nombre: str, set_code: str, numero: str, tienda: str, clave: str, persona: str
) -> Optional[OfertaImpresion]:
    return session.execute(
        select(OfertaImpresion).where(
            OfertaImpresion.persona == persona,
            OfertaImpresion.carta_nombre == carta_nombre,
            OfertaImpresion.set_code == set_code.lower(),
            OfertaImpresion.numero == str(numero),
            OfertaImpresion.tienda == tienda,
            OfertaImpresion.clave == clave,
        )
    ).scalar_one_or_none()


def guardar_veredicto(
    session: Session,
    carta_nombre: str,
    set_code: str,
    numero: str,
    tienda: str,
    clave: str,
    es_la_impresion: Optional[bool],
    etiqueta: Optional[str] = None,
    persona: str = DUENO_POR_DEFECTO,
) -> Optional[OfertaImpresion]:
    """Anota (o corrige) el veredicto de una persona. `None` lo borra: vuelve a automático.

    Desde el 2026-12-07 es de quien lo da, como los rechazos: no cambia lo que ven los demás.
    """
    fila = _buscar(session, carta_nombre, set_code, numero, tienda, clave, persona)

    if es_la_impresion is None:
        if fila is not None:
            session.delete(fila)
            session.commit()
            logger.info(f"Veredicto borrado: {carta_nombre} {set_code}#{numero} en {tienda} ({clave}).")
        return None

    if fila is None:
        fila = OfertaImpresion(
            carta_nombre=carta_nombre, set_code=set_code.lower(), numero=str(numero),
            tienda=tienda, clave=clave, es_la_impresion=bool(es_la_impresion), etiqueta=etiqueta,
            persona=persona,
        )
        session.add(fila)
    else:
        fila.es_la_impresion = bool(es_la_impresion)
        if etiqueta:
            fila.etiqueta = etiqueta

    session.commit()
    logger.info(
        f"Veredicto: {carta_nombre} en {tienda} ({clave}) "
        f"{'es' if es_la_impresion else 'no es'} {set_code.upper()} #{numero}."
    )
    return fila


def veredictos_de(
    session: Session, carta_nombre: str, set_code: str, numero: str, persona: Optional[str] = None
) -> Dict[Tuple[str, str], bool]:
    """`{(tienda, clave): es_la_impresion}` de una impresión según una persona (por defecto, el
    administrador), para clasificar."""
    filas = session.execute(
        select(OfertaImpresion).where(
            OfertaImpresion.persona == (persona or DUENO_POR_DEFECTO),
            OfertaImpresion.carta_nombre == carta_nombre,
            OfertaImpresion.set_code == set_code.lower(),
            OfertaImpresion.numero == str(numero),
        )
    ).scalars().all()
    return {(f.tienda, f.clave): bool(f.es_la_impresion) for f in filas}


def listar_veredictos(session: Session) -> List[OfertaImpresion]:
    """Todos los veredictos, del más nuevo al más viejo."""
    return list(
        session.execute(select(OfertaImpresion).order_by(OfertaImpresion.id.desc())).scalars().all()
    )


def aplicar_cambios_veredictos(
    session: Session,
    carta_nombre: str,
    set_code: str,
    numero: str,
    cambios: Dict[int, Optional[bool]],
    filas: List[dict],
    persona: str = DUENO_POR_DEFECTO,
) -> List[str]:
    """Persiste los veredictos de la grilla. Devuelve `tienda: sí/no/automático`.

    `cambios` va por **posición**, que es lo que entrega `st.data_editor`, y la
    fila se toma de `filas` (las visibles, en el orden en que se dibujaron):
    anotar el veredicto en la publicación de al lado es justo el error que no
    se ve hasta comprar la carta equivocada.
    """
    anotadas = []
    for posicion, valor in cambios.items():
        if posicion >= len(filas):
            continue
        fila = filas[posicion]
        guardar_veredicto(
            session, carta_nombre, set_code, numero, fila["Tienda"], fila["Clave"], valor,
            etiqueta=fila.get("Titulo"), persona=persona,
        )
        texto = "automático" if valor is None else ("es" if valor else "no es")
        anotadas.append(f"{fila['Tienda']}: {texto}")
    return anotadas
