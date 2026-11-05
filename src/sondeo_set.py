"""
Sondeo de un set entero: ¿hay ya copias en venta en Chile, dónde y a cuánto?

Nació con Mystery Booster Commander (`mbc`, 2026-10-19): un set recién salido,
con poca o nula oferta, que se quiere mirar cada pocos días sin meterlo en la
wishlist. Meterlo ahí no servía: Card Kingdom todavía no lo lista (sin benchmark
no hay Dólar Efectivo), el pipeline no empareja la edición (las reimpresiones
del set saldrían con el precio de cualquier otra impresión) y sus 80 cartas
habrían alargado la corrida diaria y llenado el carrito de cartas que no se
compran. Por eso es una herramienta aparte, como la búsqueda puntual:

* **No escribe en la base.** Ni precios, ni corrida, ni historial. Los resultados
  van a `reportes/sondeo_<set>/<fecha>/`, y cada sondeo se compara con el anterior.
* **Usa los mismos extractores y el mismo filtro estricto** que el pipeline, sobre
  las tiendas activas del sistema menos Card Kingdom, que es benchmark y no oferta.
* **Mira además tiendas que no están en el sistema** (`EXTERNAS_POR_MOTOR`,
  `piedrabruja`, `zendicard`, `tcgmatch`), salidas del mapeo de tiendas chilenas
  del 2026-10-06, y las listas de WhatsApp ya importadas.

**Qué cuenta como copia del set.** Una carta que nunca se imprimió antes
(`reprint` en Scryfall) se reconoce por el nombre, sin mirar la edición: es la
única impresión que existe. Una reimpresión exige que la oferta declare el set y
el número (`clasificar_impresion`, el mismo criterio de la búsqueda puntual). El
nombre único no alcanzaba: `Oracle of the Alpha` es del set (#64) y también de
Mystery Booster 2, y en el primer sondeo las tres copias de MB2 (~$190.000)
aparecían como si fueran del set.

**La referencia de precio es la de Scryfall (TCGplayer) y la de tcgmatch**, que
convierte la de TCGplayer a pesos. Ninguna es una oferta: sirven para ver cómo se
mueve el mercado mientras aquí no hay stock.
"""
import asyncio
import html
import json
import re
import time
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

import httpx
import pandas as pd
import requests
from sqlalchemy.engine import Engine

from src.analytics.whatsapp import TIPO_CARTAS, cargar_cartas, cargar_listas
from src.busqueda import (
    API_SCRYFALL,
    CABECERAS_SCRYFALL,
    MOTIVO_SIN_NUMERO,
    PAUSA_SCRYFALL,
    TIEMPO_LIMITE_SCRYFALL,
    CartaResuelta,
    ImpresionBuscada,
    clasificar_impresion,
)
from src.extractors.base import BaseExtractor
from src.extractors.jumpseller import JumpsellerExtractor
from src.extractors.shopify import ShopifyExtractor
from src.extractors.woocommerce import WooCommerceExtractor
from src.pipeline import agrupar_tiendas_por_motor
from src.utils.logger import get_logger
from src.utils.parsers import parsear_atributos_carta

logger = get_logger(__name__)

CARPETA_REPORTES = Path(__file__).resolve().parent.parent / "reportes"

# Tiendas fuera del sistema que funcionan con los extractores del proyecto
# (mapeo del 2026-10-06). chronomagic es Jumpseller: va DESPUÉS de las tiendas
# del sistema, porque el límite de Jumpseller es de la plataforma y se lo
# reparten (Arquitectura #5); en paralelo saldría de la pausa compartida.
EXTERNAS_POR_MOTOR = {
    "woocommerce": ["https://metagame.cl", "https://inekosingles.com", "https://gamehub.cl"],
    "shopify": ["https://www.afkstore.cl"],
}
EXTERNAS_JUMPSELLER = ["https://www.chronomagic.cl"]

PAUSA = 2.0  # entre peticiones a una misma tienda externa, como los extractores
TIEMPO_LIMITE = 30

# tcgmatch muestra en la página del set solo la primera tanda de fichas; el resto
# lo pide el navegador a `/api/`, que su robots.txt prohíbe. Las fichas
# (`/producto/catalogo/<id>`) sí están permitidas y sus ids son correlativos
# dentro del set, así que se completan probando los ids alrededor de los vistos.
TCGMATCH = "https://tcgmatch.cl"
SEPARACION_GRUPO_IDS = 150
MARGEN_IDS = 10

