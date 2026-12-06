import asyncio
import httpx
import re
import unicodedata
from typing import List, Dict, Optional
from src.extractors.base import BaseExtractor
from src.extractors.plataforma import RitmoDePlataforma
from src.utils.logger import get_logger
from src.utils.tokens import consulta_token, es_token, token_coincide

logger = get_logger(__name__)

# Separadores con los que las tiendas Shopify anexan edición, código de set,
# tratamiento o acabado al nombre real de la carta. Ejemplos reales:
#   "Ulamog, the Defiler (Borderless) (MH3-383) - Modern Horizons 3 Foil"
#   "Defiler of Flesh (Promo Pack) [Dominaria United Promos]"
_SEPARADORES_TITULO = re.compile(r"[()\[\]{}|]|\s[-–—:]\s|\s#")

# Palabras de acabado/tratamiento que algunas tiendas pegan al final del nombre
# sin separador ("Defile Foil"). Se recortan solo si van al final del segmento.
_SUFIJO_ADORNOS = re.compile(
    r"(?:\s*\b(?:non\s*-?\s*foil|foil|etched|borderless|showcase|retro|promo|"
    r"prerelease|surge|extended\s+art|full\s+art|alternate\s+art))+$"
)

_ESPACIOS = re.compile(r"\s+")

# Para tokens el corte del título es más suave que `_SEPARADORES_TITULO`: se
# conserva el " - " (Card Kingdom y algunas Shopify separan así las dos caras)
# y los paréntesis (el filtro de tokens los saca solo). Se corta en la edición
# entre corchetes/llaves, en el pipe y en el número de coleccionista.
_CORTE_TITULO_TOKEN = re.compile(r"[\[\]{}|]|\s#")

# Lo que separa las palabras de la consulta por título, y lo que la sintaxis de
# búsqueda de Shopify lee como operador (`title:(...)`, comillas) y se quita.
_SEPARADORES_CONSULTA = re.compile(r"[\s,/]+")
_OPERADORES_CONSULTA = re.compile(r'[():"\\]')

# Una consulta de la Storefront API trae los productos de una carta con TODAS
# sus variantes: lo que antes costaba un `suggest.json` más una ficha `.js` por
# producto. Los topes de `first` no son decorativos: paytowin tiene productos
# con 40 variantes (idioma x estado x acabado), y con 30 se perdían.
_CONSULTA_PRODUCTOS = """
query Productos($consulta: String!, $despues: String) {
  products(first: %(productos)d, after: $despues, query: $consulta) {
    pageInfo { hasNextPage endCursor }
    nodes {
      handle
      title
      variants(first: %(variantes)d) {
        nodes { id title availableForSale price { amount currencyCode } }
      }
    }
  }
}
"""


