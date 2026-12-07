"""Consultas sobre `dim_tienda_entrega` (cómo llega la carta y cuánto cuesta).

La entrega dejó de ser un puñado de columnas de `dim_tiendas` porque no es un
atributo de la tienda: son varias filas. Una tienda ofrece retiro y despacho a
la vez, con precios, umbrales y comunas distintos, y con `costo_envio` +
`retiro_en_tienda` eso no se podía escribir — el retiro quedaba de adorno y una
tienda con retiro gratis perdía en el ranking contra una que despacha por
$4.000.
"""

from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.db.models import EntregaPersona, Tienda, TiendaEntrega
from src.db.wishlist import DUENO_POR_DEFECTO
from src.utils.logger import get_logger

logger = get_logger(__name__)

# Modalidades reconocidas, con su etiqueta para el dashboard. La clave es lo que
# se guarda; agregar una nueva es agregarla acá, no inventar un string suelto en
# la vista.
MODALIDADES: Dict[str, str] = {
    "envio_domicilio": "Envío a domicilio",
    "retiro_tienda": "Retiro en tienda",
    "punto_despacho": "Punto de despacho",
}

# Campos editables con su validación. Mismo criterio que
# `CONDICIONES_EDITABLES`: un umbral negativo o un plazo absurdo no fallan
# solos, se propagan callados al `Precio_Total_CLP` de toda la tienda.
ENTREGA_EDITABLE: Dict[str, Any] = {
    "costo": {"tipo": float, "min": 0.0, "obligatorio": True},
    "gratis_desde": {"tipo": float, "min": 0.0, "obligatorio": False},
    "plazo_dias": {"tipo": int, "min": 0, "max": 365, "obligatorio": False},
    "comuna": {"tipo": str, "obligatorio": False},
    "preferida": {"tipo": bool, "obligatorio": True},
}


# Con qué recibe una persona que no eligió (2026-12-07, decisión del usuario): el envío sirve
# viva donde viva; el retiro supone que la tienda le queda cerca.
MODALIDAD_POR_DEFECTO = "envio_domicilio"


class ModalidadDesconocida(ValueError):
    """La modalidad no está en `MODALIDADES`.

    Se levanta en vez de guardar el string tal cual: una modalidad mal tipeada
    no rompe nada visible, simplemente nunca la elige la analítica y la tienda
    queda comparándose como si la entrega fuera gratis.
    """


def listar_entregas(session: Session, tienda_id: Optional[int] = None) -> List[TiendaEntrega]:
    """Modalidades registradas, ordenadas por tienda y con la preferida primero."""
    consulta = select(TiendaEntrega).order_by(
        TiendaEntrega.tienda_id, TiendaEntrega.preferida.desc(), TiendaEntrega.costo
    )
    if tienda_id is not None:
        consulta = consulta.where(TiendaEntrega.tienda_id == tienda_id)
    return list(session.execute(consulta).scalars().all())


def entrega_preferida(session: Session, tienda_id: int) -> Optional[TiendaEntrega]:
    """Con qué modalidad se compara esta tienda.

    La marcada como preferida; si no hay ninguna, la más barata. `None` si la
    tienda no declaró ninguna modalidad, y en ese caso la analítica la trata
    como si no cobrara entrega — que es lo mismo que hacía antes de existir esta
    tabla, y por eso conviene completarlas.

    Es el mismo criterio que aplica la consulta del snapshot vigente; vive
    también acá para que el dashboard pueda mostrar cuál va a ganar sin repetir
    el SQL.
    """
    entregas = listar_entregas(session, tienda_id)
    return entregas[0] if entregas else None


def _normalizar_campo(columna: str, valor: Any) -> Any:
    """Valida y convierte un valor editado. Levanta `ValueError` si no sirve."""
    regla = ENTREGA_EDITABLE[columna]

    if regla["tipo"] is bool:
        return bool(valor)

    if regla["tipo"] is str:
        texto = str(valor).strip() if valor is not None else ""
        return texto or None

    vacio = (0.0 if regla["tipo"] is float else 0) if regla["obligatorio"] else None

    # Numéricos: vacío es "sin dato". En los obligatorios eso es cero (no
    # cobra), en los opcionales es NULL (el beneficio no existe).
    if valor is None or (isinstance(valor, str) and not valor.strip()):
        return vacio

    numero = float(valor)
    if numero != numero:  # NaN, lo que manda el editor al borrar la celda
        return vacio

    if numero < regla["min"]:
        raise ValueError(f"{columna} no puede ser menor que {regla['min']:g} (llegó {numero:g})")
    if "max" in regla and numero > regla["max"]:
        raise ValueError(f"{columna} no puede superar {regla['max']:g} (llegó {numero:g})")

    return regla["tipo"](numero)


