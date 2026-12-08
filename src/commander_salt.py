"""Commander Salt: su lectura del mazo y lo que llevan los mazos del mismo comandante en el
mismo bracket (`.claude/rules/analisis-mazos.md`).

**No tiene API pública**: esto usa la que usa su propio sitio (`api.commandersalt.com`),
sin cuenta, por decisión del usuario (2026-11-15). Dos llamadas, medidas ese día con
"atraxa irl":

* `POST /decks?url=<enlace de Moxfield o Archidekt>`: importa y analiza el mazo, **y lo
  crea o actualiza en su sitio** (es lo mismo que pegar el enlace en su web). ~1,3 s, ~440
  KB. Trae `bracketRating` (continuo, 3,44), `details.brackets` (`csBracket` 3, las razones
  y qué lo subiría o bajaría), `powerLevelRating` (6,2 de 10), `saltRating`,
  `archetypeLabel`, una reseña en texto y la categoría de cada carta (`ramp`, `fastmana`,
  `cantrip`, `tutor`, `spotRemoval`, `boardWipes`...).
* `GET /commandercardstats?id=<comandante>&bracket=<n>`: los mazos de ese comandante en ese
  bracket (Atraxa en el 3: 2.535). ~2,2 s y ~2,8 MB: se guarda solo el promedio de cada
  categoría y de tierras.

Todo se guarda **resumido** en `cache_commandersalt.json` (fuera de git) una semana: el
mazo por su contenido (nombres y cantidades: la edición o el idioma no lo cambian), las
estadísticas por comandante y bracket. Sin red devuelve lo último que tenga. `requests`,
como Spellbook: está fuera de la extracción de precios.
"""
import json
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import requests

from src.utils.logger import get_logger

logger = get_logger(__name__)

API = "https://api.commandersalt.com"
ENLACE_MAZO = "https://commandersalt.com/details/deck/{id}"
RAIZ = Path(__file__).resolve().parent.parent
ARCHIVO_CACHE = RAIZ / "cache_commandersalt.json"
SEGUNDOS_CACHE = 7 * 24 * 3600
SEGUNDOS_ENTRE_INTENTOS = 10 * 60
# Medido: 1,3 s el mazo y 2,2 s las estadísticas. El timeout de requests es por lectura, no
# total, y la ruta espera también a Spellbook: 20 s acota el peor caso.
TIMEOUT = 20
HEADERS = {"User-Agent": "MTGPriceTracker/1.0", "Content-type": "application/json;charset=UTF-8"}
MAXIMO_EN_CACHE = 200

# Sus categorías que se comparan con los mazos del mismo comandante: la de la estadística
# y la de cada carta del mazo (el robo se llama `draw` en una y `cantrip` en la otra).
CATEGORIAS = {
    "ramp": ("ramp", "Ramp"),
    "fastmana": ("fastmana", "Maná rápido"),
    "draw": ("cantrip", "Robo y ventaja de cartas"),
    "tutors": ("tutor", "Tutores"),
    "spotRemoval": ("spotRemoval", "Removal puntual"),
    "boardWipes": ("boardWipes", "Barridas"),
}

_lock = threading.Lock()
_ultimo_fallo = [float("-inf")]


# --- Resúmenes (puros: se prueban con las respuestas reales) --------------------------------

def _textos(lista: Any) -> List[dict]:
    return [{"id": x.get("id"), "titulo": x.get("label"), "por_que": x.get("why"), "sentido": x.get("direction")}
            for x in (lista or []) if isinstance(x, dict)]


def resumir_mazo(respuesta: dict) -> dict:
    """Lo que se usa de su análisis del mazo."""
    brackets = (respuesta.get("details") or {}).get("brackets") or {}
    perfil = brackets.get("profile") or {}
    categorias: Dict[str, List[str]] = {}
    for carta in (respuesta.get("cards") or {}).values():
        if carta.get("isCommander"):
            continue
        for categoria, tiene in ((carta.get("categories") or {}).get("stats") or {}).items():
            if tiene:
                categorias.setdefault(categoria, []).extend([carta.get("name", "")] * int(carta.get("count", 1)))
    if not respuesta.get("id") or brackets.get("csBracket") is None:
        # Respondió, pero sin lo que se usa (cambió su API): es un fallo, no se guarda una semana.
        raise ValueError("la respuesta de Commander Salt no trae el mazo analizado")
    resena = ((respuesta.get("manuel") or {}).get("listOfResponses") or [None])[0]
    combos = ((respuesta.get("details") or {}).get("combos") or {}).get("list") or []
    return {
        "id": respuesta.get("id"),
        "enlace": ENLACE_MAZO.format(id=respuesta["id"]) if respuesta.get("id") else None,
        "comandante": respuesta.get("commanderIndexId"),
        "bracket": brackets.get("csBracket"),
        "bracket_continuo": respuesta.get("bracketRating"),
        "poder": respuesta.get("powerLevelRating"),
        "salt": respuesta.get("saltRating"),
        "arquetipo": respuesta.get("archetypeLabel"),
        "categoria": (respuesta.get("manuel") or {}).get("category"),
        "resena": resena,
        "criterios": brackets.get("reasons") or {},
        "razones": _textos(perfil.get("rationale")),
        "subirlo": _textos(perfil.get("harden")),
        "bajarlo": _textos(perfil.get("soften")),
        "combos": len(combos),
        "categorias": {k: sorted(v) for k, v in categorias.items()},
    }


