"""La colección de cada persona: importar lo que se escaneó con ManaBox (F2 de `coleccion-mazos.md`).

ManaBox es el escáner (decisión del usuario, 2026-11-15). Su CSV de colección, medido
con la exportación real del usuario ese día (588 filas, 653 copias), trae por fila:
`Name, Set code, Set name, Collector number, Foil, Rarity, Quantity, ManaBox ID,
Scryfall ID, Purchase price, Misprint, Altered, Signed, Condition, Language, Proxy,
Purchase price currency, Added`. El `Scryfall ID` es el de la impresión **en inglés**
aunque la copia sea en español (el idioma va aparte): las 588 se resolvieron contra el
catálogo local sin red.

Lo que importa hacer bien:
* **Un valor desconocido no se adivina.** Un estado o un acabado que no está en las
  tablas de abajo deja la fila como error, con su número de línea; nunca cae a NM o a
  no foil (la misma regla de los extractores: un código desconocido se descarta).
* **Volver a importar la misma lista la reemplaza** (`src/db/coleccion.py`).
* **Lo importado apaga lo que los mazos de esa persona piden** (`quien_la_tiene`): el
  resultado dice qué cartas de la wishlist dejan de buscarse.
"""
import csv
import io
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

from sqlalchemy.orm import Session

from src.db import coleccion as db_coleccion
from src.mazos import COMANDANTE, MAINBOARD
from src.db import mazos as db_mazos
from src.db import catalogo as db_catalogo
from src.db.modelos_catalogo import CartaOracle
from src.db.wishlist import DUENO_POR_DEFECTO, WishlistVacia, membresias, obtener_wishlist_activa, validar_dueno
from src.utils.logger import get_logger

logger = get_logger(__name__)

ORIGEN_MANABOX = "manabox"

# Las colecciones con nombre (decisión del usuario, 2026-11-15): aparecen en la app
# aunque todavía no tengan nada, para poder importarles la primera lista.
DUENOS_COLECCION = (DUENO_POR_DEFECTO, "Mari")

COLUMNAS_OBLIGATORIAS = ("Name", "Set code", "Collector number", "Foil", "Quantity", "Scryfall ID",
                         "Condition", "Language")

# ManaBox → Scryfall (`finishes`).
ACABADOS = {"normal": "nonfoil", "foil": "foil", "etched": "etched"}

# ManaBox → la escala del proyecto (`ESTADOS_TITULO`: NM, LP, MP, HP, DM). Medido solo
# `near_mint` (el 100% del CSV del 2026-11-15); el resto sale de las opciones que ofrece
# ManaBox al escanear. Las de escala europea ("excellent", "good") no tienen un
# equivalente seguro y quedan como error hasta ver una copia real.
ESTADOS = {
    "mint": "NM", "near_mint": "NM",
    "lightly_played": "LP", "light_played": "LP",
    "moderately_played": "MP", "played": "MP",
    "heavily_played": "HP",
    "damaged": "DM", "poor": "DM",
}


@dataclass
class LecturaManaBox:
    """Lo que salió de un CSV: las copias válidas y lo que no se pudo leer."""
    copias: List[dict] = field(default_factory=list)
    errores: List[Tuple[int, str]] = field(default_factory=list)  # (línea del archivo, motivo)
    sin_catalogo: int = 0  # filas cuyo Scryfall ID no está en el catálogo local


def _booleano(valor: str) -> bool:
    return (valor or "").strip().lower() == "true"


def _numero(valor: str) -> Optional[float]:
    try:
        return float(valor) if (valor or "").strip() else None
    except ValueError:
        return None


def _fecha(valor: str) -> Optional[datetime]:
    """La fecha `Added` de ManaBox, siempre con zona (UTC si no la trae: Base de datos)."""
    try:
        fecha = datetime.fromisoformat(valor.replace("Z", "+00:00")) if valor else None
    except ValueError:
        return None
    return fecha.replace(tzinfo=timezone.utc) if fecha is not None and fecha.tzinfo is None else fecha


