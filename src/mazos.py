"""
Importar un mazo entero a la wishlist: Moxfield, Archidekt o una lista pegada.

Tipear cien cartas a mano es la razón por la que una wishlist se queda corta.
Acá se baja el mazo desde su URL pública (o se parsea la exportación en
texto) y se separa en secciones —mazo principal, comandante, sideboard,
considerando— para que quien importa elija cuáles entran. Lo que entra se da
de alta en la wishlist y queda en el mazo (`dim_mazo_carta`): una carta puede
estar en varios mazos, de varias personas.

Dos fuentes con dos formas de llegar:

* **Archidekt** expone `/api/decks/{id}/` en JSON y responde a `httpx` con los
  headers de Chrome de siempre.
* **Moxfield** (`api2.moxfield.com/v3/decks/all/{id}`) está detrás de
  Cloudflare y responde 403 a httpx con cualquier header (medido el
  2026-09-15); pasa con `curl_cffi` y su huella de Chrome, la misma que se usa
  para el pricelist de Card Kingdom. Es la **segunda** excepción a "curl_cffi
  solo para CK", y con el mismo motivo; sigue sin entrar al backend de
  extracción.

Los nombres llegan como los escribe Scryfall, con ` // ` en las cartas dobles,
así que calzan con el filtro estricto sin más. Las tierras básicas se omiten
por defecto: no se rastrean.
"""
import json
import re
from dataclasses import dataclass, field, replace
from typing import Dict, Iterable, List, Optional, Tuple

import httpx
from sqlalchemy.orm import Session, object_session

from sqlalchemy import select

from src.db import (
    agregar_a_wishlist,
    asegurar_mazo,
    listar_wishlist,
    membresias,
    poner_en_mazo,
    validar_dueno,
)
from src.db.mazos import entradas_de, reemplazar_entradas, seguir_copias_armadas
from src.db.models import Mazo, MazoCarta
from src.utils.logger import get_logger
from src.db.nombres import guardados

logger = get_logger(__name__)

MAINBOARD = "mainboard"
COMANDANTE = "comandante"
SIDEBOARD = "sideboard"
CONSIDERANDO = "considerando"

# Orden de presentación y etiqueta de cada sección.
SECCIONES: Dict[str, str] = {
    COMANDANTE: "Comandante",
    MAINBOARD: "Mazo principal",
    SIDEBOARD: "Sideboard",
    CONSIDERANDO: "Considerando (maybeboard)",
}
# Lo que se importa si nadie elige: el mazo que se juega.
SECCIONES_POR_DEFECTO = (COMANDANTE, MAINBOARD)

TIERRAS_BASICAS = {
    "Plains", "Island", "Swamp", "Mountain", "Forest", "Wastes",
    "Snow-Covered Plains", "Snow-Covered Island", "Snow-Covered Swamp",
    "Snow-Covered Mountain", "Snow-Covered Forest", "Snow-Covered Wastes",
}

# Mismos headers de navegador que los extractores: un User-Agent de Chrome sin
# sus acompañantes es una firma de bot.
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json",
    "Accept-Language": "es-CL,es;q=0.9,en;q=0.8",
}
TIMEOUT = 20

_URL_MOXFIELD = re.compile(r"moxfield\.com/decks/([A-Za-z0-9_-]+)")
_URL_ARCHIDEKT = re.compile(r"archidekt\.com/(?:api/)?decks/(\d+)")

# "1 Sol Ring (CMM) 379 *F*"  →  cantidad, nombre. El set, el número y el acabado son
# opcionales: la wishlist es por nombre, pero desde la F3 se guardan para el mazo.
_LINEA_CARTA = re.compile(r"^\s*(\d+)\s*[xX]?\s+(.+?)\s*$")
_SUFIJO_EDICION = re.compile(
    r"\s+\((?P<set>[A-Za-z0-9]{2,6})\)(?:\s+(?P<numero>[A-Za-z0-9-]+))?(?:\s+\*(?P<marca>\w+)\*)?\s*$"
)
# La marca de acabado de una lista exportada (Moxfield: `*F*` foil, `*E*` etched).
_MARCAS_ACABADO = {"F": "foil", "E": "etched"}
_ENCABEZADOS = {
    "commander": COMANDANTE, "commanders": COMANDANTE, "comandante": COMANDANTE,
    "deck": MAINBOARD, "main": MAINBOARD, "mainboard": MAINBOARD, "main deck": MAINBOARD,
    "companion": MAINBOARD,
    "sideboard": SIDEBOARD, "side": SIDEBOARD,
    "maybeboard": CONSIDERANDO, "maybe": CONSIDERANDO, "considering": CONSIDERANDO,
    "considerando": CONSIDERANDO,
}


