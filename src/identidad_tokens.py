"""Quién es cada token de la wishlist, y en qué impresiones existe.

El nombre de un token no lo identifica. "Plant Token" son al menos tres cartas
distintas —el 0/1 de Zendikar, el 0/2 de Ixalan, el 1/1 de Karlov Manor— y el
filtro de nombres, que es correcto, acepta a las tres. Como el ranking se queda
con la más barata, el tablero terminaba recomendando el Plant equivocado
(medido el 2026-09-17: ganaba un `TBFZ` a $300 cuando el que servía era el 0/2
de Dowsing Dagger, a $500 en oasisgames).

Lo que sí lo identifica es su **impresión**, y el camino hasta ella ya estaba
en la wishlist: `generado_por`. De la carta que lo genera, Scryfall devuelve el
token exacto en `all_parts`, y de ese token su `oracle_id`, que es lo que
agrupa al MISMO token entre sets. Con el `oracle_id` se piden todas sus
impresiones:

    Dowsing Dagger -> all_parts -> Plant 0/2 (txln #6)
                   -> oracle_id 639d5f0d... -> txln (Ixalan Tokens)
                                               plst (The List)

De cada impresión se guardan los cuatro nombres con los que las tiendas la
escriben, porque no hay dos que la escriban igual: `TXLN` (marketplace,
catlotus, magic4ever), "Ixalan Tokens" (oasisgames) e "Ixalan" —el set padre—
en Card Kingdom. Esa equivalencia sale del propio Scryfall (`parent_set_code`)
y no de una tabla escrita a mano.

**Esto no es extracción de precios**: corre a mano desde el tablero, contra la
API pública y documentada de Scryfall, con su pausa de cortesía. Por eso usa
`requests` síncrono, como el resto de las consultas a Scryfall del dashboard, y
no le aplica la regla de asincronía del backend.

Límite conocido: un token de **doble cara** (`Copy Token // Otter Token`) se
identifica por su primera cara, porque Scryfall no modela como una sola carta
el producto que las tiendas sí venden. El set que devuelve es igualmente el del
producto impreso, así que el filtro funciona; lo que no se puede es distinguir
dos productos distintos que compartan esa primera cara.
"""

import time
import unicodedata
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import requests

from src.utils.logger import get_logger
from src.utils.tokens import consulta_token

logger = get_logger(__name__)

API = "https://api.scryfall.com"

# Scryfall pide identificarse y dejar 50-100 ms entre peticiones. Se respeta al
# pie: son ~3 peticiones por token y la identificación se corre a mano.
CABECERAS = {"User-Agent": "mtg-price-tracker/1.0", "Accept": "application/json"}
PAUSA = 0.12
TIEMPO_LIMITE = 20

# Separadores con los que `generado_por` lista varias cartas. La coma es
# ambigua —"Ral, Crackling Wit" es UN nombre— así que primero se prueba el
# texto entero y recién si no existe se parte por coma.
SEPARADOR_FIRME = ";"


class TokenNoIdentificado(RuntimeError):
    """No se pudo llegar al token desde `generado_por`."""


@dataclass(frozen=True)
class Impresion:
    """Una impresión del token, con los alias con que la nombran las tiendas."""
    set_code: str
    set_nombre: Optional[str] = None
    padre_code: Optional[str] = None
    padre_nombre: Optional[str] = None
    numero: Optional[str] = None


@dataclass
class IdentidadToken:
    """El token exacto detrás de una fila de la wishlist."""
    carta_nombre: str
    nombre_scryfall: str
    ficha: str
    oracle_id: str
    impresiones: List[Impresion] = field(default_factory=list)
    generadora: Optional[str] = None
    # Si hay una carta (no token) que se llama igual. Ver `_es_homonima`.
    homonima: bool = False


def _normalizar(texto: str) -> str:
    """Minúsculas, sin acentos y sin espacios de más, para comparar nombres."""
    sin_acentos = unicodedata.normalize("NFKD", texto or "")
    sin_acentos = "".join(c for c in sin_acentos if not unicodedata.combining(c))
    return " ".join(sin_acentos.lower().replace("’", "'").split())


def _sesion() -> requests.Session:
    sesion = requests.Session()
    sesion.headers.update(CABECERAS)
    return sesion


def _pedir(sesion: requests.Session, url: str, params: Optional[dict] = None) -> Optional[dict]:
    """GET a Scryfall con pausa de cortesía. None si responde 404."""
    respuesta = sesion.get(url, params=params, timeout=TIEMPO_LIMITE)
    time.sleep(PAUSA)
    if respuesta.status_code == 404:
        return None
    respuesta.raise_for_status()
    return respuesta.json()


