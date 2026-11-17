"""EDHTop16: lo que se juega en los torneos de cEDH (bracket 5), para el constructor (`constructor.md`).

Es la fuente que el usuario eligió para el bracket 5 (2026-11-16): resultados de torneos, no
popularidad de mazos en línea. No tiene API pública: su GraphQL solo acepta las consultas que su
propio sitio registra, así que se leen sus **páginas públicas** (su `robots.txt` no restringe
nada), que traen los datos ya resueltos en el HTML:

* `/commander/<nombre>?tab=staples`: las 100 cartas más jugadas con ese comandante en el último
  año, con su tasa de juego (`playRateLastYear`, 0-1), y las entradas del último año en torneos
  de 50 o más (`count`). **No trae tierras.**
* `/`: los comandantes más jugados de los últimos seis meses (20 entradas o más, torneos de 50
  o más) con su identidad: con eso se sabe si un comandante se juega en cEDH y, si no, qué
  comandantes de sus colores sí.

Se guarda resumido una semana en `cache_edhtop16.json` (como EDHREC); un comandante sin página
se guarda también (vacío), para no preguntar de nuevo en cada armado.
"""
import json
import re
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import quote

import requests

from src.utils.logger import get_logger

logger = get_logger(__name__)

SITIO = "https://edhtop16.com"
RAIZ = Path(__file__).resolve().parent.parent
ARCHIVO_CACHE = RAIZ / "cache_edhtop16.json"
SEGUNDOS_CACHE = 7 * 24 * 3600
SEGUNDOS_ENTRE_INTENTOS = 10 * 60
TIMEOUT = 20
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; MTGPriceTracker/1.0)"}
MAXIMO_EN_CACHE = 200
# Entre pedidos de red (solo sin caché): un armado del 5 sin cEDH lee la portada y varias páginas.
PAUSA_ENTRE_PEDIDOS = 1.0

_lock = threading.Lock()
_ultimo_fallo = [float("-inf")]

# Una carta de la lista de staples, tal como viene en el HTML (JSON de Relay, con escapes).
_STAPLE = re.compile(r'"name":("(?:[^"\\]|\\.)*"),"type":"(?:[^"\\]|\\.)*","manaCost":"(?:[^"\\]|\\.)*",'
                     r'"playRateLastYear":([0-9.eE+-]+)')
# En la página entera hay un solo "count" (las entradas del último año; medido el 2026-11-16).
_ENTRADAS = re.compile(r'"count":([0-9]+)')
_COMANDANTE = re.compile(r'"name":("(?:[^"\\]|\\.)*"),"colorId":"([WUBRGC]*)"')


def nombre_de(comandantes: List[str]) -> str:
    """Cómo nombra EDHTop16 a un comandante: los compañeros en orden alfabético, con " / "."""
    return " / ".join(sorted(comandantes))


def leer_staples(html: str) -> Tuple[Dict[str, float], int]:
    """({carta: tasa de juego}, entradas del último año) de la página de staples."""
    cartas: Dict[str, float] = {}
    for nombre, tasa in _STAPLE.findall(html):
        cartas.setdefault(json.loads(nombre), round(float(tasa), 4))
    entradas = _ENTRADAS.search(html)
    return cartas, int(entradas.group(1)) if entradas else 0


def leer_comandantes(html: str) -> List[Tuple[str, str]]:
    """[(comandante, identidad WUBRG)] de la portada, en su orden (los más jugados primero)."""
    vistos, salida = set(), []
    for nombre, identidad in _COMANDANTE.findall(html):
        nombre = json.loads(nombre)
        if nombre not in vistos:
            vistos.add(nombre)
            salida.append((nombre, "" if identidad == "C" else identidad))
    return salida


# --- Caché y red ----------------------------------------------------------------------------

