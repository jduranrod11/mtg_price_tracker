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

**Desde el 2026-11-16 el catálogo local va primero** (`catalogo_scryfall.db`): si se sabe la
impresión (su id, su set y número, o la más reciente con ese nombre), la URL del CDN se arma
con su id (`cards.scryfall.io/<versión>/front/<a>/<b>/<id>.jpg`, el mismo camino que devuelve
la API, comprobado con una carta normal, una de dos caras y la K'rrik Phyrexian) sin pedirle
nada a la API. Armar un mazo pedía 99 imágenes en fila; Scryfall respondió 429, eso se tomaba
por "no encontrada" y se guardaba 30 días un respaldo que apunta a su API, así que el
navegador seguía pidiéndole y Buscar carta también fallaba. Ahora un 429 o un 5xx no se
guarda, se respeta su `Retry-After` y, mientras dura la pausa, la ruta responde 503 en vez de
mandar al navegador a la API.

Es `requests` síncrono a propósito: no es extracción de precios (Arquitectura
#3) y FastAPI corre las rutas síncronas en su pool de hilos.
"""

import json
import math
import re
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import requests
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import RedirectResponse

from src.db import catalogo as db_catalogo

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
# Hasta cuándo no se le pide nada a la API (un 429 o un 5xx con su Retry-After).
_pausa_hasta = [0.0]
PAUSA_MAXIMA = 300
CDN = "https://cards.scryfall.io/{version}/front/{a}/{b}/{id}.jpg"
# El respaldo por nombre apunta a la API (ver el docstring). Los guardados antes de respetar los
# 429 pueden ser un 429 disfrazado: no cuentan. Los de después son un "no existe" de verdad
# (Scryfall respondió y no la tiene) y sí cuentan: si no, se repetiría la consulta en cada visita.
RESPALDO = "https://api.scryfall.com/cards/named"
CORTE_RESPALDOS = 1794855135.0   # el momento del cambio (2026-11-16, UTC)


class ScryfallEnPausa(requests.RequestException):
    """Scryfall pidió esperar (429) o falló (5xx): no se le pide nada hasta `_pausa_hasta`."""


def url_del_cdn(scryfall_id: str, version: str) -> str:
    return CDN.format(version=version, a=scryfall_id[0], b=scryfall_id[1], id=scryfall_id)


def en_pausa() -> bool:
    return time.monotonic() < _pausa_hasta[0]


def _id_del_catalogo(carta: str, edicion: Optional[str], scryfall_id: Optional[str], numero: Optional[str],
                     idioma: Optional[str]) -> Optional[str]:
    """El id de la impresión según el catálogo local (sin red), o None si no la sabe."""
    if scryfall_id:
        return scryfall_id
    if es_token(carta):
        return None   # los tokens no están en el catálogo: van por la API
    sesion = db_catalogo.sesion_si_hay_catalogo()
    if sesion is None:
        return None
    try:
        impresiones = db_catalogo.impresiones_de(sesion, carta)   # la más reciente primero
    finally:
        sesion.close()
    # La edición de las tiendas llega en mayúsculas ("CMM"); el catálogo, en minúsculas. El número
    # solo vale con su set (sin set calzaría otra carta con el mismo número en otro).
    if edicion:
        impresiones = [i for i in impresiones if i.set_code == edicion.lower()]
        if numero:
            impresiones = [i for i in impresiones if i.numero == numero.lower()]
    # El idioma pedido o nada (sigue a la API, que sí lo tiene: la "impresión exacta"); sin
    # pedir, el inglés: en 333 cartas la más reciente del catálogo no lo es (Force of Will de
    # SOA sale en japonés), y la API por nombre daba la inglesa (lo midió revisor-reglas).
    if idioma:
        impresiones = [i for i in impresiones if i.idioma == idioma]
    else:
        impresiones = [i for i in impresiones if i.idioma == "en"] or impresiones
    return impresiones[0].scryfall_id if impresiones else None


def _clave(carta: str, edicion: Optional[str], version: str, impresion: Optional[str] = None) -> str:
    # Sin impresión, la clave de siempre: el caché que ya existe sigue sirviendo.
    return f"{carta}|{edicion or ''}|{version}" + (f"|{impresion}" if impresion else "")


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
    """Un pedido a la API de Scryfall, respetando su ritmo. None si no hay resultado.

    Un 429 o un 5xx no es "no hay resultado": levanta `ScryfallEnPausa` y deja la API en pausa
    lo que diga `Retry-After` (antes se tomaba por "no encontrada" y se guardaba el respaldo).
    """
    if en_pausa():
        raise ScryfallEnPausa("Scryfall pidió esperar")
    with _lock_ritmo:
        espera = PAUSA_ENTRE_PEDIDOS - (time.monotonic() - _ultimo_pedido[0])
        if espera > 0:
            time.sleep(espera)
        _ultimo_pedido[0] = time.monotonic()
    respuesta = _sesion.get(url, timeout=TIMEOUT)
    if respuesta.status_code == 429 or respuesta.status_code >= 500:
        try:
            segundos = float(respuesta.headers.get("Retry-After") or 60)
        except ValueError:
            segundos = 60.0
        _pausa_hasta[0] = time.monotonic() + min(max(segundos, 1.0), PAUSA_MAXIMA)
        raise ScryfallEnPausa(f"Scryfall respondió {respuesta.status_code}")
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


# Lo que puede ir en la ruta de la API de Scryfall. `quote()` deja pasar "/" por defecto: sin
# esto, un número como "../../bulk-data" pedía otra ruta de su API (lo encontró revisor-reglas).
_ID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_EDICION = re.compile(r"^[a-z0-9]{2,6}$")
_NUMERO = re.compile(r"^[0-9a-z★†\-]{1,10}$")
_IDIOMA = re.compile(r"^[a-z]{2,3}$")


def impresion_valida(scryfall_id: Optional[str], edicion: Optional[str], numero: Optional[str],
                     idioma: Optional[str]) -> tuple:
    """La impresión con solo lo que tiene forma válida; lo demás se ignora (cae al nombre) en
    vez de rechazar el pedido: un dato mal guardado no rompe la imagen."""
    sid = (scryfall_id or "").lower()
    ed = (edicion or "").lower()
    num = (numero or "").lower()
    lang = (idioma or "").lower()
    return (sid if _ID.match(sid) else None, ed if _EDICION.match(ed) else None,
            num if _NUMERO.match(num) else None, lang if _IDIOMA.match(lang) else None)


def _consultas(carta: str, edicion: Optional[str], scryfall_id: Optional[str] = None,
               numero: Optional[str] = None, idioma: Optional[str] = None) -> List[str]:
    """Búsquedas a intentar, de la más precisa a la más general.

    Con la impresión exacta (la carta de un mazo: su `scryfall_id`, o set, número e idioma)
    va primero: el comandante de "k'rrik irl" es la SLD #1204 en phyrexiano, y por nombre y
    set Scryfall devolvía otra de Secret Lair (la #2732 en inglés).

    Un token o emblema no lo encuentra `named?exact=` (la wishlist lo guarda
    como "Bird Token" y Scryfall lo llama "Bird", con `t:token`), así que se
    busca pelado y con su tipo; un emblema sí lleva la palabra en el nombre.
    """
    base = "https://api.scryfall.com/cards/search?q="
    consultas = []
    sid, ed, num, lang = impresion_valida(scryfall_id, edicion, numero, idioma)
    if sid:
        consultas.append(f"https://api.scryfall.com/cards/{urllib.parse.quote(sid, safe='')}")
    if ed and num:
        sufijo = f"/{urllib.parse.quote(lang, safe='')}" if lang and lang != "en" else ""
        consultas.append(f"https://api.scryfall.com/cards/{urllib.parse.quote(ed, safe='')}/"
                         f"{urllib.parse.quote(num, safe='')}{sufijo}")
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


def resolver_imagen(carta: str, edicion: Optional[str], version: str = "normal", scryfall_id: Optional[str] = None,
                    numero: Optional[str] = None, idioma: Optional[str] = None) -> Tuple[str, bool]:
    """(URL de la imagen, si es definitiva). La impresión de la tienda si Scryfall la encuentra.

    No es definitiva cuando Scryfall no respondió: se devuelve el respaldo por
    nombre y no se guarda, para volver a intentarlo la próxima vez.
    """
    for url in _consultas(carta, edicion, scryfall_id, numero, idioma):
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


def url_imagen(carta: str, edicion: Optional[str] = None, version: str = "normal", scryfall_id: Optional[str] = None,
               numero: Optional[str] = None, idioma: Optional[str] = None) -> str:
    """URL de la imagen en el CDN de Scryfall, del caché en disco o resuelta ahora.

    La usa también la foto para el móvil (`src/movil.py`), que no tiene este
    servidor detrás y necesita las URLs ya resueltas.
    """
    # Primero el catálogo local: sin red ni ritmo que respetar.
    sid = _id_del_catalogo(carta, edicion, scryfall_id, numero, idioma)
    if sid:
        return url_del_cdn(sid, version)
    impresion = "|".join(x or "" for x in (scryfall_id, numero, idioma)) if (scryfall_id or numero) else None
    clave = _clave(carta, edicion, version, impresion)
    ahora = time.time()
    with _lock_cache:
        guardada = _cargar().get(clave)
    vieja = guardada is not None and guardada[1].startswith(RESPALDO) and guardada[0] < CORTE_RESPALDOS
    if guardada is not None and ahora - guardada[0] <= SEGUNDOS_CACHE and not vieja:
        url = guardada[1]
    else:
        url, definitiva = resolver_imagen(carta, edicion, version, scryfall_id, numero, idioma)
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
    id: Optional[str] = Query(None, max_length=40, description="scryfall_id de la impresión exacta"),
    numero: Optional[str] = Query(None, max_length=20),
    idioma: Optional[str] = Query(None, max_length=5),
) -> RedirectResponse:
    # La impresión se valida campo a campo y lo inválido se ignora: la imagen cae al nombre.
    sid, _, num, lang = impresion_valida(id, edicion, numero, idioma)
    url = url_imagen(carta, edicion, version, sid, num, lang)
    if url.startswith(RESPALDO) and en_pausa():
        # Mandar al navegador a la API en plena pausa empeora el 429: mejor una imagen que falla.
        queda = max(1, math.ceil(_pausa_hasta[0] - time.monotonic()))
        raise HTTPException(status_code=503, detail="Scryfall pidió esperar", headers={"Retry-After": str(queda)})
    # El navegador también la recuerda: la misma carta no vuelve a pasar por acá.
    return RedirectResponse(url, status_code=302, headers={"Cache-Control": "public, max-age=86400"})
