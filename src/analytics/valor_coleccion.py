"""Cuánto vale una colección en CLP, a precio de Card Kingdom (F2b de `coleccion-mazos.md`).

El valor de referencia de una copia es lo que Card Kingdom cobra por **esa impresión, en
ese acabado y en ese estado**, por la tasa vigente. Sale del mismo `ck_pricelist_cache.json`
que usa el pipeline (Reglas #1: nada sale a la red), que trae el `scryfall_id` de cada
impresión. Medido con la colección real del usuario (2026-11-15): 588 de 589 filas
encontraron su impresión exacta; la otra era un acabado que Card Kingdom no vende.

Es una referencia, no un precio de venta: lo que Card Kingdom pagaría (`price_buy`) es
mucho menos, y lo que se consigue en Chile es lo que mide el resto del sistema.

Cómo se elige el precio, de más a menos preciso (`origen` de cada copia):
* `impresion`: la misma impresión y el mismo acabado.
* `nombre`: no está esa impresión en ese acabado; la más barata con el mismo nombre y
  acabado (en NM). Se marca, porque puede ser otra edición con otro precio.
* `None`: ni eso; la copia no suma al valor y se cuenta aparte.
"""
import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from src.db.session import RAIZ_PROYECTO, raiz_produccion
from src.extractors.cardkingdom import CardKingdomExtractor, no_legal_en_torneo
from src.utils.logger import get_logger

logger = get_logger(__name__)

# El caché vive en la carpeta de producción; desde un worktree se lee ese (solo lectura).
ARCHIVO_PRICELIST = raiz_produccion(RAIZ_PROYECTO) / "ck_pricelist_cache.json"

# La escala del proyecto → las condiciones del pricelist (`condition_values`). El pipeline
# usa NM y LP (`CardKingdomExtractor.CONDICIONES`); acá, que es la colección, también MP y
# HP. DM no tiene precio en Card Kingdom: se usa el de HP, el más bajo que publica.
CLAVE_PRECIO = {"NM": "nm_price", "LP": "ex_price", "MP": "vg_price", "HP": "g_price", "DM": "g_price"}

PrecioPorEstado = Dict[str, float]


@dataclass(frozen=True)
class IndiceCK:
    por_impresion: Dict[Tuple[str, str], PrecioPorEstado]  # (scryfall_id, acabado) → precios
    por_nombre: Dict[Tuple[str, str], float]               # (nombre en minúsculas, acabado) → NM más barato
    fecha: Optional[str]


def _acabado_ck(item: dict) -> str:
    """El acabado de una línea del pricelist, en el vocabulario de Scryfall.

    El foil y el etched de una misma impresión vienen los dos con `is_foil = "true"` y
    se distinguen por la variación ("Foil Etched").
    """
    if item.get("is_foil") != "true":
        return "nonfoil"
    return "etched" if "etched" in (item.get("variation") or "").lower() else "foil"


def _precios(item: dict) -> PrecioPorEstado:
    # El precio de una condición sale de la misma función que usa el pipeline (con su
    # respaldo en `price_retail` para NM): una sola fuente para "el precio de CK".
    condiciones = item.get("condition_values") or {}
    precios: PrecioPorEstado = {}
    for estado, clave in CLAVE_PRECIO.items():
        valor = CardKingdomExtractor._precio(condiciones, clave, item)
        if valor > 0:
            precios[estado] = valor
    return precios


def indexar(datos: dict) -> IndiceCK:
    por_impresion: Dict[Tuple[str, str], PrecioPorEstado] = {}
    por_nombre: Dict[Tuple[str, str], float] = {}
    for item in datos.get("data", []):
        precios = _precios(item)
        if not precios:
            continue
        acabado = _acabado_ck(item)
        if item.get("scryfall_id"):
            por_impresion.setdefault((item["scryfall_id"], acabado), precios)
        nm = precios.get("NM")
        clave = ((item.get("name") or "").lower(), acabado)
        # Por nombre, solo lo legal en torneo: si no, el "más barato" de Chrome Mox era el de World
        # Championships (US$59,99). La impresión exacta sí conserva su precio (una copia de esas
        # que alguien tenga vale lo que vale).
        if nm and not no_legal_en_torneo(item) and (clave not in por_nombre or nm < por_nombre[clave]):
            por_nombre[clave] = nm
    return IndiceCK(por_impresion, por_nombre, (datos.get("meta") or {}).get("created_at"))