def nombres_generadores(generado_por: Optional[str]) -> List[str]:
    """Los nombres de carta que hay en un `generado_por` de texto libre.

    Devuelve primero el texto completo y después sus partes por coma, en ese
    orden, porque las dos lecturas son válidas y solo Scryfall sabe cuál es:
    "Ral, Crackling Wit" es una carta y "Spawnbed Protector, Warping Wail" son
    dos. Quien llame prueba en orden y se queda con la que exista.
    """
    if not generado_por or not generado_por.strip():
        return []

    candidatos: List[str] = []
    for bloque in generado_por.split(SEPARADOR_FIRME):
        bloque = bloque.strip().strip('"').strip("'")
        if not bloque:
            continue
        candidatos.append(bloque)
        if "," in bloque:
            candidatos.extend(p.strip() for p in bloque.split(",") if p.strip())
    return candidatos


def _ficha(token: dict) -> str:
    """Una línea que dice quién es el token: "Plant 0/2 · Token Creature — Plant"."""
    partes = [token.get("name", "")]
    if token.get("power") is not None and token.get("toughness") is not None:
        partes.append(f"{token['power']}/{token['toughness']}")
    linea = " ".join(p for p in partes if p)
    tipo = token.get("type_line")
    return f"{linea} · {tipo}" if tipo else linea


def _mapa_sets(sesion: requests.Session) -> Dict[str, dict]:
    """Todos los sets de Scryfall por código, en una sola petición.

    Hace falta para el nombre del set **padre**: Card Kingdom publica los tokens
    bajo el set principal ("Ixalan") y no bajo el de tokens ("Ixalan Tokens").
    Pedir cada padre por separado serían N peticiones más por token.
    """
    datos = _pedir(sesion, f"{API}/sets") or {}
    return {s["code"]: s for s in datos.get("data", [])}


def _impresiones_de_oracle(
    sesion: requests.Session, oracle_id: str, sets: Dict[str, dict]
) -> List[Impresion]:
    """Todas las impresiones del mismo token, **una por set**, con su padre resuelto.

    Un set puede traer varias impresiones del mismo token con otra ilustración
    —el Hero de Final Fantasy son 16, todas en `TFIN`— y la identidad filtra
    por set, no por número: las tiendas publican el set y casi nunca el número.
    Guardarlas por separado además violaba `uq_token_impresion`
    (`carta_nombre`, `set_code`) y la tanda entera se caía con IntegrityError
    (2026-09-26). Los números quedan juntos en `numero`, informativos.
    """
    datos = _pedir(
        sesion, f"{API}/cards/search", {"q": f"oracleid:{oracle_id}", "unique": "prints"}
    )
    cartas = []
    while datos:
        cartas.extend(datos.get("data", []))
        siguiente = datos.get("next_page") if datos.get("has_more") else None
        datos = _pedir(sesion, siguiente) if siguiente else None

    por_set: Dict[str, dict] = {}
    numeros: Dict[str, List[str]] = {}
    for carta in cartas:
        codigo = carta.get("set", "")
        por_set.setdefault(codigo, carta)
        if carta.get("collector_number"):
            numeros.setdefault(codigo, []).append(carta["collector_number"])

    impresiones = []
    for codigo, carta in por_set.items():
        info = sets.get(codigo, {})
        padre = info.get("parent_set_code")
        impresiones.append(
            Impresion(
                set_code=codigo.upper(),
                set_nombre=carta.get("set_name"),
                padre_code=padre.upper() if padre else None,
                padre_nombre=sets.get(padre, {}).get("name") if padre else None,
                numero=", ".join(numeros.get(codigo, [])) or None,
            )
        )
    return impresiones


def _es_homonima(sesion: requests.Session, nombre_token: str) -> bool:
    """Si existe una carta —no token, no emblema— con el mismo nombre.

    Pasa con los tokens que copian a su carta: el Offspring de `Coruscation
    Mage` es un token llamado "Coruscation Mage". magic4ever y el marketplace
    publican los tokens pelados, sin la palabra "token", así que el filtro de
    nombres no puede separarlos: lo único que los distingue es la edición, y
    ahí el set **padre** del token (`BLB`) es justo el set de la carta. Saberlo
    le dice a la analítica que no acepte el padre en las tiendas locales.
    """
    if not nombre_token or '"' in nombre_token:
        return False
    datos = _pedir(
        sesion, f"{API}/cards/search",
        {"q": f'!"{nombre_token}" -t:token -t:emblem', "unique": "cards"},
    )
    return bool(datos and datos.get("data"))


