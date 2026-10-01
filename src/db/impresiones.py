"""Impresiones aceptadas por token (`dim_token_impresion`).

Es la respuesta a "¿cuál de todos los Plant es el que busco?". El nombre agrupa
a una familia de tokens distintos y el ranking se quedaba con el más barato, así
que la wishlist necesitaba poder decir *qué impresión* sirve. Las tiendas la
publican —`TXLN`, "Ixalan Tokens", "Ixalan"— y `src/identidad_tokens.py` la
saca de Scryfall a partir de `generado_por`.

Como la tasa o las condiciones de entrega, esto es **configuración y no
historial**: apagar una impresión re-evalúa también las corridas ya cargadas.

Un token sin ninguna fila se comporta como antes (gana el más barato): la tabla
es una restricción que se agrega token por token, no un requisito para buscar.
"""

from typing import Dict, Iterable, List, Optional, Set, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.utils.logger import get_logger
from src.utils.parsers import normalizar_edicion

from .models import TokenImpresion, Wishlist

logger = get_logger(__name__)


def listar_impresiones(
    session: Session, carta_nombre: Optional[str] = None
) -> List[TokenImpresion]:
    """Las impresiones declaradas, de un token o de todos."""
    consulta = select(TokenImpresion)
    if carta_nombre:
        consulta = consulta.where(TokenImpresion.carta_nombre == carta_nombre)
    return list(
        session.execute(
            consulta.order_by(TokenImpresion.carta_nombre, TokenImpresion.set_code)
        ).scalars().all()
    )


def guardar_identidad(session, identidad) -> int:
    """Escribe la identidad de un token: su ficha y sus impresiones.

    Es idempotente y **conserva lo que el usuario decidió**: una impresión que
    ya estaba apagada sigue apagada aunque Scryfall la vuelva a listar. Volver
    a identificar un token no puede deshacer a mano un "esta no la quiero".

    Las impresiones que Scryfall ya no lista se borran: dejaron de existir como
    impresión de ese token (o la identificación anterior era de otro token).
    Devuelve cuántas quedaron.
    """
    apagadas = {
        fila.set_code
        for fila in listar_impresiones(session, identidad.carta_nombre)
        if not fila.aceptada
    }

    for fila in listar_impresiones(session, identidad.carta_nombre):
        session.delete(fila)
    session.flush()

    # Una fila por set: `uq_token_impresion` lo exige, y un set con el mismo
    # token en varias ilustraciones (el Hero de TFIN son 16) hacía caer la
    # tanda entera. `_impresiones_de_oracle` ya las junta; esto es la red.
    unicas = {}
    for impresion in identidad.impresiones:
        unicas.setdefault(impresion.set_code, impresion)

    for impresion in unicas.values():
        session.add(
            TokenImpresion(
                carta_nombre=identidad.carta_nombre,
                set_code=impresion.set_code,
                set_nombre=impresion.set_nombre,
                padre_code=impresion.padre_code,
                padre_nombre=impresion.padre_nombre,
                numero=impresion.numero,
                aceptada=impresion.set_code not in apagadas,
            )
        )

    fila_wishlist = session.execute(
        select(Wishlist).where(Wishlist.carta_nombre == identidad.carta_nombre)
    ).scalar_one_or_none()
    if fila_wishlist is not None:
        fila_wishlist.ficha = identidad.ficha
        fila_wishlist.scryfall_oracle_id = identidad.oracle_id
        fila_wishlist.token_homonimo = bool(getattr(identidad, "homonima", False))

    session.commit()
    logger.info(
        f"Identidad guardada para '{identidad.carta_nombre}': {identidad.ficha} "
        f"({len(unicas)} impresión/es)."
    )
    return len(unicas)


def aplicar_cambios_impresiones(
    session: Session, cambios: Dict[int, dict], filas: List[dict]
) -> Tuple[List[str], List[str]]:
    """Persiste los toggles de la grilla. Devuelve `(aceptadas, apagadas)`.

    `cambios` viene con la **posición** de la fila editada, como lo entrega
    `st.data_editor`, y `filas` es la lista que se dibujó: el id sale de ahí y
    no de la posición, que es el bug clásico de editar la fila de al lado.
    """
    aceptadas, apagadas = [], []
    for posicion, cambio in cambios.items():
        if 'aceptada' not in cambio or posicion >= len(filas):
            continue
        fila = session.get(TokenImpresion, filas[posicion]['id'])
        if fila is None:
            continue
        fila.aceptada = bool(cambio['aceptada'])
        etiqueta = f"{fila.carta_nombre} · {fila.set_code}"
        (aceptadas if fila.aceptada else apagadas).append(etiqueta)

    if aceptadas or apagadas:
        session.commit()
    return aceptadas, apagadas


