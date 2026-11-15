"""Escrituras y consultas de la colección con copias (`dim_copia`, F2 de `coleccion-mazos.md`).

Una lista importada (dueño, origen, lista) se reemplaza entera: ManaBox exporta una
foto, no un cambio, así que volver a importar la misma lista deja exactamente lo que
trae el archivo (lo que se vendió o se cambió de carpeta desaparece solo).
"""
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from src.db.models import Copia, Mazo
from src.utils.logger import get_logger

logger = get_logger(__name__)

# La lista de un mazo armado se llama como el mazo (F3, `armar_mazo` en `src/coleccion.py`).
ORIGEN_MAZO = "mazo"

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


def _utc(valor: Any) -> Any:
    """SQLite devuelve las marcas sin zona aunque se guarden en UTC: se la devuelve."""
    if isinstance(valor, datetime) and valor.tzinfo is None:
        return valor.replace(tzinfo=timezone.utc)
    return valor


def copias_de(session: Session, dueno: str) -> List[dict]:
    """Las copias de una persona, como diccionarios, ordenadas por carta."""
    columnas = [c.key for c in Copia.__table__.columns]
    filas = session.scalars(select(Copia).where(Copia.dueno == dueno).order_by(Copia.carta_nombre, Copia.set_code))
    return [{c: _utc(getattr(f, c)) for c in columnas} for f in filas]


def listas_de(session: Session, dueno: str) -> List[Dict]:
    """Las listas importadas de una persona: origen, nombre, copias y cuándo se importó."""
    filas = session.execute(
        select(Copia.origen, Copia.lista, func.sum(Copia.cantidad), func.max(Copia.importada_utc))
        .where(Copia.dueno == dueno).group_by(Copia.origen, Copia.lista).order_by(Copia.lista)
    ).all()
    return [{"origen": o, "lista": l, "copias": int(c or 0), "importada": _utc(i)} for o, l, c, i in filas]


def borrar_lista(session: Session, dueno: str, origen: str, lista: str) -> int:
    """Saca de la colección una lista importada entera. Devuelve cuántas filas borró.

    Para corregir una importación equivocada (otro dueño, otro archivo). Hace commit:
    es una escritura puntual de la app (Reglas #6).
    """
    resultado = session.execute(
        delete(Copia).where(Copia.dueno == dueno, Copia.origen == origen, Copia.lista == lista)
    )
    if origen == ORIGEN_MAZO:
        # Sin sus copias, el mazo ya no está armado: si no, diría "armado" con la colección vacía.
        session.execute(update(Mazo).where(Mazo.nombre == lista, Mazo.dueno == dueno).values(armado_utc=None))
    session.commit()
    return resultado.rowcount


def mover_lista(session: Session, origen: str, dueno: str, lista: str, dueno_nuevo: str, lista_nueva: str) -> int:
    """Pasa una lista a otro dueño o a otro nombre. Devuelve cuántas filas movió.

    Para un mazo armado que cambia de dueño o de nombre: si no, sus copias quedaban
    descolgadas (desarmarlo no las encontraba y seguían apagando la wishlist de la otra
    persona). Lo que hubiera con el nombre de destino es un resto viejo y se reemplaza.
    No hace commit: va con el cambio del mazo.
    """
    if (dueno, lista) == (dueno_nuevo, lista_nueva):
        return 0
    session.execute(delete(Copia).where(Copia.dueno == dueno_nuevo, Copia.origen == origen, Copia.lista == lista_nueva))
    resultado = session.execute(
        update(Copia).where(Copia.dueno == dueno, Copia.origen == origen, Copia.lista == lista)
        .values(dueno=dueno_nuevo, lista=lista_nueva)
    )
    return resultado.rowcount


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


ORIGEN_MANUAL = "manual"
LISTA_SUELTAS = "Sueltas"


def agregar_copia(session: Session, dueno: str, copia: dict) -> int:
    """Suma una carta suelta a la lista "Sueltas" de una persona. Devuelve la cantidad que quedó.

    A diferencia de una lista importada, esta no se reemplaza: cada carta que se agrega
    se suma a la misma copia si ya estaba (misma impresión, acabado, idioma y estado).
    Hace commit: es una escritura puntual de la app (Reglas #6).
    """
    clave = {c: copia[c] for c in CAMPOS_CLAVE}
    fila = session.scalars(select(Copia).filter_by(dueno=dueno, origen=ORIGEN_MANUAL, lista=LISTA_SUELTAS, **clave)).first()
    if fila is None:
        fila = Copia(dueno=dueno, origen=ORIGEN_MANUAL, lista=LISTA_SUELTAS, **copia)
        session.add(fila)
    else:
        fila.cantidad += copia["cantidad"]
    session.commit()
    logger.info(f"Carta suelta: {copia['carta_nombre']} ({copia['set_code']} #{copia['numero']}, {copia['acabado']}) "
                f"x{copia['cantidad']} para {dueno}; quedan {fila.cantidad}.")
    return fila.cantidad
