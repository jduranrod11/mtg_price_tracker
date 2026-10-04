"""
Imágenes de las cartas, desde la API pública de Scryfall (Reglas #5).

El front pide `<img src="/api/imagen?carta=...&edicion=...">` y la API responde
con una redirección a la imagen de Scryfall. Resolverla acá y no en el
navegador tiene dos motivos:

* los tokens y la impresión exacta necesitan una búsqueda (`/cards/search`),
  no solo el nombre, y esa lógica ya estaba escrita del lado de Python;
* el resultado se recuerda 24 h en memoria, así que la tabla del carrito no
  le vuelve a preguntar a Scryfall por cada carta en cada visita.

Es `requests` síncrono a propósito: no es extracción de precios (Arquitectura
#3) y FastAPI corre las rutas síncronas en su pool de hilos.
"""

import threading
import time
import urllib.parse
from typing import Dict, Optional, Tuple

import requests
from fastapi import APIRouter, Query
from fastapi.responses import RedirectResponse

from src.utils.logger import get_logger
from src.utils.tokens import consulta_token, es_token

logger = get_logger(__name__)

router = APIRouter(prefix="/api", tags=["imagenes"])

SEGUNDOS_CACHE = 24 * 3600
TIMEOUT = 5
# Scryfall pide identificarse con User-Agent y Accept en su API.
HEADERS = {"User-Agent": "MTGPriceTracker/1.0", "Accept": "application/json"}

_sesion = requests.Session()
_sesion.headers.update(HEADERS)
_resueltas: Dict[Tuple[str, Optional[str], str], Tuple[float, str]] = {}
_lock = threading.Lock()


def _url_por_nombre(carta: str, version: str) -> str:
    """El endpoint `named` redirige a la imagen: no hace falta consultarlo."""
    return (
        "https://api.scryfall.com/cards/named?exact="
        f"{urllib.parse.quote_plus(carta)}&format=image&version={version}"
    )


def _imagen_de(datos: dict, version: str) -> Optional[str]:
    if "image_uris" in datos:
        return datos["image_uris"].get(version)
    caras = datos.get("card_faces") or []
    if caras:
        return (caras[0].get("image_uris") or {}).get(version)
    return None


def _buscar(consulta: str, version: str) -> Optional[str]:
    url = f"https://api.scryfall.com/cards/search?q={urllib.parse.quote_plus(consulta)}"
    respuesta = _sesion.get(url, timeout=TIMEOUT)
    if respuesta.status_code != 200:
        return None
    resultados = respuesta.json().get("data") or []
    return _imagen_de(resultados[0], version) if resultados else None


def resolver_imagen(carta: str, edicion: Optional[str], version: str = "normal") -> str:
    """URL de la imagen: la impresión de la tienda si Scryfall la encuentra.

    Un token o emblema no lo encuentra `named?exact=` (la wishlist lo guarda
    como "Bird Token" y Scryfall lo llama "Bird", con `t:token`), así que se
    busca pelado y con su tipo; un emblema sí lleva la palabra en el nombre.
    """
    consultas = []
    if es_token(carta):
        if carta.lower().endswith(" emblem"):
            nombre, tipo = carta, "emblem"
        else:
            nombre, tipo = consulta_token(carta), "token"
        if edicion:
            consultas.append(f'!"{nombre}" t:{tipo} set:"{edicion}"')
        consultas.append(f'!"{nombre}" t:{tipo}')
    elif edicion:
        consultas.append(f'!"{carta}" set:"{edicion}"')

    for consulta in consultas:
        try:
            imagen = _buscar(consulta, version)
        except requests.RequestException as e:
            logger.warning(f"Scryfall no respondió por la imagen de '{carta}' [{edicion}]: {e}")
            break
        if imagen:
            return imagen
    return _url_por_nombre(carta, version)


@router.get("/imagen", response_class=RedirectResponse)
def imagen(
    carta: str,
    edicion: Optional[str] = None,
    version: str = Query("normal", pattern="^(small|normal|large|art_crop)$"),
) -> RedirectResponse:
    clave = (carta, edicion or None, version)
    ahora = time.time()
    with _lock:
        guardada = _resueltas.get(clave)
    if guardada is None or ahora - guardada[0] > SEGUNDOS_CACHE:
        url = resolver_imagen(carta, edicion, version)
        with _lock:
            _resueltas[clave] = (ahora, url)
    else:
        url = guardada[1]
    # El navegador también la cachea: la misma carta no vuelve a pasar por acá.
    return RedirectResponse(url, status_code=302, headers={"Cache-Control": "public, max-age=86400"})
