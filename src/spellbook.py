"""Commander Spellbook: los combos de un mazo y su bracket según ellos (F4 de
`.claude/rules/coleccion-mazos.md`).

`POST https://backend.commanderspellbook.com/estimate-bracket` con
`{"commanders": [{"card", "quantity"}], "main": [...]}` devuelve (medido el 2026-11-15
con los mazos reales del usuario):

* `bracketTag`: su **escala propia**, no el número oficial: E *Exhibition*, C *Core*,
  O *Oddball*, P *Powerful*, S *Spicy*, R *Ruthless*, B *Banned*. Se muestra con su nombre,
  sin traducirla a un número que Spellbook no dice.
* `cards`: cada carta con `gameChanger`, `massLandDenial`, `extraTurn` y `banned`.
* `combos`: cada combo (`combo.uses[].card.name`, `combo.produces[].feature.name`, `id`)
  con `definitelyTwoCard`, `arguablyTwoCard`, `relevant`, `extraTurn`, `massLandDenial`.

Es una API abierta, sin clave. Una respuesta pesa ~100 KB: se guarda **resumida** en
`cache_spellbook.json` (fuera de git) por una semana y por el contenido exacto del mazo,
así que cambiar una carta vuelve a preguntar. `requests` y no httpx: está fuera de la
extracción de precios, como `identidad_tokens.py`.
"""
import hashlib
import json
import threading
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import requests

from src.analytics.analisis_mazo import Combo
from src.utils.logger import get_logger

logger = get_logger(__name__)

URL = "https://backend.commanderspellbook.com/estimate-bracket"
ENLACE_COMBO = "https://commanderspellbook.com/combo/{id}/"
RAIZ = Path(__file__).resolve().parent.parent
ARCHIVO_CACHE = RAIZ / "cache_spellbook.json"
SEGUNDOS_CACHE = 7 * 24 * 3600   # su base de combos crece; una semana basta
TIMEOUT = 40                     # un mazo de 100 tardó ~1,5 s; las candidatas de un armado (600), ~5 s
# Con Spellbook caído, no volver a preguntar en cada apertura del mazo (cada intento espera el timeout).
SEGUNDOS_ENTRE_INTENTOS = 10 * 60
MAXIMO_EN_CACHE = 200            # mazos distintos; se sacan los más viejos
HEADERS = {"User-Agent": "MTGPriceTracker/1.0", "Accept": "application/json"}
ETIQUETAS = {"E": "Exhibition", "C": "Core", "O": "Oddball", "P": "Powerful", "S": "Spicy", "R": "Ruthless",
             "B": "Banned"}

_lock = threading.Lock()
_ultimo_fallo = [float("-inf")]  # cuándo falló la última consulta


def clave_mazo(comandantes: List[Tuple[str, int]], principal: List[Tuple[str, int]]) -> str:
    """El mismo mazo da la misma clave, sin importar el orden de las cartas."""
    texto = json.dumps([sorted(comandantes), sorted(principal)], ensure_ascii=False)
    return hashlib.sha1(texto.encode("utf-8")).hexdigest()


def resumir(respuesta: dict) -> dict:
    """Lo que se usa de la respuesta: la etiqueta, las cartas marcadas y los combos."""
    cartas = respuesta.get("cards") or []

    def marcadas(campo: str) -> List[str]:
        return sorted({c["card"]["name"] for c in cartas if c.get(campo)})

    combos = []
    for variante in respuesta.get("combos") or []:
        combo = variante.get("combo") or {}
        combos.append({
            "id": combo.get("id"),
            "cartas": [u["card"]["name"] for u in combo.get("uses") or []],
            "produce": [p["feature"]["name"] for p in combo.get("produces") or []],
            "dos_cartas": bool(variante.get("definitelyTwoCard") or variante.get("arguablyTwoCard")),
            "relevante": bool(variante.get("relevant")),
            "turnos_extra": bool(variante.get("extraTurn")),
            "tierras_masivas": bool(variante.get("massLandDenial")),
        })
    etiqueta = respuesta.get("bracketTag")
    return {
        "etiqueta": etiqueta,
        "nombre": ETIQUETAS.get(etiqueta or "", etiqueta),
        "game_changers": marcadas("gameChanger"),
        "tierras_masivas": marcadas("massLandDenial"),
        "turnos_extra": marcadas("extraTurn"),
        "prohibidas": marcadas("banned"),
        "combos": combos,
    }