def leer_csv_manabox(texto: str, sesion_catalogo: Optional[Session] = None) -> LecturaManaBox:
    """Las copias de un CSV de colección de ManaBox, resueltas contra el catálogo si se da.

    Con el catálogo, el nombre y el set salen de Scryfall (son los que usan la wishlist y
    las tiendas) y la copia guarda su `oracle_id`; sin él, quedan los del archivo.
    Levanta `ValueError` si faltan columnas: el formato cambió y no se adivina.
    """
    lector = csv.DictReader(io.StringIO(texto.lstrip("﻿")))
    faltan = [c for c in COLUMNAS_OBLIGATORIAS if c not in (lector.fieldnames or [])]
    if faltan:
        raise ValueError(f"No parece una exportación de colección de ManaBox: faltan las columnas {', '.join(faltan)}.")

    lectura = LecturaManaBox()
    vistas: Dict[Tuple, dict] = {}
    for linea, fila in enumerate(lector, start=2):  # la 1 es el encabezado
        acabado = ACABADOS.get((fila["Foil"] or "").strip().lower())
        estado = ESTADOS.get((fila["Condition"] or "").strip().lower())
        try:
            cantidad = int(fila["Quantity"])
        except (TypeError, ValueError):
            cantidad = 0
        scryfall_id = (fila["Scryfall ID"] or "").strip()
        if not scryfall_id:
            lectura.errores.append((linea, f"'{fila['Name']}' no trae Scryfall ID"))
            continue
        if acabado is None:
            lectura.errores.append((linea, f"'{fila['Name']}': acabado desconocido '{fila['Foil']}'"))
            continue
        if estado is None:
            lectura.errores.append((linea, f"'{fila['Name']}': estado desconocido '{fila['Condition']}'"))
            continue
        if cantidad <= 0:
            lectura.errores.append((linea, f"'{fila['Name']}': cantidad '{fila['Quantity']}'"))
            continue

        copia = {
            "scryfall_id": scryfall_id,
            "oracle_id": None,
            "carta_nombre": fila["Name"].strip(),
            "set_code": (fila["Set code"] or "").strip().lower(),
            "set_nombre": (fila.get("Set name") or "").strip(),
            "numero": (fila["Collector number"] or "").strip(),
            "acabado": acabado,
            "idioma": (fila["Language"] or "en").strip().lower(),
            "estado": estado,
            "cantidad": cantidad,
            "proxy": _booleano(fila.get("Proxy", "")),
            "firmada": _booleano(fila.get("Signed", "")),
            "alterada": _booleano(fila.get("Altered", "")),
            "mal_impresa": _booleano(fila.get("Misprint", "")),
            "precio_compra": _numero(fila.get("Purchase price", "")),
            "moneda_compra": (fila.get("Purchase price currency") or "").strip() or None,
            "agregada_utc": _fecha((fila.get("Added") or "").strip()),
        }
        impresion = db_catalogo.impresion_por_id(sesion_catalogo, scryfall_id) if sesion_catalogo else None
        if impresion is not None:
            carta = sesion_catalogo.get(CartaOracle, impresion.oracle_id)
            copia.update(oracle_id=impresion.oracle_id, set_code=impresion.set_code,
                         set_nombre=impresion.set_nombre, numero=impresion.numero)
            if carta is not None:
                copia["carta_nombre"] = carta.nombre
        else:
            lectura.sin_catalogo += 1
        # Dos filas con la misma clave de `uq_copia` (en el CSV real no hay ninguna, pero
        # ManaBox podría separar copias que solo difieren en el precio o la fecha) son la
        # misma copia: se suman en vez de tumbar la importación entera con IntegrityError.
        clave = tuple(copia[c] for c in db_coleccion.CAMPOS_CLAVE)
        previa = vistas.get(clave)
        if previa is not None:
            previa["cantidad"] += copia["cantidad"]
            continue
        vistas[clave] = copia
        lectura.copias.append(copia)
    return lectura


def _le_faltan_a(session: Session, dueno: str) -> Set[str]:
    """Las cartas que los mazos de esta persona todavía piden."""
    return {carta for carta, suyas in membresias(session).items()
            if any(m.dueno == dueno and m.pendiente for m in suyas)}


def _buscadas(session: Session) -> Set[str]:
    """Lo que sale a buscarse en las tiendas (`se_busca`), para todos."""
    try:
        return set(obtener_wishlist_activa(session))
    except WishlistVacia:
        return set()


@dataclass
class ResultadoImportacion:
    """Qué cambió. Son dos cosas distintas y se dicen por separado (`revisor-reglas`,
    2026-11-15): lo que **ya no le falta** a esta persona puede **seguir buscándose**
    porque otra persona también lo necesita."""
    dueno: str
    lista: str
    cambios: Dict[str, int]
    errores: List[Tuple[int, str]]
    sin_catalogo: int
    ya_no_le_faltan: List[str]      # cartas de sus mazos que ahora tiene
    le_vuelven_a_faltar: List[str]  # las que tenía en esta lista y ya no
    dejan_de_buscarse: List[str]    # salen de la búsqueda en las tiendas, para todos
    vuelven_a_buscarse: List[str]
    siguen_buscandose: List[str]    # ya no le faltan, pero otra persona las pide


