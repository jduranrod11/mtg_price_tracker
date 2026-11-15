"""El mazo como objeto de juego: su lista completa y la marca de "armado" (F3 de `coleccion-mazos.md`).

`src/db/wishlist.py` sigue siendo el dueño del vínculo mazo ↔ wishlist (qué se busca, por
nombre). Esto guarda lo que la wishlist no necesita: las cantidades, las básicas y la
impresión de cada carta, y la marca de armado. Pasar sus cartas a la colección es
`armar_mazo` (`src/coleccion.py`).
"""
from datetime import datetime
from typing import Dict, Iterable, List, Optional, Set, Tuple

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from src.db import coleccion as db_coleccion
from src.db.models import Mazo, MazoCarta, MazoEntrada

# Lo que distingue a dos entradas de un mismo mazo: una lista pegada puede repetir una
# línea, y se suman.
_CLAVE = ("seccion", "carta_nombre", "scryfall_id", "set_code", "numero", "acabado", "idioma", "proxy")


def reemplazar_entradas(session: Session, mazo_id: int, filas: Iterable[dict]) -> int:
    """Deja el mazo con exactamente estas entradas. Devuelve cuántas quedaron.

    No hace commit: va dentro de la importación del mazo (`src/mazos.py`).
    """
    juntas: Dict[Tuple, dict] = {}
    for fila in filas:
        clave = tuple(fila.get(c) for c in _CLAVE)
        if clave in juntas:
            juntas[clave]["cantidad"] += fila["cantidad"]
        else:
            juntas[clave] = dict(fila)
    session.execute(delete(MazoEntrada).where(MazoEntrada.mazo_id == mazo_id))
    session.add_all(MazoEntrada(mazo_id=mazo_id, **f) for f in juntas.values())
    session.flush()
    return len(juntas)


def entradas_de(session: Session, mazo_id: int) -> List[MazoEntrada]:
    return list(session.scalars(
        select(MazoEntrada).where(MazoEntrada.mazo_id == mazo_id).order_by(MazoEntrada.seccion, MazoEntrada.carta_nombre)
    ))


def obtener_mazo(session: Session, mazo_id: int) -> Mazo:
    mazo = session.get(Mazo, mazo_id)
    if mazo is None:
        raise ValueError(f"No hay un mazo con id {mazo_id}.")
    return mazo


def marcar_armado(session: Session, mazo_id: int, cuando: Optional[datetime]) -> None:
    """Cuándo se armó el mazo; `None` lo vuelve a "en diseño". No hace commit: va con sus copias."""
    obtener_mazo(session, mazo_id).armado_utc = cuando


def secciones_de(session: Session, mazo_id: int) -> Set[str]:
    """Las secciones con que se importó el mazo a la wishlist (para volver a importarlo igual)."""
    return set(session.scalars(select(MazoCarta.seccion).where(MazoCarta.mazo_id == mazo_id).distinct()))


def seguir_copias_armadas(session: Session, mazo: Mazo, dueno_antes: str, nombre_antes: str) -> int:
    """Si un mazo armado cambió de dueño o de nombre, su lista en la colección lo sigue."""
    if mazo.armado_utc is None:
        return 0
    return db_coleccion.mover_lista(session, db_coleccion.ORIGEN_MAZO, dueno_antes, nombre_antes, mazo.dueno, mazo.nombre)
