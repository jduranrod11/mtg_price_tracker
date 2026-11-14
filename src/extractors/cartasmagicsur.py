import asyncio
import httpx
import json
import urllib.parse
from typing import Dict, List, Optional

from bs4 import BeautifulSoup

from src.extractors.base import BaseExtractor
from src.utils.logger import get_logger

logger = get_logger(__name__)

# Next.js serializa los datos de la página (RSC) en scripts `self.__next_f.push([1, "..."])`;
# concatenados, esos strings son el flujo donde viven las impresiones del listado.
_PREFIJO_RSC = "self.__next_f.push("

# La página parte las impresiones en dos listas: las 12 que dibuja de entrada y las
# que difiere al cliente. Las dos son resultados de la búsqueda.
_LISTAS_IMPRESIONES = ("initialCards", "deferredCards")

# Lo que la página dibuja cuando la búsqueda no trae nada con stock. Distingue
# "no hay resultados" de "cambió el formato y ya no se encuentra el payload".
_MARCA_SIN_RESULTADOS = "emptyState"

# El parser del pipeline reconoce el idioma por la palabra, nunca por el código.
# La tienda escribe el español como `SP` en los datos (y `ES` en el badge de la tarjeta).
_IDIOMAS = {"EN": "Inglés", "SP": "Español", "ES": "Español", "JP": "Japonés", "PT": "Portugués",
            "IT": "Italiano", "FR": "Francés", "DE": "Alemán", "RU": "Ruso", "KO": "Coreano", "CN": "Chino"}

# Escala de condición de la tienda -> la del proyecto (ver `src/utils/parsers.py`).
_ESTADOS = {"NM": "NM", "EX": "LP", "LP": "LP", "SP": "LP", "VG": "MP", "GD": "MP",
            "MP": "MP", "HP": "HP", "PL": "HP", "DM": "DM", "PO": "DM"}