class MazoNoDisponible(RuntimeError):
    """No se pudo bajar o entender el mazo."""


@dataclass(frozen=True)
class CartaImportada:
    nombre: str
    cantidad: int
    seccion: str
    # La impresión, cuando la fuente la da (F3, 2026-11-15): es lo que pasa a la
    # colección al marcar el mazo como armado. La wishlist sigue usando solo el nombre.
    scryfall_id: Optional[str] = None
    set_code: Optional[str] = None
    numero: Optional[str] = None
    acabado: str = "nonfoil"  # nonfoil | foil | etched, como Scryfall
    idioma: Optional[str] = None
    proxy: bool = False


@dataclass
class MazoImportado:
    nombre: str
    fuente: str          # moxfield | archidekt | texto
    cartas: List[CartaImportada] = field(default_factory=list)
    url: Optional[str] = None
    # F4: lo que Moxfield dice del bracket (su estimado y el que puso el dueño).
    bracket_moxfield: Optional[int] = None
    bracket_declarado: Optional[int] = None

    def por_seccion(self) -> Dict[str, List[CartaImportada]]:
        grupos: Dict[str, List[CartaImportada]] = {s: [] for s in SECCIONES}
        for carta in self.cartas:
            grupos.setdefault(carta.seccion, []).append(carta)
        return grupos


@dataclass
class ResultadoImportacion:
    mazo: str = ""
    dueno: str = ""
    sincronizado: bool = False                            # el mazo ya existía
    agregadas: List[str] = field(default_factory=list)    # nuevas en la wishlist
    ya_estaban: List[str] = field(default_factory=list)   # ya en la wishlist; ahora también en este mazo
    omitidas: List[str] = field(default_factory=list)     # tierras básicas
    salieron: List[str] = field(default_factory=list)     # estaban en el mazo y ya no
    volvieron: List[str] = field(default_factory=list)    # habían salido y volvieron
    reactivadas: List[str] = field(default_factory=list)  # las había apagado un mazo borrado
    compartidas: List[str] = field(default_factory=list)  # también las pide otra persona
    nuevas_en_mazo: List[str] = field(default_factory=list)  # no estaban en este mazo (lo que ve un amigo)
    entradas: int = 0                                     # filas de la lista completa (F3)


class MazoEnConflicto(ValueError):
    """Ya hay un mazo con ese nombre que viene de otra URL."""


# --- Detección y descarga ---------------------------------------------------

def detectar_fuente(url: str) -> Optional[Tuple[str, str]]:
    """('moxfield', id) | ('archidekt', id) | None."""
    url = url.strip()
    if m := _URL_MOXFIELD.search(url):
        return "moxfield", m.group(1)
    if m := _URL_ARCHIDEKT.search(url):
        return "archidekt", m.group(1)
    return None


def _descargar_archidekt(deck_id: str) -> dict:
    respuesta = httpx.get(
        f"https://archidekt.com/api/decks/{deck_id}/", headers=HEADERS,
        timeout=TIMEOUT, follow_redirects=True,
    )
    if respuesta.status_code != 200:
        raise MazoNoDisponible(f"Archidekt respondió {respuesta.status_code} para el mazo {deck_id}.")
    return respuesta.json()


def _descargar_moxfield(deck_id: str) -> dict:
    # Import diferido: curl_cffi es pesado y solo hace falta acá y en CK.
    from curl_cffi import requests as cf_requests

    respuesta = cf_requests.get(
        f"https://api2.moxfield.com/v3/decks/all/{deck_id}", impersonate="chrome",
        timeout=TIMEOUT, headers={"Accept-Language": HEADERS["Accept-Language"]},
    )
    if respuesta.status_code != 200:
        raise MazoNoDisponible(f"Moxfield respondió {respuesta.status_code} para el mazo {deck_id}.")
    return respuesta.json()