MOTIVO_OTRA = "otra impresión"
SUFIJO_PARCIAL = "_parcial"
FUENTE_TCGMATCH = "tcgmatch.cl"
FUENTE_PIEDRABRUJA = "piedrabruja.cl"
FUENTE_ZENDICARD = "zendicard.cl"
ARCHIVO_META = "meta.json"

# Un código de set de Scryfall. Va a la URL de Scryfall, a un argumento del
# subproceso y al nombre de una carpeta: desde la app web llega escrito a mano.
CODIGO_SET = re.compile(r"[a-z0-9]{2,6}")


@dataclass(frozen=True)
class CartaDelSet:
    nombre: str
    numero: str
    rareza: str
    # Ya impresa antes en otro set: el nombre no basta para saber que es esta.
    reimpresion: bool
    usd: Optional[float] = None
    usd_foil: Optional[float] = None

    def resuelta(self, set_code: str, set_nombre: str) -> CartaResuelta:
        impresion = ImpresionBuscada(set_code, set_nombre, self.numero) if self.reimpresion else None
        return CartaResuelta(nombre=self.nombre, impresion=impresion)


# --- Nombres -------------------------------------------------------------------

def normalizar(texto: Optional[str]) -> str:
    """Como `BaseExtractor._normalizar_nombre`, desescapando HTML antes."""
    return BaseExtractor._normalizar_nombre(html.unescape(texto or ""))


def indice_nombres(cartas: Iterable[CartaDelSet]) -> Dict[str, CartaDelSet]:
    """Nombre normalizado -> carta, los más largos primero (ver `carta_del_titulo`)."""
    indice = {normalizar(c.nombre): c for c in cartas}
    return dict(sorted(indice.items(), key=lambda kv: -len(kv[0])))


def carta_del_titulo(titulo: str, indice: Dict[str, CartaDelSet]) -> Optional[CartaDelSet]:
    """La carta del set con cuyo nombre EMPIEZA el título, como palabra entera.

    Es para las fuentes sin extractor (catálogos y listados con el título entero,
    edición y estado incluidos): igualdad exacta del nombre seguida de un
    separador, nunca subcadena. "Mind Stone" no calzaría con un "Mind Stone Mage",
    y como el índice va de más largo a más corto, un nombre que es prefijo de
    otro no le gana a la carta completa.
    """
    plano = normalizar(titulo)
    for nombre, carta in indice.items():
        if plano == nombre or (plano.startswith(nombre) and not plano[len(nombre)].isalnum()):
            return carta
    return None


# --- Scryfall --------------------------------------------------------------------

def _usd(valor) -> Optional[float]:
    return float(valor) if valor not in (None, "") else None


def cartas_desde_scryfall(datos: List[dict]) -> List[CartaDelSet]:
    """Las cartas del set, una por nombre (la primera impresión que trae)."""
    cartas: Dict[str, CartaDelSet] = {}
    for c in datos:
        if c["name"] in cartas:
            continue
        precios = c.get("prices") or {}
        cartas[c["name"]] = CartaDelSet(
            nombre=c["name"], numero=str(c["collector_number"]), rareza=c.get("rarity", ""),
            reimpresion=bool(c.get("reprint")),
            usd=_usd(precios.get("usd")), usd_foil=_usd(precios.get("usd_foil")),
        )
    return list(cartas.values())


def cargar_set(set_code: str) -> Tuple[str, List[CartaDelSet]]:
    """Nombre del set y sus cartas, desde la API pública de Scryfall."""
    sesion = requests.Session()
    sesion.headers.update(CABECERAS_SCRYFALL)
    datos_set = sesion.get(f"{API_SCRYFALL}/sets/{set_code}", timeout=TIEMPO_LIMITE_SCRYFALL)
    datos_set.raise_for_status()
    datos: List[dict] = []
    url = datos_set.json()["search_uri"]
    while url:
        time.sleep(PAUSA_SCRYFALL)
        pagina = sesion.get(url, timeout=TIEMPO_LIMITE_SCRYFALL)
        pagina.raise_for_status()
        cuerpo = pagina.json()
        datos.extend(cuerpo.get("data", []))
        url = cuerpo.get("next_page") if cuerpo.get("has_more") else None
    return datos_set.json()["name"], cartas_desde_scryfall(datos)