def _marcar_unica_preferida(session: Session, entrega: TiendaEntrega) -> None:
    """Deja a `entrega` como la única preferida de su tienda.

    La invariante se sostiene acá y no con una restricción de la base porque
    SQLite no tiene índices únicos parciales portables. Sin esto, dos preferidas
    conviven y cuál gana lo decide el desempate por precio: la tabla diría una
    cosa y el ranking haría otra.
    """
    for otra in listar_entregas(session, entrega.tienda_id):
        if otra.id != entrega.id and otra.preferida:
            otra.preferida = False


def guardar_entrega(
    session: Session,
    tienda_id: int,
    modalidad: str,
    costo: float = 0.0,
    gratis_desde: Optional[float] = None,
    plazo_dias: Optional[int] = None,
    comuna: Optional[str] = None,
    preferida: bool = False,
) -> TiendaEntrega:
    """Da de alta o actualiza una modalidad de entrega de la tienda."""
    if modalidad not in MODALIDADES:
        raise ModalidadDesconocida(
            f"'{modalidad}' no es una modalidad válida. Opciones: {', '.join(MODALIDADES)}."
        )

    entrega = session.execute(
        select(TiendaEntrega).where(
            TiendaEntrega.tienda_id == tienda_id, TiendaEntrega.modalidad == modalidad
        )
    ).scalar_one_or_none()

    if entrega is None:
        entrega = TiendaEntrega(tienda_id=tienda_id, modalidad=modalidad)
        session.add(entrega)

    entrega.costo = float(costo or 0.0)
    entrega.gratis_desde = float(gratis_desde) if gratis_desde is not None else None
    entrega.plazo_dias = int(plazo_dias) if plazo_dias is not None else None
    entrega.comuna = (comuna or "").strip() or None
    entrega.preferida = bool(preferida)

    # Necesita id para poder desmarcar a las demás sin desmarcarse a sí misma.
    session.flush()
    if entrega.preferida:
        _marcar_unica_preferida(session, entrega)

    session.commit()
    logger.info(
        f"Entrega guardada: tienda {tienda_id}, {modalidad}, costo {entrega.costo:g}"
        f"{' (preferida)' if entrega.preferida else ''}."
    )
    return entrega


def eliminar_entrega(session: Session, tienda_id: int, modalidad: str) -> bool:
    """Saca una modalidad. Devuelve False si no estaba registrada."""
    entrega = session.execute(
        select(TiendaEntrega).where(
            TiendaEntrega.tienda_id == tienda_id, TiendaEntrega.modalidad == modalidad
        )
    ).scalar_one_or_none()

    if entrega is None:
        return False

    session.delete(entrega)
    session.commit()
    logger.info(f"Entrega eliminada: tienda {tienda_id}, {modalidad}.")
    return True


def aplicar_cambios_entregas(
    session: Session,
    cambios: Dict[Any, Dict[str, Any]],
    filas: List[Dict[str, Any]],
) -> Tuple[List[str], List[str]]:
    """Persiste las modalidades editadas en la grilla del dashboard.

    Mismo contrato que `aplicar_cambios_condiciones_tiendas`: `cambios` llega
    como `{posición de la fila: {columna: valor}}` y las posiciones se resuelven
    contra `filas`, que debe ser la lista dibujada, en ese mismo orden.

    Devuelve `(descripciones aplicadas, errores)`. Un valor fuera de rango no
    tumba el resto de la edición: se descarta esa columna y se informa, porque
    la grilla manda varias celdas juntas y perder las buenas por una mala sería
    peor que el error.
    """
    aplicados: List[str] = []
    errores: List[str] = []

    for posicion, campos in cambios.items():
        editadas = {c: v for c, v in campos.items() if c in ENTREGA_EDITABLE}
        if not editadas:
            continue

        fila = filas[int(posicion)]
        entrega = session.get(TiendaEntrega, fila["id"])
        if entrega is None:
            logger.warning(f"La entrega id={fila['id']} ya no existe; se omite el cambio.")
            continue

        etiqueta = fila.get("tienda", entrega.tienda_id)

        for columna, valor in editadas.items():
            try:
                normalizado = _normalizar_campo(columna, valor)
            except (TypeError, ValueError) as e:
                errores.append(f"{etiqueta}: {e}")
                logger.warning(f"Entrega rechazada en {etiqueta}: {e}")
                continue

            setattr(entrega, columna, normalizado)
            aplicados.append(f"{etiqueta}, {columna} = {normalizado}")

        if entrega.preferida:
            _marcar_unica_preferida(session, entrega)

    session.commit()

    if aplicados:
        logger.info(f"Modalidades de entrega actualizadas: {len(aplicados)} campo(s).")

    return aplicados, errores


# Card Kingdom es el benchmark de valor de mercado, no una compra que se vaya a
# hacer: la analítica nunca le aplica costos (Reglas de Negocio #7), así que
# pedir su modalidad de entrega sería pedir un dato que nadie va a usar.
# Se lo reconoce por el dominio, igual que en `calcular_benchmark_dolar_efectivo`;
# el día que haya un segundo benchmark esto pide un flag en `dim_tiendas`.
_DOMINIO_BENCHMARK = "cardkingdom"


