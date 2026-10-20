"""
Imágenes de las cartas, desde la API pública de Scryfall (Reglas #5).

El front pide `<img src="/api/imagen?carta=...&edicion=...">` y la API responde
con una redirección a la imagen en el CDN de Scryfall (`cards.scryfall.io`).
Resolverla acá y no en el navegador tiene tres motivos:

* los tokens y la impresión exacta necesitan una búsqueda (`/cards/search`),
  no solo el nombre, y esa lógica ya estaba escrita del lado de Python;
* la API de Scryfall pide no pasar de ~10 pedidos por segundo, y una tabla de
  150 cartas los dispararía todos juntos desde el navegador. Acá van en fila,
  con `PAUSA_ENTRE_PEDIDOS`; el CDN de imágenes no tiene ese límite;
* la URL resuelta es estable, así que se guarda en disco
  (`cache_imagenes.json`, fuera de git) y sobrevive a reiniciar el servidor.

Es `requests` síncrono a propósito: no es extracción de precios (Arquitectura
#3) y FastAPI corre las rutas síncronas en su pool de hilos.
"""

import json
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import requests
from fastapi import APIRouter, Query
from fastapi.responses import RedirectResponse

from src.utils.logger import get_logger
from src.utils.tokens import consulta_token, es_token

logger = get_logger(__name__)

router = APIRouter(prefix="/api", tags=["imagenes"])

RAIZ = Path(__file__).resolve().parent.parent.parent.parent
ARCHIVO_CACHE = RAIZ / "cache_imagenes.json"

# Las imágenes de una impresión no cambian; el plazo es solo para que una carta
# recién impresa (o un arreglo de Scryfall) termine apareciendo.
SEGUNDOS_CACHE = 30 * 24 * 3600
TIMEOUT = 5
# Scryfall pide entre 50 y 100 ms entre pedidos a su API.
PAUSA_ENTRE_PEDIDOS = 0.1
# Scryfall pide identificarse con User-Agent y Accept en su API.
HEADERS = {"User-Agent": "MTGPriceTracker/1.0", "Accept": "application/json"}

_sesion = requests.Session()
_sesion.headers.update(HEADERS)
_lock_cache = threading.Lock()
_lock_ritmo = threading.Lock()
_ultimo_pedido = [0.0]
_resueltas: Optional[Dict[str, Tuple[float, str]]] = None


def _clave(carta: str, edicion: Optional[str], version: str) -> str:
    return f"{carta}|{edicion or ''}|{version}"


def _cargar() -> Dict[str, Tuple[float, str]]:
    global _resueltas
    if _resueltas is None:
        try:
            datos = json.loads(ARCHIVO_CACHE.read_text(encoding="utf-8"))
            _resueltas = {k: (float(v[0]), str(v[1])) for k, v in datos.items()}
        except (OSError, ValueError, TypeError, IndexError):
            _resueltas = {}
    return _resueltas


def _guardar(resueltas: Dict[str, Tuple[float, str]]) -> None:
    temporal = ARCHIVO_CACHE.with_suffix(".parcial")
    try:
        temporal.write_text(json.dumps(resueltas, ensure_ascii=False), encoding="utf-8")
        temporal.replace(ARCHIVO_CACHE)
    except OSError as e:
        logger.warning(f"No se pudo guardar el caché de imágenes: {e}")


def _pedir(url: str) -> Optional[dict]:
    """Un pedido a la API de Scryfall, respetando su ritmo. None si no hay resultado."""
    with _lock_ritmo:
        espera = PAUSA_ENTRE_PEDIDOS - (time.monotonic() - _ultimo_pedido[0])
        if espera > 0:
            time.sleep(espera)
        _ultimo_pedido[0] = time.monotonic()
    respuesta = _sesion.get(url, timeout=TIMEOUT)
    if respuesta.status_code != 200:
        return None
    return respuesta.json()


