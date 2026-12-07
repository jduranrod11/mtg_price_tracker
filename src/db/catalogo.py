"""El catálogo local de Scryfall: su archivo, su esquema, escrituras y consultas.

F1 de `coleccion-mazos.md`. Vive en `catalogo_scryfall.db`, aparte de la base
principal (ver `modelos_catalogo.py` por qué). Las cartas y las impresiones se
**actualizan sin borrar** (upsert): lo que el usuario guarde sobre ellas no tiene que
perder su referencia porque Scryfall deje de listar una. Las etiquetas funcionales,
en cambio, se reemplazan enteras: una etiqueta que Scryfall retiró tiene que irse.
"""
import json
import os
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, Iterator, List, Optional, Set, Tuple, Type

from sqlalchemy import Engine, create_engine, delete, func, select, text
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session, sessionmaker

from src.db.modelos_catalogo import (
    VERSION_ESQUEMA,
    BaseCatalogo,
    CartaEtiqueta,
    CartaOracle,
    CatalogoActualizacion,
    EtiquetaOracle,
    Impresion,
)
from src.utils.parsers import normalizar_edicion

VARIABLE_URL_CATALOGO = "MTG_CATALOGO_URL"
# Junto a la base principal de cada checkout. En un worktree se crea uno propio:
# es un caché que se llena en ~30 s, y así un worktree no escribe en producción.
ARCHIVO_CATALOGO = Path(__file__).resolve().parents[2] / "catalogo_scryfall.db"


def url_catalogo() -> str:
    return os.environ.get(VARIABLE_URL_CATALOGO) or f"sqlite:///{ARCHIVO_CATALOGO.as_posix()}"


# Los PRAGMA (claves foráneas, WAL, busy_timeout) los pone el listener global de
# `session.py`, que corre para cualquier motor SQLite.
motor_catalogo = create_engine(url_catalogo())
SesionCatalogo = sessionmaker(autocommit=False, autoflush=False, bind=motor_catalogo)


def sesion_si_hay_catalogo() -> Optional[Session]:
    """Una sesión del catálogo si está cargado y al día; None si no.

    Mira el archivo antes de conectar: SQLite crea uno vacío al abrir una ruta que no
    existe, y una consulta de solo lectura (la app, una importación) no debe dejarlo.
    """
    if not os.environ.get(VARIABLE_URL_CATALOGO) and not ARCHIVO_CATALOGO.is_file():
        return None
    return SesionCatalogo() if esquema_vigente() else None


def _tablas(conexion) -> List[str]:
    return list(conexion.execute(text(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
    )).scalars())


def esquema_vigente(motor: Engine = motor_catalogo) -> Optional[bool]:
    """Si el archivo tiene el esquema vigente; None si está vacío. Solo lee."""
    with motor.connect() as conexion:
        if not _tablas(conexion):
            return None
        return conexion.execute(text("PRAGMA user_version")).scalar() == VERSION_ESQUEMA


def asegurar_esquema(motor: Engine = motor_catalogo) -> bool:
    """Deja el archivo con el esquema vigente. Devuelve True si tuvo que reconstruirlo.

    La versión va en `PRAGMA user_version`. Si no coincide con `VERSION_ESQUEMA`, se
    borran **todas** las tablas del archivo, no solo las de los modelos de hoy: una
    tabla que una versión futura quite y que apunte a las cartas haría fallar el
    `DROP` de las cartas con las claves foráneas encendidas, y el catálogo quedaría
    trabado. Es un caché: la próxima actualización (que ve las versiones de archivo
    borradas) lo vuelve a llenar entero.
    """
    reconstruir = esquema_vigente(motor) is False
    with motor.connect() as conexion:
        if reconstruir:
            # Fuera de una transacción: SQLite ignora este PRAGMA dentro de una.
            conexion.exec_driver_sql("PRAGMA foreign_keys = OFF")
            try:
                for tabla in _tablas(conexion):
                    conexion.exec_driver_sql(f'DROP TABLE "{tabla}"')
                conexion.commit()
            finally:
                conexion.exec_driver_sql("PRAGMA foreign_keys = ON")
        BaseCatalogo.metadata.create_all(conexion)
        conexion.exec_driver_sql(f"PRAGMA user_version = {int(VERSION_ESQUEMA)}")
        conexion.commit()
    return reconstruir