def borrar_impresiones(session: Session, carta_nombre: str) -> int:
    """Saca todas las impresiones de un token: vuelve a competir por precio."""
    filas = listar_impresiones(session, carta_nombre)
    for fila in filas:
        session.delete(fila)
    fila_wishlist = session.execute(
        select(Wishlist).where(Wishlist.carta_nombre == carta_nombre)
    ).scalar_one_or_none()
    if fila_wishlist is not None:
        fila_wishlist.ficha = None
        fila_wishlist.scryfall_oracle_id = None
        fila_wishlist.token_homonimo = False
    session.commit()
    return len(filas)


def alias_de_impresion(impresion: TokenImpresion, solo_propios: bool = False) -> Set[str]:
    """Con qué textos nombra cada tienda a esta impresión, ya normalizados.

    Los cuatro alias son necesarios y ninguno alcanza solo: el marketplace y
    catlotus escriben el código del set de tokens (`TXLN`), oasisgames su nombre
    ("Ixalan Tokens") y Card Kingdom el del set padre ("Ixalan").

    `solo_propios` deja solo los del set de tokens, **sin** sacarles la palabra
    "tokens" ("bloomburrowtokens", no "bloomburrow"): es la vara de las tiendas
    locales para un token homónimo de una carta (ver `alias_locales_por_token`).
    """
    if solo_propios:
        return {
            normalizar_edicion(c, estricta=True)
            for c in (impresion.set_code, impresion.set_nombre) if c
        }
    candidatos = (
        impresion.set_code,
        impresion.set_nombre,
        impresion.padre_code,
        impresion.padre_nombre,
    )
    return {normalizar_edicion(c) for c in candidatos if c}


def _alias_aceptados(session: Session, solo_propios: bool, tokens: Optional[Set[str]] = None):
    mapa: Dict[str, Set[str]] = {}
    for impresion in listar_impresiones(session):
        if not impresion.aceptada:
            continue
        if tokens is not None and impresion.carta_nombre not in tokens:
            continue
        mapa.setdefault(impresion.carta_nombre, set()).update(
            alias_de_impresion(impresion, solo_propios=solo_propios)
        )
    return {nombre: alias for nombre, alias in mapa.items() if alias}


def alias_por_token(session: Session) -> Dict[str, Set[str]]:
    """Por token, los alias de sus impresiones **aceptadas**.

    Un token cuyas impresiones están todas apagadas no aparece en el mapa: sin
    impresión aceptada no hay con qué filtrar, y dejarlo con un conjunto vacío
    descartaría todas sus ofertas, que no es lo que apagarlas quiso decir.
    """
    return _alias_aceptados(session, solo_propios=False)


def alias_locales_por_token(session: Session) -> Dict[str, Set[str]]:
    """Para los tokens homónimos de una carta, los alias que valen fuera de CK.

    El Offspring de `Coruscation Mage` es un token "Coruscation Mage" del set
    `TBLB`, cuyo padre es `BLB`: el set de la carta. Card Kingdom publica el
    token bajo "Bloomburrow" pero su índice de tokens solo admite productos que
    dicen "Token", así que ahí el padre es seguro. En las tiendas locales no:
    magic4ever y el marketplace publican los tokens pelados, y aceptar `BLB`
    hacía ganar a la carta a $1.800 (2026-09-26). Por eso, para esos tokens, las
    tiendas locales se miden solo contra el set de tokens (`TBLB`, "Bloomburrow
    Tokens" completo).

    Los tokens no homónimos no aparecen: para ellos vale `alias_por_token`.
    """
    homonimos = {
        nombre for (nombre,) in session.execute(
            select(Wishlist.carta_nombre).where(Wishlist.token_homonimo.is_(True))
        ).all()
    }
    if not homonimos:
        return {}
    return _alias_aceptados(session, solo_propios=True, tokens=homonimos)


def fichas_de_tokens(session: Session) -> Dict[str, str]:
    """Qué es cada token, para mostrarlo al lado de su nombre en el tablero."""
    filas = session.execute(
        select(Wishlist.carta_nombre, Wishlist.ficha).where(Wishlist.ficha.isnot(None))
    ).all()
    return {nombre: ficha for nombre, ficha in filas}


def tokens_sin_identidad(session: Session, solo_activos: bool = True) -> List[Wishlist]:
    """Tokens de la wishlist a los que todavía no se les preguntó a Scryfall."""
    consulta = select(Wishlist).where(Wishlist.tipo == "token")
    if solo_activos:
        consulta = consulta.where(Wishlist.activa.is_(True))
    identificados = {fila.carta_nombre for fila in listar_impresiones(session)}
    return [
        fila
        for fila in session.execute(consulta.order_by(Wishlist.carta_nombre)).scalars().all()
        if fila.carta_nombre not in identificados
    ]