class CartasMagicsurExtractor(BaseExtractor):
    """
    Extractor para cartasmagicsur.cl (Next.js sobre Vercel, backend Supabase).

    La ficha `/carta/{set}-{n}-{slug}` no sirve: renderiza en el servidor solo las
    recomendaciones del pie, y el precio del producto principal lo pide el navegador
    después. Los precios sí viven en el Supabase de la tienda, pero su `robots.txt`
    declara `Disallow: /api/` y el cliente nunca consulta las cartas desde ahí, así
    que llegar a esa vía exigiría enumerar su esquema: fuera de lo que hace este
    proyecto.

    Lo que sí es público, permitido y server-side es el listado `/catalogo?q=`, que
    filtra por subcadena sobre el nombre de la carta. Se lee de los **datos** que la
    página trae serializados (RSC), no de la tarjeta dibujada, por dos motivos medidos
    el 2026-09-25:

    * Cada impresión es un producto con **variantes** (idioma × condición), cada una
      con su precio y su stock. La tarjeta muestra "desde $X" —el mínimo de TODAS las
      variantes, agotadas incluidas— junto al badge de la variante que se agregaría al
      carrito, que es otra. `Mystic Remora (ICE)` se cargaba como EN/LP a $6.900
      cuando ese precio era el de la española MP con stock 0; la inglesa LP disponible
      costaba $10.490.
    * Cada página trae **30** impresiones pero dibuja solo 12; las otras 18 van en
      `deferredCards`. Leyendo las tarjetas se perdían las posiciones 13-30 de cada
      página (con "Tutor", el `Vampiric Tutor (J18)` foil).

    Ojo con el atajo que no funciona: recorrer `/catalogo?page=N` sin `q` parece
    traer el catálogo completo (termina cerca de la página 101), pero está truncado
    y omite cartas que sí tienen stock — `Solemn Simulacrum (TSR)`, `Skullclamp (FIC)`
    y `Feign Death (AFR)` aparecen en el buscador y no en ese recorrido. Hay que
    consultar carta por carta.
    """

    IMPRESIONES_POR_PAGINA = 30
    MAX_PAGINAS = 10  # ~300 impresiones por carta; los nombres raíz cortos paginan

    def __init__(self, delay_entre_peticiones: float = 2.0):
        super().__init__(
            delay_entre_peticiones=delay_entre_peticiones,
            headers={
                'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
                'sec-fetch-dest': 'document',
                'sec-fetch-mode': 'navigate',
                'sec-fetch-site': 'same-origin',
                'Upgrade-Insecure-Requests': '1',
            },
        )

    # ---------- Parseo del listado ----------

    @staticmethod
    def _flujo_rsc(html: str) -> str:
        """Reconstruye el flujo RSC concatenando los strings de `self.__next_f.push`."""
        sopa = BeautifulSoup(html, "html.parser")
        trozos = []
        for script in sopa.find_all("script"):
            texto = (script.string or "").strip()
            if not texto.startswith(_PREFIJO_RSC) or not texto.endswith(")"):
                continue
            try:
                entrada = json.loads(texto[len(_PREFIJO_RSC):-1])
            except json.JSONDecodeError:
                continue
            # [1, "..."] es un trozo del flujo; [0], [2] y [3] son arranque y binarios.
            if len(entrada) > 1 and entrada[0] == 1 and isinstance(entrada[1], str):
                trozos.append(entrada[1])
        return "".join(trozos)

    @classmethod
    def _extraer_impresiones(cls, html: str) -> Optional[List[Dict]]:
        """Impresiones de la página tal como las serializa la tienda.

        Devuelve `[]` si la página declara que no hay resultados y `None` si no se
        encuentran los datos: eso es un cambio de formato, no una búsqueda vacía.
        """
        flujo = cls._flujo_rsc(html)
        decodificador = json.JSONDecoder()
        impresiones: List[Dict] = []
        encontrada = False

        for clave in _LISTAS_IMPRESIONES:
            marca = f'"{clave}":'
            inicio = flujo.find(marca)
            if inicio < 0:
                continue
            try:
                lista, _ = decodificador.raw_decode(flujo, inicio + len(marca))
            except json.JSONDecodeError:
                continue
            if isinstance(lista, list):
                encontrada = True
                impresiones.extend(i for i in lista if isinstance(i, dict))

        if encontrada:
            return impresiones
        return [] if _MARCA_SIN_RESULTADOS in html else None

    @staticmethod
    def _ofertas_de(impresion: Dict) -> List[Dict]:
        """Una oferta por variante con stock de la impresión.

        El `price_from` de la impresión no se usa nunca: es el mínimo de todas las
        variantes, incluidas las agotadas, y no es el precio de ninguna en particular.
        """
        nombre = (impresion.get("card_name") or "").strip()
        edicion = (impresion.get("set_code") or "").strip()
        finish = impresion.get("finish") or "Non-Foil"
        slug = impresion.get("slug")
        if not nombre or not edicion:
            return []

        ofertas = []
        for variante in impresion.get("conditions") or []:
            stock = variante.get("stock")
            precio = variante.get("price_clp")
            if not isinstance(stock, int) or stock <= 0 or not precio or precio <= 0:
                continue

            idioma = _IDIOMAS.get(variante.get("language"))
            estado = _ESTADOS.get(variante.get("condition"))
            if not idioma or not estado:
                # Un código desconocido no se asume: caer a EN/NM cargaría una copia
                # en otro idioma o más gastada como si fuera la que se busca.
                logger.debug(f"Variante con códigos desconocidos en '{nombre} ({edicion})': {variante}")
                continue

            ofertas.append({
                "href": f"/carta/{slug}?finish={urllib.parse.quote(finish)}" if slug else None,
                "nombre": nombre,
                "edicion": edicion,
                "acabado": "No Foil" if finish == "Non-Foil" else "Foil",
                "idioma": idioma,
                "estado": estado,
                "precio": float(precio),
                "stock": stock,
            })
        return ofertas

    @staticmethod
    def _armar_titulo(producto: Dict) -> str:
        """Formato canónico que consume `parsear_atributos_carta`."""
        return (
            f"{producto['nombre']} [{producto['edicion']}] - "
            f"{producto['idioma']} {producto['estado']} {producto['acabado']}"
        )

    # ---------- Extracción ----------

    async def _fetch_single_card(self, client: httpx.AsyncClient, tienda_url: str, carta_nombre: str) -> List[Dict]:
        # Excepción medida a la Búsqueda Amplia (CLAUDE.md #6): este buscador filtra
        # por subcadena y SÍ tolera el apóstrofe y la coma, así que se consulta el
        # nombre completo. Medido el 2026-09-25 sobre 20 cartas en stock (`Gaea's
        # Cradle`, `Akroma's Will`, `Teferi, Hero of Dominaria`...): el nombre completo
        # las trajo todas, y la raíz no encontró ninguna que él no trajera. La raíz
        # solo sumaba ruido: "Wizard" (de `Wizard's Staff`) llenaba las 10 páginas del
        # tope sin traer la carta. Ojo: el apóstrofe NO se cambia por espacio como en
        # el marketplace; acá `Gaea s Cradle` devuelve cero.
        # Solo la primera cara: calza por subcadena con `Cara A // Cara B` y con la
        # cara suelta, se publique como se publique la carta doble.
        consulta = carta_nombre.split("//")[0].strip() or carta_nombre
        base = tienda_url.rstrip('/')
        resultados: List[Dict] = []

        for pagina in range(1, self.MAX_PAGINAS + 1):
            if pagina > 1:
                await asyncio.sleep(self.delay)  # Pausa de cortesía entre páginas

            url = f"{base}/catalogo?q={urllib.parse.quote(consulta)}&page={pagina}"
            response = await self._get_with_retry(client, url)
            if not response:
                break

            impresiones = self._extraer_impresiones(response.text)
            if impresiones is None:
                # Cuenta para el cortacircuitos (ver `BaseExtractor._formato_no_reconocido`).
                self._formato_no_reconocido(url, f"los datos del listado de '{carta_nombre}'")
                break
            self._formato_reconocido(url)
            if not impresiones:
                break

            for impresion in impresiones:
                # Filtro estricto local: igualdad exacta contra el nombre de la carta.
                nombre = impresion.get("card_name") or ""
                if not self._nombre_coincide(carta_nombre, nombre):
                    logger.debug(f"Descartado por filtro estricto: '{nombre}' no es '{carta_nombre}'")
                    continue

                for oferta in self._ofertas_de(impresion):
                    resultados.append(
                        self._construir_resultado(
                            tienda_url, carta_nombre, self._armar_titulo(oferta), oferta['precio'],
                            stock=oferta['stock'],
                            url_oferta=self._url_absoluta(tienda_url, oferta.get('href')),
                        )
                    )

            # El listado no viene ordenado por relevancia, así que se recorren todas
            # las páginas de la raíz: cortar antes se comería impresiones válidas.
            if len(impresiones) < self.IMPRESIONES_POR_PAGINA:
                break
        else:
            logger.warning(
                f"'{consulta}' alcanzó el tope de {self.MAX_PAGINAS} páginas en {base}: "
                f"puede haber impresiones sin revisar."
            )

        return resultados
