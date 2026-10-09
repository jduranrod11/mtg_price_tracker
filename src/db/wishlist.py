"""Consultas sobre `dim_wishlist` (catálogo de cartas objetivo).

Reemplaza al diccionario `CARTAS_TARGET` que vivía incrustado en `main.py`:
agregar, sacar o recategorizar una carta ya no es editar código.
"""

from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session
from sqlalchemy.sql import Select

from src.db.models import Mazo, Wishlist
from src.utils.logger import get_logger
from src.utils.tokens import nombre_canonico_token

logger = get_logger(__name__)

# Tipos de entrada de la wishlist. Un emblema es un token a estos efectos: se
# busca y se compara igual, y tampoco pertenece a un mazo.
TIPO_CARTA = "carta"
TIPO_TOKEN = "token"
TIPOS = (TIPO_CARTA, TIPO_TOKEN)


class WishlistVacia(RuntimeError):
    """No hay ninguna carta activa que rastrear.

    Aborta la corrida en vez de dejarla pasar en vacío: un run sin cartas
    escribiría cero filas y, por la regla de "última ejecución por tienda"
    (CLAUDE.md, Reglas #2), no rompería nada visible — simplemente el
    dashboard se quedaría mostrando datos viejos sin explicación.
    """


def _solo_activas(consulta: Select) -> Select:
    """Acota una consulta sobre `dim_wishlist` a lo que se sale a buscar.

    Activa es la carta encendida **y** su mazo encendido (`dim_mazo`). Un mazo
    sin fila está encendido, y un token —sin mazo— depende solo de su fila: por
    eso el cruce es externo y el NULL cuenta como encendido.
    """
    return consulta.outerjoin(Mazo, Mazo.nombre == Wishlist.mazo).where(
        Wishlist.activa.is_(True),
        or_(Mazo.activo.is_(None), Mazo.activo.is_(True)),
    )


def mazos_apagados(session: Session) -> Set[str]:
    """Nombres de los mazos apagados en `dim_mazo`."""
    return set(session.execute(select(Mazo.nombre).where(Mazo.activo.is_(False))).scalars())


def obtener_wishlist_activa(session: Session) -> Dict[str, str]:
    """Catálogo objetivo como `{nombre de carta: mazo}`, solo las activas.

    Devuelve la misma forma que tenía `CARTAS_TARGET`, para que el resto del
    pipeline no distinga si el catálogo vino del código o de la base. Una carta
    de un mazo apagado no entra aunque ella esté activa.
    """
    filas = session.execute(
        _solo_activas(select(Wishlist.carta_nombre, Wishlist.mazo))
        .order_by(Wishlist.mazo, Wishlist.carta_nombre)
    ).all()
    apagados = mazos_apagados(session)

    if not filas:
        raise WishlistVacia(
            "No hay cartas activas en `dim_wishlist`. Siembra el catálogo con "
            "`uv run scripts/sembrar_catalogo.py` o reactiva alguna carta o mazo antes "
            "de correr el pipeline."
        )

    catalogo = {nombre: mazo for nombre, mazo in filas}
    detalle = f" Mazos apagados: {', '.join(sorted(apagados))}." if apagados else ""
    logger.info(f"Wishlist cargada desde la BD: {len(catalogo)} cartas activas.{detalle}")
    return catalogo


def tipos_wishlist(session: Session, nombres: Iterable[str]) -> Dict[str, str]:
    """`{nombre: tipo}` para los nombres pedidos; lo que no está en la wishlist es carta.

    Lo usa el pipeline al sincronizar `dim_cartas`: el tipo vive en la
    wishlist y no en el diccionario `{nombre: mazo}` que recorre el resto,
    para no cambiarle la forma a lo que ya consumen los extractores.
    """
    nombres = list(nombres)
    if not nombres:
        return {}
    filas = session.execute(
        select(Wishlist.carta_nombre, Wishlist.tipo).where(Wishlist.carta_nombre.in_(nombres))
    ).all()
    tipos = {nombre: tipo for nombre, tipo in filas}
    return {nombre: tipos.get(nombre, TIPO_CARTA) for nombre in nombres}


def agregar_a_wishlist(
    session: Session,
    carta_nombre: str,
    mazo: Optional[str] = None,
    activa: bool = True,
    tipo: str = TIPO_CARTA,
    generado_por: Optional[str] = None,
) -> Wishlist:
    """Da de alta una carta o token en la wishlist, o la actualiza si ya existe.

    El nombre debe ir exactamente como en Scryfall, con ` // ` en las cartas
    dobles y split: con una sola barra no calza con ninguna tienda y la carta
    desaparece del seguimiento en silencio (CLAUDE.md, Catálogo de cartas).

    Un **token** (`tipo=TIPO_TOKEN`) se guarda con la marca puesta en cada cara,
    como lo nombra Card Kingdom: se puede pasar ``Bird`` o ``Elephant //
    Zombie`` y queda ``Bird Token`` / ``Elephant Token // Zombie Token``; un
    emblema se pasa ya con su marca (``Ral, Crackling Wit Emblem``). Esa marca
    es lo que hace que los extractores lo comparen como token. No lleva mazo
    —lo genera cualquier carta con el efecto— sino `generado_por`.
    """
    if tipo not in TIPOS:
        raise ValueError(f"Tipo desconocido '{tipo}': debe ser uno de {TIPOS}.")

    if tipo == TIPO_TOKEN:
        carta_nombre = nombre_canonico_token(carta_nombre)
        mazo = None
    else:
        generado_por = None

    entrada = session.execute(
        select(Wishlist).where(Wishlist.carta_nombre == carta_nombre)
    ).scalar_one_or_none()

    if entrada is None:
        entrada = Wishlist(
            carta_nombre=carta_nombre, mazo=mazo, activa=activa,
            tipo=tipo, generado_por=generado_por,
        )
        session.add(entrada)
    else:
        entrada.mazo = mazo
        entrada.activa = activa
        entrada.tipo = tipo
        entrada.generado_por = generado_por

    session.commit()
    return entrada