def descargar_mazo(url: str) -> MazoImportado:
    """Baja y parsea el mazo de su URL pública. Levanta `MazoNoDisponible`."""
    fuente = detectar_fuente(url)
    if fuente is None:
        raise MazoNoDisponible(
            "No reconozco la URL: se esperan enlaces de moxfield.com/decks/... o archidekt.com/decks/..."
        )
    origen, deck_id = fuente
    try:
        if origen == "archidekt":
            mazo = parsear_archidekt(_descargar_archidekt(deck_id))
        else:
            mazo = parsear_moxfield(_descargar_moxfield(deck_id))
    except MazoNoDisponible:
        raise
    except Exception as e:
        raise MazoNoDisponible(f"No se pudo bajar el mazo desde {origen}: {e}") from e
    mazo.url = url.strip()
    logger.info(f"Mazo '{mazo.nombre}' bajado de {origen}: {len(mazo.cartas)} carta(s).")
    return mazo


# --- Parseo -----------------------------------------------------------------

def _agregar(cartas: List[CartaImportada], nombre: str, cantidad: int, seccion: str, **impresion) -> None:
    nombre = " ".join(str(nombre).split())
    if not nombre:
        return
    cartas.append(CartaImportada(nombre, max(int(cantidad or 1), 1), seccion, **impresion))


# Moxfield → Scryfall (`finish` de cada entrada del mazo, medido el 2026-11-15).
_ACABADOS_MOXFIELD = {"nonFoil": "nonfoil", "foil": "foil", "etched": "etched"}


def _impresion_moxfield(entrada: dict) -> dict:
    """La impresión de una entrada de Moxfield: `card.scryfall_id`, `set`, `cn`, `lang`,
    y en la entrada `finish` e `isProxy`. Un acabado desconocido queda en no foil."""
    carta = entrada.get("card") or {}
    return {
        "scryfall_id": carta.get("scryfall_id") or None,
        "set_code": (carta.get("set") or "").lower() or None,
        "numero": carta.get("cn") or None,
        "acabado": _ACABADOS_MOXFIELD.get(entrada.get("finish") or "", "nonfoil"),
        "idioma": carta.get("lang") or None,
        "proxy": bool(entrada.get("isProxy")),
    }


def parsear_moxfield(datos: dict) -> MazoImportado:
    """`boards` de la API v3: commanders, mainboard, companions, sideboard, maybeboard."""
    boards = datos.get("boards") or {}
    mapa = {
        "commanders": COMANDANTE, "mainboard": MAINBOARD, "companions": MAINBOARD,
        "sideboard": SIDEBOARD, "maybeboard": CONSIDERANDO,
    }
    cartas: List[CartaImportada] = []
    for board, seccion in mapa.items():
        for entrada in (boards.get(board) or {}).get("cards", {}).values():
            _agregar(cartas, (entrada.get("card") or {}).get("name", ""), entrada.get("quantity", 1), seccion,
                     **_impresion_moxfield(entrada))
    if not cartas:
        raise MazoNoDisponible("El mazo de Moxfield no trae cartas (¿es privado?).")
    return MazoImportado(nombre=datos.get("name") or "Mazo de Moxfield", fuente="moxfield", cartas=cartas,
                         bracket_moxfield=_bracket(datos.get("autoBracket")),
                         bracket_declarado=_bracket(datos.get("bracket")))


def _bracket(valor: object) -> Optional[int]:
    """Un bracket de Moxfield, del 1 al 5; cualquier otra cosa (0, nulo) es "no dice"."""
    return valor if isinstance(valor, int) and 1 <= valor <= 5 else None