# --- Ofertas ---------------------------------------------------------------------

def motivo_no_es_del_set(
    titulo: str, url: Optional[str], carta: CartaDelSet, set_code: str, set_nombre: str
) -> str:
    """"" si la oferta es del set; si no, por qué (o por qué no se sabe)."""
    if not carta.reimpresion:
        return ""
    edicion = parsear_atributos_carta(titulo)["edicion"]
    return clasificar_impresion(titulo, edicion, url, carta.resuelta(set_code, set_nombre))


def fila_oferta(
    fuente: str, en_sistema: bool, carta: CartaDelSet, titulo: str, precio: Optional[float],
    url: Optional[str], set_code: str, set_nombre: str, stock=None, motivo: Optional[str] = None,
) -> dict:
    atributos = parsear_atributos_carta(titulo)
    if motivo is None:
        motivo = motivo_no_es_del_set(titulo, url, carta, set_code, set_nombre)
    return {
        "Fuente": fuente, "En_Sistema": en_sistema, "N": carta.numero, "Carta": carta.nombre,
        "Titulo": html.unescape(titulo), "Edicion": atributos["edicion"], "Acabado": atributos["acabado"],
        "Idioma": atributos["idioma"], "Estado": atributos["estado"],
        "Precio_CLP": precio, "Stock": stock, "URL": url,
        "Del_Set": motivo == "", "Motivo": motivo or None,
    }


def ofertas_de_extractores(
    registros: List[dict], indice: Dict[str, CartaDelSet], en_sistema: bool,
    set_code: str, set_nombre: str,
) -> List[dict]:
    filas = []
    for r in registros:
        carta = indice.get(normalizar(r["carta_nombre"]))
        if carta is None:
            continue
        fuente = r["tienda_url"].split("//")[-1].replace("www.", "").rstrip("/")
        filas.append(fila_oferta(
            fuente, en_sistema, carta, r["titulo_tienda"], float(r["precio_clp"]),
            r.get("url_oferta"), set_code, set_nombre, stock=r.get("stock"),
        ))
    return filas


async def _correr_motores(motores: List[Tuple[BaseExtractor, List[str]]], nombres: List[str]) -> List[dict]:
    """Los extractores en paralelo; uno que revienta no se lleva a los demás."""
    resultados = await asyncio.gather(
        *(m.extraer_precios_batch(urls, nombres) for m, urls in motores), return_exceptions=True
    )
    registros: List[dict] = []
    for (motor, urls), resultado in zip(motores, resultados):
        if isinstance(resultado, BaseException):
            logger.error(f"{motor.__class__.__name__} falló en el sondeo ({urls}): {resultado!r}")
        else:
            registros.extend(resultado)
    return registros


# --- tcgmatch ----------------------------------------------------------------------

def _next_data(texto: str) -> dict:
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', texto, re.S)
    return json.loads(m.group(1)) if m else {}


def listado_tcgmatch(texto: str) -> Tuple[int, List[dict]]:
    """Total de cartas del set y las fichas que trae la página del set."""
    singles = _next_data(texto).get("props", {}).get("pageProps", {}).get("singles", {})
    fichas = [{
        "id": i["id"], "nombre": i["name"], "numero": str(i.get("cardCode") or ""),
        "precio_ref": i.get("marketPrice"), "menor_precio": i.get("lowestPrice"),
        "publicaciones": i.get("listingsCount") or 0,
    } for i in singles.get("items", [])]
    return int(singles.get("total") or len(fichas)), fichas


