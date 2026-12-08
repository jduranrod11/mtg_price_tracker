"""Consultas sobre `dim_wishlist` (catálogo de cartas objetivo).

Reemplaza al diccionario `CARTAS_TARGET` que vivía incrustado en `main.py`:
agregar, sacar o recategorizar una carta ya no es editar código.
"""

from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from src.db.mazos import seguir_copias_armadas
from src.db.models import Coleccion, Copia, Mazo, MazoCarta, Wishlist
from src.db.nombres import guardado
from src.utils.logger import get_logger
from src.utils.tokens import nombre_canonico_token

logger = get_logger(__name__)

# Tipos de entrada de la wishlist. Un emblema es un token a estos efectos: se
# busca y se compara igual, y tampoco pertenece a un mazo.
TIPO_CARTA = "carta"
TIPO_TOKEN = "token"
TIPOS = (TIPO_CARTA, TIPO_TOKEN)

# De quién es un mazo si no se dice: la app no tiene cuentas, el dueño es una
# etiqueta ("Pepe", "Mari"). Era "Yo" hasta el 2026-11-15, cuando el usuario puso
# nombre a las dos colecciones (la suya y la de su novia, `coleccion-mazos.md`).
DUENO_POR_DEFECTO = "Pepe"
# Cómo se muestran los mazos de una carta en una sola columna.
SEPARADOR_MAZOS = " · "


class WishlistVacia(RuntimeError):
    """No hay ninguna carta activa que rastrear.

    Aborta la corrida en vez de dejarla pasar en vacío: un run sin cartas
    escribiría cero filas y, por la regla de "última ejecución por tienda"
    (CLAUDE.md, Reglas #2), no rompería nada visible — simplemente el
    dashboard se quedaría mostrando datos viejos sin explicación.
    """


@dataclass(frozen=True)
class MembresiaCarta:
    """Una carta en un mazo, con todo lo que decide si ese mazo la sigue pidiendo."""
    mazo: str
    dueno: str
    en_mazo: bool       # False: "salió del mazo" al volver a importarlo
    mazo_activo: bool
    falta: bool         # el dueño todavía no la tiene (no está en su colección)

    @property
    def pendiente(self) -> bool:
        """El mazo la pide hoy: está en él, el mazo está encendido y a su dueño le falta."""
        return self.en_mazo and self.mazo_activo and self.falta


# Qué copia cuenta como "la tiene": la misma condición acá, en `marcar_en_coleccion` y en
# el CTE `Membresias` de la consulta de precios (`dolar_efectivo.py`).
_COPIA_CUENTA = (Copia.proxy.is_(False), Copia.cantidad > 0)


def quien_la_tiene(session: Session) -> Set[Tuple[str, str]]:
    """`{(dueño, carta)}`: lo que cada persona ya tiene.

    Dos fuentes (2026-11-15): la marca a mano de `dim_coleccion` y las copias
    importadas de ManaBox (`dim_copia`). Un proxy no cuenta: tener la impresión
    de mentira no apaga las ganas de comprar la de verdad.
    """
    marcadas = set(session.execute(select(Coleccion.dueno, Coleccion.carta_nombre)).all())
    copias = set(session.execute(
        select(Copia.dueno, Copia.carta_nombre).where(*_COPIA_CUENTA).distinct()
    ).all())
    return {(dueno, carta) for dueno, carta in marcadas | copias}


def membresias(session: Session) -> Dict[str, List[MembresiaCarta]]:
    """`{carta: [sus mazos]}`, con lo que cada mazo dice de ella.

    Una carta está **pendiente** para una persona si está en algún mazo
    encendido suyo y no la tiene (`quien_la_tiene`): una copia alcanza para
    todos sus mazos (2026-11-08). Las tablas son chicas (cientos de filas): se
    resuelve en Python, donde se puede probar, y la consulta de precios lo
    repite en SQL.
    """
    coleccion = quien_la_tiene(session)
    filas = session.execute(
        select(MazoCarta.carta_nombre, Mazo.nombre, Mazo.dueno, MazoCarta.en_mazo, Mazo.activo)
        .join(Mazo, Mazo.id == MazoCarta.mazo_id)
        .order_by(Mazo.nombre)
    ).all()
    resultado: Dict[str, List[MembresiaCarta]] = {}
    for carta, mazo, dueno, en_mazo, activo in filas:
        resultado.setdefault(carta, []).append(
            MembresiaCarta(mazo, dueno, bool(en_mazo), bool(activo), (dueno, carta) not in coleccion)
        )
    return resultado


