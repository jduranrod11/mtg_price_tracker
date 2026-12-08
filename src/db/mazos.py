"""El mazo como objeto de juego: su lista completa y la marca de "armado" (F3 de `coleccion-mazos.md`).

`src/db/wishlist.py` sigue siendo el dueño del vínculo mazo ↔ wishlist (qué se busca, por
nombre). Esto guarda lo que la wishlist no necesita: las cantidades, las básicas y la
impresión de cada carta, y la marca de armado. Pasar sus cartas a la colección es
`armar_mazo` (`src/coleccion.py`).
"""
from collections import Counter
from datetime import datetime
from typing import Dict, Iterable, List, Optional, Set, Tuple

from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from src.db import coleccion as db_coleccion
from src.db.models import Mazo, MazoCarta, MazoEntrada
from src.db.nombres import guardados

# Lo que distingue a dos entradas de un mismo mazo: una lista pegada puede repetir una
# línea, y se suman.
_CLAVE = ("seccion", "carta_nombre", "scryfall_id", "set_code", "numero", "acabado", "idioma", "proxy")
# Lo que el usuario puede corregir de una entrada.
CAMPOS_IMPRESION = ("scryfall_id", "set_code", "numero", "acabado", "idioma", "proxy")


def reemplazar_entradas(session: Session, mazo_id: int, filas: Iterable[dict]) -> int:
    """Deja el mazo con exactamente estas entradas. Devuelve cuántas quedaron.

    No hace commit: va dentro de la importación del mazo (`src/mazos.py`).
    """
    # Lo corregido a mano se respeta (la fuente sigue diciendo la impresión equivocada):
    # si la carta vuelve en una sola fila, lleva la impresión editada.
    # Por (sección, carta): el comandante que también está en el principal son dos filas.
    editadas = {(e.seccion, e.carta_nombre): e for e in session.scalars(
        select(MazoEntrada).where(MazoEntrada.mazo_id == mazo_id, MazoEntrada.editada.is_(True)))}
    filas = list(filas)
    # El nombre oficial (la cara de adelante de una doble, src/nombres.py): el de la wishlist.
    nombres = guardados(session, (f["carta_nombre"] for f in filas))
    filas = [{**f, "carta_nombre": nombres[f["carta_nombre"]]} for f in filas]
    veces = Counter((f["seccion"], f["carta_nombre"]) for f in filas)
    if editadas:
        filas = [
            {**f, **{c: getattr(editadas[(f["seccion"], f["carta_nombre"])], c) for c in CAMPOS_IMPRESION}, "editada": True}
            if (f["seccion"], f["carta_nombre"]) in editadas and veces[(f["seccion"], f["carta_nombre"])] == 1 else f
            for f in filas
        ]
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


def olvidar_comandantes_elegidos(session: Session, mazo_id: int) -> None:
    """Vuelve al comandante de la fuente (2026-12-08). **Sin commit**: va en la misma transacción
    que la importación que lo sigue, y si esa falla, la elección queda."""
    obtener_mazo(session, mazo_id).comandantes_elegidos = None


def cambiar_publico(session: Session, mazo_id: int, publico: bool, pide_ofertas: Optional[bool] = None) -> Mazo:
    """Comparte el mazo (o deja de compartirlo, Fase 4), y si deja que le ofrezcan lo que le falta
    («yo la tengo», 2026-12-08). Dejar de compartirlo apaga también eso. Hace commit."""
    mazo = obtener_mazo(session, mazo_id)
    mazo.publico = publico
    if pide_ofertas is not None:
        mazo.pide_ofertas = pide_ofertas
    if not publico:
        mazo.pide_ofertas = False
    session.commit()
    return mazo


def publicos(session: Session) -> List[Mazo]:
    """Los mazos compartidos, de cualquier dueño (Fase 4)."""
    return list(session.scalars(select(Mazo).where(Mazo.publico.is_(True)).order_by(Mazo.nombre)))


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


def obtener_entrada(session: Session, mazo_id: int, entrada_id: int) -> MazoEntrada:
    entrada = session.get(MazoEntrada, entrada_id)
    if entrada is None or entrada.mazo_id != mazo_id:
        raise ValueError(f"El mazo {mazo_id} no tiene la entrada {entrada_id}.")
    return entrada


def editar_entrada(session: Session, entrada: MazoEntrada, cambios: dict) -> None:
    """Corrige la impresión de una entrada y la marca como editada. No hace commit."""
    for campo in CAMPOS_IMPRESION:
        if campo in cambios:
            setattr(entrada, campo, cambios[campo])
    entrada.editada = True
    session.flush()


def comandantes_de_otros(session: Session, mazo_id: int, dueno: Optional[str] = None) -> Set[str]:
    """Los comandantes de los demás mazos (F5: no se proponen para entrar a este). Con `dueno`, solo
    los de sus mazos: los de otra persona no se mueven al armar el suyo (`cuentas.md`)."""
    consulta = select(MazoEntrada.carta_nombre).where(MazoEntrada.mazo_id != mazo_id, MazoEntrada.seccion == "comandante")
    if dueno is not None:
        consulta = consulta.join(Mazo, Mazo.id == MazoEntrada.mazo_id).where(Mazo.dueno == dueno)
    return set(session.scalars(consulta))


def mazo_ajeno(session: Session, nombre: str, url: Optional[str], persona: Optional[str]) -> bool:
    """Si importar `nombre` (o `url`) caería sobre un mazo de otra persona (`cuentas.md`)."""
    condicion = Mazo.nombre == nombre
    if url:
        condicion = or_(condicion, Mazo.fuente_url == url)
    return session.scalars(select(Mazo.id).where(condicion, Mazo.dueno != persona)).first() is not None