def ficha_tcgmatch(texto: str, set_nombre: str) -> Optional[dict]:
    """Una ficha suelta: nombre, número y su oferta del ld+json. None si no es del set.

    El ld+json trae `price` aun sin stock (es la referencia de mercado); lo que
    dice si hay copias es `availability`.
    """
    m = re.search(r'"@type":"Product","name":"([^"]+)".*?"offers":(\{.*?\})', texto, re.S)
    if not m:
        return None
    # "Ekthi, Contaminator Priest R 1 — Mystery Booster Commander Edition · Magic TCG"
    partes = re.match(r"^(.*) [A-Z] (\S+) — (.*?) · ", html.unescape(m.group(1)))
    if not partes or partes.group(3) != set_nombre:
        return None
    oferta = json.loads(m.group(2))
    disponible = "InStock" in str(oferta.get("availability"))
    return {
        "nombre": partes.group(1), "numero": partes.group(2), "precio_ref": oferta.get("price"),
        "menor_precio": oferta.get("price") if disponible else None,
        "publicaciones": None if disponible else 0,
    }


def ids_por_sondear(vistos: Iterable[int], total: int) -> List[int]:
    """Ids de ficha que faltan, completando los grupos de ids vistos.

    Medido en `mbc`: la página del set trajo 24 de 80 fichas, en dos grupos
    (307409-307410, dos cartas adelantadas, y 309398-309473). Se rellena cada
    grupo y, si con eso no alcanza el total, se sigue hacia arriba del grupo
    más grande con un margen.
    """
    vistos = set(vistos)
    ids = sorted(vistos)
    if not ids:
        return []
    grupos: List[List[int]] = [[ids[0]]]
    for i in ids[1:]:
        if i - grupos[-1][-1] <= SEPARACION_GRUPO_IDS:
            grupos[-1].append(i)
        else:
            grupos.append([i])
    candidatos = [i for g in grupos for i in range(g[0], g[-1] + 1)]
    faltan = total - len(candidatos)
    if faltan > 0:
        tope = max(grupos, key=len)[-1]
        candidatos += range(tope + 1, tope + 1 + faltan + MARGEN_IDS)
    return [i for i in candidatos if i not in vistos]


def _slug(texto: str) -> str:
    plano = unicodedata.normalize("NFKD", texto)
    plano = "".join(c for c in plano if not unicodedata.combining(c)).lower()
    return re.sub(r"[^a-z0-9]+", "-", plano).strip("-")


async def _tcgmatch(cliente: httpx.AsyncClient, set_nombre: str) -> Tuple[List[dict], Optional[str]]:
    """Las fichas del set en tcgmatch, con su referencia y si tienen publicaciones."""
    url_set = f"{TCGMATCH}/cartas/magic/{_slug(set_nombre)}"
    respuesta = await cliente.get(url_set)
    await asyncio.sleep(PAUSA)
    if respuesta.status_code != 200:
        return [], f"tcgmatch: la página del set respondió {respuesta.status_code} ({url_set})"
    total, fichas = listado_tcgmatch(respuesta.text)
    for f in fichas:
        f["url"] = f"{TCGMATCH}/producto/catalogo/{f['id']}"
    for id_ficha in ids_por_sondear((f["id"] for f in fichas), total):
        if len(fichas) >= total:
            break
        BaseExtractor._log_buscando(FUENTE_TCGMATCH, len(fichas) + 1, total, str(id_ficha))
        url = f"{TCGMATCH}/producto/catalogo/{id_ficha}"
        respuesta = await cliente.get(url)
        await asyncio.sleep(PAUSA)
        ficha = ficha_tcgmatch(respuesta.text, set_nombre) if respuesta.status_code == 200 else None
        if ficha:
            fichas.append({**ficha, "id": id_ficha, "url": url})
    aviso = None if len(fichas) >= total else f"tcgmatch: {len(fichas)} de {total} fichas encontradas"
    BaseExtractor._log_tienda_terminada(
        FUENTE_TCGMATCH, sum(1 for f in fichas if f["publicaciones"] != 0), total,
        sum(f["publicaciones"] or 0 for f in fichas),
    )
    logger.info(f"[tcgmatch.cl] {len(fichas)} de {total} fichas del set")
    return fichas, aviso


# --- Otras fuentes externas -----------------------------------------------------------

