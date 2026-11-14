import asyncio
import re
import urllib.parse
from typing import Dict, List, Optional

import httpx
from bs4 import BeautifulSoup

from src.extractors.base import BaseExtractor
from src.extractors.plataforma import RitmoDePlataforma
from src.utils.logger import get_logger
from src.utils.parsers import titulo_canonico
from src.utils.tokens import consulta_token, es_token

logger = get_logger(__name__)

# Escala de la plataforma -> la del proyecto. DMG va como DM, que es lo que
# reconoce `parsear_atributos_carta`.
_ESTADOS = {"NM": "NM", "LP": "LP", "MP": "MP", "HP": "HP", "DMG": "DM"}

# `data-lang-code` de la ficha -> código del proyecto. Lo que no esté acá se
# descarta: suponer inglés cargaría una copia en otro idioma como la buscada.
_IDIOMAS = {
    "en": "EN", "es": "ES", "ja": "JP", "jp": "JP", "zh": "CN", "zhs": "CN", "zht": "CN",
    "cn": "CN", "it": "IT", "pt": "PT", "de": "DE", "fr": "FR", "ru": "RU", "ko": "KO",
}

# `data-finish` de la ficha -> foil o no. El grabado (etched) es un foil más.
_FOIL = {"nonfoil": False, "foil": True, "etched": True}

# "Double Masters 2022 · Carta N.º 32": el número va al final.
_NUMERO = re.compile(r"N\.?\s*[º°o]?\s*(\S+)\s*$")

# `/cards/mtg/2x2/teferi-s-protection/<uuid>`: el código del set es el tercer tramo.
_SET_EN_RUTA = re.compile(r"^/cards/[^/]+/([^/]+)/")