def tiendas_sin_entrega(session: Session) -> List[str]:
    """Tiendas activas que no declararon ninguna modalidad.

    Se comparan como si la entrega fuera gratis, así que quedan favorecidas en
    el ranking sin que nadie lo haya decidido. El dashboard lo avisa.
    """
    con_entrega = select(TiendaEntrega.tienda_id).distinct()
    return [
        nombre
        for (nombre,) in session.execute(
            select(Tienda.nombre)
            .where(
                Tienda.activa.is_(True),
                Tienda.id.not_in(con_entrega),
                Tienda.url_base.not_like(f"%{_DOMINIO_BENCHMARK}%"),
            )
            .order_by(Tienda.nombre)
        ).all()
    ]


# --- La entrega de cada persona (2026-12-07) --------------------------------
# La modalidad es decisión de cada uno: «yo no puedo decidir si comprar en una tienda particular
# es más beneficioso para todos o solo para mí». La del administrador sigue siendo `preferida`
# (la usan la corrida, las alertas, el reporte y el móvil, que son suyos); la de los demás vive
# en `dim_entrega_persona`. Lo que ofrece cada tienda y cuánto cuesta lo sigue diciendo
# `dim_tienda_entrega`, que configura el administrador.

def es_del_administrador(persona: Optional[str]) -> bool:
    """`None` es la vista del administrador (todas las personas), que mira con su entrega."""
    return persona is None or persona == DUENO_POR_DEFECTO


def _elegir(entregas: List[TiendaEntrega], modalidad: Optional[str]) -> Optional[TiendaEntrega]:
    """La elegida si la tienda la sigue ofreciendo; si no, el envío; si no despacha, la más barata."""
    if not entregas:
        return None
    por_modalidad = {e.modalidad: e for e in entregas}
    if modalidad in por_modalidad:
        return por_modalidad[modalidad]
    if MODALIDAD_POR_DEFECTO in por_modalidad:
        return por_modalidad[MODALIDAD_POR_DEFECTO]
    return min(entregas, key=lambda e: (float(e.costo or 0), e.id))


def elecciones_de(session: Session, persona: str) -> Dict[int, str]:
    """`{tienda_id: modalidad}` de lo que eligió una persona (no el administrador)."""
    filas = session.execute(
        select(EntregaPersona.tienda_id, EntregaPersona.modalidad).where(EntregaPersona.persona == persona)
    ).all()
    return {tienda_id: modalidad for tienda_id, modalidad in filas}


def entrega_de(session: Session, persona: Optional[str], tienda_id: int) -> Optional[TiendaEntrega]:
    """Con qué modalidad se le compara esta tienda a esta persona. `None` si la tienda no
    declaró ninguna (la analítica la trata como si no cobrara entrega)."""
    if es_del_administrador(persona):
        return entrega_preferida(session, tienda_id)
    return _elegir(listar_entregas(session, tienda_id), elecciones_de(session, persona).get(tienda_id))


def entregas_por_tienda(session: Session, persona: Optional[str]) -> Dict[int, TiendaEntrega]:
    """`entrega_de` de todas las tiendas que declaran alguna modalidad, de una vez."""
    por_tienda: Dict[int, List[TiendaEntrega]] = {}
    for entrega in listar_entregas(session):
        por_tienda.setdefault(entrega.tienda_id, []).append(entrega)
    if es_del_administrador(persona):
        return {tienda_id: entregas[0] for tienda_id, entregas in por_tienda.items()}
    elegidas = elecciones_de(session, persona)
    return {tienda_id: _elegir(entregas, elegidas.get(tienda_id)) for tienda_id, entregas in por_tienda.items()}


def elegir_entrega(session: Session, persona: str, tienda_id: int, modalidad: str) -> TiendaEntrega:
    """Cómo recibe esta persona de esta tienda. Re-evalúa también las corridas ya cargadas
    (Reglas #7: es configuración). Una modalidad que la tienda no ofrece no se guarda."""
    entregas = listar_entregas(session, tienda_id)
    fila = next((e for e in entregas if e.modalidad == modalidad), None)
    if fila is None:
        raise ModalidadDesconocida(f"Esa tienda no ofrece '{MODALIDADES.get(modalidad, modalidad)}'.")
    if es_del_administrador(persona):
        fila.preferida = True
        _marcar_unica_preferida(session, fila)
    else:
        eleccion = session.execute(
            select(EntregaPersona).where(EntregaPersona.persona == persona, EntregaPersona.tienda_id == tienda_id)
        ).scalar_one_or_none()
        if eleccion is None:
            session.add(EntregaPersona(persona=persona, tienda_id=tienda_id, modalidad=modalidad))
        else:
            eleccion.modalidad = modalidad
    session.commit()
    logger.info(f"Entrega: {persona} recibe de la tienda {tienda_id} por {modalidad}.")
    return fila