async def _piedrabruja(cliente: httpx.AsyncClient) -> List[dict]:
    """El catálogo completo: su buscador no sirve ("Sol Ring" trae anillos de El
    Señor de los Anillos) y el catálogo son ~26 páginas de `/products.json`."""
    productos, pagina = [], 1
    # El total de páginas no se sabe de antemano: el tablero solo la ve "buscando".
    BaseExtractor._log_buscando(FUENTE_PIEDRABRUJA, 1, 1, "catálogo completo")
    while True:
        r = await cliente.get("https://piedrabruja.cl/products.json", params={"limit": 250, "page": pagina})
        await asyncio.sleep(PAUSA)
        r.raise_for_status()
        lote = r.json().get("products", [])
        if not lote:
            break
        productos.extend(lote)
        pagina += 1
    logger.info(f"[piedrabruja.cl] {len(productos)} productos en {pagina - 1} páginas")
    return productos


def ofertas_piedrabruja(
    productos: List[dict], indice: Dict[str, CartaDelSet], set_code: str, set_nombre: str
) -> List[dict]:
    filas = []
    for p in productos:
        carta = carta_del_titulo(p["title"], indice)
        if carta is None:
            continue
        for v in p.get("variants", []):
            if not v.get("available"):
                continue
            filas.append(fila_oferta(
                FUENTE_PIEDRABRUJA, False, carta, f"{p['title']} · {v.get('title')}", float(v["price"]),
                f"https://piedrabruja.cl/products/{p['handle']}?variant={v['id']}", set_code, set_nombre,
            ))
    return filas


async def _zendicard(
    cliente: httpx.AsyncClient, cartas: List[CartaDelSet], set_code: str, set_nombre: str
) -> List[dict]:
    """Búsqueda HTML (su Store API responde 403). El listado no trae el precio:
    la fila queda con el enlace para revisarla."""
    filas = []
    for i, carta in enumerate(cartas, 1):
        BaseExtractor._log_buscando(FUENTE_ZENDICARD, i, len(cartas), carta.nombre)
        consulta = re.split(r"[',/]", carta.nombre)[0]
        r = await cliente.get("https://zendicard.cl/", params={"s": consulta, "post_type": "product"})
        await asyncio.sleep(PAUSA)
        solo = {normalizar(carta.nombre): carta}
        resultados = [(html.unescape(t), u) for u, t in
                      re.findall(r'<h2 class="entry-title"><a href="([^"]+)">([^<]+)', r.text)]
        # Un único resultado redirige directo a la ficha.
        if "/tienda/" in str(r.url):
            titulo = re.search(r"<title>([^<]+)", r.text)
            resultados.append((html.unescape(titulo.group(1)) if titulo else "", str(r.url)))
        for titulo, url in resultados:
            if carta_del_titulo(titulo, solo):
                filas.append(fila_oferta(FUENTE_ZENDICARD, False, carta, titulo, None, url, set_code, set_nombre))
    return filas


def ofertas_whatsapp(
    engine: Engine, indice: Dict[str, CartaDelSet], set_code: str, set_nombre: str
) -> List[dict]:
    """Las cartas del set en las listas de venta vigentes ya importadas.

    Las listas traen la impresión exacta (set y número), así que una reimpresión
    se reconoce por `Set_Code` y no por el título.
    """
    listas = cargar_listas(engine)
    if listas.empty:
        return []
    cartas = cargar_cartas(engine, listas)
    filas = []
    for _, c in cartas[cartas["Tipo"] == TIPO_CARTAS].iterrows():
        carta = indice.get(normalizar(c["Nombre_Lista"]))
        if carta is None:
            continue
        precio = c["Factor_CK"] * c["CK_USD"] if pd.notna(c["Factor_CK"]) and pd.notna(c["CK_USD"]) else None
        del_set = not carta.reimpresion or str(c["Set_Code"]).lower() == set_code.lower()
        titulo = f"{c['Nombre_Lista']} [{str(c['Set_Code']).upper()} #{c['Numero']}]" + (" Foil" if c["Foil"] else "")
        filas.append(fila_oferta(
            f"whatsapp ({c['Grupo']})", False, carta, titulo, precio, c["URL"], set_code, set_nombre,
            stock=c["Cantidad"], motivo="" if del_set else MOTIVO_OTRA,
        ))
    return filas


# --- Sondeo completo -------------------------------------------------------------------

@dataclass
class ResultadoSondeo:
    set_code: str
    set_nombre: str
    cartas: List[CartaDelSet]
    ofertas: pd.DataFrame
    tcgmatch: List[dict]
    avisos: List[str]


