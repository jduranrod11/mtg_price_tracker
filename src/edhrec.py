"""EDHREC: en cuántos mazos del mismo comandante (y bracket) va cada carta, y su *synergy*.

En los brackets 1 y 2 **no entra al puntaje del constructor**: su sinergia tiene un ciclo de
retroalimentación (lo que se recomienda se juega, y lo que se juega se recomienda). Desde el
2026-11-16, en los brackets 3 a 5 su inclusión sí entra, como **señal de juego**
(`senal_juego.py`; decisión del usuario tras la investigación de `reports/`). Además se usa de
dos maneras, aprobadas el 2026-11-16:

* **Como dato a la vista** en *Mejorar este mazo*: en qué % de los mazos de ese comandante en
  el bracket va cada carta que entra o sale, y su synergy.
* **Para ampliar las candidatas**, no para ordenarlas: las de mayor synergy entran sí o sí al
  grupo que el modelo evalúa (el texto no ve el poder de Karn u Oko), y el modelo las juzga con
  el mismo puntaje de siempre.

**No tiene API pública**: es el JSON que usa su propio sitio, `json.edhrec.com/pages/
commanders/<slug>[/<bracket>].json` (su `robots.txt` no lo restringe). Medido el 2026-11-16
con K'rrik: ~110 KB, ~280 cartas, cada una con `num_decks`, `potential_decks` (los mazos que
podrían llevarla), `synergy` y `lift`; la página por bracket (`/optimized`) trae los 1.913
mazos de K'rrik en el 4. Se guarda **resumido** en `cache_edhrec.json` (fuera de git) una
semana, como Commander Salt; sin red devuelve lo último que tenga. `requests`, fuera de la
extracción de precios.
"""
import json
import re
import threading
import time
import unicodedata
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import requests

from src.nombres import por_nombre
from src.utils.logger import get_logger

logger = get_logger(__name__)

API = "https://json.edhrec.com/pages/commanders"
ENLACE = "https://edhrec.com/commanders/{slug}{bracket}"
RAIZ = Path(__file__).resolve().parent.parent
ARCHIVO_CACHE = RAIZ / "cache_edhrec.json"
SEGUNDOS_CACHE = 7 * 24 * 3600
SEGUNDOS_ENTRE_INTENTOS = 10 * 60
TIMEOUT = 20
HEADERS = {"User-Agent": "MTGPriceTracker/1.0"}
MAXIMO_EN_CACHE = 200
# Los nombres de sus páginas por bracket (los de Wizards).
BRACKETS = {1: "exhibition", 2: "core", 3: "upgraded", 4: "optimized", 5: "cedh"}

_lock = threading.Lock()
_ultimo_fallo = [float("-inf")]


def slug(comandantes: List[str]) -> str:
    """Su nombre de página: minúsculas, sin acentos ni signos, guiones; los compañeros (partner)
    van juntos en orden alfabético. "K'rrik, Son of Yawgmoth" → "krrik-son-of-yawgmoth"."""
    partes = []
    for nombre in comandantes:
        frente = nombre.split(" // ")[0]
        llano = unicodedata.normalize("NFKD", frente).encode("ascii", "ignore").decode().lower()
        llano = re.sub(r"[^a-z0-9\s-]", "", llano)
        partes.append(re.sub(r"[\s-]+", "-", llano).strip("-"))
    return "-".join(sorted(p for p in partes if p))


def resumir(respuesta: dict, bracket: Optional[int]) -> dict:
    """Lo que se usa: los mazos y, por carta, su inclusión (num_decks / potential_decks), su
    synergy y en cuántos mazos va."""
    pagina = respuesta["container"]["json_dict"]
    cartas: Dict[str, dict] = {}
    for lista in pagina.get("cardlists") or []:
        for vista in lista.get("cardviews") or []:
            nombre, posibles = vista.get("name"), vista.get("potential_decks") or 0
            if not nombre or nombre in cartas:
                continue
            cartas[nombre] = {
                "inclusion": round((vista.get("num_decks") or 0) / posibles, 4) if posibles else None,
                "synergy": round(float(vista.get("synergy") or 0), 4),
                "mazos": int(vista.get("num_decks") or 0),
            }
    if not cartas:
        raise KeyError("sin cartas")
    carta = pagina.get("card") or {}
    return {"comandante": carta.get("name"), "slug": carta.get("sanitized"), "mazos": int(carta.get("num_decks") or 0),
            "bracket": bracket, "cartas": cartas, "arquetipos": arquetipos_de(respuesta),
            "composicion": composicion_de(respuesta)}


# Los tipos de carta de la composición promedio de una página (EDHREC los trae arriba del todo).
TIPOS_COMPOSICION = ("creature", "instant", "sorcery", "artifact", "enchantment", "planeswalker", "land", "basic", "nonbasic")