def _parte_calza(parte: dict, carta_nombre: str) -> bool:
    """Si esta pieza de `all_parts` es el token que busca la wishlist.

    Un emblema hay que pedirlo por su tipo, no por su componente: Scryfall
    lista el emblema de un planeswalker como `combo_piece` —igual que al propio
    planeswalker— y los dos se llaman casi igual. Sin mirar `type_line`,
    "Ral, Crackling Wit Emblem" terminaba identificado como el planeswalker
    "Ral, Crackling Wit", que vale diez veces más: es exactamente el error que
    el filtro de nombres ya evita del lado de las tiendas.

    Un token, en cambio, sí viene declarado como `component: token`, y se
    compara contra el nombre pelado ("Plant"), que es como lo nombra Scryfall.
    """
    nombre_parte = _normalizar(parte.get("name", ""))
    tipo = (parte.get("type_line") or "").strip().lower()

    if _normalizar(carta_nombre).endswith(" emblem"):
        return tipo.startswith("emblem") and nombre_parte == _normalizar(carta_nombre)

    return (
        parte.get("component") == "token"
        and nombre_parte == _normalizar(consulta_token(carta_nombre))
    )


def identificar(
    carta_nombre: str,
    generado_por: Optional[str],
    sesion: Optional[requests.Session] = None,
    sets: Optional[Dict[str, dict]] = None,
) -> IdentidadToken:
    """El token exacto de una fila de la wishlist y sus impresiones.

    Levanta `TokenNoIdentificado` con el motivo cuando no se llega: sin
    `generado_por`, con una carta que Scryfall no conoce, o cuando esa carta no
    genera ningún token con este nombre. El motivo importa: los tres se
    arreglan de forma distinta y quien lo muestra es el tablero.
    """
    candidatos = nombres_generadores(generado_por)
    if not candidatos:
        raise TokenNoIdentificado(
            f"'{carta_nombre}' no dice qué carta lo genera: sin eso no hay por dónde "
            "empezar. Escríbela en el campo 'Generado por'."
        )

    sesion = sesion or _sesion()
    sets = _mapa_sets(sesion) if sets is None else sets

    generadoras_vistas = []
    for nombre in candidatos:
        carta = _pedir(sesion, f"{API}/cards/named", {"exact": nombre})
        if carta is None:
            continue
        generadoras_vistas.append(carta.get("name", nombre))

        for parte in carta.get("all_parts", []):
            if not _parte_calza(parte, carta_nombre):
                continue

            token = _pedir(sesion, parte["uri"])
            if token is None or not token.get("oracle_id"):
                continue

            impresiones = _impresiones_de_oracle(sesion, token["oracle_id"], sets)
            # Un emblema no puede confundirse con su carta: el filtro exige que
            # la tienda lo llame emblema (ver `token_coincide`).
            es_emblema = _normalizar(carta_nombre).endswith(" emblem")
            homonima = not es_emblema and _es_homonima(sesion, token.get("name", ""))
            logger.info(
                f"'{carta_nombre}' identificado desde '{carta.get('name')}': "
                f"{_ficha(token)} — {len(impresiones)} impresión(es)"
                f"{' (homónimo de una carta)' if homonima else ''}."
            )
            return IdentidadToken(
                carta_nombre=carta_nombre,
                nombre_scryfall=token.get("name", ""),
                ficha=_ficha(token),
                oracle_id=token["oracle_id"],
                impresiones=impresiones,
                generadora=carta.get("name"),
                homonima=homonima,
            )

    if not generadoras_vistas:
        raise TokenNoIdentificado(
            f"Scryfall no conoce ninguna carta de '{generado_por}'. Revisa el nombre "
            "(va exactamente como en Scryfall)."
        )
    raise TokenNoIdentificado(
        f"{', '.join(generadoras_vistas)} no genera ningún token llamado "
        f"'{consulta_token(carta_nombre)}'. Puede que el token lo produzca otra carta."
    )


def identificar_varios(
    tokens: List[Tuple[str, Optional[str]]],
) -> Tuple[List[IdentidadToken], List[Tuple[str, str]]]:
    """Identifica una tanda. Devuelve `(identificados, [(token, motivo)…])`.

    Los fallos no cortan la tanda: un token sin `generado_por` no tiene por qué
    impedir que se identifiquen los otros ocho, y el tablero los lista aparte.
    El mapa de sets se pide **una vez** para toda la tanda.
    """
    if not tokens:
        return [], []

    sesion = _sesion()
    sets = _mapa_sets(sesion)

    identificados: List[IdentidadToken] = []
    fallidos: List[Tuple[str, str]] = []
    for nombre, generado_por in tokens:
        try:
            identificados.append(identificar(nombre, generado_por, sesion=sesion, sets=sets))
        except TokenNoIdentificado as e:
            logger.warning(f"No se pudo identificar '{nombre}': {e}")
            fallidos.append((nombre, str(e)))
        except requests.RequestException as e:
            logger.error(f"Scryfall falló al identificar '{nombre}': {e}")
            fallidos.append((nombre, f"Scryfall no respondió: {e}"))
    return identificados, fallidos