def _fuente_terminada(nombre: str, filas: List[dict], total: int) -> None:
    """El cierre de una fuente que no pasa por `_procesar_tienda`, para el tablero."""
    BaseExtractor._log_tienda_terminada(nombre, len({f["Carta"] for f in filas}), total, len(filas))


def nombres_fuentes(tiendas_sistema: Iterable[str], externas: bool = True) -> List[str]:
    """Cómo se llama cada fuente en las líneas de avance: las tarjetas del tablero."""
    urls = [t for t in tiendas_sistema if "cardkingdom" not in t]
    if externas:
        urls += [u for urls_motor in EXTERNAS_POR_MOTOR.values() for u in urls_motor]
        urls += EXTERNAS_JUMPSELLER
    nombres = [BaseExtractor._nombre_tablero(u) for u in urls]
    return nombres + ([FUENTE_TCGMATCH, FUENTE_PIEDRABRUJA, FUENTE_ZENDICARD] if externas else [])


async def _sondear(
    cartas: List[CartaDelSet], tiendas_sistema: List[str], tasa: float, set_code: str,
    set_nombre: str, externas: bool,
) -> Tuple[List[dict], List[dict], List[str]]:
    indice = indice_nombres(cartas)
    nombres = [c.nombre for c in cartas]
    avisos: List[str] = []

    async def carril_sistema() -> List[dict]:
        motores = [(m["instancia"], m["urls"]) for m in agrupar_tiendas_por_motor(tiendas_sistema, tasa).values()]
        filas = ofertas_de_extractores(await _correr_motores(motores, nombres), indice, True, set_code, set_nombre)
        if externas:
            jumpseller = [(JumpsellerExtractor(delay_entre_peticiones=2.0), EXTERNAS_JUMPSELLER)]
            filas += ofertas_de_extractores(
                await _correr_motores(jumpseller, nombres), indice, False, set_code, set_nombre
            )
        return filas

    async def carril_externo() -> Tuple[List[dict], List[dict]]:
        if not externas:
            return [], []
        motores = [
            (WooCommerceExtractor(delay_entre_peticiones=2.0), EXTERNAS_POR_MOTOR["woocommerce"]),
            (ShopifyExtractor(delay_entre_peticiones=1.5), EXTERNAS_POR_MOTOR["shopify"]),
        ]
        tarea_motores = asyncio.create_task(_correr_motores(motores, nombres))
        filas: List[dict] = []
        fichas: List[dict] = []
        async with httpx.AsyncClient(
            headers=BaseExtractor.DEFAULT_HEADERS, http2=False, timeout=TIEMPO_LIMITE, follow_redirects=True
        ) as cliente:
            # Una fuente que falla no tumba el sondeo: queda como aviso.
            try:
                fichas, aviso = await _tcgmatch(cliente, set_nombre)
                if aviso:
                    avisos.append(aviso)
            except httpx.HTTPError as e:
                avisos.append(f"tcgmatch falló: {e!r}")
            try:
                propias = ofertas_piedrabruja(await _piedrabruja(cliente), indice, set_code, set_nombre)
                _fuente_terminada(FUENTE_PIEDRABRUJA, propias, len(cartas))
                filas += propias
            except (httpx.HTTPError, ValueError) as e:
                avisos.append(f"piedrabruja falló: {e!r}")
            try:
                propias = await _zendicard(cliente, cartas, set_code, set_nombre)
                _fuente_terminada(FUENTE_ZENDICARD, propias, len(cartas))
                filas += propias
            except httpx.HTTPError as e:
                avisos.append(f"zendicard falló: {e!r}")
        filas += ofertas_de_extractores(await tarea_motores, indice, False, set_code, set_nombre)
        return filas, fichas

    filas_sistema, (filas_externas, fichas) = await asyncio.gather(carril_sistema(), carril_externo())
    return filas_sistema + filas_externas, fichas, avisos