@lru_cache(maxsize=1)  # el viejo no sirve una vez renovado el pricelist
def _indice_de(ruta: str, _modificado: float) -> IndiceCK:
    with open(ruta, encoding="utf-8") as archivo:
        return indexar(json.load(archivo))


def cargar_indice(ruta: Optional[Path] = None) -> Optional[IndiceCK]:
    """El índice del pricelist en caché, o None si no hay. Se rehace solo si el archivo cambió
    (lo baja el pipeline cada 12 h): leerlo cuesta ~0,4 s y no hay que pagarlo en cada pedido."""
    ruta = ruta or ARCHIVO_PRICELIST
    if not ruta.is_file():
        return None
    try:
        return _indice_de(str(ruta), ruta.stat().st_mtime)
    except (OSError, ValueError) as e:
        # Como `CardKingdomExtractor._cargar_cache`: un caché ilegible (a medio escribir,
        # bloqueado) es "sin pricelist", no una página caída.
        logger.warning(f"No se pudo leer el pricelist de Card Kingdom ({ruta}): {e}")
        return None


def precio_usd(indice: IndiceCK, scryfall_id: str, carta_nombre: str, acabado: str, estado: str
               ) -> Tuple[Optional[float], Optional[str]]:
    """(precio unitario en USD, origen) de una copia; (None, None) si no hay referencia."""
    precios = indice.por_impresion.get((scryfall_id, acabado))
    if precios:
        # Sin precio para su estado, el más bajo publicado: es una referencia conservadora.
        valor = precios.get(estado) or min(precios.values())
        return valor, "impresion"
    # Card Kingdom nombra las cartas de dos caras solo por la primera ("Zanarkand, Ancient
    # Metropolis", no "... // Lasting Fayth"): se prueba el nombre completo y después esa.
    for nombre in dict.fromkeys([carta_nombre, carta_nombre.split(" // ")[0]]):
        por_nombre = indice.por_nombre.get((nombre.lower(), acabado))
        if por_nombre:
            return por_nombre, "nombre"
    return None, None


def valorizar(copias: List[dict], indice: Optional[IndiceCK], tasa: float) -> List[dict]:
    """Cada copia con `precio_usd`, `origen_precio` y `valor_clp` (precio × cantidad × tasa).

    `copias` son diccionarios con `scryfall_id`, `carta_nombre`, `acabado`, `estado`,
    `cantidad` y `proxy`. Un proxy no tiene valor de mercado: queda en cero.
    """
    resultado = []
    for copia in copias:
        usd, origen = (None, None)
        if indice is not None and not copia.get("proxy"):
            usd, origen = precio_usd(indice, copia["scryfall_id"], copia["carta_nombre"],
                                     copia["acabado"], copia["estado"])
        valor = round(usd * copia["cantidad"] * tasa) if usd is not None else None
        resultado.append({**copia, "precio_usd": usd, "origen_precio": origen, "valor_clp": valor})
    return resultado


def resumir(valorizadas: List[dict]) -> Dict[str, int]:
    """El valor total y cuántas copias quedaron sin precio, sin contar los proxies.

    Un proxy no tiene valor de mercado (queda en `None`), pero tampoco es una copia
    "sin precio": no cuenta en ninguno de los dos, igual que en el resumen de copias.
    """
    reales = [c for c in valorizadas if not c.get("proxy")]
    return {
        "valor_clp": sum(c["valor_clp"] for c in reales if c["valor_clp"] is not None),
        "copias_sin_precio": sum(c["cantidad"] for c in reales if c["valor_clp"] is None),
    }