def parsear_archidekt(datos: dict) -> MazoImportado:
    """`cards[].categories` contra las `categories` del mazo.

    Una carta sin categoría es del mazo principal. `Commander`, `Sideboard` y
    `Maybeboard` son las categorías con significado propio; cualquier otra
    categoría con `includedInDeck=False` también se trata como "considerando",
    porque Archidekt deja crear categorías fuera del mazo con nombre libre.
    """
    fuera_del_mazo = {
        c.get("name") for c in (datos.get("categories") or []) if c.get("includedInDeck") is False
    }
    cartas: List[CartaImportada] = []
    for entrada in datos.get("cards") or []:
        categorias = [c for c in (entrada.get("categories") or []) if c]
        nombre = ((entrada.get("card") or {}).get("oracleCard") or {}).get("name", "")
        if "Commander" in categorias:
            seccion = COMANDANTE
        elif "Sideboard" in categorias:
            seccion = SIDEBOARD
        elif "Maybeboard" in categorias or any(c in fuera_del_mazo for c in categorias):
            seccion = CONSIDERANDO
        else:
            seccion = MAINBOARD
        _agregar(cartas, nombre, entrada.get("quantity", 1), seccion)
    if not cartas:
        raise MazoNoDisponible("El mazo de Archidekt no trae cartas (¿es privado?).")
    return MazoImportado(nombre=datos.get("name") or "Mazo de Archidekt", fuente="archidekt", cartas=cartas)


def parsear_texto(texto: str, nombre: str = "Mazo pegado") -> MazoImportado:
    """Una lista pegada: `1 Sol Ring`, `4 Lightning Bolt (M10) 146`, con
    encabezados opcionales (`Commander`, `Sideboard`, `Maybeboard`, `// Sideboard`).

    Sin encabezados todo es mazo principal. Las líneas que no se entienden se
    ignoran, no tumban la importación.
    """
    cartas: List[CartaImportada] = []
    seccion = MAINBOARD
    for linea in texto.splitlines():
        limpia = linea.strip().lstrip("/#").strip().rstrip(":").strip()
        if not limpia:
            continue
        if limpia.lower() in _ENCABEZADOS:
            seccion = _ENCABEZADOS[limpia.lower()]
            continue
        m = _LINEA_CARTA.match(limpia)
        if not m:
            continue
        cantidad, resto = int(m.group(1)), m.group(2)
        edicion = _SUFIJO_EDICION.search(resto)
        impresion = {}
        if edicion:
            impresion = {
                "set_code": edicion.group("set").lower(),
                "numero": edicion.group("numero"),
                "acabado": _MARCAS_ACABADO.get((edicion.group("marca") or "").upper(), "nonfoil"),
            }
            resto = resto[: edicion.start()]
        _agregar(cartas, resto, cantidad, seccion, **impresion)
    if not cartas:
        raise MazoNoDisponible("No encontré ninguna línea con la forma `cantidad nombre`.")
    return MazoImportado(nombre=nombre, fuente="texto", cartas=cartas)


# --- Copiar un mazo compartido a los propios (2026-12-08) ---------------------

def nombre_libre(session: Session, base: str) -> str:
    """`base`, o `base 2`, `base 3`…: los nombres de mazo son únicos entre todas las personas."""
    existentes = set(session.scalars(select(Mazo.nombre)))
    if base not in existentes:
        return base
    return next(f"{base} {n}" for n in range(2, len(existentes) + 3) if f"{base} {n}" not in existentes)


def copiar_mazo(session: Session, mazo_id: int, dueno: str) -> Mazo:
    """Una copia del mazo para `dueno`: sus cartas con su impresión y su sección, por la misma
    importación de siempre (la wishlist y la membresía, como un mazo pegado). Sin la fuente del
    original, que es del dueño (Fase 4), y privada. Con commit."""
    from src.db.mazos import obtener_mazo

    original = obtener_mazo(session, mazo_id)
    entradas = entradas_de(session, mazo_id)
    if not entradas:
        raise ValueError("Este mazo no tiene su lista completa: no hay qué copiar.")
    nombre = nombre_libre(session, f"{original.nombre} (de {original.dueno})"[:120])
    cartas = [CartaImportada(e.carta_nombre, e.cantidad, e.seccion, scryfall_id=e.scryfall_id, set_code=e.set_code,
                             numero=e.numero, acabado=e.acabado or "nonfoil", idioma=e.idioma, proxy=bool(e.proxy))
              for e in entradas]
    secciones = {e.seccion for e in entradas}
    importar_a_wishlist(session, MazoImportado(nombre=nombre, fuente="texto", cartas=cartas), secciones,
                        nombre_mazo=nombre, dueno=dueno)
    return session.execute(select(Mazo).where(Mazo.nombre == nombre)).scalar_one()


