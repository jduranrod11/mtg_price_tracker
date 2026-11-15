"""Escrituras y consultas de la colección con copias (`dim_copia`, F2 de `coleccion-mazos.md`).

Una lista importada (dueño, origen, lista) se reemplaza entera: ManaBox exporta una
foto, no un cambio, así que volver a importar la misma lista deja exactamente lo que
trae el archivo (lo que se vendió o se cambió de carpeta desaparece solo).
"""
from collections import Counter
from typing import Dict, Iterable, List, Tuple

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from src.db.models import Copia

# Lo que distingue a una copia de otra dentro de una lista (`uq_copia` sin el dueño,
# el origen y la lista, que son fijos al importar).
CAMPOS_CLAVE = ("scryfall_id", "acabado", "idioma", "estado", "proxy", "firmada", "alterada", "mal_impresa")


def _clave(fila: dict) -> Tuple:
    return tuple(fila[c] for c in CAMPOS_CLAVE)


def copias_de_lista(session: Session, dueno: str, origen: str, lista: str) -> List[Copia]:
    return list(session.scalars(
        select(Copia).where(Copia.dueno == dueno, Copia.origen == origen, Copia.lista == lista)
    ))


def reemplazar_lista(session: Session, dueno: str, origen: str, lista: str, filas: Iterable[dict]) -> Dict[str, int]:
    """Deja la lista con exactamente estas copias. Devuelve qué cambió, en copias.

    No hace commit: lo hace quien llama, para que la importación y lo que se calcule
    alrededor (lo que deja de buscarse) vayan juntos.
    """
    filas = list(filas)
    antes = Counter({_clave({c: getattr(f, c) for c in CAMPOS_CLAVE}): f.cantidad
                     for f in copias_de_lista(session, dueno, origen, lista)})
    ahora = Counter({_clave(f): f["cantidad"] for f in filas})
    session.execute(delete(Copia).where(Copia.dueno == dueno, Copia.origen == origen, Copia.lista == lista))
    session.add_all(Copia(dueno=dueno, origen=origen, lista=lista, **f) for f in filas)
    session.flush()
    return {
        "copias": sum(ahora.values()),
        "filas": len(filas),
        "nuevas": sum((ahora - antes).values()),
        "quitadas": sum((antes - ahora).values()),
    }


def resumen_por_dueno(session: Session) -> Dict[str, Dict[str, int]]:
    """`{dueño: {copias, cartas distintas, listas}}`, sin contar los proxies como copias."""
    filas = session.execute(
        select(
            Copia.dueno,
            func.sum(Copia.cantidad).filter(Copia.proxy.is_(False)),
            func.count(func.distinct(Copia.carta_nombre)),
            func.count(func.distinct(Copia.lista)),
        ).group_by(Copia.dueno)
    ).all()
    return {d: {"copias": int(c or 0), "cartas": int(n), "listas": int(l)} for d, c, n, l in filas}
