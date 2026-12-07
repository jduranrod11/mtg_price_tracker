"""Solicitudes de acceso (`dim_solicitud_acceso`, 2026-12-07, `cuentas.md`).

Quien entra con una cuenta de Google no registrada queda pendiente hasta que el administrador la
apruebe (con qué nombre queda) o la rechace. Toda escritura pasa por aquí (Reglas #6).
"""
from datetime import datetime, timezone
from typing import List, Optional, Tuple

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src.db.models import Persona, SolicitudAcceso
from src.db.personas import crear_persona
from src.utils.logger import get_logger

logger = get_logger(__name__)

PENDIENTE, APROBADA, RECHAZADA = "pendiente", "aprobada", "rechazada"
# La dirección es pública: sin tope, cualquiera con un montón de cuentas de Google llenaría la
# lista (y el Telegram del administrador). Con 20 esperando, las nuevas no se anotan.
MAXIMO_PENDIENTES = 20
# Las rechazadas quedan por si fue un error, pero el menú muestra solo las más recientes.
RECHAZADAS_A_LA_VISTA = 5


class DemasiadasSolicitudes(Exception):
    """Ya hay `MAXIMO_PENDIENTES` esperando."""


def _ahora() -> datetime:
    return datetime.now(timezone.utc)


def registrar_solicitud(session: Session, correo: str, nombre_google: Optional[str]) -> Tuple[SolicitudAcceso, bool]:
    """Anota (o refresca) la solicitud de este correo. Devuelve `(solicitud, nueva)`: `nueva` si
    hay que avisarle al administrador (la primera vez, o si se le había quitado el acceso)."""
    correo = correo.strip().lower()
    # El nombre lo controla quien pide: sin caracteres de control (va al log y a Telegram).
    nombre_google = "".join(c for c in (nombre_google or "") if c.isprintable()).strip()[:80] or None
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
        # Aprobada, pero ya no tiene persona con ese correo: se le quitó el acceso. Vuelve a esperar
        # (con el mismo tope que una nueva).
        pendientes = session.scalar(
            select(func.count()).select_from(SolicitudAcceso).where(SolicitudAcceso.estado == PENDIENTE))
        if pendientes >= MAXIMO_PENDIENTES:
            raise DemasiadasSolicitudes()
        fila.estado, fila.resuelta_utc, fila.persona = PENDIENTE, None, None
        nueva = True
    if nombre_google and fila.estado == PENDIENTE:
        fila.nombre_google = nombre_google
    fila.ultimo_intento_utc = _ahora()
    try:
        session.commit()
    except IntegrityError:
        # Dos primeros intentos del mismo correo a la vez: el otro ya la anotó (y avisó).
        session.rollback()
        fila = session.scalars(select(SolicitudAcceso).where(SolicitudAcceso.correo == correo)).one()
        return fila, False
    if nueva:
        logger.info(f"Solicitud de acceso: {correo} ({nombre_google or 'sin nombre'}).")
    return fila, nueva


def listar_solicitudes(session: Session, incluir_rechazadas: bool = True) -> List[SolicitudAcceso]:
    """Las pendientes (las más nuevas primero) y, si se piden, las últimas `RECHAZADAS_A_LA_VISTA`
    rechazadas. Una pendiente cuyo correo ya entró por otra vía (registrado a mano) se cierra sola."""
    con_cuenta = set(session.scalars(select(Persona.correo).where(Persona.correo.is_not(None))))
    pendientes = list(session.scalars(
        select(SolicitudAcceso).where(SolicitudAcceso.estado == PENDIENTE)
        .order_by(SolicitudAcceso.ultimo_intento_utc.desc())))
    cerradas = [s for s in pendientes if s.correo in con_cuenta]
    for s in cerradas:
        s.estado, s.resuelta_utc = APROBADA, _ahora()
        s.persona = session.scalars(select(Persona.nombre).where(Persona.correo == s.correo)).first()
    if cerradas:
        session.commit()
    resultado = [s for s in pendientes if s.correo not in con_cuenta]
    if incluir_rechazadas:
        resultado += list(session.scalars(
            select(SolicitudAcceso).where(SolicitudAcceso.estado == RECHAZADA)
            .order_by(SolicitudAcceso.resuelta_utc.desc()).limit(RECHAZADAS_A_LA_VISTA)))
    return resultado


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
    # Primero la solicitud, sin commit: `crear_persona` hace el commit de las dos juntas, así que
    # no queda una persona creada con su solicitud todavía pendiente.
    fila.estado, fila.resuelta_utc, fila.persona = APROBADA, _ahora(), nombre
    try:
        persona = crear_persona(session, nombre, fila.correo)
    except Exception:
        session.rollback()
        raise
    if fila.persona != persona.nombre:   # `crear_persona` normaliza el nombre
        fila.persona = persona.nombre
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
