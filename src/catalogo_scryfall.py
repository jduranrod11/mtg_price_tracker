"""Catálogo local de Scryfall: baja sus archivos masivos y los deja en la base.

F1 del plan de colección y mazos (`.claude/rules/coleccion-mazos.md`). Tres archivos,
medidos el 2026-11-15 (comprimidos):

* `oracle_cards` (25 MB, 39.295 cartas): una fila por carta, con identidad de color,
  legalidad en Commander y la marca de Game Changer.
* `default_cards` (81 MB): una fila por impresión. Con esto el `scryfall_id` que
  exporta ManaBox, o el set y número que leería un escáner, se resuelven sin red.
* `oracle_tags` (6 MB, 4.603 etiquetas): las funcionales de Scryfall Tagger, base de
  los roles del análisis (F4) y del constructor (F5).

Scryfall los publica como **JSON Lines comprimido**: se leen línea a línea, sin
cargar el archivo entero en memoria ni agregar dependencias. No corre en la corrida
diaria (nada del pipeline lo lee); se dispara con `scripts/actualizar_catalogo.py`.
Usa `requests` síncrono, como `identidad_tokens.py`: no es extracción de tiendas
(Arquitectura #3).
"""
import gzip
import json
from datetime import date
from pathlib import Path
from typing import Callable, Dict, Iterator, List, Optional, Tuple

import requests
from sqlalchemy.orm import Session

from src.db import catalogo as db_catalogo
from src.utils.logger import get_logger

logger = get_logger(__name__)

API = "https://api.scryfall.com"
CABECERAS = {"User-Agent": "mtg-price-tracker/1.0", "Accept": "application/json"}
# El orden importa: las impresiones y las etiquetas apuntan a las cartas.
ARCHIVOS = ("oracle_cards", "default_cards", "oracle_tags")
CARPETA_CACHE = Path(__file__).resolve().parents[1] / "cache_scryfall"
SEGUNDOS_DESCARGA = 600

_ORDEN_COLORES = "WUBRG"


def ordenar_colores(colores: Optional[List[str]]) -> str:
    """Colores en el orden canónico WUBRG ("G","U" → "UG"), sin repetir."""
    vistos = set(colores or [])
    return "".join(c for c in _ORDEN_COLORES if c in vistos)


def _caras(carta: dict) -> List[dict]:
    return carta.get("card_faces") or []


def fila_carta(carta: dict) -> dict:
    """Una carta de `oracle_cards` como fila de `dim_carta_oracle`.

    En las cartas de dos caras (transformables, modales, split, aventuras) el texto
    y a veces el coste están solo en `card_faces`: se unen, para que el análisis
    vea las dos caras.
    """
    caras = _caras(carta)
    texto = carta.get("oracle_text")
    # Vacío no es "sin texto": en `prepare` (Secrets of Strixhaven, 2026) Scryfall
    # pone `oracle_text: ""` arriba y el texto real en cada cara.
    if not texto and caras:
        texto = "\n//\n".join(c.get("oracle_text", "") for c in caras)
    coste = carta.get("mana_cost")
    if not coste and caras:
        coste = " // ".join(c.get("mana_cost", "") for c in caras if c.get("mana_cost")) or None
    colores = carta.get("colors")
    if colores is None:
        colores = [color for c in caras for color in c.get("colors", [])]
    return {
        "oracle_id": carta.get("oracle_id") or (caras[0].get("oracle_id") if caras else None),
        "nombre": carta["name"],
        "layout": carta.get("layout", ""),
        "coste": coste or None,
        "valor_mana": float(carta.get("cmc") or 0.0),
        "tipo": carta.get("type_line") or " // ".join(c.get("type_line", "") for c in caras),
        "texto": texto or "",
        "colores": ordenar_colores(colores),
        "identidad_color": ordenar_colores(carta.get("color_identity")),
        "palabras_clave": json.dumps(carta.get("keywords") or [], ensure_ascii=False),
        "produce_mana": ",".join(carta.get("produced_mana") or []),
        "legal_commander": (carta.get("legalities") or {}).get("commander", "not_legal"),
        "game_changer": bool(carta.get("game_changer")),
    }


