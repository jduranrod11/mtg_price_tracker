"""Las compras registradas con "La compré" (`fact_compra`, 2026-11-21, `compras.md`).

Registrar una compra hace dos cosas en la misma transacción: guarda la fila (lo que valía todo
ese día) y suma la carta a la colección de quien la compró. Con la impresión del catálogo entra
como copia a su lista «Compras»; sin ella (un token, que el catálogo no tiene) queda la marca
"ya la tengo" de `dim_coleccion`. Cualquiera de las dos apaga la carta para esa persona
(`quien_la_tiene`, `catalogo.md`): deja de buscarse si nadie más la necesita.
"""
from datetime import datetime, timezone
from typing import List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.db import coleccion as db_coleccion
from src.db.models import Coleccion, Compra, Tienda
from src.db.wishlist import marcar_en_coleccion
from src.utils.logger import get_logger
from src.db.nombres import guardado

logger = get_logger(__name__)

DESTINO_COPIA = "copia"
DESTINO_MARCA = "marca"
# Ya tenía la marca "ya la tengo" antes de comprar: anular no tiene nada que deshacer.
DESTINO_YA_LA_TENIA = "ya_la_tenia"


def _clave_copia(compra: Compra) -> dict:
    return {"scryfall_id": compra.scryfall_id, "acabado": compra.acabado_copia, "idioma": (compra.idioma or "en").lower(),
            "estado": compra.estado or "NM", "proxy": False, "firmada": False, "alterada": False, "mal_impresa": False}


def registrar_compra(session: Session, datos: dict, copia: Optional[dict]) -> Compra:
    """Guarda la compra y suma la carta a la colección de `datos["persona"]`. Hace commit.

    `datos` trae las columnas de `fact_compra` (sin `destino` ni la impresión); `copia`, la
    copia lista para `dim_copia` (con su `cantidad`), o None para dejar la marca. Levanta
    `ValueError` si la tienda no existe.
    """
    tienda = session.scalars(select(Tienda).where(Tienda.nombre == datos["tienda"])).first()
    if tienda is None:
        raise ValueError(f"No hay ninguna tienda '{datos['tienda']}'.")
    campos = {k: v for k, v in datos.items() if k != "tienda"}
    compra = Compra(tienda_id=tienda.id, destino=DESTINO_COPIA if copia else DESTINO_MARCA, **campos)
    if copia:
        compra.scryfall_id, compra.set_code = copia["scryfall_id"], copia["set_code"]
        compra.numero, compra.acabado_copia = copia["numero"], copia["acabado"]
    session.add(compra)
    session.flush()
    if copia:
        db_coleccion.agregar_copia(session, compra.persona, copia, lista=db_coleccion.LISTA_COMPRAS, commit=False)
        session.commit()
    else:
        ya_la_tenia = session.scalars(select(Coleccion.id).where(
            Coleccion.dueno == compra.persona, Coleccion.carta_nombre == compra.carta_nombre)).first() is not None
        if ya_la_tenia:
            compra.destino = DESTINO_YA_LA_TENIA
            session.commit()
        else:
            # `marcar_en_coleccion` hace su commit, que también confirma la compra.
            marcar_en_coleccion(session, compra.persona, compra.carta_nombre, True)
    logger.info(f"Compra: {compra.carta_nombre} x{compra.cantidad} en {compra.pedido} por "
                f"${compra.pagado:,.0f} c/u para {compra.persona} ({compra.destino}).")
    return compra


def anular_compra(session: Session, compra_id: int) -> Compra:
    """Anula una compra registrada por error: queda en la tabla con `anulada_utc` y sale de la
    colección lo que sumó (la copia de «Compras», o la marca si ninguna otra compra vigente de esa
    persona la sostiene). Hace commit. Levanta `ValueError` si no existe o ya estaba anulada."""
    compra = session.get(Compra, compra_id)
    if compra is None:
        raise ValueError(f"No hay ninguna compra {compra_id}.")
    if compra.anulada_utc is not None:
        raise ValueError("Esa compra ya estaba anulada.")
    compra.anulada_utc = datetime.now(timezone.utc)
    if compra.destino == DESTINO_COPIA:
        db_coleccion.restar_copia(session, compra.persona, db_coleccion.LISTA_COMPRAS, _clave_copia(compra),
                                  compra.cantidad)
    elif compra.destino == DESTINO_MARCA:
        # Otra compra vigente de la misma carta la sostiene, también una «ya la tenía»: esa salió
        # así justamente porque esta había puesto la marca (lo encontró `revisor-reglas`). La marca
        # pasa a ser suya: si después se anula también, ya no queda nadie y se va.
        otra = session.scalars(select(Compra).where(
            Compra.persona == compra.persona, Compra.carta_nombre == compra.carta_nombre,
            Compra.destino.in_((DESTINO_MARCA, DESTINO_YA_LA_TENIA)), Compra.anulada_utc.is_(None),
            Compra.id != compra.id).order_by(Compra.id)).first()
        if otra is not None:
            otra.destino = DESTINO_MARCA
        else:
            # La compra guarda el nombre de entonces; la marca, el de hoy (`unificar_nombres.py`).
            marca = session.scalars(select(Coleccion).where(
                Coleccion.dueno == compra.persona,
                Coleccion.carta_nombre.in_({compra.carta_nombre, guardado(session, compra.carta_nombre)}))).first()
            if marca is not None:
                session.delete(marca)
    session.commit()
    logger.info(f"Compra {compra_id} anulada: {compra.carta_nombre} de {compra.persona}.")
    return compra


def listar_compras(session: Session, persona: Optional[str] = None, con_anuladas: bool = True) -> List[Compra]:
    """Las compras, la más reciente primero (con su tienda cargada)."""
    consulta = select(Compra).order_by(Compra.comprada_utc.desc(), Compra.id.desc())
    if persona:
        consulta = consulta.where(Compra.persona == persona)
    if not con_anuladas:
        consulta = consulta.where(Compra.anulada_utc.is_(None))
    compras = list(session.scalars(consulta))
    for c in compras:
        _ = c.tienda  # se carga antes de cerrar la sesión
    return compras
