import asyncio
import httpx
import re
import unicodedata
import urllib.parse
from typing import Dict, List, Optional

from bs4 import BeautifulSoup

from src.extractors.base import BaseExtractor
from src.utils.logger import get_logger
from src.utils.tokens import consulta_token, es_token

logger = get_logger(__name__)

# El detalle de la impresión también viaja en el slug de la ficha:
# "/campimana/akroma-s-memorial-m13-200-ja-nm"  -> M13 #200
# "/mana-surge/urza-s-tower-2xm-331-en-nm-f"    -> 2XM #331 (el sufijo final es el acabado)
# Muchos vendedores publican sin ese detalle ("/nyangang/fire-ice").
_SLUG_DETALLE = re.compile(
    r"-(?P<edicion>[a-z0-9]{2,6})-(?P<numero>[0-9]+[a-z]?)-[a-z]{2,3}-(?:nm|ex|vg|g)(?:-[a-z]+)?$"
)

# La línea de impresión de la tarjeta: "PIP · 239", "Dominaria United · #9".
# Unos vendedores declaran el código y otros el nombre completo del set.
_CODIGO_EDICION = re.compile(r"^[A-Z0-9]{2,6}$")

# "1 unidad publicada", "12 unidades publicadas".
_UNIDADES = re.compile(r"(\d+)\s+unidad")

# Idioma de la tarjeta, en palabras -> la palabra que reconoce `parsear_atributos_carta`.
# Se compara sin acentos y en minúsculas.
_IDIOMAS = {
    "ingles": "Inglés", "espanol": "Español", "japones": "Japonés", "portugues": "Portugués",
    "italiano": "Italiano", "frances": "Francés", "aleman": "Alemán", "ruso": "Ruso",
    "coreano": "Coreano", "chino": "Chino", "chino simplificado": "Chino",
    "chino tradicional": "Chino",
}

# Escala del marketplace (NM/EX/VG/G) -> la del proyecto. EX (Excellent) equivale
# a LP y VG (Very Good)/G (Good) a MP, mismo criterio que Jumpseller y cartasmagicsur.
_ESTADOS = {"NM": "NM", "EX": "LP", "VG": "MP", "G": "MP"}

_ACABADOS = {"Normal": "No Foil", "Foil": "Foil", "Foil Etched": "Foil Etched"}


def _sin_acentos(texto: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFKD", texto) if not unicodedata.combining(c)
    ).lower().strip()