def sondear(
    set_code: str, set_nombre: str, cartas: List[CartaDelSet], tiendas_sistema: List[str],
    tasa: float, engine: Engine, externas: bool = True,
) -> ResultadoSondeo:
    """Sale a todas las fuentes. No escribe en la base."""
    tiendas = [t for t in tiendas_sistema if "cardkingdom" not in t]
    filas, fichas, avisos = asyncio.run(_sondear(cartas, tiendas, tasa, set_code, set_nombre, externas))
    if externas:
        filas += ofertas_whatsapp(engine, indice_nombres(cartas), set_code, set_nombre)
        for f in fichas:
            if f["publicaciones"] != 0:
                carta = indice_nombres(cartas).get(normalizar(re.sub(r"\s*\(.*\)$", "", f["nombre"])))
                if carta:
                    texto = f"{f['nombre']} · {f['publicaciones'] or 'con'} publicaciones"
                    filas.append(fila_oferta(FUENTE_TCGMATCH, False, carta, texto, f["menor_precio"],
                                             f["url"], set_code, set_nombre, motivo=""))
    return ResultadoSondeo(set_code, set_nombre, cartas, pd.DataFrame(filas, columns=COLUMNAS_OFERTAS),
                           fichas, avisos)


COLUMNAS_OFERTAS = ["Fuente", "En_Sistema", "N", "Carta", "Titulo", "Edicion", "Acabado", "Idioma",
                    "Estado", "Precio_CLP", "Stock", "URL", "Del_Set", "Motivo"]


# --- Resultados y comparación -------------------------------------------------------------

def tabla_referencia(resultado: ResultadoSondeo) -> pd.DataFrame:
    """Una fila por carta: su referencia y la mejor oferta del set encontrada."""
    por_numero = {f["numero"]: f for f in resultado.tcgmatch}
    del_set = resultado.ofertas[resultado.ofertas["Del_Set"].astype(bool)]
    filas = []
    for c in resultado.cartas:
        ficha = por_numero.get(c.numero, {})
        propias = del_set[del_set["Carta"] == c.nombre]
        con_precio = propias.dropna(subset=["Precio_CLP"]).sort_values("Precio_CLP")
        mejor = con_precio.iloc[0] if len(con_precio) else None
        filas.append({
            "N": c.numero, "Carta": c.nombre, "Rareza": c.rareza, "Reimpresion": c.reimpresion,
            "USD_Normal": c.usd, "USD_Foil": c.usd_foil,
            "tcgmatch_Ref_CLP": ficha.get("precio_ref"), "tcgmatch_Publicaciones": ficha.get("publicaciones"),
            "tcgmatch_URL": ficha.get("url"),
            "Ofertas_Del_Set": len(propias),
            "Mejor_CLP": mejor["Precio_CLP"] if mejor is not None else None,
            "Mejor_Fuente": mejor["Fuente"] if mejor is not None else None,
            "Mejor_URL": mejor["URL"] if mejor is not None else None,
        })
    return pd.DataFrame(filas)


def solo_del_set(ofertas: pd.DataFrame) -> pd.DataFrame:
    """Las ofertas del set. Leído de un CSV, `Del_Set` puede venir como texto."""
    return ofertas[ofertas["Del_Set"].astype(str).str.lower() == "true"]


def _clave(df: pd.DataFrame) -> pd.Series:
    return df["Fuente"].astype(str) + "|" + df["URL"].astype(str) + "|" + df["Titulo"].astype(str)


def comparar(
    ref_antes: pd.DataFrame, ofertas_antes: pd.DataFrame, ref_ahora: pd.DataFrame, ofertas_ahora: pd.DataFrame
) -> dict:
    """Qué cambió entre dos sondeos: ofertas del set nuevas o idas y referencias."""
    antes, ahora = solo_del_set(ofertas_antes), solo_del_set(ofertas_ahora)
    nuevas = ahora[~_clave(ahora).isin(set(_clave(antes)))]
    idas = antes[~_clave(antes).isin(set(_clave(ahora)))]

    cruce = ref_ahora[["N", "Carta", "tcgmatch_Ref_CLP"]].merge(
        ref_antes[["N", "tcgmatch_Ref_CLP"]].rename(columns={"tcgmatch_Ref_CLP": "Antes"}), on="N", how="inner"
    )
    cruce["N"] = cruce["N"].astype(str)
    cruce = cruce.dropna(subset=["tcgmatch_Ref_CLP", "Antes"])
    cruce = cruce[cruce["Antes"] > 0]
    cruce["Cambio_Pct"] = (cruce["tcgmatch_Ref_CLP"] / cruce["Antes"] - 1) * 100
    return {
        "nuevas": nuevas, "idas": idas,
        "referencias": cruce.sort_values("Cambio_Pct", key=abs, ascending=False),
        "mediana_cambio_pct": float(cruce["Cambio_Pct"].median()) if len(cruce) else None,
    }