def fila_impresion(carta: dict) -> Optional[dict]:
    """Una carta de `default_cards` como fila de `dim_impresion`, o None si no tiene carta.

    Las cartas reversibles traen el `oracle_id` por cara; se usa el de la primera.
    """
    caras = _caras(carta)
    oracle_id = carta.get("oracle_id") or (caras[0].get("oracle_id") if caras else None)
    if not oracle_id:
        return None
    lanzada = carta.get("released_at")
    return {
        "scryfall_id": carta["id"],
        "oracle_id": oracle_id,
        "set_code": (carta.get("set") or "").lower(),
        "set_nombre": carta.get("set_name") or "",
        "numero": carta.get("collector_number") or "",
        "idioma": carta.get("lang") or "en",
        "rareza": carta.get("rarity") or "",
        "acabados": ",".join(carta.get("finishes") or []),
        "lanzada": date.fromisoformat(lanzada) if lanzada else None,
    }


def filas_etiqueta(etiqueta: dict) -> Tuple[Optional[dict], List[dict]]:
    """Una etiqueta de `oracle_tags` y sus relaciones con cartas. Solo las de tipo oracle."""
    if etiqueta.get("type") != "oracle":
        return None, []
    fila = {
        "scryfall_id": etiqueta["id"],
        "slug": etiqueta["slug"],
        "descripcion": etiqueta.get("description") or "",
        "padres": json.dumps(etiqueta.get("parent_ids") or []),
    }
    # La relación llega con el id de Scryfall; `reemplazar_etiquetas` lo traduce
    # a la clave entera de la tabla.
    relaciones = [
        {"oracle_id": t["oracle_id"], "etiqueta_scryfall_id": etiqueta["id"], "peso": t.get("weight")}
        for t in etiqueta.get("taggings") or []
        if t.get("oracle_id")
    ]
    return fila, relaciones


# --- Lectura y descarga -------------------------------------------------------------

def leer_jsonl(ruta: Path) -> Iterator[dict]:
    """Los objetos de un archivo JSON Lines, comprimido (`.gz`) o no."""
    abrir = gzip.open if ruta.suffix == ".gz" else open
    with abrir(ruta, "rt", encoding="utf-8") as archivo:
        for linea in archivo:
            if linea.strip():
                yield json.loads(linea)


def info_archivo(sesion: requests.Session, tipo: str) -> Tuple[str, str]:
    """(URL del JSON Lines, `updated_at`) del archivo masivo `tipo`."""
    respuesta = sesion.get(f"{API}/bulk-data/{tipo}", headers=CABECERAS, timeout=30)
    respuesta.raise_for_status()
    datos = respuesta.json()
    return datos["jsonl_download_uri"], datos["updated_at"]


