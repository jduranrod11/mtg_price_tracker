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

# La continuación de un número partido en la coma de los miles: "000 Commander".
_GRUPO_DE_MILES = re.compile(r"\d{3}\b")

# Las variantes que huntercardtcg pone entre paréntesis detrás del nombre (2026-12-07):
# "Dwarven Warriors (Borderless) (Dwarvish) (Foil) – #93 – Mythic – Inglés". Es una lista
# **cerrada**, medida sobre sus 1.677 singles de ese día (Foil 1.000, Borderless 251, Surge
# Foil 79, Extended Art 75, Showcase 73, Dwarvish 10) más "Foil Etched": recortar cualquier
# paréntesis hacía calzar cartas distintas ("Unearth (Theme)" con "Unearth", "Erase (Not the
# Urza's Legacy One)" con "Erase"). Lo que no está en la lista no se recorta: se pierde la
# oferta, nunca se acepta otra carta. "Etched" a secas no va: el parser lo leería Normal.
_VARIANTES_ENTRE_PARENTESIS = {
    "foil", "surge foil", "foil etched", "borderless", "extended art", "showcase", "dwarvish",
}
_PARENTESIS_FINAL = re.compile(r"\s*\(([^()]*)\)\s*$")
# La categoría de la edición en huntercardtcg, que no publica atributos: cuelga de
# "Singles MTG" (`/categoria-producto/mtg/mtg-singles/the-hobbit/`).
_CATEGORIA_DE_EDICION = re.compile(r"/mtg-singles/([^/]+)/?$")
# Las subcategorías de "Singles MTG" que no son una edición.
_CATEGORIAS_SIN_EDICION = {"otras-ediciones-mtg"}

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
        huntercardtcg (desde el 2026-12-07) pone además las variantes entre paréntesis
        ("Sol Ring (Foil) – #212 – Uncommon – Inglés"): se recortan solo las de
        `_VARIANTES_ENTRE_PARENTESIS`, y el título las conserva (`_variantes_recortadas`).
        Un paréntesis que no es variante queda en el nombre: "B.F.M. (Big Furry
        Monster)" sigue calzando consigo misma y "Unearth (Theme)" no calza con "Unearth".
        cardnexus.cl y el resto, que ya publican el nombre limpio, quedan intactos.
        """
        nombre = _SUFIJO_ATRIBUTOS.split(nombre_producto, maxsplit=1)[0].strip()
        while True:
            final = _PARENTESIS_FINAL.search(nombre)
            if not final or " ".join(final.group(1).split()).lower() not in _VARIANTES_ENTRE_PARENTESIS:
                break
            nombre = nombre[:final.start()].strip()
        return nombre

    @staticmethod
    def _variantes_recortadas(nombre_producto: str, nombre_limpio: str) -> str:
        """Los paréntesis que `_limpiar_nombre` le sacó al nombre: "(Borderless) (Foil)"."""
        sin_sufijo = _SUFIJO_ATRIBUTOS.split(nombre_producto, maxsplit=1)[0].strip()
        if not sin_sufijo.startswith(nombre_limpio):
            return ""
        return " ".join(sin_sufijo[len(nombre_limpio):].split())

    @staticmethod
    def _detalle_del_titulo(nombre_producto: str, nombre_limpio: str) -> str:
        """Lo que el título trae además del nombre, sin los separadores:
        "(Foil) #212 Uncommon Inglés". De ahí salen acabado, idioma y número
        cuando la tienda no publica `attributes` (huntercardtcg)."""
        resto = nombre_producto[len(nombre_limpio):] if nombre_producto.startswith(nombre_limpio) else ""
        return " ".join(_SUFIJO_ATRIBUTOS.sub(" ", resto).split())

    @staticmethod
    def _edicion_por_categoria(prod: Dict) -> str:
        """La edición según la categoría "Singles MTG → <set>" (huntercardtcg), o vacío."""
        for categoria in prod.get('categories', []):
            encontrada = _CATEGORIA_DE_EDICION.search(categoria.get('link') or '')
            if encontrada and encontrada.group(1) not in _CATEGORIAS_SIN_EDICION:
                return html.unescape(categoria.get('name') or '').strip()
        return ''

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
    def _es_atributo_edicion(nombre_attr: str) -> bool:
        nombre_attr = nombre_attr.lower()
        return 'edición' in nombre_attr or 'edicion' in nombre_attr or 'set' in nombre_attr

    @staticmethod
    def _unir_terminos_edicion(terminos: List[str]) -> str:
        """La edición a partir de los términos de su atributo.

        cardnexus cargó "Warhammer 40,000 Commander" con coma en `sol-ring-28`,
        quedó partida en dos términos, y la Store API los devuelve **en orden
        alfabético**: `['000 Commander', 'Warhammer 40']` (medido el 2026-11-15;
        rhysticbazaar, también WooCommerce, trae esa edición entera). Tomar el
        primero daba "000 Commander", y el último, "Warhammer 40". Unir en el
        orden de la API tampoco sirve ("000 Commander, Warhammer 40"). La edición
        no entra al cruce con Card Kingdom (`dolar-efectivo.md`), pero es la que
        se muestra y la que `_edicion_calza` (`src/busqueda.py`) compara con el
        set de Scryfall, que se llama "Warhammer 40,000 Commander".

        Se reconstruye el número partido: un término que empieza con un grupo de
        miles ("000 ...") va después del que termina en dígito, unidos con coma
        sin espacio, como el nombre oficial. Exigir el grupo de miles evita pegar
        dos ediciones que solo tienen dígitos ("2X2" y "Double Masters 2022").
        Fuera de ese caso se unen con ", " en el orden de la API: una edición
        completa en otro orden sirve más que la mitad.
        """
        terminos = [t.strip() for t in terminos if t and t.strip()]
        if len(terminos) <= 1:
            return terminos[0] if terminos else ''
        continuaciones = [t for t in terminos if _GRUPO_DE_MILES.match(t)]
        inicios = [t for t in terminos if not _GRUPO_DE_MILES.match(t)]
        if len(continuaciones) == 1 and len(inicios) == 1 and inicios[0][-1].isdigit():
            return f"{inicios[0]},{continuaciones[0]}"
        return ', '.join(terminos)

    @classmethod
    def _edicion_de(cls, prod: Dict) -> str:
        """La edición/set del producto, o vacío."""
        for attr in prod.get('attributes', []):
            if cls._es_atributo_edicion(attr.get('name', '')):
                return cls._unir_terminos_edicion([t.get('name', '') for t in attr.get('terms', [])])
        return ''

    async def _fetch_single_card(self, client: httpx.AsyncClient, tienda_url: str, carta_nombre: str) -> List[Dict]:
        busqueda_limpia = carta_nombre.split("'")[0] if "'" in carta_nombre else carta_nombre
        query = urllib.parse.quote(busqueda_limpia)

        # Aumentamos el per_page a 100 para que no corte las variantes en cartas con muchos homónimos
        api_url = f"{tienda_url.rstrip('/')}/wp-json/wc/store/products?search={query}&per_page=100"

        resultados = []
        response = await self._get_with_retry(client, api_url)

        if not response or response.status_code != 200:
            self._marcar_incompleta(api_url)
            return resultados

        try:
            productos = response.json()
        except Exception as e:
            logger.error(f"Error decodificando JSON de {api_url}: {e}")
            self._marcar_incompleta(api_url)
            return resultados

        fichas = self._indexar_fichas(productos)

        for prod in productos:
            # WooCommerce devuelve el nombre con entidades HTML ("Inventors&#8217; Fair",
            # "R&amp;D's Secret Lair"); html.unescape cubre todas, no solo dos casos.
            nombre_crudo = html.unescape(prod.get('name', ''))
            nombre_producto = self._limpiar_nombre(nombre_crudo)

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

            # Separar Edición de otros atributos para estructurar el nombre. La
            # edición sale de `_edicion_de`, la misma que se usa con la ficha:
            # antes este bucle se quedaba con el último término y la ficha con
            # el primero, y una edición partida en dos salía distinta por cada lado.
            edicion_api = self._edicion_de(prod)
            otros_atributos = [
                term.get('name', '')
                for attr in prod.get('attributes', [])
                if not self._es_atributo_edicion(attr.get('name', ''))
                for term in attr.get('terms', [])
            ]
            # Sin atributos (huntercardtcg) el acabado, el idioma y el número vienen en el título.
            # Con atributos, lo recortado del nombre igual va al título: un "(Foil)" que los
            # atributos no declaran se leería Normal y se compararía contra otro benchmark.
            if not prod.get('attributes'):
                detalle = self._detalle_del_titulo(nombre_crudo, nombre_producto)
                if detalle:
                    otros_atributos = [detalle]
            else:
                recortado = self._variantes_recortadas(nombre_crudo, nombre_producto)
                if recortado:
                    otros_atributos.insert(0, recortado)

            # En cardnexus el hijo comprable no tiene página pública ni edición:
            # ambas salen de su ficha. Sin ficha en la respuesta queda el
            # permalink propio, que en las demás tiendas es el correcto.
            ficha = self._ficha_de(prod, fichas)
            permalink = prod.get('permalink')
            if ficha is not None:
                permalink = ficha.get('permalink') or permalink
                edicion_api = edicion_api or self._edicion_de(ficha)
            # La categoría es el último recurso (huntercardtcg no publica atributos): nunca
            # tapa la edición de la ficha de cardnexus.
            edicion_api = edicion_api or self._edicion_por_categoria(prod)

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
