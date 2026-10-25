"""
Bajar una lista de cartas en venta de ManaBox o Moxfield, con impresión y precio de CK.

Las listas que se publican en los grupos de WhatsApp (`src/whatsapp.py`) son
de dos sitios, y los dos traen por carta lo que hace falta para ponerle precio
a la oferta: impresión (set y número), acabado, cantidad y **el precio de Card
Kingdom de esa impresión**, que es contra lo que cobra el vendedor su factor
("CK750"). No hace falta el pricelist propio de CK para esto: el número que
mira el vendedor es justamente el que publica la lista.

* **ManaBox** (`manabox.app/decks/{id}`, la más usada: 40 de 66 listas el
  2026-10-25) no tiene API pública, pero la página es Astro con el mazo
  serializado en los `props` de un `<astro-island>`: cada valor va como
  `[tipo, valor]` (0 = plano, 1 = arreglo). Responde a httpx sin más. No declara
  idioma ni estado de la copia.
* **Moxfield** (`api2.moxfield.com/v3/decks/all/{id}`) es la misma API que
  `src/mazos.py` importa a la wishlist, detrás de Cloudflare: se baja con su
  `curl_cffi`. Se toman el mazo principal, el comandante y los compañeros; el
  sideboard y el maybeboard no, porque un vendedor usa esas secciones para lo
  que **no** está a la venta ("lo de sideboard está reservado", medido).

Ninguna de las dos es extracción de precios del pipeline: corre al importar un
chat, una petición por lista con pausa de cortesía entre una y otra.
"""
import html
import json
import re
from dataclasses import dataclass, field
from typing import Any, Callable, List, Optional

import httpx

from src.mazos import HEADERS, TIMEOUT, _descargar_moxfield
from src.whatsapp import MANABOX, MOXFIELD
from src.utils.logger import get_logger

logger = get_logger(__name__)

# Las secciones de Moxfield que se venden. El sideboard y el maybeboard son,
# en las listas medidas, lo reservado o lo que el vendedor todavía no suelta.
TABLEROS_EN_VENTA = ("commanders", "mainboard", "companions")

_PROPS = re.compile(r'<astro-island[^>]*\sprops="([^"]*)"')
_ID = re.compile(r"/decks/([A-Za-z0-9_-]+)")


class ListaNoDisponible(RuntimeError):
    """La lista no se pudo bajar o no trae cartas (privada, borrada, otro formato)."""


@dataclass(frozen=True)
class CartaEnLista:
    nombre: str
    set_code: Optional[str]
    numero: Optional[str]
    foil: bool
    cantidad: int
    ck_usd: Optional[float]


@dataclass
class ListaDescargada:
    nombre: str
    cartas: List[CartaEnLista] = field(default_factory=list)


# --- ManaBox ----------------------------------------------------------------

def _desastro(valor: Any) -> Any:
    """Deshace la serialización de props de Astro: cada valor es `[tipo, valor]`."""
    if not (isinstance(valor, list) and len(valor) == 2 and isinstance(valor[0], int)):
        return valor
    tipo, dato = valor
    if tipo == 1:
        return [_desastro(v) for v in dato]
    if tipo == 0 and isinstance(dato, dict):
        return {k: _desastro(v) for k, v in dato.items()}
    return dato


def parsear_manabox(pagina: str) -> ListaDescargada:
    """La página pública de una lista de ManaBox a sus cartas."""
    for props in _PROPS.findall(pagina):
        try:
            datos = json.loads(html.unescape(props))
        except json.JSONDecodeError:
            continue
        if "deck" not in datos:
            continue
        mazo = _desastro(datos["deck"])
        cartas = []
        for c in mazo.get("cards") or []:
            nombre = " ".join(str(c.get("name") or "").split())
            if not nombre:
                continue
            ck = ((c.get("pricing") or {}).get("cardKingdom") or {}).get("value")
            cartas.append(CartaEnLista(
                nombre=nombre,
                set_code=(c.get("setId") or None),
                numero=(str(c["collectorNumber"]) if c.get("collectorNumber") is not None else None),
                foil=str(c.get("variant") or "Normal") != "Normal",
                cantidad=max(int(c.get("quantity") or 1), 1),
                ck_usd=round(float(ck), 2) if ck else None,
            ))
        return ListaDescargada(nombre=str(mazo.get("name") or "Lista de ManaBox"), cartas=cartas)
    raise ListaNoDisponible("La página de ManaBox no trae la lista (¿cambió el formato?).")


def _bajar_manabox(url: str) -> ListaDescargada:
    respuesta = httpx.get(url, headers=HEADERS, timeout=TIMEOUT, follow_redirects=True)
    if respuesta.status_code != 200:
        raise ListaNoDisponible(f"ManaBox respondió {respuesta.status_code}.")
    return parsear_manabox(respuesta.text)


# --- Moxfield ---------------------------------------------------------------

def parsear_moxfield(datos: dict) -> ListaDescargada:
    """La respuesta de la API v3 de Moxfield a sus cartas en venta."""
    cartas = []
    tableros = datos.get("boards") or {}
    for tablero in TABLEROS_EN_VENTA:
        for entrada in ((tableros.get(tablero) or {}).get("cards") or {}).values():
            carta = entrada.get("card") or {}
            nombre = " ".join(str(carta.get("name") or "").split())
            if not nombre:
                continue
            foil = entrada.get("finish") not in (None, "nonFoil") or bool(entrada.get("isFoil"))
            precios = carta.get("prices") or {}
            ck = precios.get("ck_foil") if foil else precios.get("ck")
            cartas.append(CartaEnLista(
                nombre=nombre,
                set_code=carta.get("set") or None,
                numero=str(carta["cn"]) if carta.get("cn") is not None else None,
                foil=foil,
                cantidad=max(int(entrada.get("quantity") or 1), 1),
                ck_usd=round(float(ck), 2) if ck else None,
            ))
    return ListaDescargada(nombre=str(datos.get("name") or "Lista de Moxfield"), cartas=cartas)


def _bajar_moxfield(url: str) -> ListaDescargada:
    identificador = _ID.search(url)
    if identificador is None:
        raise ListaNoDisponible(f"No reconozco la URL de Moxfield: {url}")
    try:
        return parsear_moxfield(_descargar_moxfield(identificador.group(1)))
    except ListaNoDisponible:
        raise
    except Exception as e:  # MazoNoDisponible, red, JSON: todo es "no se pudo"
        raise ListaNoDisponible(str(e)) from e


BAJADORES: dict = {MANABOX: _bajar_manabox, MOXFIELD: _bajar_moxfield}


def descargar_lista(url: str, fuente: str) -> ListaDescargada:
    """Baja una lista por su fuente. Levanta `ListaNoDisponible`."""
    bajar: Optional[Callable[[str], ListaDescargada]] = BAJADORES.get(fuente)
    if bajar is None:
        raise ListaNoDisponible(f"Fuente desconocida: {fuente}")
    try:
        lista = bajar(url)
    except ListaNoDisponible:
        raise
    except httpx.HTTPError as e:
        raise ListaNoDisponible(f"Sin respuesta de {fuente}: {type(e).__name__}") from e
    if not lista.cartas:
        raise ListaNoDisponible("La lista no trae cartas (¿es privada o la vaciaron?).")
    return lista