def descargar(sesion: requests.Session, url: str, destino: Path) -> Path:
    """Baja el archivo a `destino` por partes: no pasa por memoria entero."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    temporal = destino.with_suffix(destino.suffix + ".parcial")
    try:
        with sesion.get(url, headers=CABECERAS, stream=True, timeout=SEGUNDOS_DESCARGA) as respuesta:
            respuesta.raise_for_status()
            with open(temporal, "wb") as archivo:
                for trozo in respuesta.iter_content(chunk_size=1 << 20):
                    archivo.write(trozo)
    except BaseException:
        # Una descarga cortada no deja hasta 81 MB a medio escribir.
        temporal.unlink(missing_ok=True)
        raise
    temporal.replace(destino)
    return destino


# --- Carga ---------------------------------------------------------------------------

def _cargar_cartas(session: Session, ruta: Path) -> Dict[str, int]:
    filas = (f for f in map(fila_carta, leer_jsonl(ruta)) if f["oracle_id"])
    return {"cartas": db_catalogo.guardar_cartas(session, filas)}


def _cargar_impresiones(session: Session, ruta: Path) -> Dict[str, int]:
    """Carga las impresiones de papel. Las solo digitales (Arena, MTGO: `digital`) no se
    pueden tener en una colección: no entran, y las de cargas anteriores se borran (F3: la
    carta suelta ofrecía Damn de *Arena Anthology 2*)."""
    digitales: List[str] = []

    def de_papel() -> Iterator[dict]:
        for carta in leer_jsonl(ruta):
            if carta.get("digital"):
                digitales.append(carta["id"])
                continue
            fila = fila_impresion(carta)
            if fila:
                yield fila

    guardadas, saltadas = db_catalogo.guardar_impresiones(session, de_papel())
    db_catalogo.borrar_impresiones(session, digitales)
    return {"impresiones": guardadas, "impresiones_sin_carta": saltadas, "digitales": len(digitales)}


def _cargar_etiquetas(session: Session, ruta: Path) -> Dict[str, int]:
    etiquetas, relaciones = [], []
    for objeto in leer_jsonl(ruta):
        fila, rel = filas_etiqueta(objeto)
        if fila:
            etiquetas.append(fila)
            relaciones.extend(rel)
    n_etiquetas, n_relaciones = db_catalogo.reemplazar_etiquetas(session, etiquetas, relaciones)
    return {"etiquetas": n_etiquetas, "relaciones": n_relaciones}


CARGADORES: Dict[str, Callable[[Session, Path], Dict[str, int]]] = {
    "oracle_cards": _cargar_cartas,
    "default_cards": _cargar_impresiones,
    "oracle_tags": _cargar_etiquetas,
}


# Los archivos que cuelgan de las cartas: sin cartas cargadas no guardan nada.
DEPENDEN_DE_CARTAS = ("default_cards", "oracle_tags")


def cargar_archivo(session: Session, tipo: str, ruta: Path, actualizado: str) -> Dict[str, int]:
    """Carga un archivo ya bajado y registra su versión, en una sola transacción.

    Un archivo que depende de las cartas no registra su versión si no había cartas:
    se habrían guardado cero filas y la próxima actualización lo saltaría por "sin
    cambios", dejándolo vacío hasta que Scryfall lo regenere.
    """
    if tipo in DEPENDEN_DE_CARTAS and not db_catalogo.oracle_ids_conocidos(session):
        logger.warning(f"Catálogo: {tipo} no se carga sin las cartas; primero oracle_cards.")
        return {}
    resumen = CARGADORES[tipo](session, ruta)
    db_catalogo.registrar_actualizacion(session, tipo, actualizado, next(iter(resumen.values())))
    session.commit()
    return resumen


def actualizar_catalogo(
    session: Session,
    archivos: Tuple[str, ...] = ARCHIVOS,
    forzar: bool = False,
    sesion_http: Optional[requests.Session] = None,
    carpeta: Path = CARPETA_CACHE,
) -> Dict[str, Dict[str, int]]:
    """Baja y carga los archivos que cambiaron desde la última vez (o todos, con `forzar`).

    Scryfall los regenera una vez al día: preguntar `updated_at` antes evita bajar
    ~110 MB para nada. Si el esquema del catálogo cambió, se reconstruye vacío y se
    carga todo. El archivo bajado se borra al cargarlo: volver a bajarlo cuesta
    segundos y guardarlo, ~110 MB.
    """
    if db_catalogo.asegurar_esquema(session.get_bind()):
        logger.info("Catálogo: cambió su esquema, se reconstruyó vacío y se carga entero.")
    sesion_http = sesion_http or requests.Session()
    resultado: Dict[str, Dict[str, int]] = {}
    cartas_recargadas = False
    for tipo in sorted(archivos, key=ARCHIVOS.index):
        url, actualizado = info_archivo(sesion_http, tipo)
        # Si las cartas se recargaron en esta misma pasada, lo que cuelga de ellas
        # también: puede traer impresiones o etiquetas de cartas recién llegadas.
        al_dia = db_catalogo.version_cargada(session, tipo) == actualizado
        if not forzar and al_dia and not (cartas_recargadas and tipo in DEPENDEN_DE_CARTAS):
            logger.info(f"Catálogo: {tipo} sin cambios desde {actualizado}, no se baja.")
            resultado[tipo] = {}
            continue
        logger.info(f"Catálogo: bajando {tipo} ({actualizado})...")
        ruta = descargar(sesion_http, url, carpeta / f"{tipo}.jsonl.gz")
        try:
            resultado[tipo] = cargar_archivo(session, tipo, ruta, actualizado)
        finally:
            ruta.unlink(missing_ok=True)
        cartas_recargadas = cartas_recargadas or tipo == "oracle_cards"
        logger.info(f"Catálogo: {tipo} cargado: {resultado[tipo]}")
    return resultado