def aplicar_cambio(session: Session, mazo_id: int, saca: Optional[str], pon: Optional[str]) -> None:
    """Un cambio que el dueño aceptó (2026-12-08): sale una copia de `saca` del mazo principal y
    entra `pon`. Como `cambiar_comandantes`, sin la sincronización de `importar_a_wishlist` (que
    sacaría las cartas agregadas desde la wishlist): cambian solo esas entradas y su membresía. Lo
    corregido a mano sigue corregido (`reemplazar_entradas`). Con commit. ValueError si ya no aplica."""
    from src.db.mazos import obtener_mazo

    mazo = obtener_mazo(session, mazo_id)
    entradas = entradas_de(session, mazo_id)
    cartas = [CartaImportada(e.carta_nombre, e.cantidad, e.seccion, scryfall_id=e.scryfall_id, set_code=e.set_code,
                             numero=e.numero, acabado=e.acabado or "nonfoil", idioma=e.idioma, proxy=bool(e.proxy))
              for e in entradas]
    if saca:
        i = next((i for i, c in enumerate(cartas) if c.nombre == saca and c.seccion != COMANDANTE), None)
        if i is None:
            raise ValueError(f"«{saca}» ya no está en el mazo.")
        if cartas[i].cantidad > 1:
            cartas[i] = replace(cartas[i], cantidad=cartas[i].cantidad - 1)
        else:
            del cartas[i]
    if pon:
        if not es_tierra_basica(pon) and any(c.nombre == pon for c in cartas):
            raise ValueError(f"«{pon}» ya está en el mazo.")
        i = next((i for i, c in enumerate(cartas) if c.nombre == pon and c.seccion == MAINBOARD), None)
        if i is not None:
            cartas[i] = replace(cartas[i], cantidad=cartas[i].cantidad + 1)
        else:
            cartas.append(CartaImportada(pon, 1, MAINBOARD))
    reemplazar_entradas(session, mazo_id, (
        {"seccion": c.seccion, "carta_nombre": c.nombre, "cantidad": c.cantidad, "scryfall_id": c.scryfall_id,
         "set_code": c.set_code, "numero": c.numero, "acabado": c.acabado, "idioma": c.idioma, "proxy": c.proxy}
        for c in cartas
    ))
    # La membresía, como al importar: la que entra se busca para el dueño (y se reactiva si la
    # había apagado un mazo borrado); la que sale del todo deja de buscarse para este mazo.
    if pon and not es_tierra_basica(pon):
        entrada = next((w for w in listar_wishlist(session) if w.carta_nombre == pon), None)
        if entrada is None:
            agregar_a_wishlist(session, pon)
        elif not entrada.activa and entrada.apagada_por_mazo:
            entrada.activa, entrada.apagada_por_mazo = True, False
        poner_en_mazo(session, mazo, pon, seccion=MAINBOARD)
    if saca and not any(c.nombre == saca for c in cartas):
        fila = session.execute(
            select(MazoCarta).where(MazoCarta.mazo_id == mazo.id, MazoCarta.carta_nombre == saca)
        ).scalar_one_or_none()
        if fila is not None:
            fila.en_mazo = False
    session.commit()
    logger.info(f"Mazo '{mazo.nombre}': cambio aceptado (sale {saca or '—'}, entra {pon or '—'}).")


# --- El comandante elegido a mano (2026-12-07) -------------------------------

def comandantes_elegidos(mazo: Mazo) -> List[str]:
    try:
        elegidos = [str(n) for n in json.loads(mazo.comandantes_elegidos or "[]")]
    except ValueError:
        return []
    sesion = object_session(mazo)
    if sesion is None:
        return elegidos
    nombres = guardados(sesion, elegidos)  # guardados antes del 2026-12-08 con « // »
    return [nombres[n] for n in elegidos]