# Filas por sentencia. SQLite admite hasta 32.766 parámetros por sentencia: con
# 13 columnas, 1.000 filas quedan bien por debajo.
LOTE = 1000

# Layouts que no son una carta jugable sino un objeto suelto con el mismo nombre
# (el token "Coruscation Mage" se llama como la carta, ver `catalogo.md`).
# `front_card` es memorabilia (2026: "Surprise!", "Thunderbolts"), nunca legal.
LAYOUTS_NO_CARTA = (
    "token", "double_faced_token", "emblem", "art_series", "vanguard", "scheme", "planar", "front_card",
)


def _en_lotes(filas: Iterable[dict], tamano: int = LOTE) -> Iterator[List[dict]]:
    lote: List[dict] = []
    for fila in filas:
        lote.append(fila)
        if len(lote) >= tamano:
            yield lote
            lote = []
    if lote:
        yield lote


def _upsert(session: Session, modelo: Type[BaseCatalogo], clave: str, filas: Iterable[dict]) -> int:
    total = 0
    for lote in _en_lotes(filas):
        sentencia = insert(modelo).values(lote)
        columnas = {c: sentencia.excluded[c] for c in lote[0] if c != clave}
        session.execute(sentencia.on_conflict_do_update(index_elements=[clave], set_=columnas))
        total += len(lote)
    return total


def guardar_cartas(session: Session, filas: Iterable[dict]) -> int:
    """Inserta o actualiza cartas (`dim_carta_oracle`) por `oracle_id`."""
    return _upsert(session, CartaOracle, "oracle_id", filas)


def oracle_ids_conocidos(session: Session) -> Set[str]:
    return set(session.scalars(select(CartaOracle.oracle_id)))


def guardar_impresiones(session: Session, filas: Iterable[dict]) -> Tuple[int, int]:
    """Inserta o actualiza impresiones. Devuelve (guardadas, sin carta conocida).

    Una impresión cuya carta no está en `dim_carta_oracle` se salta en vez de
    romper la clave foránea: pasa si se cargan las impresiones sin haber cargado
    antes las cartas, o con objetos que el archivo de cartas no trae.
    """
    conocidos = oracle_ids_conocidos(session)
    saltadas = 0

    def validas() -> Iterator[dict]:
        nonlocal saltadas
        for fila in filas:
            if fila["oracle_id"] in conocidos:
                yield fila
            else:
                saltadas += 1

    guardadas = _upsert(session, Impresion, "scryfall_id", validas())
    return guardadas, saltadas


def borrar_impresiones(session: Session, scryfall_ids: Iterable[str]) -> int:
    """Saca impresiones por id (las solo digitales que dejó una carga anterior)."""
    ids = list(scryfall_ids)
    borradas = 0
    for i in range(0, len(ids), 500):
        borradas += session.execute(delete(Impresion).where(Impresion.scryfall_id.in_(ids[i:i + 500]))).rowcount
    return borradas


def reemplazar_etiquetas(
    session: Session, etiquetas: Iterable[dict], relaciones: Iterable[dict]
) -> Tuple[int, int]:
    """Reemplaza todas las etiquetas funcionales y sus relaciones con las cartas.

    Cada relación trae `etiqueta_scryfall_id`, que se traduce a la clave entera de
    la etiqueta recién insertada. Las relaciones con una carta desconocida se saltan,
    como las impresiones.
    """
    session.execute(delete(CartaEtiqueta))
    session.execute(delete(EtiquetaOracle))
    n_etiquetas = 0
    for lote in _en_lotes(etiquetas):
        session.execute(insert(EtiquetaOracle).values(lote))
        n_etiquetas += len(lote)
    ids = dict(session.execute(select(EtiquetaOracle.scryfall_id, EtiquetaOracle.id)).all())
    conocidos = oracle_ids_conocidos(session)
    traducidas = (
        {"oracle_id": r["oracle_id"], "etiqueta_id": ids[r["etiqueta_scryfall_id"]], "peso": r.get("peso")}
        for r in relaciones
        if r["oracle_id"] in conocidos and r["etiqueta_scryfall_id"] in ids
    )
    n_relaciones = 0
    for lote in _en_lotes(traducidas):
        # El archivo del 2026-11-15 no trae ninguna relación repetida (medido), pero
        # una repetida no tiene por qué tumbar la carga entera: se ignora, y el
        # conteo es lo que de verdad se insertó.
        resultado = session.execute(insert(CartaEtiqueta).values(lote).on_conflict_do_nothing())
        n_relaciones += resultado.rowcount
    return n_etiquetas, n_relaciones