class ScryMarketplaceExtractor(BaseExtractor):
    """
    Extractor para marketplace.scry.cl.

    Es un marketplace, no una tienda: agrega el stock de decenas de vendedores
    chilenos bajo un mismo dominio. Cada tarjeta del resultado es la oferta de un
    vendedor, y todas se cargan contra la misma fila de `dim_tiendas` (el esquema
    de `fact_precios` no tiene dónde guardar el vendedor: la analítica lo saca de
    la URL de la oferta, `vendedor_de_url`).

    **Formato desde el 2026-09-18.** Antes era una tabla `#edhTable` de hasta 200
    filas sin paginación; el sitio la cambió por tarjetas `article.scry-search-listing`
    y el extractor quedó devolviendo cero ofertas, sin un solo error en el log, por
    una semana. Medido el 2026-09-25:

    * Cada tarjeta trae nombre, impresión ("PIP · 239" o "Dominaria United · #9"),
      detalle ("NM · Normal · Inglés"), vendedor, precio en CLP reales y
      "N unidad(es) publicada(s)". Todo server-side, sin XHR que imitar.
    * **Pagina de a 30** con `&pagina=N`; el tope de 200 filas ya no existe.
    * **Una búsqueda sin resultados responde 404** (con la página completa), que
      `_get_with_retry` trata como respuesta sin reintentos.
    * Si la página llega sin tarjetas y sin el contador "publicaciones en esta
      página", el formato volvió a cambiar: se registra un WARNING en vez de
      volver a caer a cero en silencio.

    Límites del buscador que condicionan la consulta (`_consulta_busqueda`):

    1. **El apóstrofe devuelve cero** (`Akroma's Memorial` -> 0), igual que antes.
       Cambiado por espacio **sí** funciona y calza con las dos escrituras de los
       vendedores: `Akroma s Memorial` trae tanto `Akroma's Memorial` como
       `Akroma S Memorial`. Es además la consulta más específica: sobre 10 cartas
       con apóstrofe encontró todo lo que encontraba el segmento más largo (la
       estrategia anterior), en una página cada una, mientras que el segmento
       "Champion" (de `Champion's Helm`) pasaba 10 páginas sin llegar a la carta.
    2. **La palabra "Token" devuelve cero**: los vendedores publican el token
       pelado, así que se consulta sin ella (`consulta_token`).

    El buscador filtra por **subcadena en cualquier posición** y también sobre los
    nombres traducidos ("Akroma, ángel de furia"), así que el descarte estricto
    local no es opcional.
    """

    POR_PAGINA = 30
    MAX_PAGINAS = 10  # 300 ofertas por carta; "Sol Ring", de las más publicadas, son 52

    # El contador de la página; su ausencia sin tarjetas es un cambio de formato.
    MARCA_LISTADO = "publicaciones en esta página"

    def __init__(self, delay_entre_peticiones: float = 2.0):
        super().__init__(
            delay_entre_peticiones=delay_entre_peticiones,
            # Pedimos HTML, no JSON: los sec-fetch-* deben describir una navegación
            # real o la firma queda incoherente con el User-Agent (CLAUDE.md #4).
            headers={
                'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
                'sec-fetch-dest': 'document',
                'sec-fetch-mode': 'navigate',
                'sec-fetch-site': 'none',
                'Upgrade-Insecure-Requests': '1',
            },
        )

    # ---------- Normalización y filtro ----------

    @staticmethod
    def _normalizar_nombre(texto: str) -> str:
        """Normalización de la base, más el apóstrofe convertido en espacio.

        Algunos vendedores publican el nombre con el apóstrofe reemplazado por un
        espacio ("Akroma S Memorial", de CAMPIMANA) mientras la mayoría lo conserva
        ("Akroma's Vengeance"). Sin este paso la primera forma no calzaría nunca y
        la carta desaparecería del seguimiento en silencio.

        Sigue siendo igualdad exacta, jamás subcadena: se sobreescribe solo el
        normalizador, así que `_nombre_coincide` —incluido su manejo de cartas
        dobles "Cara A // Cara B"— se hereda intacto.
        """
        normalizado = BaseExtractor._normalizar_nombre(texto).replace("'", " ")
        return re.sub(r"\s+", " ", normalizado).strip()

    @classmethod
    def _consulta_busqueda(cls, carta_nombre: str) -> str:
        """El nombre con el apóstrofe cambiado por espacio (ver el docstring de la clase).

        Un token se consulta pelado ("Bird"): con la palabra "Token" el buscador
        devuelve cero filas, porque los vendedores lo publican sin ella.
        """
        if es_token(carta_nombre):
            carta_nombre = consulta_token(carta_nombre)
        return re.sub(r"\s+", " ", carta_nombre.replace("’", " ").replace("'", " ")).strip()

    # ---------- Parseo del HTML ----------

    @staticmethod
    def _edicion_del_slug(href: str) -> str:
        """Saca el código de expansión del slug de la ficha, o "" si no lo declara."""
        slug = urllib.parse.urlparse(href or "").path.rstrip("/").rsplit("/", 1)[-1]
        slug = slug.split("#", 1)[0]
        match = _SLUG_DETALLE.search(slug)
        return match.group("edicion").upper() if match else ""

    @classmethod
    def _edicion(cls, impresion: str, href: str) -> str:
        """El código del set si alguien lo declara; si no, el nombre del set.

        Se prefiere el código porque el nombre completo lo lee también
        `parsear_atributos_carta` como parte del título, y un set con palabras
        que parecen atributos ensucia el parseo. Los dos sirven para la identidad
        de un token (`dim_token_impresion` guarda código y nombre).
        """
        declarada = (impresion or "").split("·", 1)[0].strip()
        if _CODIGO_EDICION.match(declarada):
            return declarada
        return cls._edicion_del_slug(href) or declarada

    @staticmethod
    def _parsear_entero(valor: Optional[str]) -> Optional[int]:
        """"$1.993 CLP" -> 1993. El marketplace publica CLP reales, nunca centésimas."""
        digitos = re.sub(r"[^\d]", "", valor or "")
        return int(digitos) if digitos else None

    @classmethod
    def _extraer_filas(cls, html: str) -> Optional[List[Dict]]:
        """Convierte las tarjetas del listado en ofertas planas.

        Devuelve `[]` si la página dice que no hay publicaciones y `None` si no se
        reconoce el listado: eso es un cambio de formato, no una búsqueda vacía.
        """
        sopa = BeautifulSoup(html, "html.parser")
        tarjetas = sopa.select("article.scry-search-listing")
        if not tarjetas:
            return [] if cls.MARCA_LISTADO in sopa.get_text(" ") else None

        ofertas = []
        for tarjeta in tarjetas:
            info = tarjeta.select_one(".scry-search-listing-info")
            compra = tarjeta.select_one(".scry-search-listing-purchase")
            titulo = info.select_one("h2 a") if info else None
            if not info or not compra or not titulo:
                continue

            detalle = info.select_one(".scry-search-listing-details")
            partes = [p.strip() for p in (detalle.get_text(" ", strip=True) if detalle else "").split("·")]
            estado, acabado, idioma = (partes + ["", "", ""])[:3]
            impresion = next(
                (p.get_text(" ", strip=True) for p in info.select("p") if p is not detalle), ""
            )
            vendedor = info.select_one(".scry-search-listing-store")
            precio = compra.select_one("strong")
            unidades = _UNIDADES.search(compra.get_text(" ", strip=True))
            href = titulo.get("href")

            ofertas.append({
                # La ficha del vendedor es la única forma de llegar a comprar, y
                # de su URL sale el vendedor (`vendedor_de_url`).
                "href": href,
                "nombre": titulo.get_text(" ", strip=True),
                "vendedor": vendedor.get_text(strip=True) if vendedor else "",
                "estado": estado,
                "acabado": acabado,
                "idioma": idioma,
                "stock": int(unidades.group(1)) if unidades else None,
                "precio": cls._parsear_entero(precio.get_text(" ", strip=True) if precio else None),
                "edicion": cls._edicion(impresion, href),
            })

        return ofertas

    @staticmethod
    def _armar_titulo(oferta: Dict) -> Optional[str]:
        """Título en el formato canónico que consume `parsear_atributos_carta`.

        None si el idioma o el estado no se reconocen: caer a EN/NM cargaría una
        copia en otro idioma o más gastada como si fuera la buscada.

        El vendedor queda deliberadamente fuera: incluirlo expondría el parseo de
        estado e idioma a las palabras del nombre de la tienda.
        """
        idioma = _IDIOMAS.get(_sin_acentos(oferta['idioma'] or ""))
        estado = _ESTADOS.get((oferta['estado'] or "").upper())
        if not idioma or not estado:
            return None
        titulo = f"{oferta['nombre']} [{oferta['edicion']}]" if oferta['edicion'] else oferta['nombre']
        acabado = _ACABADOS.get(oferta['acabado'], "Foil" if "foil" in (oferta['acabado'] or "").lower() else "No Foil")
        return f"{titulo} - {idioma} {estado} {acabado}"

    # ---------- Extracción ----------

    async def _fetch_single_card(self, client: httpx.AsyncClient, tienda_url: str, carta_nombre: str) -> List[Dict]:
        consulta = self._consulta_busqueda(carta_nombre)
        base = tienda_url.rstrip('/')
        ofertas: List[Dict] = []

        for pagina in range(1, self.MAX_PAGINAS + 1):
            if pagina > 1:
                await asyncio.sleep(self.delay)  # Pausa de cortesía entre páginas

            url = f"{base}/filtros?nombre_carta={urllib.parse.quote(consulta)}&pagina={pagina}"
            response = await self._get_with_retry(client, url)
            if not response:
                break  # Sin resultados (404) o fallo ya registrado por la base

            filas = self._extraer_filas(response.text)
            if filas is None:
                # Cuenta para el cortacircuitos: un formato nuevo se abandona con
                # el motivo a la vista en vez de quedar una semana en cero.
                self._formato_no_reconocido(url, f"el listado de '{carta_nombre}'")
                break
            self._formato_reconocido(url)

            ofertas.extend(filas)
            if len(filas) < self.POR_PAGINA:
                break
        else:
            logger.warning(
                f"'{consulta}' alcanzó el tope de {self.MAX_PAGINAS} páginas en {base}: "
                f"puede haber ofertas de '{carta_nombre}' sin revisar."
            )

        resultados: List[Dict] = []
        for oferta in ofertas:
            # Filtro estricto local: igualdad exacta, jamás subcadena. El buscador
            # matchea en cualquier posición, así que sin esto la consulta "Memorial"
            # cargaría "Tannuk, Memorial Ensign" como si fuera la carta buscada.
            if not self._nombre_coincide(carta_nombre, oferta['nombre']):
                logger.debug(f"Descartado por filtro estricto: '{oferta['nombre']}' no es '{carta_nombre}'")
                continue

            if not oferta['precio'] or oferta['precio'] <= 0:
                logger.debug(f"Sin precio publicado: '{oferta['nombre']}' en {base}")
                continue

            if oferta['stock'] is not None and oferta['stock'] <= 0:
                continue

            titulo = self._armar_titulo(oferta)
            if titulo is None:
                logger.debug(
                    f"Atributos no reconocidos en '{oferta['nombre']}' de {oferta['vendedor']}: "
                    f"{oferta['estado']}/{oferta['idioma']}"
                )
                continue

            logger.debug(
                f"Oferta de '{carta_nombre}' en {base}: {oferta['vendedor']} "
                f"${oferta['precio']} ({oferta['estado']}/{oferta['idioma']})"
            )
            resultados.append(
                self._construir_resultado(
                    tienda_url, carta_nombre, titulo, float(oferta['precio']),
                    stock=oferta['stock'],
                    url_oferta=self._url_absoluta(tienda_url, oferta['href']),
                )
            )

        return resultados