def carpeta_sondeos(set_code: str) -> Path:
    return CARPETA_REPORTES / f"sondeo_{set_code}"


def sets_sondeados() -> List[str]:
    """Los sets con algún sondeo guardado."""
    codigos = [c.name.removeprefix("sondeo_") for c in CARPETA_REPORTES.glob("sondeo_*")]
    return sorted(c for c in codigos if sondeos_guardados(c))


def sondeos_guardados(set_code: str) -> List[Path]:
    """Los sondeos de un set, del más viejo al más nuevo (las carpetas son fechas
    ordenables). Incluye los acotados a algunas cartas."""
    return sorted(p for p in carpeta_sondeos(set_code).glob("*") if (p / "referencia.csv").exists())


def sondeos_completos(set_code: str) -> List[Path]:
    """Los que sirven de base: contra uno acotado, las demás cartas parecerían nuevas."""
    return [p for p in sondeos_guardados(set_code) if not p.name.endswith(SUFIJO_PARCIAL)]


def sondeo_anterior(set_code: str, antes_de: str) -> Optional[Path]:
    """El sondeo completo más reciente anterior a `antes_de`."""
    previas = [p for p in sondeos_completos(set_code) if p.name < antes_de]
    return previas[-1] if previas else None


def guardar(resultado: ResultadoSondeo, parcial: bool = False, ahora: Optional[datetime] = None) -> Path:
    """Escribe `referencia.csv` y `ofertas.csv` en una carpeta con la fecha y hora.

    `;` y coma decimal con BOM, para que Excel en español los abra derecho.
    """
    nombre = (ahora or datetime.now()).strftime("%Y-%m-%d_%H%M") + (SUFIJO_PARCIAL if parcial else "")
    carpeta = carpeta_sondeos(resultado.set_code) / nombre
    carpeta.mkdir(parents=True, exist_ok=True)
    opciones = dict(index=False, encoding="utf-8-sig", sep=";", decimal=",")
    tabla_referencia(resultado).to_csv(carpeta / "referencia.csv", **opciones)
    resultado.ofertas.to_csv(carpeta / "ofertas.csv", **opciones)
    (carpeta / ARCHIVO_META).write_text(
        json.dumps({"set_nombre": resultado.set_nombre, "avisos": resultado.avisos}, ensure_ascii=False),
        encoding="utf-8",
    )
    return carpeta


def leer(carpeta: Path) -> Tuple[pd.DataFrame, pd.DataFrame]:
    opciones = dict(sep=";", decimal=",", encoding="utf-8-sig", dtype={"N": str})
    return pd.read_csv(carpeta / "referencia.csv", **opciones), pd.read_csv(carpeta / "ofertas.csv", **opciones)


def leer_meta(carpeta: Path) -> dict:
    """Nombre del set y avisos de un sondeo. Los primeros no los guardaban."""
    ruta = carpeta / ARCHIVO_META
    return json.loads(ruta.read_text(encoding="utf-8")) if ruta.exists() else {"set_nombre": None, "avisos": []}


def resultados(carpeta: Path, anterior: Optional[Path]) -> dict:
    """Un sondeo guardado, separado en lo que se muestra: la consola y la app web
    leen lo mismo. `cambios` es `comparar` contra `anterior`, o None sin base."""
    referencia, ofertas = leer(carpeta)
    publicaciones = pd.to_numeric(referencia["tcgmatch_Publicaciones"], errors="coerce").fillna(0)
    return {
        "referencia": referencia,
        "del_set": solo_del_set(ofertas).sort_values("Precio_CLP", na_position="last"),
        "dudosas": ofertas[ofertas["Motivo"].astype(str).str.contains(MOTIVO_SIN_NUMERO, regex=False)],
        "con_publicaciones": referencia[publicaciones > 0],
        "fichas": int(referencia["tcgmatch_URL"].notna().sum()),
        "cambios": comparar(*leer(anterior), referencia, ofertas) if anterior is not None else None,
    }