def version_cargada(session: Session, archivo: str) -> Optional[str]:
    """El `updated_at` de Scryfall del archivo que está cargado, o None."""
    fila = session.get(CatalogoActualizacion, archivo)
    return fila.actualizado_scryfall if fila else None


def registrar_actualizacion(session: Session, archivo: str, actualizado_scryfall: str, filas: int) -> None:
    fila = session.get(CatalogoActualizacion, archivo) or CatalogoActualizacion(archivo=archivo)
    fila.actualizado_scryfall = actualizado_scryfall
    fila.cargado_utc = datetime.now(timezone.utc)
    fila.filas = filas
    session.add(fila)


def estado_catalogo(session: Session) -> Dict[str, CatalogoActualizacion]:
    return {f.archivo: f for f in session.scalars(select(CatalogoActualizacion))}


# --- Consultas -------------------------------------------------------------------

def carta_por_nombre(session: Session, nombre: str) -> Optional[CartaOracle]:
    """La carta jugable con ese nombre exacto; si solo hay objetos sueltos, el primero.

    Un token puede llamarse igual que una carta: se prefiere la carta.

    **Una carta doble también se encuentra por su cara de adelante** (2026-12-07). Scryfall la
    nombra «Fell the Profane // Fell Mire», pero una lista pegada (el mazo de Matías) y Card Kingdom
    la nombran solo «Fell the Profane»: sin esto, el análisis la dejaba «sin el catálogo
    de Scryfall» y un comandante doble (Tergrid) se quedaba sin imagen ni identidad. Es igualdad
    exacta con la **primera** cara, nunca con la segunda: como en el filtro de las tiendas
    (`BaseExtractor._nombre_coincide`), la cara de atrás puede llamarse como otra carta. Entre
    los objetos con esa cara gana el jugable: «Kefka, Court Mage» es la carta *transform*, no su
    *art series* («Kefka, Court Mage // Kefka, Court Mage»).
    """
    candidatas = list(session.scalars(select(CartaOracle).where(CartaOracle.nombre == nombre)))
    jugables = [c for c in candidatas if c.layout not in LAYOUTS_NO_CARTA]
    if not jugables and nombre and " // " not in nombre:
        # Rango sobre el índice de `nombre`: «A // » ≤ x < «A // \uffff» son las que empiezan
        # exactamente con «A // ». También cuando lo exacto no es jugable: «Armed» es la
        # `front_card` suelta; la carta es «Armed // Dangerous».
        prefijo = f"{nombre} // "
        por_cara = list(session.scalars(
            select(CartaOracle).where(CartaOracle.nombre >= prefijo, CartaOracle.nombre < prefijo + "\uffff")))
        # La primera cara no es única: «Start» es «Start // Finish» y un playtest «Start // Fire».
        # Gana la que se juega en Commander (el playtest no), y entre iguales, la de nombre más corto.
        jugables = sorted((c for c in por_cara if c.layout not in LAYOUTS_NO_CARTA),
                          key=lambda c: (c.legal_commander == "not_legal", len(c.nombre), c.nombre))
        candidatas += por_cara
    return (jugables or candidatas or [None])[0]


def impresion_por_id(session: Session, scryfall_id: str) -> Optional[Impresion]:
    return session.get(Impresion, scryfall_id)


def impresion_por_set_numero(session: Session, set_code: str, numero: str) -> Optional[Impresion]:
    return session.scalars(
        select(Impresion).where(Impresion.set_code == set_code.lower(), Impresion.numero == numero)
    ).first()


def resolver_impresion(
    session: Session,
    nombre: str,
    scryfall_id: Optional[str] = None,
    set_code: Optional[str] = None,
    numero: Optional[str] = None,
) -> Tuple[Optional[Impresion], Optional[CartaOracle], str]:
    """La impresión de una carta de un mazo, de la más precisa a la menos: (impresión, carta, cómo).

    `cómo` es `id` (el `scryfall_id` de la fuente), `set` (set y número) o `carta` (sin
    impresión: la más reciente de esa carta, para que la copia tenga una). Sin nada,
    (None, None, "").
    """
    if scryfall_id:
        impresion = impresion_por_id(session, scryfall_id)
        if impresion is not None:
            return impresion, session.get(CartaOracle, impresion.oracle_id), "id"
    if set_code and numero:
        impresion = impresion_por_set_numero(session, set_code, numero)
        if impresion is not None:
            return impresion, session.get(CartaOracle, impresion.oracle_id), "set"
    carta = carta_por_nombre(session, nombre)
    if carta is None and " // " in nombre:
        carta = carta_por_nombre(session, nombre.split(" // ")[0])
    if carta is not None:
        impresion = session.scalars(
            select(Impresion).where(Impresion.oracle_id == carta.oracle_id)
            .order_by(Impresion.lanzada.desc().nulls_last(), Impresion.set_code)
        ).first()
        if impresion is not None:
            return impresion, carta, "carta"
    return None, None, ""


