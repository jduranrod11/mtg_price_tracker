import asyncio
import httpx
import re
import unicodedata
import urllib.parse
from typing import List, Dict
from src.extractors.base import BaseExtractor
from src.extractors.plataforma import RitmoDePlataforma
from src.utils.logger import get_logger
from src.utils.tokens import es_token, token_coincide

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


class ShopifyExtractor(RitmoDePlataforma, BaseExtractor):
    # Separación mínima entre dos peticiones cualesquiera a la plataforma, sea de
    # la tienda que sea (ver `RitmoDePlataforma`). Desde el 2026-11-03 Shopify
    # limita por IP en toda la plataforma: con cinco tiendas a su `delay` de
    # 1,5 s (~2,5 peticiones/s en total, el ritmo de siempre) el 2026-11-07 las
    # cinco se bloquearon juntas a los dos minutos de corrida, y una sola tienda
    # a ~0,47 peticiones/s respondió 30 de 30 fichas sin un 429. 1 s deja a la
    # plataforma en ~1 petición/s; las tiendas Shopify pasan a tardar ~20 min,
    # del orden de Jumpseller. Bajar el intervalo es subir la carga: no sin medir.
    INTERVALO_PLATAFORMA = 1.0

    # El `Retry-After: 60` de Shopify se queda corto con la IP castigada: en la
    # corrida del 2026-11-07 a las 20:53, cada reintento tras 60-72 s de silencio
    # total de las cinco tiendas volvía a recibir 429, y una vez bastaron ~2 min
    # (20:22 → 20:24). Si el bloqueo sigue al vencer la pausa, la siguiente dura
    # el doble: 60, 120, 240 s, hasta `PAUSA_MAXIMA` (300 s).
    ESCALAR_PAUSA = True

    # Si tras 60 + 120 + 240 s de silencio total las fichas siguen en 429, la IP
    # está castigada y no se levanta dentro de la corrida: el 2026-11-07 el
    # castigo duró ~22 h (12:47 → 10:50 del día siguiente). Seguir costaba hasta
    # el tope de tiempo de cada tienda (~1 h) a una carta por minuto, y los 429 de
    # más no ayudan a que se levante. Al cuarto bloqueo seguido se abandonan las
    # cinco; lo que trajeron se carga y la analítica sigue con su último snapshot
    # sano (Reglas #2).
    PAUSAS_PARA_ABANDONAR = 4

    def __init__(self, delay_entre_peticiones: float = 1.5):
        """
        :param delay_entre_peticiones: Segundos a esperar entre consultas a la misma tienda.
        """
        super().__init__(delay_entre_peticiones=delay_entre_peticiones)

    def _familia_peticion(self, url: str) -> str:
        """La búsqueda y las fichas llevan rachas de fallos separadas.

        Desde el 2026-11-03 Shopify limita las fichas `.js` y deja pasar
        `suggest.json`. Con una sola racha, la búsqueda buena de cada carta la
        reiniciaba y la tienda no se abandonaba nunca: el 2026-11-07 paytowin
        perdió 111 búsquedas así, con rachas de hasta 24 fichas perdidas
        seguidas. En los días con bloqueos leves (11-03, 11-04) la racha de
        fichas más larga en una tienda que siguió trayendo ofertas fue de 2,
        así que el umbral de siempre (8) conserva su margen de 4x.
        """
        return "ficha" if "/products/" in urllib.parse.urlparse(url).path else "busqueda"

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
    def _vale_la_ficha(cls, carta_nombre: str, producto: Dict) -> bool:
        """Decide, con lo que ya trae `suggest.json`, si vale pedir la ficha `.js`.

        La sugerencia devuelve el `title` y el `available` del producto, que
        son los mismos datos con los que después se descartaba la ficha: el
        título es el mismo campo y `available` es True si alguna variante lo
        está. Filtrar antes no pierde ofertas y ahorra la petición con su pausa.
        Medido el 2026-09-29 sobre las 157 cartas de la wishlist: oasisgames
        pedía 1.318 fichas para usar 63, y paytowin 1.346 para usar 341
        (~46 min por tienda → ~7 y ~15 min), sin perder ninguna de las ofertas
        de la corrida anterior. El ritmo por petición no cambia: acelerar
        subiendo la tasa es lo que causó la tormenta de 429 del 2026-08-15.

        Si el tema de la tienda no publica alguno de los dos campos, se pide la
        ficha igual, como antes: la duda no descarta.
        """
        titulo = producto.get('title')
        if titulo is not None and not cls._titulo_coincide(carta_nombre, titulo):
            logger.debug(f"Descartado por filtro estricto (sugerencia): '{titulo}' no es '{carta_nombre}'")
            return False
        if producto.get('available') is False:
            logger.debug(f"Descartado sin stock (sugerencia): '{titulo}'")
            return False
        return True

    async def _fetch_single_card(self, client: httpx.AsyncClient, tienda_url: str, carta_nombre: str) -> List[Dict]:
        """Busca el identificador de la carta y luego extrae sus variantes exactas."""
        query = urllib.parse.quote(carta_nombre)
        search_url = f"{tienda_url.rstrip('/')}/search/suggest.json?q={query}&resources[type]=product"

        resultados = []

        # 1. Obtener los identificadores (handles)
        response = await self._get_with_retry(client, search_url)
        if not response:
            return resultados

        data = response.json()
        products = data.get('resources', {}).get('results', {}).get('products', [])
        handles = [p['handle'] for p in products if p.get('handle') and self._vale_la_ficha(carta_nombre, p)]

        # 2. Consultar el JSON detallado de cada producto encontrado
        for handle in handles:
            await asyncio.sleep(self.delay)  # Pausa de cortesía para la API

            prod_url = f"{tienda_url.rstrip('/')}/products/{handle}.js"
            prod_response = await self._get_with_retry(client, prod_url)

            if not prod_response:
                continue

            prod_data = prod_response.json()
            titulo_base = prod_data.get('title', '')

            # Filtro estricto: descarta homónimos parciales ('Defiler of Flesh' para 'Defile')
            if not self._titulo_coincide(carta_nombre, titulo_base):
                logger.debug(f"Descartado por filtro estricto: '{titulo_base}' no es '{carta_nombre}'")
                continue

            variantes = prod_data.get('variants', [])

            # 3. Iterar sobre las versiones de la carta (NM, Foil, Español, etc.)
            for variant in variantes:
                # Omitir lo que no tiene stock
                if not variant.get('available', False):
                    continue

                titulo_variante = variant.get('title', '')
                if titulo_variante and titulo_variante.lower() != 'default title':
                    titulo_completo = f"{titulo_base} - {titulo_variante}"
                else:
                    titulo_completo = titulo_base

                # Shopify API (.js) nativamente devuelve los precios multiplicados por 100
                # Ej: 39500 pesos los devuelve como 3950000. Siempre, sin excepción.
                precio_clp = self._normalizar_precio_clp(variant.get('price', 0), unidad_menor=2)

                # El enlace apunta a la variante exacta, no al producto: una
                # carta Shopify tiene una variante por idioma/estado y abrir el
                # producto pelado obliga a volver a elegirla.
                url_variante = f"{tienda_url.rstrip('/')}/products/{handle}"
                if variant.get('id'):
                    url_variante += f"?variant={variant['id']}"

                # `available` es un booleano, no una cantidad: la API `.js` no
                # publica el inventario, así que el stock queda en None (=no lo
                # sabemos) en vez de inventar un 1.
                resultados.append(
                    self._construir_resultado(
                        tienda_url, carta_nombre, titulo_completo, precio_clp,
                        url_oferta=url_variante,
                    )
                )

        return resultados