def importar_manabox(
    session: Session,
    texto: str,
    dueno: str,
    lista: str,
    sesion_catalogo: Optional[Session] = None,
    guardar: bool = True,
) -> ResultadoImportacion:
    """Importa (o vuelve a importar) una lista de ManaBox a la colección de `dueno`.

    Con `guardar=False` hace todo, informa lo que pasaría y deshace: la vista previa.
    """
    dueno = validar_dueno(dueno)
    lista = (lista or "").strip()
    if not lista:
        raise ValueError("La lista necesita un nombre (el de la carpeta o el archivo de ManaBox).")
    lectura = leer_csv_manabox(texto, sesion_catalogo)
    return _reemplazar_y_contar(session, dueno, ORIGEN_MANABOX, lista, lectura.copias, lectura.errores,
                                lectura.sin_catalogo, guardar)


def _reemplazar_y_contar(
    session: Session,
    dueno: str,
    origen: str,
    lista: str,
    copias: List[dict],
    errores: List[Tuple[int, str]],
    sin_catalogo: int,
    guardar: bool,
) -> ResultadoImportacion:
    """Deja la lista con estas copias y dice qué cambió para la wishlist (ManaBox y mazos)."""
    faltaban, buscadas = _le_faltan_a(session, dueno), _buscadas(session)
    cambios = db_coleccion.reemplazar_lista(session, dueno, origen, lista, copias)
    faltan, se_buscan = _le_faltan_a(session, dueno), _buscadas(session)
    resultado = ResultadoImportacion(
        dueno=dueno, lista=lista, cambios=cambios, errores=errores, sin_catalogo=sin_catalogo,
        ya_no_le_faltan=sorted(faltaban - faltan), le_vuelven_a_faltar=sorted(faltan - faltaban),
        dejan_de_buscarse=sorted(buscadas - se_buscan), vuelven_a_buscarse=sorted(se_buscan - buscadas),
        siguen_buscandose=sorted((faltaban - faltan) & se_buscan),
    )
    if guardar:
        session.commit()
        logger.info(f"Colección de {dueno}: lista '{lista}' ({origen}): {cambios}, "
                    f"{len(errores)} filas con error, {len(resultado.ya_no_le_faltan)} ya no le faltan, "
                    f"{len(resultado.dejan_de_buscarse)} dejan de buscarse.")
    else:
        session.rollback()
    return resultado


# --- Un mazo armado pasa a la colección (F3) -------------------------------------------

ORIGEN_MAZO = db_coleccion.ORIGEN_MAZO
# Lo que se juega: el sideboard y las "considerando" no son cartas que el mazo tenga.
SECCIONES_ARMADAS = (COMANDANTE, MAINBOARD)


def _copia_de_mazo(impresion: Any, nombre: str, acabado: str, idioma: Optional[str], cantidad: int,
                   proxy: bool) -> dict:
    """Una copia de un mazo armado: la impresión del catálogo, en NM (el mazo no dice el estado)."""
    return {
        "scryfall_id": impresion.scryfall_id, "oracle_id": impresion.oracle_id, "carta_nombre": nombre,
        "set_code": impresion.set_code, "set_nombre": impresion.set_nombre, "numero": impresion.numero,
        "acabado": acabado, "idioma": idioma or "en", "estado": "NM", "cantidad": cantidad, "proxy": proxy,
        "firmada": False, "alterada": False, "mal_impresa": False,
        "precio_compra": None, "moneda_compra": None, "agregada_utc": None,
    }


def armar_mazo(
    session: Session,
    mazo_id: int,
    sesion_catalogo: Optional[Session],
    guardar: bool = True,
) -> ResultadoImportacion:
    """Marca un mazo como armado: sus cartas pasan a la colección de su dueño.

    Una lista de origen `mazo` con el nombre del mazo, con la impresión y el acabado que
    trae la fuente (o, sin ella, la impresión más reciente de la carta: la copia necesita
    una). Es una **foto**: si el mazo cambia después, no se toca hasta volver a armarlo
    (decisión del usuario, 2026-11-15). Sin catálogo no se puede resolver la impresión, y
    la carta queda como error.
    """
    mazo = db_mazos.obtener_mazo(session, mazo_id)
    copias: List[dict] = []
    errores: List[Tuple[int, str]] = []
    sin_impresion = 0
    for i, entrada in enumerate(db_mazos.entradas_de(session, mazo_id), start=1):
        if entrada.seccion not in SECCIONES_ARMADAS:
            continue
        impresion, carta, como = (None, None, "")
        if sesion_catalogo is not None:
            impresion, carta, como = db_catalogo.resolver_impresion(
                sesion_catalogo, entrada.carta_nombre, entrada.scryfall_id, entrada.set_code, entrada.numero)
        if impresion is None:
            errores.append((i, f"'{entrada.carta_nombre}': no se encontró su impresión en el catálogo de Scryfall"))
            continue
        if como == "carta":
            sin_impresion += 1
        copias.append(_copia_de_mazo(impresion, carta.nombre if carta is not None else entrada.carta_nombre,
                                     entrada.acabado, entrada.idioma, entrada.cantidad, entrada.proxy))
    # Dos entradas que resuelven a la misma copia (el comandante también en el principal) se suman.
    juntas: Dict[Tuple, dict] = {}
    for copia in copias:
        clave = tuple(copia[c] for c in db_coleccion.CAMPOS_CLAVE)
        if clave in juntas:
            juntas[clave]["cantidad"] += copia["cantidad"]
        else:
            juntas[clave] = copia
    if guardar:
        db_mazos.marcar_armado(session, mazo_id, datetime.now(timezone.utc))
    return _reemplazar_y_contar(session, mazo.dueno, ORIGEN_MAZO, mazo.nombre, list(juntas.values()),
                                errores, sin_impresion, guardar)