def poner_comandantes(cartas: List[CartaImportada], elegidos: List[str],
                      quitar: Iterable[str] = ()) -> List[CartaImportada]:
    """La lista con `elegidos` como comandantes. El comandante que estaba y no sigue pasa al mazo
    principal (o sale, si está en `quitar`). Un elegido que ya estaba en el principal **se mueve**
    (una copia, con su impresión): así el mazo sigue en 100. Uno que no estaba entra nuevo."""
    quitar = set(quitar)
    resultado: List[CartaImportada] = []
    for c in cartas:
        if c.seccion == COMANDANTE and c.nombre not in elegidos:
            if c.nombre not in quitar:
                resultado.append(replace(c, seccion=MAINBOARD))
        else:
            resultado.append(c)
    for nombre in elegidos:
        if any(c.seccion == COMANDANTE and c.nombre == nombre for c in resultado):
            continue
        en_principal = next((i for i, c in enumerate(resultado) if c.seccion == MAINBOARD and c.nombre == nombre), None)
        if en_principal is None:
            resultado.append(CartaImportada(nombre, 1, COMANDANTE))
            continue
        c = resultado[en_principal]
        if c.cantidad > 1:
            resultado[en_principal] = replace(c, cantidad=c.cantidad - 1)
        else:
            del resultado[en_principal]
        resultado.append(replace(c, cantidad=1, seccion=COMANDANTE))
    return resultado


def cambiar_comandantes(session: Session, mazo_id: int, elegidos: List[str],
                        quitar_anteriores: bool = False) -> List[str]:
    """Deja `elegidos` como comandantes del mazo y guarda la elección (volver a importar la
    respeta). Devuelve los comandantes que había. Una sola transacción, con commit.

    **No pasa por la sincronización de `importar_a_wishlist`**: esa deja como "salió del mazo"
    todo lo que no está en la lista, y una carta agregada al mazo desde la wishlist no tiene
    entrada en la lista (lo encontró `revisor-reglas`, 2026-12-07). Acá cambian solo las entradas
    y la membresía de los comandantes, el que entra y el que sale. Validar es de quien llama
    (`src/analytics/comandante.py`): aquí no se decide si es legal."""
    from src.db.mazos import CAMPOS_IMPRESION, obtener_mazo

    mazo = obtener_mazo(session, mazo_id)
    entradas = entradas_de(session, mazo_id)
    anteriores = [e.carta_nombre for e in entradas if e.seccion == COMANDANTE]
    cartas = [CartaImportada(e.carta_nombre, e.cantidad, e.seccion, scryfall_id=e.scryfall_id, set_code=e.set_code,
                             numero=e.numero, acabado=e.acabado or "nonfoil", idioma=e.idioma, proxy=bool(e.proxy))
              for e in entradas]
    # Lo corregido a mano sigue corregido aunque cambie de sección (al principal o al comandante):
    # `reemplazar_entradas` lo reconoce solo por (sección, carta).
    editadas = {(e.carta_nombre,) + tuple(getattr(e, c) for c in CAMPOS_IMPRESION) for e in entradas if e.editada}
    quitar = anteriores if quitar_anteriores else []
    nuevas = poner_comandantes(cartas, elegidos, quitar)
    nombres = guardados(session, elegidos)
    elegidos = [nombres[n] for n in elegidos]
    mazo.comandantes_elegidos = json.dumps(list(elegidos), ensure_ascii=False)
    reemplazar_entradas(session, mazo_id, (
        {"seccion": c.seccion, "carta_nombre": c.nombre, "cantidad": c.cantidad, "scryfall_id": c.scryfall_id,
         "set_code": c.set_code, "numero": c.numero, "acabado": c.acabado, "idioma": c.idioma, "proxy": c.proxy}
        for c in nuevas
    ))
    session.flush()
    for e in entradas_de(session, mazo_id):
        if (e.carta_nombre,) + tuple(getattr(e, c) for c in CAMPOS_IMPRESION) in editadas:
            e.editada = True

    # La membresía (lo que se busca para el dueño): el comandante nuevo entra, igual que al importar
    # (una carta apagada por borrar un mazo se reactiva); el que sale pasa al principal o sale.
    en_wishlist = {w.carta_nombre: w for w in listar_wishlist(session)}
    for nombre in elegidos:
        if es_tierra_basica(nombre):
            continue
        entrada = en_wishlist.get(nombre)
        if entrada is None:
            agregar_a_wishlist(session, nombre)
        elif not entrada.activa and entrada.apagada_por_mazo:
            entrada.activa, entrada.apagada_por_mazo = True, False
        poner_en_mazo(session, mazo, nombre, seccion=COMANDANTE)
    siguen = {c.nombre for c in nuevas}
    for nombre in anteriores:
        if nombre in elegidos:
            continue
        if nombre in siguen:
            poner_en_mazo(session, mazo, nombre, seccion=MAINBOARD)
        else:
            fila = session.execute(
                select(MazoCarta).where(MazoCarta.mazo_id == mazo.id, MazoCarta.carta_nombre == nombre)
            ).scalar_one_or_none()
            if fila is not None:
                fila.en_mazo = False
    session.commit()
    logger.info(f"Mazo '{mazo.nombre}': comandante {' + '.join(elegidos)} (antes: {' + '.join(anteriores) or 'ninguno'}).")
    return anteriores