class ShopifyExtractor(RitmoDePlataforma, BaseExtractor):
    """Tiendas Shopify, por la Storefront API (GraphQL, acceso público sin token).

    Hasta el 2026-11-08 se leía `/search/suggest.json` y después la ficha
    `/products/{handle}.js` de cada producto que calzaba. Desde el 2026-11-03
    Shopify limita esas fichas por IP en toda la plataforma, y las cinco tiendas
    se bloqueaban a los ~2 min de corrida (ver `tiendas.md`). La Storefront API
    es la vía que Shopify publica para que terceros lean el catálogo: una
    consulta por carta trae sus productos con todas las variantes. Medido ese
    día sobre la wishlist completa en las cinco tiendas, con la IP todavía
    bloqueada para las fichas: ni un freno en ~950 consultas a 1 por segundo, y
    las mismas ofertas que el camino anterior (58 de 58 idénticas en las cartas
    que la corrida de las 19:00 alcanzó a traer) más los tokens que la sugerencia
    cortaba en 10 productos.

    No es un rodeo del límite: no se cambia IP ni huella, se usa la puerta
    documentada para leer, a la misma tasa, y con ~10 veces menos peticiones.
    Si esta API también frena (429, 430 o `THROTTLED` en el cuerpo), se respeta
    con la misma pausa compartida y el mismo corte de plataforma.
    """

    # Versión de la API. Shopify mantiene cada una ~12 meses y responde con la
    # más vieja vigente si se pide una retirada; al vencer, se sube y se mide.
    VERSION_API = "2026-10"
    PRODUCTOS_POR_PAGINA = 100
    VARIANTES_POR_PRODUCTO = 100
    # Con la consulta por título, la wishlist completa entró en una página por
    # carta en las cinco tiendas. El tope existe por si una consulta se vuelve
    # amplia de golpe (una carta de nombre muy común): se avisa, no se cuelga.
    MAX_PAGINAS = 5

    # 430 es el "Security Rejection" de Shopify: un freno, como el 429.
    RETRY_STATUS_CODES = {403, 429, 430}

    # Separación mínima entre dos peticiones cualesquiera a la plataforma, sea de
    # la tienda que sea (ver `RitmoDePlataforma`). Desde el 2026-11-03 Shopify
    # limita por IP en toda la plataforma: con cinco tiendas a su `delay` de
    # 1,5 s (~2,5 peticiones/s en total) el 2026-11-07 las cinco se bloquearon
    # juntas a los dos minutos. Con la Storefront API es una consulta por carta y
    # tienda: ~600 por corrida, ~10 min para las cinco. Bajar el intervalo es
    # subir la carga: no sin medir.
    INTERVALO_PLATAFORMA = 1.0

    # Si un freno sigue al vencer la pausa, la siguiente dura el doble: 60, 120,
    # 240 s, hasta `PAUSA_MAXIMA` (300 s). Con las fichas `.js`, el 2026-11-07 cada
    # reintento tras 60-72 s de silencio total volvía a recibir 429.
    ESCALAR_PAUSA = True

    # Si tras 60 + 120 + 240 s de silencio total la plataforma sigue frenando, no
    # se levanta dentro de la corrida (con las fichas, el castigo del 2026-11-07
    # duró ~22 h). Al cuarto bloqueo seguido se abandonan las cinco; lo que
    # trajeron se carga y la analítica sigue con su último snapshot sano (Reglas #2).
    PAUSAS_PARA_ABANDONAR = 4

    def __init__(self, delay_entre_peticiones: float = 1.5):
        """
        :param delay_entre_peticiones: Segundos a esperar entre consultas a la misma tienda.
        """
        super().__init__(delay_entre_peticiones=delay_entre_peticiones)

    @staticmethod
    def _normalizar(texto: str) -> str:
        """Minúsculas, sin acentos y con apóstrofes/espacios unificados.

        Permite que 'Lim-Dul's Vault' calce con "Lim-Dûl’s Vault".
        """
        texto = texto.replace("’", "'").replace("`", "'")
        texto = unicodedata.normalize("NFKD", texto)
        texto = "".join(c for c in texto if not unicodedata.combining(c))
        return _ESPACIOS.sub(" ", texto).strip().lower()

    @classmethod
    def _nombres_candidatos(cls, titulo: str) -> List[str]:
        """Extrae el nombre de carta que declara el título, ya normalizado.

        El nombre siempre ocupa el primer segmento (lo que va antes del primer
        paréntesis/corchete de tratamiento o edición); los segmentos posteriores
        se ignoran a propósito, porque hay ediciones que se llaman igual que una
        carta ("Fire // Ice [Apocalypse]" no debe validar la carta 'Apocalypse').

        "Defiled Crypt // Cadaver Lab (DSK-091) - Duskmourn: House of Horror Foil"
        -> ['defiled crypt // cadaver lab', 'defiled crypt']

        La segunda cara no es candidata: puede llamarse igual que otra carta
        ("Emeritus of Woe // Demonic Tutor"), ver `BaseExtractor._nombre_coincide`.
        """
        for bruto in _SEPARADORES_TITULO.split(titulo):
            nombre = _SUFIJO_ADORNOS.sub("", cls._normalizar(bruto)).strip()
            if not nombre:
                continue  # Segmento vacío o puro acabado ("(Foil)")

            candidatos = [nombre]

            # Cartas dobles/split ("Fire // Ice"): la primera cara es la forma corta.
            if "//" in nombre:
                primera = nombre.split("//")[0].strip()
                if primera:
                    candidatos.append(primera)

            return candidatos

        return []

    @classmethod
    def _titulo_coincide(cls, carta_nombre: str, titulo: str) -> bool:
        """Filtro estricto local de la Búsqueda Amplia (CLAUDE.md #4).

        La API se consulta con la raíz del nombre (búsqueda amplia), así que el
        título devuelto debe validarse aquí de forma exacta: el nombre buscado
        tiene que ser EXACTAMENTE el nombre que declara el título (lo que va
        antes de los paréntesis/corchetes de la edición), no una subcadena.

        Así 'Defile' calza con "Defile [Dark Ascension]" pero se rechazan
        'Defiler of Flesh', 'Depth Defiler' y 'Ulamog, the Defiler'.
        """
        if not carta_nombre or not titulo:
            return False

        # Tokens: "Emblem - Ral, Izzet Viceroy [Guilds of Ravnica Tokens]" o
        # "Bird (003) // Serra the Benevolent Emblem Double-Sided Token [...]".
        # Con los separadores de cartas el primer segmento quedaría en "Emblem"
        # o en "Bird" a secas y se perdería la otra cara.
        if es_token(carta_nombre):
            cabecera = _CORTE_TITULO_TOKEN.split(titulo, maxsplit=1)[0]
            return token_coincide(carta_nombre, cabecera, cls._normalizar)

        carta = cls._normalizar(carta_nombre)
        if not carta:
            return False

        return carta in cls._nombres_candidatos(titulo)

    @classmethod
    def _consulta_titulo(cls, carta_nombre: str) -> str:
        """La consulta de búsqueda: cada palabra del nombre en el título, con stock.

        `Bolas's Citadel` -> `title:Bolas's AND title:Citadel AND available_for_sale:true`

        Es la Búsqueda Amplia (Arquitectura #6) en la sintaxis de Shopify: pide
        las palabras, no la frase, así que trae de más (`Citadel Siege` no, pero
        `Bolas's Citadel (Promo Pack)` sí) y el filtro estricto decide después.
        Se eligió sobre el `search` libre de la Storefront API, que en
        tiendalacomarca devolvía hasta 1.000 productos por relevancia difusa
        para cualquier carta y dejaba coincidencias reales en la posición 59,
        entre ruido: medido el 2026-11-08 sobre la wishlist en las cinco
        tiendas, por título fue una página por carta con las mismas coincidencias.

        Un token se busca sin su marca (`consulta_token`): `Spirit (002/016)
        [Ultimate Masters Tokens]` no dice "Token" en el título y con
        `title:Token` se perdía. `//` se quita: cada cara aporta sus palabras.
        """
        base = consulta_token(carta_nombre) if es_token(carta_nombre) else carta_nombre
        palabras = []
        for palabra in _SEPARADORES_CONSULTA.split(base):
            # Un guion al principio es el NOT de la sintaxis de Shopify.
            palabra = _OPERADORES_CONSULTA.sub("", palabra).lstrip("-")
            if palabra:
                palabras.append(f"title:{palabra}")
        palabras.append("available_for_sale:true")
        return " AND ".join(palabras)

    @staticmethod
    def _errores_graphql(response: httpx.Response) -> List[Dict]:
        try:
            datos = response.json()
        except ValueError:
            return []
        errores = datos.get("errors") if isinstance(datos, dict) else None
        return errores if isinstance(errores, list) else []

    def _bloqueo_en_el_cuerpo(self, response: httpx.Response) -> bool:
        """La Storefront API frena con 200 y `THROTTLED` en el cuerpo."""
        return any(
            (e.get("extensions") or {}).get("code") == "THROTTLED"
            for e in self._errores_graphql(response)
            if isinstance(e, dict)
        )

    def _error_en_el_cuerpo(self, response: httpx.Response) -> Optional[str]:
        """Cualquier otro error de GraphQL hace inservible la respuesta.

        GraphQL puede devolver datos a medias junto con `errors` (un campo sin
        permiso, por ejemplo): se descartan enteros, porque una carta a medias
        es peor que una carta que falta (ver `_fetch_single_card`).
        """
        errores = self._errores_graphql(response)
        if errores:
            return "; ".join(str(e.get("message", e)) if isinstance(e, dict) else str(e) for e in errores)[:300]
        try:
            productos = response.json()["data"]["products"]
            productos["nodes"], productos["pageInfo"]
        except (ValueError, KeyError, TypeError):
            return "respuesta sin `data.products`"
        return None

    async def _fetch_single_card(self, client: httpx.AsyncClient, tienda_url: str, carta_nombre: str) -> List[Dict]:
        """Los productos de la carta con sus variantes, en una consulta (o pocas, si pagina).

        **Una carta se carga entera o no se carga.** Si se pierde una página, se
        descartan también las anteriores: una carta a medias puede dejar fuera
        justo la oferta más barata, y la tienda aparecería ese día más cara de lo
        que está. Sin la carta, la analítica la trata como cualquier búsqueda
        perdida. Con las fichas `.js` pasaba seguido: el 2026-11-08 a las 19:00,
        `Overgrown Tomb` de reino-eldrazi se cargó con 3 ofertas tras perder una
        ficha.
        """
        base = tienda_url.rstrip('/')
        url = f"{base}/api/{self.VERSION_API}/graphql.json"
        consulta = _CONSULTA_PRODUCTOS % {
            "productos": self.PRODUCTOS_POR_PAGINA,
            "variantes": self.VARIANTES_POR_PRODUCTO,
        }
        variables = {"consulta": self._consulta_titulo(carta_nombre), "despues": None}

        productos: List[Dict] = []
        for pagina in range(1, self.MAX_PAGINAS + 1):
            if pagina > 1:
                await asyncio.sleep(self.delay)
            response = await self._get_with_retry(
                client, url, cuerpo_json={"query": consulta, "variables": variables}
            )
            if response is None:
                if productos:
                    logger.warning(
                        f"[{self._nombre_tablero(tienda_url)}] Se perdió la página {pagina} de "
                        f"'{carta_nombre}': la carta no se carga en esta corrida, para no cargarla a medias."
                    )
                return []
            datos = response.json()["data"]["products"]
            productos.extend(n for n in datos["nodes"] if n)
            if not datos["pageInfo"]["hasNextPage"]:
                break
            variables = {**variables, "despues": datos["pageInfo"]["endCursor"]}
        else:
            logger.warning(
                f"[{self._nombre_tablero(tienda_url)}] '{carta_nombre}' llegó al tope de "
                f"{self.MAX_PAGINAS} páginas: puede haber productos sin revisar."
            )
            self._marcar_incompleta(tienda_url)

        resultados = []
        for producto in productos:
            titulo_base = producto.get("title") or ""

            # Filtro estricto: descarta homónimos parciales ('Defiler of Flesh' para 'Defile')
            if not self._titulo_coincide(carta_nombre, titulo_base):
                logger.debug(f"Descartado por filtro estricto: '{titulo_base}' no es '{carta_nombre}'")
                continue

            variantes = (producto.get("variants") or {}).get("nodes") or []
            if len(variantes) >= self.VARIANTES_POR_PRODUCTO:
                logger.warning(
                    f"[{self._nombre_tablero(tienda_url)}] '{titulo_base}' tiene "
                    f"{self.VARIANTES_POR_PRODUCTO} variantes o más: puede haber variantes sin revisar."
                )

            # Una oferta por versión de la carta (NM, Foil, Español...) con stock.
            for variante in variantes:
                if not variante.get("availableForSale"):
                    continue

                precio = variante.get("price") or {}
                if precio.get("currencyCode") != "CLP":
                    # Sin `@inContext` la API responde en la moneda de la tienda.
                    # Otra moneda sería un precio que no se puede comparar.
                    logger.warning(
                        f"[{self._nombre_tablero(tienda_url)}] '{titulo_base}' viene en "
                        f"{precio.get('currencyCode')}, no en CLP: se descarta."
                    )
                    continue

                titulo_variante = variante.get("title") or ""
                if titulo_variante and titulo_variante.lower() != "default title":
                    titulo_completo = f"{titulo_base} - {titulo_variante}"
                else:
                    titulo_completo = titulo_base

                # `MoneyV2.amount` es un decimal en pesos ("23007.0"), no en
                # centésimas como la ficha `.js`: la unidad menor es 0.
                precio_clp = self._normalizar_precio_clp(precio.get("amount", 0), unidad_menor=0)

                # El enlace apunta a la variante exacta, no al producto: una carta
                # Shopify tiene una variante por idioma/estado y abrir el producto
                # pelado obliga a volver a elegirla. El id viene como
                # `gid://shopify/ProductVariant/47005658808493`.
                url_variante = f"{base}/products/{producto.get('handle')}"
                id_variante = str(variante.get("id") or "").rsplit("/", 1)[-1]
                if id_variante.isdigit():
                    url_variante += f"?variant={id_variante}"

                # `availableForSale` es un booleano, no una cantidad: el inventario
                # pide un permiso que solo la tienda da, así que el stock queda en
                # None (= no lo sabemos) en vez de inventar un 1.
                resultados.append(
                    self._construir_resultado(
                        tienda_url, carta_nombre, titulo_completo, precio_clp,
                        url_oferta=url_variante,
                    )
                )

        return resultados