def combos_de(resumen: dict) -> List[Combo]:
    return [Combo(cartas=c["cartas"], produce=c["produce"], dos_cartas=c["dos_cartas"], relevante=c["relevante"],
                  turnos_extra=c["turnos_extra"], tierras_masivas=c["tierras_masivas"],
                  enlace=ENLACE_COMBO.format(id=c["id"]) if c.get("id") else None)
            for c in resumen["combos"]]


def _leer_cache() -> Dict[str, dict]:
    """El caché, sin las entradas que no tengan la forma esperada (un archivo roto no tumba la ruta)."""
    try:
        datos = json.loads(ARCHIVO_CACHE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(datos, dict):
        return {}
    return {k: v for k, v in datos.items()
            if isinstance(v, dict) and isinstance(v.get("resumen"), dict) and isinstance(v.get("consultado"), (int, float))}


def _guardar_cache(cache: Dict[str, dict]) -> None:
    temporal = ARCHIVO_CACHE.with_suffix(".parcial")
    recientes = dict(sorted(cache.items(), key=lambda kv: kv[1]["consultado"])[-MAXIMO_EN_CACHE:])
    try:
        temporal.write_text(json.dumps(recientes, ensure_ascii=False), encoding="utf-8")
        temporal.replace(ARCHIVO_CACHE)
    except OSError as e:
        logger.warning(f"No se pudo guardar el caché de Commander Spellbook: {e}")
        temporal.unlink(missing_ok=True)


def consultar(comandantes: List[Tuple[str, int]], principal: List[Tuple[str, int]],
              ahora: Optional[float] = None) -> Optional[dict]:
    """El resumen de Spellbook para el mazo, del caché si está fresco. `None` si no respondió:
    el análisis sigue sin sus combos y lo dice."""
    ahora = time.time() if ahora is None else ahora
    clave = clave_mazo(comandantes, principal)
    with _lock:
        guardado = _leer_cache().get(clave)
    if guardado and ahora - guardado["consultado"] < SEGUNDOS_CACHE:
        return guardado["resumen"]
    if ahora - _ultimo_fallo[0] < SEGUNDOS_ENTRE_INTENTOS:
        return guardado["resumen"] if guardado else None
    cuerpo = {"commanders": [{"card": n, "quantity": q} for n, q in comandantes],
              "main": [{"card": n, "quantity": q} for n, q in principal]}
    try:
        respuesta = requests.post(URL, json=cuerpo, headers=HEADERS, timeout=TIMEOUT)
        respuesta.raise_for_status()
        resumen = resumir(respuesta.json())
    except requests.HTTPError as e:
        # Un 4xx es del pedido (más de 600 cartas, un nombre que no conoce), no una caída: no apaga
        # Spellbook para el análisis de los demás mazos (lo encontró `revisor-reglas`).
        codigo = e.response.status_code if e.response is not None else 0
        if 400 <= codigo < 500:
            logger.error(f"Commander Spellbook rechazó el pedido ({codigo}): {(e.response.text or '')[:300]}")
            return guardado["resumen"] if guardado else None
        logger.warning(f"Commander Spellbook no respondió: {e}")
        _ultimo_fallo[0] = ahora
        return guardado["resumen"] if guardado else None
    except (requests.RequestException, ValueError, KeyError, TypeError) as e:
        logger.warning(f"Commander Spellbook no respondió: {e}")
        _ultimo_fallo[0] = ahora
        return guardado["resumen"] if guardado else None   # uno viejo es mejor que nada
    with _lock:
        cache = _leer_cache()
        cache[clave] = {"consultado": ahora, "resumen": resumen}
        _guardar_cache(cache)
    logger.info(f"Commander Spellbook: {resumen['nombre']}, {len(resumen['combos'])} combo(s).")
    return resumen