class TCGFieldExtractor(RitmoDePlataforma, BaseExtractor):
    """Tiendas sobre TCGField (`cdn.tcgfield.com`, tema "Field 2026").

    reino-eldrazi.cl dejó Shopify por esta plataforma el 2026-11-14 (y se mudó a
    `www.`). No hay API pública: el JavaScript del sitio solo habla con el
    carrito. Se lee el HTML, medido ese día:

    * **El listado `/search?q=` no alcanza.** Cada tarjeta es una impresión y
      muestra una fila por estado (NM, LP, MP, HP, DMG) con el idioma y el
      acabado "preferidos", y en `data-available` suma las unidades de TODAS sus
      variantes. Además sus botones dicen `data-finish="nonfoil"` siempre:
      `Teferi's Protection` de Double Masters 2022 N.º 32 aparecía como normal y
      es foil (misma variante en la ficha). `Bot Bashing Time` decía 13 normales
      a $350 y eran 11 normales a $350 y 2 foils a $490; `Indebted Spirit`
      escondía una copia en español. Es la trampa del "desde $X" que ya tuvieron
      cartasmagicsur y magic4ever.
    * **La ficha sí trae cada variante**, como un botón por estado × acabado ×
      idioma con su precio en CLP, sus unidades y si se puede comprar. Hay que
      leer solo el bloque del producto (`article.v-carddetail`, `buy-table`):
      la ficha trae abajo otras ocho tarjetas recomendadas con su propia botonera.
    * El listado viene **por relevancia** y las coincidencias exactas salen
      primero (la página 2 de "Sol Ring" no trae ninguna Sol Ring), así que se
      pagina solo si las coincidencias llegan a la cola de la página, como en
      Jumpseller.
    * Por defecto el listado ya trae solo lo que tiene stock (con y sin
      `inStock=1` dio lo mismo); se pide explícito por si eso cambia.
    * No expone el tratamiento (borderless, showcase): el párrafo existe pero
      viene vacío y oculto. Sí el set y el número de coleccionista.
    * `robots.txt` prohíbe las páginas de listado salvo de la 2 a la 10, y solo
      si `page=N` va al final de la URL: por eso el parámetro va último y el tope
      queda bajo 10.

    Costo: una petición por carta más una por impresión que calza y tiene stock.
    """

    POR_PAGINA = 24
    MAX_PAGINAS = 4
    # Se pide la página siguiente solo si hubo una coincidencia en las últimas
    # `COLA_PARA_SEGUIR` tarjetas. Provisional (2026-11-14): en las búsquedas
    # medidas las coincidencias ocuparon siempre las primeras posiciones.
    COLA_PARA_SEGUIR = 6

    # Ritmo de la plataforma: varias tiendas TCGField comparten infraestructura
    # (las imágenes salen del mismo CDN, por inquilino). Hoy hay una sola; el
    # intervalo deja preparado que una segunda no sume su ritmo al total.
    INTERVALO_PLATAFORMA = 2.0

    def __init__(self, delay_entre_peticiones: float = 2.0):
        super().__init__(
            delay_entre_peticiones=delay_entre_peticiones,
            # Pedimos HTML, no JSON: los sec-fetch-* deben describir una navegación
            # real o la firma queda incoherente con el User-Agent (CLAUDE.md #4).
            headers={
                'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
                'sec-fetch-dest': 'document',
                'sec-fetch-mode': 'navigate',
                'sec-fetch-site': 'same-origin',
                'Upgrade-Insecure-Requests': '1',
            },
        )

    # ---------- Consulta ----------

    @staticmethod
    def _consulta_busqueda(carta_nombre: str) -> str:
        """Lo que se manda a `q=`.

        El buscador tolera el apóstrofe y la coma (`Bolas's Citadel` sale
        primera), así que va el nombre completo, salvo dos casos: una carta
        doble se busca por su primera cara (la tienda la publica como `Malakir
        Rebirth // Malakir Mire` y el filtro estricto la valida entera), y un
        token se busca pelado, como en Jumpseller y el marketplace.
        """
        base = consulta_token(carta_nombre) if es_token(carta_nombre) else carta_nombre
        return base.split("//")[0].strip() or base

    @classmethod
    def _url_busqueda(cls, base: str, consulta: str, pagina: int) -> str:
        """La URL del listado, con `page` al final como pide `robots.txt`."""
        url = f"{base}/search?gameKey=mtg&inStock=1&q={urllib.parse.quote_plus(consulta)}"
        return url + (f"&page={pagina}" if pagina > 1 else "")

    # ---------- Parseo ----------

    @staticmethod
    def _extraer_listado(html: str) -> Optional[List[Dict]]:
        """Las tarjetas del listado: nombre, ficha y si tiene algo vendible.

        Devuelve `[]` si la búsqueda no trajo nada y `None` si no se reconoce el
        listado: eso es un cambio de formato, no una búsqueda vacía. Solo se mira
        el nombre y si hay stock; precio, idioma y acabado salen de la ficha
        (ver el docstring de la clase).
        """
        sopa = BeautifulSoup(html, "html.parser")
        listado = sopa.select_one("[data-listing-results]")
        if listado is None:
            return None

        tarjetas = []
        for tarjeta in listado.select("div.v-card-wrap[data-buybox]"):
            titulo = tarjeta.select_one("a.v-card__title")
            if titulo is None or not titulo.get("href"):
                continue
            tarjetas.append({
                "nombre": titulo.get_text(" ", strip=True),
                "href": titulo["href"],
                "con_stock": any(
                    b.get("data-sellable") == "1" for b in tarjeta.select("[data-buy-row]")
                ),
            })
        return tarjetas

    @staticmethod
    def _extraer_ficha(html: str) -> Optional[Dict]:
        """El producto de la ficha y sus variantes vendibles, o `None` si no se reconoce."""
        sopa = BeautifulSoup(html, "html.parser")
        producto = sopa.select_one("article.v-carddetail")
        tabla = producto.select_one('[data-testid="buy-table"]') if producto else None
        nombre = producto.select_one('[data-testid="card-name"]') if producto else None
        if tabla is None or nombre is None:
            return None

        set_el = producto.select_one('[data-testid="card-set"]')
        numero = _NUMERO.search(set_el.get_text(" ", strip=True)) if set_el else None

        variantes = []
        for boton in tabla.select("[data-buy-row]"):
            if boton.get("data-sellable") != "1":
                continue
            try:
                precio = int(boton.get("data-price-amount") or 0)
                unidades = int(boton.get("data-available") or 0)
            except ValueError:
                continue
            variantes.append({
                "estado": boton.get("data-grade") or "",
                "acabado": boton.get("data-finish") or "",
                "idioma": (boton.get("data-lang-code") or "").lower(),
                "precio": precio,
                "moneda": boton.get("data-price-currency") or "",
                "unidades": unidades,
            })

        return {
            "nombre": nombre.get_text(" ", strip=True),
            "numero": numero.group(1) if numero else "",
            "variantes": variantes,
        }

    @staticmethod
    def _edicion_de(href: str) -> str:
        """El código del set, desde la ruta de la ficha (`/cards/mtg/2x2/...` -> 2X2)."""
        match = _SET_EN_RUTA.match(urllib.parse.urlparse(href or "").path)
        return match.group(1).upper() if match else ""

    @staticmethod
    def _titulo_variante(nombre: str, edicion: str, numero: str, variante: Dict) -> Optional[str]:
        """Título canónico de una variante, o None si trae un código que no se conoce."""
        estado = _ESTADOS.get(variante["estado"].upper())
        idioma = _IDIOMAS.get(variante["idioma"])
        foil = _FOIL.get(variante["acabado"].lower())
        if estado is None or idioma is None or foil is None:
            return None
        return titulo_canonico(nombre, idioma, estado, foil, edicion=edicion, numero=numero)

    # ---------- Extracción ----------

    async def _listado(self, client: httpx.AsyncClient, base: str, carta_nombre: str) -> Optional[List[Dict]]:
        """Las tarjetas que calzan con la carta y tienen stock, o None si se perdió una página."""
        consulta = self._consulta_busqueda(carta_nombre)
        coincidencias: List[Dict] = []

        for pagina in range(1, self.MAX_PAGINAS + 1):
            if pagina > 1:
                await asyncio.sleep(self.delay)
            url = self._url_busqueda(base, consulta, pagina)
            response = await self._get_with_retry(client, url)
            if response is None:
                return None
            tarjetas = self._extraer_listado(response.text)
            if tarjetas is None:
                self._formato_no_reconocido(url, "el listado de búsqueda")
                return None
            self._formato_reconocido(url)

            ultima = -1
            for posicion, tarjeta in enumerate(tarjetas):
                # Filtro estricto local: igualdad exacta, jamás subcadena. El
                # buscador es difuso: "Rout" trae `Migratory Route` y `Wild Roads`.
                if not self._nombre_coincide(carta_nombre, tarjeta["nombre"]):
                    logger.debug(f"Descartado por filtro estricto: '{tarjeta['nombre']}' no es '{carta_nombre}'")
                    continue
                ultima = posicion
                if tarjeta["con_stock"]:
                    coincidencias.append(tarjeta)

            if len(tarjetas) < self.POR_PAGINA:
                break
            # Por relevancia: si las coincidencias terminaron antes de la cola de
            # esta página, la siguiente no trae más.
            if ultima < len(tarjetas) - self.COLA_PARA_SEGUIR:
                break
        else:
            logger.warning(
                f"[{self._nombre_tablero(base)}] '{carta_nombre}' llegó al tope de "
                f"{self.MAX_PAGINAS} páginas: puede haber impresiones sin revisar."
            )

        return coincidencias

    async def _fetch_single_card(self, client: httpx.AsyncClient, tienda_url: str, carta_nombre: str) -> List[Dict]:
        """Listado, filtro estricto y una ficha por impresión que calza.

        **Una carta se carga entera o no se carga** (como en Shopify): si se
        pierde una página o una ficha, se descarta la carta en esta corrida. Una
        carta a medias puede dejar fuera justo la oferta más barata, y la tienda
        aparecería ese día más cara de lo que está.
        """
        base = tienda_url.rstrip('/')
        tienda = self._nombre_tablero(tienda_url)

        impresiones = await self._listado(client, base, carta_nombre)
        if impresiones is None:
            return []

        resultados: List[Dict] = []
        for impresion in impresiones:
            url_ficha = self._url_absoluta(base, impresion["href"])
            await asyncio.sleep(self.delay)  # Pausa de cortesía: es una petición más
            response = await self._get_with_retry(client, url_ficha)
            if response is None:
                logger.warning(
                    f"[{tienda}] Se perdió la ficha {url_ficha}: '{carta_nombre}' no se carga "
                    f"en esta corrida, para no cargarla a medias."
                )
                return []
            ficha = self._extraer_ficha(response.text)
            if ficha is None:
                self._formato_no_reconocido(url_ficha, "la ficha de la carta")
                return []
            self._formato_reconocido(url_ficha)

            # La ficha es la fuente de verdad: si su nombre no calza, el listado
            # apuntaba a otra carta y no se carga nada de ella.
            if not self._nombre_coincide(carta_nombre, ficha["nombre"]):
                logger.warning(f"[{tienda}] La ficha {url_ficha} es de '{ficha['nombre']}', no de '{carta_nombre}'.")
                continue

            edicion = self._edicion_de(impresion["href"])
            for variante in ficha["variantes"]:
                if variante["precio"] <= 0 or variante["unidades"] <= 0:
                    continue
                if variante["moneda"] and variante["moneda"] != "CLP":
                    logger.warning(f"[{tienda}] Variante en {variante['moneda']}, no en CLP: se descarta ({url_ficha}).")
                    continue
                titulo = self._titulo_variante(ficha["nombre"], edicion, ficha["numero"], variante)
                if titulo is None:
                    logger.debug(f"Variante con códigos desconocidos en {url_ficha}: {variante}")
                    continue
                # El precio es un entero en pesos (`data-price-amount`), y las
                # unidades por variante son exactas: la tienda las publica.
                resultados.append(
                    self._construir_resultado(
                        tienda_url, carta_nombre, titulo, float(variante["precio"]),
                        stock=variante["unidades"], url_oferta=url_ficha,
                    )
                )

        return resultados