def resumir_estadisticas(respuesta: dict) -> dict:
    """El promedio de cada categoría en los mazos del comandante en ese bracket.

    Cerca de un cuarto de esos mazos viene sin categorías (Atraxa en el 3: 1.860 de 2.535
    las tienen): el promedio se divide por esa fracción. **Es una hipótesis**: que su promedio
    cuente como cero a los mazos sin categorías no está documentado (ver `analisis-mazos.md`).
    """
    bin_ = respuesta.get("bin") or {}
    mazos = int(bin_.get("deckCount") or 0)
    stats = bin_.get("cardCategoryStats") or {}
    con_datos = max((r.get("decksWithAny") or 0 for r in (stats.get("roles") or {}).values()), default=0)
    if not respuesta.get("eligible") or mazos == 0 or con_datos == 0:
        # Pocos mazos de ese comandante en ese bracket: es una respuesta (se guarda), no un fallo.
        return {"elegible": False, "bracket": int(str(bin_.get("binKey", "_0")).split("_")[-1] or 0), "mazos": mazos}
    fraccion = con_datos / mazos
    sub = stats.get("subCategories") or {}
    promedios = {k: round((sub.get(k) or {}).get("avgCardsPerDeck", 0) / fraccion, 2) for k in CATEGORIAS}
    tierras = (bin_.get("manabaseStats") or {}).get("avgLandCount")
    return {"elegible": True, "bracket": int(str(bin_.get("binKey", "_0")).split("_")[-1] or 0), "mazos": mazos,
            "con_categorias": con_datos, "promedios": promedios, "tierras": tierras}


# --- Caché y red ----------------------------------------------------------------------------

def _leer_cache() -> Dict[str, Dict[str, dict]]:
    try:
        datos = json.loads(ARCHIVO_CACHE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"mazos": {}, "comandantes": {}}
    if not isinstance(datos, dict):
        return {"mazos": {}, "comandantes": {}}
    limpio: Dict[str, Dict[str, dict]] = {}
    for seccion in ("mazos", "comandantes"):
        entradas = datos.get(seccion)
        if not isinstance(entradas, dict):
            entradas = {}
        limpio[seccion] = {k: v for k, v in entradas.items() if isinstance(v, dict) and "resumen" in v
                           and isinstance(v.get("consultado"), (int, float))}
    return limpio


def _guardar_cache(cache: Dict[str, Dict[str, dict]]) -> None:
    temporal = ARCHIVO_CACHE.with_suffix(".parcial")
    recortado = {s: dict(sorted(e.items(), key=lambda kv: kv[1]["consultado"])[-MAXIMO_EN_CACHE:]) for s, e in cache.items()}
    try:
        temporal.write_text(json.dumps(recortado, ensure_ascii=False), encoding="utf-8")
        temporal.replace(ARCHIVO_CACHE)
    except OSError as e:
        logger.warning(f"No se pudo guardar el caché de Commander Salt: {e}")
        temporal.unlink(missing_ok=True)


def _consultar(seccion: str, clave: str, pedir: Callable[[], requests.Response],
               resumir: Callable[[dict], Optional[dict]], ahora: Optional[float]) -> Optional[dict]:
    ahora = time.time() if ahora is None else ahora
    with _lock:
        guardado = _leer_cache()[seccion].get(clave)
    if guardado and ahora - guardado["consultado"] < SEGUNDOS_CACHE:
        return guardado["resumen"]
    if ahora - _ultimo_fallo[0] < SEGUNDOS_ENTRE_INTENTOS:
        return guardado["resumen"] if guardado else None
    try:
        respuesta = pedir()
        respuesta.raise_for_status()
        resumen = resumir(respuesta.json())
    except (requests.RequestException, ValueError, KeyError, TypeError, AttributeError) as e:
        logger.warning(f"Commander Salt no respondió ({seccion}): {e}")
        _ultimo_fallo[0] = ahora
        return guardado["resumen"] if guardado else None
    with _lock:
        cache = _leer_cache()
        cache[seccion][clave] = {"consultado": ahora, "resumen": resumen}
        _guardar_cache(cache)
    return resumen


def consultar_mazo(url: str, clave_mazo: str, ahora: Optional[float] = None) -> Optional[dict]:
    """Su análisis del mazo de esa URL. `clave_mazo` es el contenido (`spellbook.clave_mazo`):
    si las cartas no cambian, no se vuelve a importar."""
    resumen = _consultar("mazos", f"{url}|{clave_mazo}",
                         lambda: requests.post(f"{API}/decks", params={"url": url}, headers=HEADERS, timeout=TIMEOUT),
                         resumir_mazo, ahora)
    if resumen is not None:
        logger.info(f"Commander Salt: bracket {resumen['bracket']}, poder {resumen['poder']}.")
    return resumen


def mazo_en_cache(url: str, clave_mazo: str) -> Optional[dict]:
    """Lo que ya se guardó del mazo, sin consultar: para quien mira un mazo público ajeno (Fase 4).
    Consultar importa el mazo en el sitio de Commander Salt desde la URL del dueño, y eso no lo
    decide otra persona."""
    with _lock:
        guardado = _leer_cache()["mazos"].get(f"{url}|{clave_mazo}")
    return guardado["resumen"] if guardado else None


def consultar_estadisticas(comandante: str, bracket: int, ahora: Optional[float] = None) -> Optional[dict]:
    """Los promedios de los mazos de ese comandante en ese bracket (`elegible` falso si son
    pocos; `None` si no respondió)."""
    return _consultar("comandantes", f"{comandante}|{bracket}",
                      lambda: requests.get(f"{API}/commandercardstats", params={"id": comandante, "bracket": bracket},
                                           headers=HEADERS, timeout=TIMEOUT),
                      resumir_estadisticas, ahora)