def desarmar_mazo(session: Session, mazo_id: int) -> int:
    """Vuelve el mazo a "en diseño" y saca sus copias de la colección. Devuelve cuántas filas sacó."""
    mazo = db_mazos.obtener_mazo(session, mazo_id)
    db_mazos.marcar_armado(session, mazo_id, None)
    # `borrar_lista` hace el commit de las dos cosas juntas.
    sacadas = db_coleccion.borrar_lista(session, mazo.dueno, ORIGEN_MAZO, mazo.nombre)
    logger.info(f"Mazo '{mazo.nombre}' vuelve a en diseño: {sacadas} fila(s) salen de la colección de {mazo.dueno}.")
    return sacadas


def corregir_entrada(
    session: Session,
    mazo_id: int,
    entrada_id: int,
    sesion_catalogo: Session,
    scryfall_id: str,
    acabado: str,
    idioma: str,
    proxy: bool,
) -> dict:
    """Corrige la impresión de una carta del mazo (se cargó otra edición sin querer).

    La impresión tiene que ser de la misma carta y existir en ese acabado. Si el mazo está
    armado, su copia en la colección cambia con ella (si no, la colección seguiría con la
    edición equivocada). La entrada queda `editada`: volver a importar el mazo la respeta.
    """
    mazo = db_mazos.obtener_mazo(session, mazo_id)
    entrada = db_mazos.obtener_entrada(session, mazo_id, entrada_id)
    impresion = db_catalogo.impresion_por_id(sesion_catalogo, scryfall_id)
    carta = db_catalogo.carta_por_nombre(sesion_catalogo, entrada.carta_nombre)
    if impresion is None or carta is None or impresion.oracle_id != carta.oracle_id:
        raise ValueError(f"Esa impresión no es de '{entrada.carta_nombre}'.")
    acabados = [a for a in impresion.acabados.split(",") if a]
    if acabados and acabado not in acabados:
        raise ValueError(f"{impresion.set_code.upper()} #{impresion.numero} no existe en {acabado}: solo en {', '.join(acabados)}.")
    # La copia de antes, resuelta igual que al armar (id → set y número → la más reciente).
    impresion_antes, _, _ = db_catalogo.resolver_impresion(
        sesion_catalogo, entrada.carta_nombre, entrada.scryfall_id, entrada.set_code, entrada.numero)
    antes = None
    if impresion_antes is not None:
        antes = {c: v for c, v in _copia_de_mazo(impresion_antes, carta.nombre, entrada.acabado, entrada.idioma,
                                                  entrada.cantidad, entrada.proxy).items()
                 if c in db_coleccion.CAMPOS_CLAVE}
    db_mazos.editar_entrada(session, entrada, {
        "scryfall_id": impresion.scryfall_id, "set_code": impresion.set_code, "numero": impresion.numero,
        "acabado": acabado, "idioma": idioma.lower(), "proxy": proxy,
    })
    copia_movida = None
    if mazo.armado_utc is not None and entrada.seccion in SECCIONES_ARMADAS:
        despues = _copia_de_mazo(impresion, carta.nombre, acabado, idioma.lower(), entrada.cantidad, proxy)
        copia_movida = antes is not None and db_coleccion.mover_copia(
            session, mazo.dueno, ORIGEN_MAZO, mazo.nombre, antes, despues, entrada.cantidad)
    session.commit()
    logger.info(f"Mazo '{mazo.nombre}': {entrada.carta_nombre} pasa a {impresion.set_code.upper()} #{impresion.numero} "
                f"({acabado}, {idioma}{', proxy' if proxy else ''}).")
    return {"carta_nombre": entrada.carta_nombre, "set_code": impresion.set_code, "numero": impresion.numero,
            "acabado": acabado, "idioma": idioma.lower(), "proxy": proxy, "armado": mazo.armado_utc is not None,
            # False: el mazo está armado pero su copia no calzaba; hay que actualizar sus copias.
            "copia_movida": copia_movida}