# --- Alta en la wishlist ----------------------------------------------------

def es_tierra_basica(nombre: str) -> bool:
    return nombre in TIERRAS_BASICAS


def _buscar_mazo(session: Session, nombre: str, url: Optional[str]) -> Optional[Mazo]:
    """El mazo al que va la importación: el de la misma URL, o el del mismo nombre.

    Por URL primero, para que renombrarlo en Moxfield no cree otro. Un mazo del
    mismo nombre que viene de **otra** URL es otro mazo: se pide otro nombre en
    vez de mezclar las cartas de dos.
    """
    if url:
        por_url = session.execute(select(Mazo).where(Mazo.fuente_url == url)).scalar_one_or_none()
        if por_url is not None:
            return por_url
    por_nombre = session.execute(select(Mazo).where(Mazo.nombre == nombre)).scalar_one_or_none()
    if por_nombre is not None and url and por_nombre.fuente_url and por_nombre.fuente_url != url:
        raise MazoEnConflicto(
            f"Ya hay un mazo '{nombre}' importado desde otra URL ({por_nombre.fuente_url}). "
            "Ponle otro nombre a este."
        )
    return por_nombre


def importar_a_wishlist(
    session: Session,
    mazo: MazoImportado,
    secciones: Iterable[str] = SECCIONES_POR_DEFECTO,
    nombre_mazo: Optional[str] = None,
    omitir_basicas: bool = True,
    dueno: Optional[str] = None,
) -> ResultadoImportacion:
    """Deja en el mazo las cartas de las secciones elegidas, y lo sincroniza si ya existía.

    **Una carta que ya estaba en la wishlist entra igual a este mazo** (2026-11-08).
    Antes se dejaba con su mazo de siempre para no "robársela", y con eso se
    perdía que el mazo nuevo —el de un amigo, por ejemplo— también la
    necesitaba. Ahora queda en los dos, y cada dueño la pide hasta tenerla.

    Volver a importar el mismo mazo (misma URL, o mismo nombre) lo sincroniza:
    lo nuevo entra, lo que volvió recupera su lugar y lo que ya no está queda
    como "salió del mazo" (no se borra). Una carta repetida dentro del mazo
    entra una vez: una copia por persona alcanza.
    """
    secciones = set(secciones)
    # Una vez, al entrar: Moxfield nombra «A // B» y la base guarda el nombre oficial (la cara de
    # adelante, src/nombres.py). Lo que sigue compara por nombre con lo ya guardado.
    nombres = guardados(session, (c.nombre for c in mazo.cartas))
    mazo = replace(mazo, cartas=[replace(c, nombre=nombres[c.nombre]) for c in mazo.cartas])
    nombre_mazo = (nombre_mazo or mazo.nombre).strip() or mazo.nombre
    existente = _buscar_mazo(session, nombre_mazo, mazo.url)
    if existente is None:
        destino = asegurar_mazo(session, nombre_mazo, dueno, fuente_url=mazo.url)
    else:
        destino = existente
        dueno_antes, nombre_antes = destino.dueno, destino.nombre
        if destino.nombre != nombre_mazo and session.execute(
            select(Mazo.id).where(Mazo.nombre == nombre_mazo)
        ).first():
            raise MazoEnConflicto(f"Ya hay otro mazo llamado '{nombre_mazo}'. Ponle otro nombre.")
        destino.nombre = nombre_mazo
        if mazo.url:
            destino.fuente_url = mazo.url
        if dueno and dueno.strip():
            destino.dueno = validar_dueno(dueno)
        seguir_copias_armadas(session, destino, dueno_antes, nombre_antes)
    # De otra fuente, el de Moxfield que hubiera quedado ya no es de este mazo.
    destino.bracket_moxfield, destino.bracket_declarado = mazo.bracket_moxfield, mazo.bracket_declarado
    session.flush()
    # El comandante elegido a mano manda sobre el de la fuente (2026-12-07): la fuente puede no
    # traerlo (una lista pegada sin «Commander») o traer otro (Moxfield, que siempre trae el suyo).
    # Pero una lista **pegada que sí declara su comandante** lo está eligiendo: manda ella, y la
    # elección se olvida (2026-12-08; antes quedaba pegada sin forma de volver).
    elegidos = comandantes_elegidos(destino)
    if elegidos and not mazo.url and any(c.seccion == COMANDANTE for c in mazo.cartas):
        destino.comandantes_elegidos = None
    elif elegidos:
        mazo = replace(mazo, cartas=poner_comandantes(mazo.cartas, elegidos))

    previas = {
        f.carta_nombre: f for f in session.execute(
            select(MazoCarta).where(MazoCarta.mazo_id == destino.id)
        ).scalars()
    }
    en_wishlist = {w.carta_nombre: w for w in listar_wishlist(session)}
    resultado = ResultadoImportacion(mazo=destino.nombre, dueno=destino.dueno, sincronizado=existente is not None)
    vistas = set()

    for carta in mazo.cartas:
        if carta.seccion not in secciones or carta.nombre in vistas:
            continue
        vistas.add(carta.nombre)
        if omitir_basicas and es_tierra_basica(carta.nombre):
            resultado.omitidas.append(carta.nombre)
            continue
        entrada = en_wishlist.get(carta.nombre)
        if entrada is None:
            agregar_a_wishlist(session, carta.nombre)
            resultado.agregadas.append(carta.nombre)
        else:
            resultado.ya_estaban.append(carta.nombre)
            if not entrada.activa and entrada.apagada_por_mazo:
                # La apagó un mazo borrado, no una persona: se enciende de nuevo. Desde el
                # 2026-12-07 una carta de mazo se busca igual (el interruptor no decide por los
                # mazos); encenderla deja la wishlist como estaba antes de borrar.
                entrada.activa, entrada.apagada_por_mazo = True, False
                resultado.reactivadas.append(carta.nombre)
        previa = previas.get(carta.nombre)
        if previa is None:
            resultado.nuevas_en_mazo.append(carta.nombre)
        elif not previa.en_mazo:
            resultado.volvieron.append(carta.nombre)
        poner_en_mazo(session, destino, carta.nombre, seccion=carta.seccion)

    if existente is not None:
        for nombre, fila in previas.items():
            if fila.en_mazo and nombre not in vistas:
                fila.en_mazo = False
                resultado.salieron.append(nombre)
    # La lista completa, como objeto de juego (F3): básicas, cantidades e impresión de
    # las secciones importadas. Se reemplaza entera; las copias de un mazo ya armado no
    # se tocan (son una foto, decisión del usuario del 2026-11-15).
    resultado.entradas = reemplazar_entradas(session, destino.id, (
        {
            "seccion": c.seccion, "carta_nombre": c.nombre, "cantidad": c.cantidad,
            "scryfall_id": c.scryfall_id, "set_code": c.set_code, "numero": c.numero,
            "acabado": c.acabado, "idioma": c.idioma, "proxy": c.proxy,
        }
        for c in mazo.cartas if c.seccion in secciones
    ))
    session.commit()

    # Lo que además pide otra persona: es lo que hay que avisarle.
    suyas = membresias(session)
    resultado.compartidas = sorted(
        nombre for nombre in vistas
        if any(m.pendiente and m.dueno != destino.dueno for m in suyas.get(nombre, []))
    )

    logger.info(
        f"Mazo '{destino.nombre}' ({destino.dueno}) {'sincronizado' if existente else 'importado'}: "
        f"{len(resultado.agregadas)} nueva(s) en la wishlist, {len(resultado.ya_estaban)} ya estaba(n), "
        f"{len(resultado.salieron)} salieron, {len(resultado.compartidas)} también las pide otra persona, "
        f"{len(resultado.omitidas)} básica(s) omitida(s)."
    )
    return resultado