def se_busca(entrada: Wishlist, suyas: Optional[List[MembresiaCarta]]) -> bool:
    """Si la carta sale a buscarse hoy.

    Una carta de mazo se busca si está **pendiente para alguien** (en un mazo encendido
    suyo y no la tiene), sin mirar su interruptor: desde el 2026-12-07 el interruptor de
    *Ajustes* no decide por los mazos de otras personas (decisión del usuario: «mis
    decisiones en ajustes no debieran afectar la experiencia de los usuarios»). Cada
    uno dice "ya la tengo" en su mazo o pausa el mazo entero.
    Una carta sin mazos (suelta, o un token) depende solo de su interruptor.
    Una que salió de todos sus mazos ya no la pide nadie: no se busca.
    """
    if not suyas:
        return bool(entrada.activa)
    return any(m.pendiente for m in suyas)


def mazos_de(suyas: Optional[List[MembresiaCarta]]) -> Optional[str]:
    """Los mazos que la piden ("Urtet · Mazo de Pedro"), o en los que está si ya nadie la pide."""
    if not suyas:
        return None
    nombres = [m.mazo for m in suyas if m.pendiente] or [m.mazo for m in suyas if m.en_mazo]
    return SEPARADOR_MAZOS.join(nombres) or None


def separar_mazos(valor: Optional[str]) -> List[str]:
    """Lo inverso de `mazos_de`: la columna `Mazo` de la analítica, de vuelta a nombres."""
    if not isinstance(valor, str) or not valor:
        return []
    return [m for m in valor.split(SEPARADOR_MAZOS) if m]


def mazos_apagados(session: Session) -> Set[str]:
    """Nombres de los mazos apagados en `dim_mazo`."""
    return set(session.execute(select(Mazo.nombre).where(Mazo.activo.is_(False))).scalars())


def obtener_wishlist_activa(session: Session) -> Dict[str, Optional[str]]:
    """Catálogo objetivo como `{nombre de carta: mazos que la piden}`, solo lo que se busca.

    Devuelve la misma forma que tenía `CARTAS_TARGET`, para que el resto del
    pipeline no distinga si el catálogo vino del código o de la base. Una carta
    entra si está pendiente para alguien (`se_busca`): comprada por todos los
    que la necesitan, o con todos sus mazos apagados, no se busca.
    """
    suyas = membresias(session)
    filas = session.execute(select(Wishlist).order_by(Wishlist.carta_nombre)).scalars().all()
    catalogo = {
        w.carta_nombre: mazos_de(suyas.get(w.carta_nombre))
        for w in filas if se_busca(w, suyas.get(w.carta_nombre))
    }
    apagados = mazos_apagados(session)

    if not catalogo:
        raise WishlistVacia(
            "No hay cartas activas en `dim_wishlist`. Siembra el catálogo con "
            "`uv run scripts/sembrar_catalogo.py` o reactiva alguna carta o mazo antes "
            "de correr el pipeline."
        )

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


def validar_dueno(dueno: Optional[str]) -> str:
    """El dueño limpio, o el por defecto. La coma separa dueños en la consulta de precios."""
    dueno = (dueno or "").strip() or DUENO_POR_DEFECTO
    if "," in dueno:
        raise ValueError(f"El nombre del dueño no puede llevar coma: '{dueno}'.")
    return dueno


def asegurar_mazo(
    session: Session, nombre: str, dueno: Optional[str] = None, fuente_url: Optional[str] = None
) -> Mazo:
    """El mazo con ese nombre, creándolo si no existe (encendido, del dueño dado).

    Un mazo que ya existe conserva su dueño: dar de alta una carta en "Urtet"
    no se lo cambia a nadie. La URL se completa si faltaba.
    """
    nombre = nombre.strip()
    if SEPARADOR_MAZOS.strip() in nombre:
        # Es el separador de la columna `Mazo`: partiría el nombre en dos.
        raise ValueError(f"El nombre del mazo no puede llevar '{SEPARADOR_MAZOS.strip()}': '{nombre}'.")
    mazo = session.execute(select(Mazo).where(Mazo.nombre == nombre)).scalar_one_or_none()
    if mazo is None:
        mazo = Mazo(nombre=nombre, activo=True, dueno=validar_dueno(dueno), fuente_url=fuente_url)
        session.add(mazo)
        session.flush()
    elif fuente_url and not mazo.fuente_url:
        mazo.fuente_url = fuente_url
    return mazo