def _leer_cache() -> Dict[str, dict]:
    try:
        datos = json.loads(ARCHIVO_CACHE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(datos, dict):
        return {}
    return {k: v for k, v in datos.items() if isinstance(v, dict) and isinstance(v.get("consultado"), (int, float))}


def _guardar_cache(cache: Dict[str, dict]) -> None:
    temporal = ARCHIVO_CACHE.with_suffix(".parcial")
    recortado = dict(sorted(cache.items(), key=lambda kv: kv[1]["consultado"])[-MAXIMO_EN_CACHE:])
    try:
        temporal.write_text(json.dumps(recortado, ensure_ascii=False), encoding="utf-8")
        temporal.replace(ARCHIVO_CACHE)
    except OSError as e:
        logger.warning(f"No se pudo guardar el caché de EDHTop16: {e}")
        temporal.unlink(missing_ok=True)


def _consultar(clave: str, url: str, leer: Callable[[str], Any], ahora: Optional[float],
               sin_pagina: Optional[Callable[[], Any]] = None) -> Any:
    """Lo guardado si está fresco, si no la red. `sin_pagina`: qué guardar si el sitio responde con
    un error de página (404/500) y eso no es una caída (devuelve None si sí lo es)."""
    ahora = time.time() if ahora is None else ahora
    with _lock:
        guardado = _leer_cache().get(clave)
    if guardado and ahora - guardado["consultado"] < SEGUNDOS_CACHE:
        return guardado["dato"]
    if ahora - _ultimo_fallo[0] < SEGUNDOS_ENTRE_INTENTOS:
        return guardado["dato"] if guardado else None
    time.sleep(PAUSA_ENTRE_PEDIDOS)
    try:
        respuesta = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
        if sin_pagina is not None and respuesta.status_code in (404, 500):
            dato = sin_pagina()
            if dato is None:
                respuesta.raise_for_status()
            # No se guarda: un 500 de una caída real con la portada fresca en caché quedaría una
            # semana como "no se juega en cEDH" (lo encontró `revisor-reglas`). Se pregunta de
            # nuevo en el próximo armado, sin bloquear el sitio.
            return dato
        else:
            respuesta.raise_for_status()
            dato = leer(respuesta.text)
    except (requests.RequestException, ValueError) as e:
        logger.warning(f"EDHTop16 no respondió ({url}): {e}")
        _ultimo_fallo[0] = ahora
        return guardado["dato"] if guardado else None
    with _lock:
        cache = _leer_cache()
        cache[clave] = {"consultado": ahora, "dato": dato}
        _guardar_cache(cache)
    return dato


def staples(comandantes: List[str], ahora: Optional[float] = None) -> Optional[dict]:
    """{"comandante", "entradas", "cartas": {carta: tasa}} de ese comandante; con `cartas` vacío
    si no se juega en torneos (no tiene página), None si EDHTop16 no respondió."""
    nombre = nombre_de(comandantes)
    url = f"{SITIO}/commander/{quote(nombre, safe='')}?tab=staples"

    def leer(html: str) -> dict:
        cartas, entradas = leer_staples(html)
        # Sin entradas no es su lista: la página de un comandante que no se juega en torneos
        # (Chandler) igual trae 100 cartas, con 0 entradas (medido el 2026-11-16).
        return {"comandante": nombre, "entradas": entradas, "cartas": cartas if entradas else {}, "enlace": url}
    def sin_pagina() -> Optional[dict]:
        # Desde el 2026-11-17 la página de un comandante que no conoce responde 500 (antes, 200 con
        # 0 entradas; medido con Ekthi y Tsagan). Si la portada responde y no lo lista, no se juega
        # en cEDH: se guarda vacío, como antes. Si la portada tampoco responde, es una caída.
        portada = comandantes_cedh(ahora)
        if portada is None or nombre in {c for c, _ in portada}:
            return None
        return {"comandante": nombre, "entradas": 0, "cartas": {}, "enlace": url}
    dato = _consultar(f"staples|{nombre}", url, leer, ahora, sin_pagina)
    if dato and dato["cartas"]:
        logger.info(f"EDHTop16: {len(dato['cartas'])} staples de {nombre} ({dato['entradas']} entradas en un año).")
    return dato


def comandantes_cedh(ahora: Optional[float] = None) -> Optional[List[Tuple[str, str]]]:
    """Los comandantes que se juegan en cEDH, los más jugados primero, con su identidad."""
    dato = _consultar("portada", SITIO + "/", lambda html: [list(c) for c in leer_comandantes(html)], ahora)
    return [tuple(c) for c in dato] if dato is not None else None
