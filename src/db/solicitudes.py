"""Solicitudes de acceso (`dim_solicitud_acceso`, 2026-12-07, `cuentas.md`).

Quien entra con una cuenta de Google no registrada queda pendiente hasta que el administrador la
apruebe (con qué nombre queda) o la rechace. Toda escritura pasa por aquí (Reglas #6).
"""
from datetime import datetime, timezone
from typing import List, Optional, Tuple

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from src.db.models import Persona, SolicitudAcceso
from src.db.personas import crear_persona
from src.utils.logger import get_logger

logger = get_logger(__name__)

PENDIENTE, APROBADA, RECHAZADA = "pendiente", "aprobada", "rechazada"
# La dirección es pública: sin tope, cualquiera con un montón de cuentas de Google llenaría la
# lista (y el Telegram del administrador). Con 20 esperando, las nuevas no se anotan.
MAXIMO_PENDIENTES = 20


class DemasiadasSolicitudes(Exception):
    """Ya hay `MAXIMO_PENDIENTES` esperando."""


def _ahora() -> datetime:
    return datetime.now(timezone.utc)


def registrar_solicitud(session: Session, correo: str, nombre_google: Optional[str]) -> Tuple[SolicitudAcceso, bool]:
    """Anota (o refresca) la solicitud de este correo. Devuelve `(solicitud, nueva)`: `nueva` si
    hay que avisarle al administrador (la primera vez, o si se le había quitado el acceso)."""
    correo = correo.strip().lower()
    nombre_google = (nombre_google or "").strip()[:80] or None
    fila = session.scalars(select(SolicitudAcceso).where(SolicitudAcceso.correo == correo)).first()
    nueva = False
    if fila is None:
        pendientes = session.scalar(
            select(func.count()).select_from(SolicitudAcceso).where(SolicitudAcceso.estado == PENDIENTE))
        if pendientes >= MAXIMO_PENDIENTES:
            raise DemasiadasSolicitudes()
        fila = SolicitudAcceso(correo=correo, nombre_google=nombre_google, estado=PENDIENTE)
        session.add(fila)
        nueva = True
    elif fila.estado == APROBADA:
        # Aprobada, pero ya no tiene persona con ese correo: se le quitó el acceso. Vuelve a esperar.
        fila.estado, fila.resuelta_utc, fila.persona = PENDIENTE, None, None
        nueva = True
    if nombre_google and fila.estado == PENDIENTE:
        fila.nombre_google = nombre_google
    fila.ultimo_intento_utc = _ahora()
    session.commit()
    if nueva:
        logger.info(f"Solicitud de acceso: {correo} ({nombre_google or 'sin nombre'}).")
    return fila, nueva


def listar_solicitudes(session: Session, incluir_rechazadas: bool = True) -> List[SolicitudAcceso]:
    """Las pendientes (las más nuevas primero) y, si se piden, las rechazadas."""
    estados = [PENDIENTE, RECHAZADA] if incluir_rechazadas else [PENDIENTE]
    return list(session.scalars(
        select(SolicitudAcceso).where(SolicitudAcceso.estado.in_(estados))
        .order_by(SolicitudAcceso.estado, SolicitudAcceso.ultimo_intento_utc.desc())))


def aprobar_solicitud(session: Session, id_solicitud: int, nombre: str) -> Persona:
    """Le da acceso con este nombre. Si el nombre ya es de alguien **sin** correo (un dueño de mazo
    de antes, como Adriano), la cuenta pasa a ser la suya y ve lo que ya tenía; si es de otra cuenta,
    `ValueError`. Hace commit."""
    fila = session.get(SolicitudAcceso, id_solicitud)
    if fila is None or fila.estado == APROBADA:
        raise LookupError("Esa solicitud ya no está.")
    nombre = (nombre or "").strip()
    existente = session.scalars(select(Persona).where(Persona.nombre == nombre)).first()
    if existente is not None and existente.correo and existente.correo != fila.correo:
        raise ValueError(f"{nombre} ya tiene su propia cuenta: elige otro nombre.")
    persona = crear_persona(session, nombre, fila.correo)
    fila.estado, fila.resuelta_utc, fila.persona = APROBADA, _ahora(), persona.nombre
    session.commit()
    logger.info(f"Solicitud aprobada: {fila.correo} entra como {persona.nombre}.")
    return persona


def rechazar_solicitud(session: Session, id_solicitud: int) -> bool:
    """No le da acceso. Queda en la lista (rechazada) por si fue un error. Hace commit."""
    fila = session.get(SolicitudAcceso, id_solicitud)
    if fila is None or fila.estado != PENDIENTE:
        return False
    fila.estado, fila.resuelta_utc = RECHAZADA, _ahora()
    session.commit()
    logger.info(f"Solicitud rechazada: {fila.correo}.")
    return True