def poner_en_mazo(session: Session, mazo: Mazo, carta_nombre: str, seccion: Optional[str] = None) -> bool:
    """Deja la carta en el mazo (o la devuelve, si había salido). True si no estaba."""
    carta_nombre = guardado(session, carta_nombre)  # «Malakir Rebirth», no «… // Malakir Mire» (src/nombres.py)
    fila = session.execute(
        select(MazoCarta).where(MazoCarta.mazo_id == mazo.id, MazoCarta.carta_nombre == carta_nombre)
    ).scalar_one_or_none()
    if fila is None:
        session.add(MazoCarta(mazo_id=mazo.id, carta_nombre=carta_nombre, seccion=seccion, en_mazo=True))
        return True
    nueva = not fila.en_mazo
    fila.en_mazo = True
    if seccion:
        fila.seccion = seccion
    return nueva


def agregar_a_wishlist(
    session: Session,
    carta_nombre: str,
    mazo: Optional[str] = None,
    activa: bool = True,
    tipo: str = TIPO_CARTA,
    generado_por: Optional[str] = None,
    dueno: Optional[str] = None,
) -> Wishlist:
    """Da de alta una carta o token en la wishlist, o la actualiza si ya existe.

    El nombre va como en Scryfall, con ` // ` en las cartas dobles y split: con
    una sola barra no calza con ninguna tienda y la carta desaparece del
    seguimiento en silencio (CLAUDE.md, Catálogo de cartas). Se guarda su nombre
    **oficial** (`src/nombres.py`): una doble, por su cara de adelante.

    Con `mazo`, la carta queda **además** en ese mazo (que se crea, del `dueno`
    dado, si no existía). No sale de los otros: hasta el 2026-11-08 una carta
    tenía un solo mazo, y darla de alta en otro se lo cambiaba.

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
        # Una doble se guarda con su nombre oficial, la cara de adelante (src/nombres.py), salvo que
        # ya esté guardada con el completo: no se parte en dos filas (`guardado`).
        carta_nombre = guardado(session, carta_nombre)

    entrada = session.execute(
        select(Wishlist).where(Wishlist.carta_nombre == carta_nombre)
    ).scalar_one_or_none()

    if entrada is None:
        entrada = Wishlist(
            carta_nombre=carta_nombre, activa=activa,
            tipo=tipo, generado_por=generado_por, apagada_por_mazo=False,
        )
        session.add(entrada)
        session.flush()
    else:
        entrada.activa = activa
        entrada.apagada_por_mazo = False
        entrada.tipo = tipo
        entrada.generado_por = generado_por

    if mazo and mazo.strip():
        poner_en_mazo(session, asegurar_mazo(session, mazo, dueno), carta_nombre)

    session.commit()
    return entrada


def desactivar_carta(session: Session, carta_nombre: str) -> bool:
    """Deja de seguir una carta suelta (o un token), sin borrar su historial.

    Desde el 2026-12-07 no decide por los mazos: una carta de mazo se busca mientras a alguien
    le falte (`se_busca`), y el interruptor vuelve a contar solo si se queda sin mazos. "Ya la
    compré" de una carta de mazo es `marcar_en_coleccion`, de cada persona.

    Devuelve False si la carta no estaba en la wishlist.
    """
    entrada = session.execute(
        select(Wishlist).where(Wishlist.carta_nombre == carta_nombre)
    ).scalar_one_or_none()

    if entrada is None:
        logger.warning(f"'{carta_nombre}' no está en la wishlist: nada que desactivar.")
        return False

    entrada.activa = False
    entrada.apagada_por_mazo = False
    session.commit()
    logger.info(f"'{carta_nombre}' desactivada: sale de las próximas corridas.")
    return True


def marcar_en_coleccion(session: Session, dueno: str, carta_nombre: str, la_tiene: bool) -> bool:
    """"Ya la tengo" (o "ya no") de una persona. Devuelve si cambió algo.

    Una copia alcanza para todos los mazos de esa persona; los de otras siguen
    pidiéndola.
    """
    carta_nombre = guardado(session, carta_nombre)
    dueno = validar_dueno(dueno)
    if not session.execute(select(Wishlist.id).where(Wishlist.carta_nombre == carta_nombre)).first():
        raise ValueError(f"'{carta_nombre}' no está en la wishlist.")
    fila = session.execute(
        select(Coleccion).where(Coleccion.dueno == dueno, Coleccion.carta_nombre == carta_nombre)
    ).scalar_one_or_none()
    if not la_tiene and session.execute(
        select(Copia.id).where(Copia.dueno == dueno, Copia.carta_nombre == carta_nombre, *_COPIA_CUENTA)
    ).first():
        # Quitarle la marca no cambiaría nada: la sigue teniendo por sus copias.
        raise ValueError(f"{dueno} tiene '{carta_nombre}' en su colección (ManaBox, un mazo armado o suelta): "
                         "se quita desde la colección.")
    if la_tiene and fila is None:
        session.add(Coleccion(dueno=dueno, carta_nombre=carta_nombre))
    elif not la_tiene and fila is not None:
        session.delete(fila)
    else:
        return False
    session.commit()
    logger.info(f"'{carta_nombre}' {'en' if la_tiene else 'fuera de'} la colección de {dueno}.")
    return True


def marcas_de(session: Session, dueno: str) -> Set[str]:
    """Las cartas que `dueno` tiene **solo** por su marca a mano (`dim_coleccion`): son las que
    "deshacer" puede desmarcar. Si además tiene una copia que cuenta, desmarcar no le quita la
    carta (se quita desde la colección), así que no se ofrece."""
    marcadas = set(session.execute(select(Coleccion.carta_nombre).where(Coleccion.dueno == dueno)).scalars())
    if not marcadas:
        return marcadas
    con_copia = set(session.execute(
        select(Copia.carta_nombre).where(Copia.dueno == dueno, *_COPIA_CUENTA).distinct()
    ).scalars())
    return marcadas - con_copia


def coleccion_de(session: Session) -> Dict[str, Set[str]]:
    """`{carta: dueños que ya la tienen}`, a mano o con una copia importada."""
    resultado: Dict[str, Set[str]] = {}
    for dueno, carta in quien_la_tiene(session):
        resultado.setdefault(carta, set()).add(dueno)
    return resultado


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
            # devolverle su tipo y origen, porque `agregar_a_wishlist` los
            # reescribe. Sus mazos no se tocan.
            agregar_a_wishlist(
                session, nombre, None, activa=True,
                tipo=fila.get("tipo") or TIPO_CARTA,
                generado_por=fila.get("generado_por") or None,
            )
            activadas.append(nombre)
        else:
            desactivar_carta(session, nombre)
            desactivadas.append(nombre)

    return activadas, desactivadas


def listar_wishlist(session: Session, solo_activas: bool = False) -> List[Wishlist]:
    """Wishlist completa (o solo lo que se busca): cartas por nombre, tokens al final.

    `solo_activas` es `se_busca`: descuenta lo que ya no pide ningún mazo
    (comprado por todos, mazos apagados o fuera de todos sus mazos).
    """
    filas = list(session.execute(select(Wishlist).order_by(Wishlist.tipo, Wishlist.carta_nombre)).scalars().all())
    if solo_activas:
        suyas = membresias(session)
        filas = [w for w in filas if se_busca(w, suyas.get(w.carta_nombre))]
    return filas


def listar_mazos(session: Session) -> List[Dict[str, Any]]:
    """Los mazos, con su dueño, su interruptor y sus cuentas.

    `cartas` son las que están en el mazo; `pendientes`, las que su dueño
    todavía no tiene (lo que vuelve a buscarse si se enciende); `salieron`, las
    que salieron al volver a importarlo.
    """
    suyas = membresias(session)
    cuentas: Dict[str, Dict[str, int]] = {}
    for lista in suyas.values():
        for m in lista:
            c = cuentas.setdefault(m.mazo, {"cartas": 0, "pendientes": 0, "salieron": 0})
            if m.en_mazo:
                c["cartas"] += 1
                # Sin mirar el interruptor del mazo: es lo que pediría encendido.
                c["pendientes"] += int(m.falta)
            else:
                c["salieron"] += 1
    mazos = session.execute(select(Mazo).order_by(Mazo.dueno, Mazo.nombre)).scalars().all()
    return [
        {
            "id": m.id, "nombre": m.nombre, "dueno": m.dueno, "activo": bool(m.activo), "fuente_url": m.fuente_url,
            **cuentas.get(m.nombre, {"cartas": 0, "pendientes": 0, "salieron": 0}),
        }
        for m in mazos
    ]


def listar_duenos(session: Session) -> List[str]:
    """Las personas con algún mazo o alguna carta en su colección; el dueño por defecto primero."""
    duenos = (set(session.execute(select(Mazo.dueno)).scalars())
              | set(session.execute(select(Coleccion.dueno)).scalars())
              | set(session.execute(select(Copia.dueno)).scalars()))
    duenos.add(DUENO_POR_DEFECTO)
    return sorted(duenos, key=lambda d: (d != DUENO_POR_DEFECTO, d.lower()))


def cambiar_mazo_activo(session: Session, nombre: str, activo: bool) -> int:
    """Enciende o apaga un mazo entero. Devuelve cuántas cartas tiene.

    No toca nada de sus cartas: apagado y vuelto a encender, cada carta queda
    como estaba (la ya comprada sigue comprada). Levanta `ValueError` si el
    mazo no existe.
    """
    fila = session.execute(select(Mazo).where(Mazo.nombre == nombre)).scalar_one_or_none()
    if fila is None:
        raise ValueError(f"No hay ningún mazo '{nombre}'.")
    cartas = session.execute(
        select(func.count(MazoCarta.id)).where(MazoCarta.mazo_id == fila.id, MazoCarta.en_mazo.is_(True))
    ).scalar_one()
    fila.activo = activo
    session.commit()
    logger.info(
        f"Mazo '{nombre}' {'encendido' if activo else 'apagado'}: "
        f"{cartas} carta(s) {'vuelven a' if activo else 'dejan de'} buscarse."
    )
    return int(cartas)


def borrar_mazo(session: Session, mazo_id: int) -> Dict[str, Any]:
    """Borra un mazo y su lista de cartas (no las cartas ni su historial de precios).

    Existe para deshacer un error al importar (2026-11-08: un mazo propio cargado
    con el dueño de otra persona; para eso también está `cambiar_dueno_mazo`).

    Una carta que se queda **sin ningún mazo** se deja de seguir (`activa`
    falso): si no, pasaría a ser una carta suelta y se buscaría igual, que es lo
    contrario de lo que se pidió al borrar el mazo que la traía. Queda en la
    wishlist con su historial y con `apagada_por_mazo`: volver a importar un mazo
    que la trae la reactiva sola (decisión del usuario del 2026-12-07, cuando los
    amigos empezaron a borrar sus mazos). Una carta que ya estaba apagada a mano
    no se marca: sigue siendo una decisión de alguien.
    La colección de cada persona no se toca: lo que alguien ya tiene, lo sigue
    teniendo.
    """
    mazo = session.get(Mazo, mazo_id)
    if mazo is None:
        raise ValueError("Ese mazo ya no existe.")
    nombre = mazo.nombre
    cartas = list(session.execute(
        select(MazoCarta.carta_nombre).where(MazoCarta.mazo_id == mazo_id)
    ).scalars())
    session.query(MazoCarta).filter(MazoCarta.mazo_id == mazo_id).delete(synchronize_session=False)
    session.delete(mazo)
    session.flush()

    con_otro_mazo = set(session.execute(
        select(MazoCarta.carta_nombre).where(MazoCarta.carta_nombre.in_(cartas))
    ).scalars()) if cartas else set()
    sin_mazo = sorted(set(cartas) - con_otro_mazo)
    for entrada in session.execute(select(Wishlist).where(Wishlist.carta_nombre.in_(sin_mazo))).scalars():
        if entrada.activa:
            entrada.activa = False
            entrada.apagada_por_mazo = True
    session.commit()
    logger.info(
        f"Mazo '{nombre}' borrado: {len(cartas)} carta(s) en su lista, "
        f"{len(sin_mazo)} sin otro mazo quedan sin seguir."
    )
    return {"mazo": nombre, "cartas": len(cartas), "sin_mazo": sin_mazo}


def cambiar_dueno_mazo(session: Session, nombre: str, dueno: str) -> None:
    """De quién es un mazo. Lo que esa persona ya tiene deja de pedirse por él."""
    fila = session.execute(select(Mazo).where(Mazo.nombre == nombre)).scalar_one_or_none()
    if fila is None:
        raise ValueError(f"No hay ningún mazo '{nombre}'.")
    antes = fila.dueno
    fila.dueno = validar_dueno(dueno)
    # Un mazo armado se lleva sus copias: si no, seguirían contando para el dueño anterior.
    seguir_copias_armadas(session, fila, antes, fila.nombre)
    session.commit()


def buscar_para_mazo(session: Session, mazo: Mazo, carta_nombre: str, seccion: Optional[str] = None) -> None:
    """La carta entra a un mazo después de importarlo (cambiar el comandante, aceptar un cambio):
    se da de alta si no estaba, se **reactiva solo si la había apagado un mazo borrado**
    (`apagada_por_mazo`: el interruptor manual del administrador manda) y queda en el mazo.
    `agregar_a_wishlist` hace commit si la da de alta."""
    nombre = guardado(session, carta_nombre)
    entrada = session.execute(select(Wishlist).where(Wishlist.carta_nombre == nombre)).scalar_one_or_none()
    if entrada is None:
        agregar_a_wishlist(session, carta_nombre)
    elif not entrada.activa and entrada.apagada_por_mazo:
        entrada.activa, entrada.apagada_por_mazo = True, False
    poner_en_mazo(session, mazo, carta_nombre, seccion=seccion)