def arquetipos_de(respuesta: dict) -> List[dict]:
    """Los arquetipos y tribus con que EDHREC etiqueta los mazos del comandante, de más a menos
    mazos: [{"slug": "equipment", "nombre": "Equipment", "mazos": 366}, ...]."""
    enlaces = ((respuesta.get("panels") or {}).get("taglinks") or []) if isinstance(respuesta, dict) else []
    salida = [{"slug": e["slug"], "nombre": e.get("value") or e["slug"], "mazos": int(e.get("count") or 0)}
              for e in enlaces if isinstance(e, dict) and e.get("slug")]
    return sorted(salida, key=lambda a: -a["mazos"])


def composicion_de(respuesta: dict) -> Dict[str, float]:
    """Cuántas cartas de cada tipo lleva el mazo promedio de la página."""
    if not isinstance(respuesta, dict):
        return {}
    return {t: float(respuesta[t]) for t in TIPOS_COMPOSICION if isinstance(respuesta.get(t), (int, float))}


def leer_mazo_promedio(respuesta: dict) -> List[Tuple[str, int]]:
    """[(carta, cantidad)] del mazo promedio (`average-decks/...`), sin el comandante."""
    mazo = respuesta.get("deck") or {}
    cartas = mazo.get("cards") or {}
    salida: List[Tuple[str, int]] = []
    for grupo in cartas.values():
        for entrada in grupo or []:
            if isinstance(entrada, list) and entrada and isinstance(entrada[0], str):
                salida.append((entrada[0], int(entrada[1]) if len(entrada) > 1 else 1))
    if not salida:
        raise KeyError("mazo promedio vacío")
    return salida


def dato_de(resumen: Optional[dict], nombre: str) -> Optional[dict]:
    """El dato de una carta, por su nombre o por su primera cara (las de dos caras)."""
    if not resumen:
        return None
    cartas = resumen["cartas"]
    return por_nombre(cartas, nombre)


def mas_sinergicas(resumen: Optional[dict], maximo: int = 60) -> List[str]:
    """Las de mayor synergy positiva: las que se aseguran entre las candidatas."""
    if not resumen:
        return []
    positivas = [(d["synergy"], n) for n, d in resumen["cartas"].items() if d["synergy"] > 0]
    return [n for _, n in sorted(positivas, key=lambda x: (-x[0], x[1]))[:maximo]]


def enlace(resumen: dict) -> str:
    bracket = resumen.get("bracket")
    return ENLACE.format(slug=resumen["slug"], bracket=f"/{BRACKETS[bracket]}" if bracket in BRACKETS else "")


# --- Caché y red ----------------------------------------------------------------------------