def buscar_nombres(session: Session, texto: str, limite: int = 20) -> List[str]:
    """Nombres de cartas jugables que contienen `texto`, los que empiezan así primero.

    Para el buscador de una carta suelta: es un catálogo local, así que buscar por
    subcadena es barato y no hay filtro de tiendas que respetar (Arquitectura #6 es
    sobre lo que devuelven las tiendas, no sobre esto).
    """
    texto = (texto or "").strip()
    if len(texto) < 2:
        return []
    filas = session.scalars(
        select(CartaOracle.nombre)
        .where(CartaOracle.nombre.ilike(f"%{texto}%"), CartaOracle.layout.notin_(LAYOUTS_NO_CARTA))
        .order_by(CartaOracle.nombre.ilike(f"{texto}%").desc(), func.length(CartaOracle.nombre), CartaOracle.nombre)
        .limit(limite)
    )
    return list(dict.fromkeys(filas))


def impresiones_de(session: Session, nombre: str) -> List[Impresion]:
    """Las impresiones de una carta, la más reciente primero."""
    carta = carta_por_nombre(session, nombre)
    if carta is None:
        return []
    return list(session.scalars(
        select(Impresion).where(Impresion.oracle_id == carta.oracle_id)
        .order_by(Impresion.lanzada.desc().nulls_last(), Impresion.set_code, Impresion.numero)
    ))


def etiquetas_con_ancestros(session: Session, oracle_ids: Iterable[str]) -> Dict[str, Set[str]]:
    """`{oracle_id: slugs}` de las etiquetas funcionales de cada carta **y de sus ancestros**
    (F4): `mana-rock` es hija de `ramp`, así que una Sol Ring también es `ramp`. Las
    etiquetas son jerárquicas (`padres`) y la carta solo lleva las hojas."""
    arbol = {sid: (slug, json.loads(padres or "[]")) for sid, slug, padres in
             session.execute(select(EtiquetaOracle.scryfall_id, EtiquetaOracle.slug, EtiquetaOracle.padres))}
    por_id = {eid: sid for eid, sid in session.execute(select(EtiquetaOracle.id, EtiquetaOracle.scryfall_id))}
    ancestros: Dict[str, Set[str]] = {}

    def subir(sid: str) -> Set[str]:
        if sid not in ancestros:
            ancestros[sid] = set()  # corta un ciclo, si Scryfall trajera uno
            slug, padres = arbol.get(sid, ("", []))
            ancestros[sid] = {slug} | set().union(*(subir(p) for p in padres if p in arbol))
        return ancestros[sid]

    ids = list(oracle_ids)
    resultado: Dict[str, Set[str]] = {o: set() for o in ids}
    for i in range(0, len(ids), 500):
        for oracle_id, etiqueta_id in session.execute(
            select(CartaEtiqueta.oracle_id, CartaEtiqueta.etiqueta_id).where(CartaEtiqueta.oracle_id.in_(ids[i:i + 500]))
        ):
            if etiqueta_id in por_id:
                resultado[oracle_id] |= subir(por_id[etiqueta_id])
    return resultado


def puede_ser_comandante(carta: CartaOracle) -> bool:
    """Legal en Commander y comandante por sí misma: criatura legendaria (la cara de adelante)
    o el texto que lo permite ("can be your commander", algunos planeswalkers y fondos).
    Primera versión de armar desde cero: un solo comandante (los compañeros, después)."""
    if carta.legal_commander != "legal" or carta.layout in LAYOUTS_NO_CARTA:
        return False
    frente = (carta.tipo or "").split("//")[0]
    return ("Legendary" in frente and "Creature" in frente) or "can be your commander" in (carta.texto or "")