def desactivar_carta(session: Session, carta_nombre: str) -> bool:
    """Saca una carta de las próximas corridas sin borrar su historial.

    Devuelve False si la carta no estaba en la wishlist.
    """
    entrada = session.execute(
        select(Wishlist).where(Wishlist.carta_nombre == carta_nombre)
    ).scalar_one_or_none()

    if entrada is None:
        logger.warning(f"'{carta_nombre}' no está en la wishlist: nada que desactivar.")
        return False

    entrada.activa = False
    session.commit()
    logger.info(f"'{carta_nombre}' desactivada: sale de las próximas corridas.")
    return True


def aplicar_cambios_activa(
    session: Session,
    cambios: Dict[Any, Dict[str, Any]],
    filas: List[Dict[str, Any]],
) -> Tuple[List[str], List[str]]:
    """Aplica un lote de cambios de `activa` hecho sobre una grilla.

    `cambios` viene con la forma que usa el editor de tablas del dashboard:
    `{posición de la fila: {columna: valor nuevo}}`. Las posiciones se
    resuelven contra `filas`, que debe ser exactamente la lista que se dibujó
    —filtrada y en el mismo orden—, porque el editor no reporta el id.

    Devuelve `(activadas, desactivadas)` con los nombres afectados. Vive acá y
    no en el dashboard para poder probar el mapeo posición → carta: un
    off-by-one desactivaría la carta de al lado y no se notaría hasta que
    faltara en la próxima corrida.
    """
    activadas: List[str] = []
    desactivadas: List[str] = []

    for posicion, campos in cambios.items():
        if "activa" not in campos:
            continue

        fila = filas[int(posicion)]
        nombre = fila["carta_nombre"]

        if campos["activa"]:
            # Reactivar es un alta sobre una fila que ya existe: hay que
            # devolverle su mazo, tipo y origen, porque `agregar_a_wishlist`
            # los reescribe.
            agregar_a_wishlist(
                session, nombre, fila.get("mazo") or None, activa=True,
                tipo=fila.get("tipo") or TIPO_CARTA,
                generado_por=fila.get("generado_por") or None,
            )
            activadas.append(nombre)
        else:
            desactivar_carta(session, nombre)
            desactivadas.append(nombre)

    return activadas, desactivadas


def listar_wishlist(session: Session, solo_activas: bool = False) -> List[Wishlist]:
    """Wishlist completa (o solo las activas): cartas por mazo y nombre, tokens al final.

    `solo_activas` descuenta también las cartas de un mazo apagado.
    """
    consulta = select(Wishlist).order_by(Wishlist.tipo, Wishlist.mazo, Wishlist.carta_nombre)
    if solo_activas:
        consulta = _solo_activas(consulta)
    return list(session.execute(consulta).scalars().all())


def listar_mazos(session: Session) -> List[Dict[str, Any]]:
    """Los mazos que tienen cartas en la wishlist, con su interruptor y sus cuentas.

    `activas` cuenta las cartas encendidas una por una, sin mirar el mazo: es
    lo que vuelve a buscarse si se enciende.
    """
    filas = session.execute(
        select(
            Wishlist.mazo,
            func.count(Wishlist.id),
            func.sum(case((Wishlist.activa.is_(True), 1), else_=0)),
        )
        .where(Wishlist.mazo.is_not(None), Wishlist.mazo != "")
        .group_by(Wishlist.mazo)
        .order_by(Wishlist.mazo)
    ).all()
    apagados = mazos_apagados(session)
    return [
        {"nombre": mazo, "activo": mazo not in apagados, "cartas": int(cartas), "activas": int(activas or 0)}
        for mazo, cartas, activas in filas
    ]


def cambiar_mazo_activo(session: Session, nombre: str, activo: bool) -> int:
    """Enciende o apaga un mazo entero. Devuelve cuántas cartas tiene.

    No toca el `activa` de sus cartas: apagado y vuelto a encender, cada carta
    queda como estaba (la ya comprada sigue apagada). Levanta `ValueError` si
    ninguna carta de la wishlist es de ese mazo, para que un nombre mal escrito
    no deje una fila huérfana que apague un mazo que todavía no existe.
    """
    cartas = session.execute(
        select(func.count(Wishlist.id)).where(Wishlist.mazo == nombre)
    ).scalar_one()
    if not cartas:
        raise ValueError(f"Ninguna carta de la wishlist es del mazo '{nombre}'.")

    fila = session.execute(select(Mazo).where(Mazo.nombre == nombre)).scalar_one_or_none()
    if fila is None:
        session.add(Mazo(nombre=nombre, activo=activo))
    else:
        fila.activo = activo
    session.commit()
    logger.info(
        f"Mazo '{nombre}' {'encendido' if activo else 'apagado'}: "
        f"{cartas} carta(s) {'vuelven a' if activo else 'dejan de'} buscarse."
    )
    return int(cartas)
