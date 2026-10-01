import html
import httpx
import re
import urllib.parse
from typing import List, Dict, Optional
from src.extractors.base import BaseExtractor
from src.utils.logger import get_logger

logger = get_logger(__name__)

# Separadores con los que algunas tiendas anexan condición/idioma al nombre del
# producto: "Sol Ring — Near Mint · Spanish" (rhysticbazaar.cl). Se exige espacio
# a ambos lados para no tocar nombres con guion ("Lim-Dûl's Vault") ni cartas
# dobles ("Fire // Ice").
_SUFIJO_ATRIBUTOS = re.compile(r"\s+[—–·|]\s+")

class WooCommerceExtractor(BaseExtractor):
    def __init__(self, delay_entre_peticiones: float = 2.0):
        super().__init__(
            delay_entre_peticiones=delay_entre_peticiones,
            headers={
                'Accept-Language': 'es-CL,es;q=0.9,en;q=0.8',
                'Upgrade-Insecure-Requests': '1',
            },
        )

    @staticmethod
    def _limpiar_nombre(nombre_producto: str) -> str:
        """Recorta los atributos que algunas tiendas anexan al nombre del producto.

        rhysticbazaar.cl publica "Sol Ring — Near Mint · Spanish"; la condición y el
        idioma vienen además en `attributes`, así que acá solo nos interesa quedarnos
        con el nombre de la carta para poder compararlo de forma exacta.
        cardnexus.cl y el resto, que ya publican el nombre limpio, quedan intactos.
        """
        return _SUFIJO_ATRIBUTOS.split(nombre_producto, maxsplit=1)[0].strip()

    @staticmethod
    def _indexar_fichas(productos: List[Dict]) -> Dict[str, Dict]:
        """Productos "ficha" de la respuesta, por SKU.

        cardnexus.cl publica cada impresión dos veces: una ficha no comprable
        (`/product/demonic-tutor-5/`, SKU "STA 27", con la edición en sus
        atributos) y un hijo comprable por idioma/estado/acabado
        (`/product/cn-child-<hash>/`, SKU "STA 27 Inglés NM") que trae el precio
        pero cuyo permalink responde **404** y que no declara la edición. El hijo
        es la oferta; la ficha, su página pública.
        """
        return {
            sku: prod for prod in productos
            if not prod.get('is_purchasable', False) and (sku := (prod.get('sku') or '').strip())
        }

    @staticmethod
    def _ficha_de(prod: Dict, fichas: Dict[str, Dict]) -> Optional[Dict]:
        """La ficha cuyo SKU es el prefijo más largo del SKU del hijo, si la hay.

        El más largo y no el primero porque hay SKUs que son prefijo de otros
        de la misma carta ("SOS 8" / "SOS 80"); por eso además se exige que el
        prefijo termine donde empieza una palabra.
        """
        sku = (prod.get('sku') or '').strip()
        candidatas = [
            ficha_sku for ficha_sku in fichas
            if ficha_sku != sku and sku.startswith(ficha_sku + ' ')
        ]
        return fichas[max(candidatas, key=len)] if candidatas else None

    @staticmethod
    def _edicion_de(prod: Dict) -> str:
        """El término del atributo de edición/set del producto, o vacío."""
        for attr in prod.get('attributes', []):
            nombre_attr = attr.get('name', '').lower()
            if 'edición' in nombre_attr or 'edicion' in nombre_attr or 'set' in nombre_attr:
                for term in attr.get('terms', []):
                    return term.get('name', '')
        return ''

    async def _fetch_single_card(self, client: httpx.AsyncClient, tienda_url: str, carta_nombre: str) -> List[Dict]:
        busqueda_limpia = carta_nombre.split("'")[0] if "'" in carta_nombre else carta_nombre
        query = urllib.parse.quote(busqueda_limpia)

        # Aumentamos el per_page a 100 para que no corte las variantes en cartas con muchos homónimos
        api_url = f"{tienda_url.rstrip('/')}/wp-json/wc/store/products?search={query}&per_page=100"

        resultados = []
        response = await self._get_with_retry(client, api_url)

        if not response or response.status_code != 200:
            return resultados

        try:
            productos = response.json()
        except Exception as e:
            logger.error(f"Error decodificando JSON de {api_url}: {e}")
            return resultados

        fichas = self._indexar_fichas(productos)

        for prod in productos:
            # WooCommerce devuelve el nombre con entidades HTML ("Inventors&#8217; Fair",
            # "R&amp;D's Secret Lair"); html.unescape cubre todas, no solo dos casos.
            nombre_producto = self._limpiar_nombre(html.unescape(prod.get('name', '')))

            # El buscador de WooCommerce responde por subcadena y trae homónimos
            # ('Defiler of Flesh' al buscar 'Defile'): exigimos el nombre exacto.
            if not self._nombre_coincide(carta_nombre, nombre_producto):
                logger.debug(f"Descartado por filtro estricto: '{nombre_producto}' no es '{carta_nombre}'")
                continue

            if not prod.get('is_purchasable', False) or not prod.get('is_in_stock', False):
                continue

            # La Store API declara la escala del precio: en CLP `currency_minor_unit`
            # es 0, así que 2690 son $2.690 y no $26,90.
            precios = prod.get('prices', {})
            try:
                precio_clp = self._normalizar_precio_clp(
                    precios.get('price', '0'), int(precios.get('currency_minor_unit', 0))
                )
            except (ValueError, TypeError):
                continue

            if precio_clp <= 0:
                continue

            # Separar Edición de otros atributos para estructurar el nombre
            edicion_api = ""
            otros_atributos = []

            for attr in prod.get('attributes', []):
                nombre_attr = attr.get('name', '').lower()
                for term in attr.get('terms', []):
                    term_name = term.get('name', '')
                    # Detectar si el atributo corresponde a la expansión/edición
                    if 'edición' in nombre_attr or 'edicion' in nombre_attr or 'set' in nombre_attr:
                        edicion_api = term_name
                    else:
                        otros_atributos.append(term_name)

            # En cardnexus el hijo comprable no tiene página pública ni edición:
            # ambas salen de su ficha. Sin ficha en la respuesta queda el
            # permalink propio, que en las demás tiendas es el correcto.
            ficha = self._ficha_de(prod, fichas)
            permalink = prod.get('permalink')
            if ficha is not None:
                permalink = ficha.get('permalink') or permalink
                edicion_api = edicion_api or self._edicion_de(ficha)

            # Formatear: "NombreCarta [Edición] - Atributos Extra"
            titulo_tienda = nombre_producto
            if edicion_api:
                titulo_tienda += f" [{edicion_api}]"
            if otros_atributos:
                titulo_tienda += f" - {' '.join(otros_atributos)}"

            # La Store API trae el enlace público del producto; el stock solo
            # como booleano (`is_in_stock`), así que la cantidad queda en None.
            resultados.append(
                self._construir_resultado(
                    tienda_url, carta_nombre, titulo_tienda, precio_clp,
                    url_oferta=self._url_absoluta(tienda_url, permalink),
                )
            )

        return resultados