def _imagen_de(datos: dict, version: str) -> Optional[str]:
    if "image_uris" in datos:
        return datos["image_uris"].get(version)
    caras = datos.get("card_faces") or []
    if caras:
        return (caras[0].get("image_uris") or {}).get(version)
    return None


def _url_por_nombre(carta: str, version: str) -> str:
    """Respaldo sin consultar: el endpoint `named` redirige él mismo a la imagen."""
    return (
        "https://api.scryfall.com/cards/named?exact="
        f"{urllib.parse.quote_plus(carta)}&format=image&version={version}"
    )


def _consultas(carta: str, edicion: Optional[str]) -> List[str]:
    """Búsquedas a intentar, de la más precisa a la más general.

    Un token o emblema no lo encuentra `named?exact=` (la wishlist lo guarda
    como "Bird Token" y Scryfall lo llama "Bird", con `t:token`), así que se
    busca pelado y con su tipo; un emblema sí lleva la palabra en el nombre.
    """
    base = "https://api.scryfall.com/cards/search?q="
    consultas = []
    if es_token(carta):
        if carta.lower().endswith(" emblem"):
            nombre, tipo = carta, "emblem"
        else:
            nombre, tipo = consulta_token(carta), "token"
        if edicion:
            consultas.append(base + urllib.parse.quote_plus(f'!"{nombre}" t:{tipo} set:"{edicion}"'))
        consultas.append(base + urllib.parse.quote_plus(f'!"{nombre}" t:{tipo}'))
        return consultas
    if edicion:
        consultas.append(base + urllib.parse.quote_plus(f'!"{carta}" set:"{edicion}"'))
    consultas.append(f"https://api.scryfall.com/cards/named?exact={urllib.parse.quote_plus(carta)}")
    return consultas


def resolver_imagen(carta: str, edicion: Optional[str], version: str = "normal") -> Tuple[str, bool]:
    """(URL de la imagen, si es definitiva). La impresión de la tienda si Scryfall la encuentra.

    No es definitiva cuando Scryfall no respondió: se devuelve el respaldo por
    nombre y no se guarda, para volver a intentarlo la próxima vez.
    """
    for url in _consultas(carta, edicion):
        try:
            datos = _pedir(url)
        except requests.RequestException as e:
            logger.warning(f"Scryfall no respondió por la imagen de '{carta}' [{edicion}]: {e}")
            return _url_por_nombre(carta, version), False
        if not datos:
            continue
        candidato = (datos.get("data") or [None])[0] if "data" in datos else datos
        imagen = _imagen_de(candidato, version) if candidato else None
        if imagen:
            return imagen, True
    return _url_por_nombre(carta, version), True


def url_imagen(carta: str, edicion: Optional[str] = None, version: str = "normal") -> str:
    """URL de la imagen en el CDN de Scryfall, del caché en disco o resuelta ahora.

    La usa también la foto para el móvil (`src/movil.py`), que no tiene este
    servidor detrás y necesita las URLs ya resueltas.
    """
    clave = _clave(carta, edicion, version)
    ahora = time.time()
    with _lock_cache:
        guardada = _cargar().get(clave)
    if guardada is not None and ahora - guardada[0] <= SEGUNDOS_CACHE:
        url = guardada[1]
    else:
        url, definitiva = resolver_imagen(carta, edicion, version)
        if definitiva:
            with _lock_cache:
                resueltas = _cargar()
                resueltas[clave] = (ahora, url)
                _guardar(resueltas)
    return url


@router.get("/imagen", response_class=RedirectResponse)
def imagen(
    carta: str,
    edicion: Optional[str] = None,
    version: str = Query("normal", pattern="^(small|normal|large|art_crop)$"),
) -> RedirectResponse:
    url = url_imagen(carta, edicion, version)
    # El navegador también la recuerda: la misma carta no vuelve a pasar por acá.
    return RedirectResponse(url, status_code=302, headers={"Cache-Control": "public, max-age=86400"})
