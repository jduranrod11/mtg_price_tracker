"""
Grupos de WhatsApp, sus listas en venta y las cartas de cada lista.

Solo lectura y escritura de filas: qué es una lista en venta y cómo se lee el
chat lo decide `src/whatsapp.py`, y la importación completa (leer, guardar,
bajar) vive en `src/importar_whatsapp.py`.

SQLite guarda las marcas de tiempo sin zona aunque la columna diga
`timezone=True`, así que todo lo que sale de acá se devuelve en UTC con zona
(`_utc`) y todo lo que entra se compara ya en UTC.
"""

from datetime import datetime, timezone
from typing import Iterable, List, Optional, Tuple

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from src.whatsapp import clave_grupo

from .models import CartaListaVenta, GrupoWhatsapp, ListaVenta


def _utc(momento: Optional[datetime]) -> Optional[datetime]:
    if momento is None:
        return None
    return momento.replace(tzinfo=timezone.utc) if momento.tzinfo is None else momento.astimezone(timezone.utc)


def buscar_grupo(session: Session, nombre: str) -> Optional[GrupoWhatsapp]:
    """El grupo por su identidad (`clave_grupo`), no por cómo vino escrito esta vez."""
    clave = clave_grupo(nombre)
    return next((g for g in listar_grupos(session) if clave_grupo(g.nombre) == clave), None)


def registrar_grupo(
    session: Session, nombre: str, ultimo_mensaje: Optional[datetime], mensajes: int,
    ahora: Optional[datetime] = None,
) -> GrupoWhatsapp:
    """Anota que se importó el chat de un grupo (y lo crea si es nuevo).

    `importado_utc` es la base del recordatorio de exportar. Solo avanza si el
    archivo es al menos tan reciente como lo ya importado: reimportar un archivo
    viejo no puede hacer creer que el grupo está al día.
    """
    ahora = ahora or datetime.now(timezone.utc)
    grupo = buscar_grupo(session, nombre)
    if grupo is None:
        grupo = GrupoWhatsapp(nombre=nombre, importado_utc=ahora, ultimo_mensaje_utc=ultimo_mensaje, mensajes=mensajes)
        session.add(grupo)
    else:
        anterior = _utc(grupo.ultimo_mensaje_utc)
        if anterior is None or ultimo_mensaje is None or ultimo_mensaje >= anterior:
            grupo.importado_utc = ahora
            grupo.ultimo_mensaje_utc = ultimo_mensaje or anterior
            grupo.mensajes = mensajes
    session.commit()
    return grupo


def guardar_publicaciones(session: Session, grupo: GrupoWhatsapp, publicaciones: Iterable) -> Tuple[int, int]:
    """Da de alta o actualiza cada lista en venta por su URL. Devuelve (nuevas, actualizadas).

    La publicación más reciente manda (factor, autor, tipo, texto): el vendedor
    puede cambiar el precio al republicar. Una más vieja solo puede adelantar
    `primera_vez_utc`, que es lo que pasa al importar dos chats que se solapan.
    """
    nuevas = actualizadas = 0
    for p in publicaciones:
        lista = session.execute(select(ListaVenta).where(ListaVenta.url == p.url)).scalar_one_or_none()
        if lista is None:
            session.add(ListaVenta(
                url=p.url, fuente=p.fuente, grupo_id=grupo.id, autor=p.autor, tipo=p.tipo,
                factor_ck=p.factor_ck, precio_clp=p.precio_clp, texto=p.texto,
                primera_vez_utc=p.primera_vez, ultima_vez_utc=p.momento,
            ))
            nuevas += 1
            continue
        lista.primera_vez_utc = min(_utc(lista.primera_vez_utc), p.primera_vez)
        if p.momento >= _utc(lista.ultima_vez_utc):
            lista.ultima_vez_utc = p.momento
            lista.grupo_id = grupo.id
            lista.autor = p.autor
            lista.tipo = p.tipo
            lista.factor_ck = p.factor_ck or lista.factor_ck
            lista.precio_clp = p.precio_clp if p.precio_clp is not None else lista.precio_clp
            lista.texto = p.texto
        actualizadas += 1
    session.commit()
    return nuevas, actualizadas


def listas_publicadas_desde(session: Session, desde: datetime) -> List[ListaVenta]:
    """Las listas republicadas desde `desde`: las que todavía se consideran en venta."""
    desde = _utc(desde).replace(tzinfo=None)
    consulta = select(ListaVenta).where(ListaVenta.ultima_vez_utc >= desde).order_by(ListaVenta.id)
    return list(session.execute(consulta).scalars().all())


def guardar_descarga(
    session: Session, lista_id: int, nombre: Optional[str], cartas: Iterable,
    error: Optional[str] = None, ahora: Optional[datetime] = None,
) -> None:
    """Reemplaza las cartas de una lista por las de su última descarga.

    Si la descarga falló (`error`), las cartas de la vez anterior se conservan:
    una lista que no respondió hoy no es una lista vendida entera.
    """
    lista = session.get(ListaVenta, lista_id)
    if lista is None:
        return
    lista.error = error
    if error is None:
        lista.nombre = nombre
        lista.descargada_utc = ahora or datetime.now(timezone.utc)
        session.execute(delete(CartaListaVenta).where(CartaListaVenta.lista_id == lista_id))
        session.add_all([
            CartaListaVenta(
                lista_id=lista_id, carta_nombre=c.nombre, set_code=c.set_code, numero=c.numero,
                foil=c.foil, cantidad=c.cantidad, ck_usd=c.ck_usd,
            )
            for c in cartas
        ])
    session.commit()


def listar_grupos(session: Session) -> List[GrupoWhatsapp]:
    return list(session.execute(select(GrupoWhatsapp).order_by(GrupoWhatsapp.nombre)).scalars().all())