def _leer_cache() -> Dict[str, dict]:
    try:
        datos = json.loads(ARCHIVO_CACHE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(datos, dict):
        return {}
    return {k: v for k, v in datos.items()
            if isinstance(v, dict) and "resumen" in v and isinstance(v.get("consultado"), (int, float))}


def _guardar_cache(cache: Dict[str, dict]) -> None:
    temporal = ARCHIVO_CACHE.with_suffix(".parcial")
    recortado = dict(sorted(cache.items(), key=lambda kv: kv[1]["consultado"])[-MAXIMO_EN_CACHE:])
    try:
        temporal.write_text(json.dumps(recortado, ensure_ascii=False), encoding="utf-8")
        temporal.replace(ARCHIVO_CACHE)
    except OSError as e:
        logger.warning(f"No se pudo guardar el caché de EDHREC: {e}")
        temporal.unlink(missing_ok=True)


def consultar(comandantes: List[str], bracket: Optional[int], ahora: Optional[float] = None,
              tema: Optional[str] = None) -> Optional[dict]:
    """La página de ese comandante en ese bracket (o la general si `bracket` es None), o la de
    ese comandante en un arquetipo (`tema`: "equipment", "aggro", "phyrexians"...; entonces el
    bracket no se usa). `None` si no respondió y no hay nada guardado."""
    nombre = slug(comandantes)
    if not nombre:
        return None
    clave = f"{nombre}|t:{tema}" if tema else f"{nombre}|{bracket or ''}"
    ahora = time.time() if ahora is None else ahora
    with _lock:
        guardado = _leer_cache().get(clave)
    # Uno guardado antes de leer los arquetipos (2026-11-17) se renueva una vez.
    if guardado and ahora - guardado["consultado"] < SEGUNDOS_CACHE and "arquetipos" in guardado["resumen"]:
        return guardado["resumen"]
    if ahora - _ultimo_fallo[0] < SEGUNDOS_ENTRE_INTENTOS:
        return guardado["resumen"] if guardado else None
    if tema:
        url = f"{API}/{nombre}/{tema}.json"
    else:
        url = f"{API}/{nombre}{'/' + BRACKETS[bracket] if bracket in BRACKETS else ''}.json"
    try:
        respuesta = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
        if tema and respuesta.status_code in (403, 404):
            logger.info(f"EDHREC no tiene la página de {nombre} en «{tema}» ({respuesta.status_code}).")
            vacia = {"comandante": None, "slug": nombre, "mazos": 0, "bracket": None, "cartas": {}, "arquetipos": [],
                     "composicion": {}, "tema": tema}
            with _lock:
                cache = _leer_cache()
                cache[clave] = {"consultado": ahora, "resumen": vacia}
                _guardar_cache(cache)
            return None
        respuesta.raise_for_status()
        datos = respuesta.json()
        try:
            resumen = resumir(datos, bracket if bracket in BRACKETS else None)
        except KeyError:
            # La página existe pero ese comandante no tiene mazos en ese bracket (Chandler en cEDH:
            # 200 con "header" y sin cartas). Es un dato, no un fallo: no bloquea las consultas
            # de los demás comandantes, y se guarda como cualquier otro.
            pagina = ((datos.get("container") or {}).get("json_dict") if isinstance(datos, dict) else None) or {}
            if not (isinstance(datos, dict) and datos.get("header") and "card" in pagina and "cardlists" not in pagina):
                raise
            resumen = {"comandante": None, "slug": nombre, "mazos": 0,
                       "bracket": bracket if bracket in BRACKETS else None, "cartas": {},
                       "arquetipos": arquetipos_de(datos), "composicion": composicion_de(datos)}
        resumen["slug"] = resumen.get("slug") or nombre   # sin el suyo, el enlace decía "None"
        resumen["tema"] = tema
    except (requests.RequestException, ValueError, KeyError, TypeError, AttributeError) as e:
        logger.warning(f"EDHREC no respondió ({nombre}, bracket {bracket}): {e}")
        _ultimo_fallo[0] = ahora
        return guardado["resumen"] if guardado else None
    with _lock:
        cache = _leer_cache()
        cache[clave] = {"consultado": ahora, "resumen": resumen}
        _guardar_cache(cache)
    logger.info(f"EDHREC: {resumen['mazos']} mazos de {resumen['comandante'] or nombre} "
                f"({'arquetipo ' + tema if tema else f'bracket {bracket}'}).")
    return resumen


RAIZ_PAGINAS = "https://json.edhrec.com/pages"


def _pagina(clave: str, url: str, convertir: Callable[[dict], dict], ahora: Optional[float]) -> Optional[dict]:
    """Una página de EDHREC convertida, con el mismo caché semanal y la misma pausa ante un fallo
    que `consultar`."""
    ahora = time.time() if ahora is None else ahora
    with _lock:
        guardado = _leer_cache().get(clave)
    if guardado and ahora - guardado["consultado"] < SEGUNDOS_CACHE:
        return guardado["resumen"]
    if ahora - _ultimo_fallo[0] < SEGUNDOS_ENTRE_INTENTOS:
        return guardado["resumen"] if guardado else None
    try:
        respuesta = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
        if respuesta.status_code in (403, 404):
            # La página no existe (un tema sin mazo promedio, una tribu sin página): no es una caída
            # y no bloquea las consultas de los demás (lo encontró `revisor-reglas`).
            logger.info(f"EDHREC no tiene {url} ({respuesta.status_code}).")
            return None
        respuesta.raise_for_status()
        resumen = convertir(respuesta.json())
    except (requests.RequestException, ValueError, KeyError, TypeError, AttributeError) as e:
        logger.warning(f"EDHREC no respondió ({url}): {e}")
        _ultimo_fallo[0] = ahora
        return guardado["resumen"] if guardado else None
    with _lock:
        cache = _leer_cache()
        cache[clave] = {"consultado": ahora, "resumen": resumen}
        _guardar_cache(cache)
    return resumen


def mazo_promedio(comandantes: List[str], tema: Optional[str] = None, bracket: Optional[int] = None,
                  ahora: Optional[float] = None) -> Optional[dict]:
    """{"cartas": [(carta, cantidad)], "composicion", "tema", "bracket"}: el mazo promedio del
    comandante en ese arquetipo (o bracket). Es la plantilla del arquetipo (`arquetipos.py`)."""
    nombre = slug(comandantes)
    if not nombre:
        return None
    sufijo = tema or (BRACKETS.get(bracket) if bracket else None)
    url = f"{RAIZ_PAGINAS}/average-decks/{nombre}{'/' + sufijo if sufijo else ''}.json"

    def convertir(datos: dict) -> dict:
        return {"cartas": leer_mazo_promedio(datos), "composicion": composicion_de(datos), "tema": tema, "bracket": bracket}
    return _pagina(f"{nombre}|prom:{sufijo or ''}", url, convertir, ahora)


def consultar_tag(tema: str, ahora: Optional[float] = None) -> Optional[dict]:
    """La página de un arquetipo o tribu para todos los comandantes (`tags/phyrexians`): lo que
    juegan los mazos de ese tema, con su inclusión (el paquete de apoyo de una tribu)."""
    return _pagina(f"tag|{tema}", f"{RAIZ_PAGINAS}/tags/{tema}.json", lambda d: {**resumir(d, None), "tema": tema}, ahora)