def _llano(texto: str) -> str:
    """Minúsculas, sin acentos ni signos: "K'rrik" y "krrik" son lo mismo para buscar."""
    return re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode().lower())


def comandantes_que_calzan(session: Session, texto: str, limite: int = 15, con_fondos: bool = False) -> List[str]:
    """Nombres de cartas que pueden ser comandante y contienen `texto` sin importar signos ni
    acentos (para el buscador de *armar un mazo*: "krrik" encuentra a K'rrik), los que
    empiezan así primero. Son unas pocas miles de legendarias: se filtran en Python.

    Con `con_fondos`, también los *Background* legales: van de segundo comandante junto a uno
    con «Choose a Background» (el compañero de *cambiar el comandante*, 2026-12-07)."""
    buscado = _llano(texto or "")
    if len(buscado) < 2:
        return []
    filas = session.scalars(select(CartaOracle).where(
        CartaOracle.legal_commander == "legal",
        (CartaOracle.tipo.like("%Legendary%")) | (CartaOracle.texto.like("%can be your commander%"))))
    calzan = [(not _llano(c.nombre).startswith(buscado), len(c.nombre), c.nombre) for c in filas
              if buscado in _llano(c.nombre)
              and (puede_ser_comandante(c) or (con_fondos and "Background" in (c.tipo or "").split("//")[0]))]
    return list(dict.fromkeys(n for _, _, n in sorted(calzan)))[:limite]


def tierras_de(session: Session, identidad: str) -> List[CartaOracle]:
    """Las tierras legales en Commander dentro de una identidad, sin las básicas (armar un
    mazo pone las básicas aparte)."""
    permitidos = set(identidad)
    filas = session.scalars(select(CartaOracle).where(CartaOracle.legal_commander == "legal"))
    return [c for c in filas
            if c.layout not in LAYOUTS_NO_CARTA and "Land" in (c.tipo or "").split("//")[0]
            and not (c.tipo or "").startswith("Basic") and set(c.identidad_color or "") <= permitidos]


def candidatas_de(session: Session, identidad: str) -> List[CartaOracle]:
    """Las cartas legales en Commander dentro de una identidad de color, sin tierras (F5)."""
    permitidos = set(identidad)
    filas = session.scalars(select(CartaOracle).where(CartaOracle.legal_commander == "legal"))
    return [c for c in filas
            if c.layout not in LAYOUTS_NO_CARTA and "Land" not in (c.tipo or "").split("//")[0]
            and set(c.identidad_color or "") <= permitidos]



def impresiones_para_edicion(session: Session, nombre: str, edicion: Optional[str]) -> Tuple[List[Impresion], int]:
    """Las impresiones de una carta con las que calzan con la edición que publicó una tienda
    primero (`compras.md`): (impresiones, cuántas calzan). Las tiendas publican el código ("NEO",
    como el catálogo pero en mayúsculas) o el nombre del set ("Kamigawa: Neon Dynasty Promos"),
    que se compara normalizado. Las que calzan, la inglesa y la de número más bajo primero (la
    normal antes que sus variantes); el resto, como `impresiones_de` (la más reciente primero)."""
    todas = [i for i in impresiones_de(session, nombre)]
    if not todas and " // " in nombre:
        todas = impresiones_de(session, nombre.split(" // ")[0])
    objetivo = (edicion or "").strip()
    normal = normalizar_edicion(objetivo)

    def calza(i: Impresion) -> bool:
        return bool(objetivo) and (i.set_code == objetivo.lower() or (bool(normal) and normalizar_edicion(i.set_nombre) == normal))

    calzan = [i for i in todas if calza(i)]
    resto = [i for i in todas if not calza(i)]
    # Dentro del set, la de número más bajo primero: la impresión normal va antes que sus
    # variantes (showcase, sin borde, phyrexiana), que se numeran después del tamaño del set.
    # Medido con Cloudsteel Kirin en NEO: la normal es la #8, y la #364 y la #435 son variantes.
    calzan.sort(key=lambda i: (i.idioma != "en", _numero_de_coleccion(i.numero)))
    return calzan + resto, len(calzan)


def _numero_de_coleccion(numero: str) -> Tuple[int, str]:
    """`"8"` → (8, ""), `"8p"` → (8, "p"), `"250★"` → (250, "★"): para ordenar como número."""
    cifras = re.match(r"\d+", numero or "")
    return (int(cifras.group()) if cifras else 10**9, (numero or "")[cifras.end():] if cifras else (numero or ""))
