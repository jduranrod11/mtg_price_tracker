import asyncio
import httpx
import json
import re
import time
import urllib.parse
from typing import Dict, List, Optional

from bs4 import BeautifulSoup

from src.extractors.base import BaseExtractor
from src.utils.logger import get_logger
from src.utils.tokens import consulta_token, es_token

logger = get_logger(__name__)

# Jumpseller no expone una API JSON pública de storefront: `/api/products` exige
# credenciales de administrador (403) y no existe `/products.json`. La búsqueda
# `/search?q=` sí devuelve el catálogo renderizado, con nombre, precio, SKU y
# estado de stock en cada bloque de producto, así que esa es la fuente.
_PRECIO = re.compile(r"\d[\d.]*")

# SKU de magic4ever: "M-C19-0221" -> edición C19. gamequest trae la edición en el
# propio título, así que este patrón solo aplica cuando el título no la declara.
# El número admite sufijos de tratamiento: "M-40K-0249★", "M-STX-0246PP" (promo
# pack), "M-DTK-0001TL" (The List), "M-BFZ-0087PR" (prerelease).
_SKU_EDICION = re.compile(r"^[A-Z]+-([A-Z0-9]{2,6})-\d+\S*$", re.IGNORECASE)

_SEPARADOR_ATRIBUTOS = re.compile(r"\s*\|\s*")
_TRATAMIENTO = re.compile(r"\s*\(([^)]*)\)\s*$")

# Las tiendas escriben el idioma en español; `parsear_atributos_carta` lo detecta
# por la palabra completa, nunca por el código de dos letras.
_IDIOMAS = {
    "ingles": "Inglés", "inglés": "Inglés", "english": "Inglés", "en": "Inglés",
    "espanol": "Español", "español": "Español", "spanish": "Español", "es": "Español",
    "japones": "Japonés", "japonés": "Japonés", "japanese": "Japonés", "jp": "Japonés",
    "chino": "Chinese", "chinese": "Chinese",
}

# Escala de condición de las tiendas -> los códigos que usa `src/utils/parsers.py`.
# EX (Excellent) equivale a LP y VG (Very Good) a MP en la nomenclatura del proyecto.
_ESTADOS = {
    "m": "NM", "nm": "NM", "mint": "NM", "near mint": "NM",
    "ex": "LP", "sp": "LP", "lp": "LP", "excellent": "LP", "lightly played": "LP",
    "vg": "MP", "gd": "MP", "mp": "MP", "good": "MP", "moderately played": "MP",
    "pl": "HP", "hp": "HP", "heavily played": "HP", "poor": "DM", "po": "DM", "dm": "DM",
}

_SIN_STOCK = ("agotado", "sin stock", "no disponible")

# Palabras que se sacan de la consulta. El buscador de Jumpseller tarda en
# proporción a cuántos productos calzan con cada palabra, y estas calzan con casi
# todo el catálogo. Medido en magic4ever el 2026-10-02 (`x-runtime` del servidor):
# "in" 33 s (33.016 productos), "of" 11 s, "the" 10 s, "to" 9 s, "on" 6 s, "a" 5 s,
# "and" 4 s, contra 0,7 s de "Opal". "Sign in Blood" tardaba 32 s y "Sign Blood"
# 0,7 s, con las mismas coincidencias arriba: como la búsqueda hace OR entre
# palabras, quitar una que está en todos lados no pierde nada y sí ordena mejor.
_PALABRAS_VACIAS = frozenset({
    "a", "an", "the", "of", "in", "and", "to", "on", "for", "from", "with", "at", "by", "into",
})

# Valores de la opción "Acabado" en la ficha de magic4ever.
_ACABADOS_FICHA = {"foil": "Foil", "no foil": "No Foil", "non foil": "No Foil", "non-foil": "No Foil"}


class JumpsellerExtractor(BaseExtractor):
    """
    Extractor para tiendas Jumpseller (magic4ever.cl, gamequest.cl, cartaslafortaleza.cl).

    A diferencia de Shopify o WooCommerce, acá no hay JSON: se parsea el HTML de
    `/search?q=`. Sigue siendo asíncrono con httpx (CLAUDE.md #3) — nada de
    navegadores headless.

    El buscador de Jumpseller hace OR entre las palabras de la consulta, así que
    "Sol Ring" devuelve 120+ páginas de cualquier cosa con "sol" o "ring". Los
    resultados vienen ordenados por relevancia y las coincidencias exactas se
    agrupan al principio, de modo que solo pasamos a la página siguiente si el
    grupo de coincidencias llega hasta la cola de la actual (`COLA_PARA_SEGUIR`).
    """

    RESULTADOS_POR_PAGINA = 40
    MAX_PAGINAS = 4

    # Se pide la página siguiente solo si hubo una coincidencia entre los últimos
    # `COLA_PARA_SEGUIR` bloques: ahí el grupo podría seguir de largo. Antes
    # bastaba con cualquier coincidencia, y medido el 2026-10-02 sobre las 157
    # cartas de la wishlist (con las consultas viejas y las nuevas) eso pedía 76
    # páginas extra en magic4ever y 15 en gamequest sin que NINGUNA trajera una
    # coincidencia. Las coincidencias no son siempre contiguas —"Spirit Token"
    # las tiene salteadas hasta la posición 24 de 40—, por eso se mira una cola
    # y no solo el último bloque. La más tardía vista fue la 24: 10 deja margen.
    COLA_PARA_SEGUIR = 10

    # Jumpseller limita por **ventanas de aproximadamente un minuto**: en el log
    # los 429 aparecen en racimos separados ~60 s (10:57:38, 10:58:41, 10:59:37,
    # 11:00:42, 11:01:47...). Contra eso el backoff por defecto —hasta 4 s— nunca
    # alcanzaba a que la ventana venciera, así que los tres intentos se gastaban
    # dentro del mismo bloqueo y la búsqueda se perdía: 10 y 11 búsquedas caídas
    # en las dos últimas corridas completas. Con estos valores las esperas son
    # 4, 8, 16 y 32 s, o sea 60 s acumulados, que sí cubren la ventana.
    MAX_REINTENTOS = 5
    BACKOFF_BASE = 4.0
    BACKOFF_MAX = 45.0

    # Separación mínima entre dos peticiones cualesquiera a la plataforma, sea
    # de la tienda que sea. El límite es de Jumpseller y no de cada sitio (ver
    # `_al_bloquearse`), así que el `delay` por tienda no alcanza: cada tienda
    # nueva sumaba su propio ritmo al total. Medido el 2026-10-06 con las dos de
    # entonces sobre 40 cartas: 0,39 peticiones/s en total (24-29 por minuto) y
    # 16 respuestas 429, o sea que ya estaban en el borde. Con este tope la
    # plataforma recibe lo mismo que antes aunque se agreguen tiendas; lo que
    # crece es lo que tarda el motor, no la carga. Las peticiones se reparten
    # por orden de llegada, así que ninguna tienda acapara el cupo.
    INTERVALO_PLATAFORMA = 2.5

    def __init__(self, delay_entre_peticiones: float = 2.0):
        # Pausa y turno compartidos por TODAS las tiendas Jumpseller de esta
        # instancia (el pipeline crea una sola por motor y le pasa sus URLs).
        self._pausa_hasta = 0.0
        self._proximo_turno = 0.0
        self._cerrojo = asyncio.Lock()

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

    # ---------- Ritmo compartido entre las tiendas de la plataforma ----------

    async def _antes_de_pedir(self, url: str) -> None:
        """Respeta la pausa que haya dejado un bloqueo y el ritmo de la plataforma.

        Cada petición reserva el siguiente hueco libre, separado del anterior por
        `INTERVALO_PLATAFORMA` y nunca antes de que venza la pausa de un bloqueo
        (un 429 de cualquier tienda frena a todas). Reservar en vez de esperar y
        volver a mirar hace que el orden sea el de llegada y que dos tiendas no
        tomen el mismo hueco.
        """
        async with self._cerrojo:
            ahora = time.monotonic()
            turno = max(ahora, self._proximo_turno, self._pausa_hasta)
            self._proximo_turno = turno + self.INTERVALO_PLATAFORMA

        espera = turno - ahora
        if espera > 0:
            logger.debug(f"Turno de la plataforma: {espera:.1f}s antes de pedir {url}")
            await asyncio.sleep(espera)

    async def _al_bloquearse(self, url: str, espera: float) -> None:
        """Un 429 en una tienda frena también a la otra.

        El límite es de la plataforma, no del sitio: en el log los 429 de
        gamequest y magic4ever caen juntos (13 de 23 a menos de 10 s uno del
        otro, y los racimos grandes son mitad y mitad), cosa que dos servidores
        independientes no harían por casualidad. Mientras una tienda espera, la
        otra seguía pidiendo y sostenía el bloqueo de las dos.

        No es un cerrojo permanente: fuera de un bloqueo ambas siguen corriendo
        en paralelo al ritmo de siempre.
        """
        async with self._cerrojo:
            self._pausa_hasta = max(self._pausa_hasta, time.monotonic() + espera)

    # ---------- Parseo del HTML ----------

    @staticmethod
    def _parsear_precio(texto: str) -> Optional[float]:
        """"$2.000" -> 2000.0. En CLP el punto es separador de miles, no decimal.

        No se usa `_normalizar_precio_clp`: Jumpseller publica el precio ya
        formateado en pesos, y la heurística de centésimas lo dividiría por 100.
        """
        match = _PRECIO.search(texto or "")
        if not match:
            return None
        try:
            return float(match.group(0).replace(".", ""))
        except ValueError:
            return None

    @classmethod
    def _extraer_bloques(cls, html: str) -> List[Dict]:
        """Convierte cada bloque de producto del listado en un dict plano."""
        sopa = BeautifulSoup(html, "html.parser")
        bloques = []

        for articulo in sopa.select("article"):
            nombre_el = articulo.select_one(".product-block__name")
            if not nombre_el:
                continue

            # Con variantes, el bloque muestra "desde $450 / hasta $550": nos
            # quedamos con el primer precio real (el mínimo), que es el que
            # alimenta la comparación de mejor precio local.
            precios = [
                p.get_text(strip=True)
                for p in articulo.select(".product-block__price")
                if "product-block__price--text" not in (p.get("class") or [])
            ]
            estado_el = articulo.select_one(".product-block__label--status")
            sku_el = articulo.select_one(".product-block__sku")

            enlace = articulo.select_one('a[href]')

            bloques.append({
                "titulo": nombre_el.get_text(strip=True),
                "href": enlace.get("href") if enlace else None,
                "precio": cls._parsear_precio(precios[0]) if precios else None,
                "sku": sku_el.get_text(strip=True) if sku_el else "",
                "etiqueta_estado": estado_el.get_text(strip=True) if estado_el else "",
            })

        return bloques

    @classmethod
    def _descomponer_titulo(cls, titulo: str, sku: str) -> Dict[str, str]:
        """Separa el título de la tienda en los campos que espera el pipeline.

        gamequest: "Sol Ring (Borderless foil) | Inglés | NM | PIP"
        magic4ever: "Sol Ring" + SKU "M-C19-0221"
        """
        segmentos = [s.strip() for s in _SEPARADOR_ATRIBUTOS.split(titulo) if s.strip()]
        nombre_bruto = segmentos[0] if segmentos else titulo.strip()

        idioma, estado, edicion = "Inglés", "NM", ""
        # Si el título no declara idioma ni estado, los de arriba son un
        # supuesto: la ficha del producto es la que sabe (ver `_fetch_single_card`).
        atributos_declarados = len(segmentos) > 1
        for segmento in segmentos[1:]:
            clave = segmento.lower()
            if clave in _IDIOMAS:
                idioma = _IDIOMAS[clave]
            elif clave in _ESTADOS:
                estado = _ESTADOS[clave]
            elif not edicion:
                edicion = segmento  # El código de expansión ("PIP", "40K")

        if not edicion:
            match_sku = _SKU_EDICION.match(sku or "")
            if match_sku:
                edicion = match_sku.group(1).upper()

        # El tratamiento va entre paréntesis al final del nombre y no forma parte
        # de él: "Sol Ring (Borderless foil)" es igualmente la carta "Sol Ring".
        tratamiento = ""
        match_tratamiento = _TRATAMIENTO.search(nombre_bruto)
        if match_tratamiento:
            tratamiento = match_tratamiento.group(1).strip()
            nombre_bruto = nombre_bruto[:match_tratamiento.start()].strip()

        contexto = f"{tratamiento} {titulo}".lower()
        es_foil = "foil" in contexto and not re.search(r"non[\s-]*foil|no foil", contexto)

        # "Borderless foil" -> "Borderless": el acabado se informa aparte.
        variante = re.sub(r"\bnon[\s-]*foil\b|\bfoil\b", "", tratamiento, flags=re.IGNORECASE).strip()

        return {
            "nombre": nombre_bruto,
            "idioma": idioma,
            "estado": estado,
            "edicion": edicion,
            "acabado": "Foil" if es_foil else "No Foil",
            "variante": variante,
            "atributos_declarados": atributos_declarados,
        }

    # ---------- Variantes de la ficha (magic4ever) ----------

    @staticmethod
    def _extraer_variantes(html: str) -> List[Dict]:
        """Las variantes de un producto, desde el JSON que la ficha trae embebido.

        magic4ever publica cada carta como UN producto con variantes por
        Lenguaje / Acabado / Condición, cada una con su precio y su stock, en
        `<script type="application/json" class="product-json">`. El listado
        solo muestra el mínimo ("desde $60.000") y el título no dice de qué
        variante es: así "Rhystic Study" se cargaba como Inglés NM a $60.000
        cuando esa era la copia en español MP, y la inglesa LP valía $67.500.

        Una variante con `stock: 0` sigue diciendo `status: available` —la
        etiqueta "Agotado" del listado es del producto entero—, así que el
        stock se mira acá, variante por variante. gamequest no usa variantes
        (la lista viene vacía) y sigue por el listado.
        """
        sopa = BeautifulSoup(html, "html.parser")
        script = sopa.select_one("script.product-json")
        if script is None:
            return []
        try:
            datos = json.loads(script.get_text())
        except json.JSONDecodeError as e:
            logger.warning(f"No se pudo leer el JSON de variantes de la ficha: {e}")
            return []

        variantes = []
        for entrada in datos or []:
            variante = entrada.get("variant") or {}
            try:
                precio = float(entrada.get("price") or variante.get("price") or 0)
            except (TypeError, ValueError):
                precio = 0.0
            stock = variante.get("stock")
            variantes.append({
                "precio": precio,
                "stock": int(stock) if stock is not None else None,
                "ilimitado": bool(variante.get("stock_unlimited")),
                "disponible": entrada.get("status") == "available",
                "sku": variante.get("sku") or "",
                "valores": [
                    (v.get("value") or {}).get("name", "") for v in entrada.get("values") or []
                ],
            })
        return variantes

    @staticmethod
    def _aplicar_variante(info: Dict[str, str], variante: Dict) -> Dict[str, str]:
        """El `info` del título con el idioma, estado y acabado que declara la variante.

        Los valores vienen sin orden fijo (["MP", "Español", "No Foil"] o
        ["Inglés", "No Foil", "LP"]), así que se reconocen por su texto y no por
        posición. Lo que la variante no declara se hereda del título.
        """
        resultado = dict(info)
        for valor in variante["valores"]:
            clave = valor.strip().lower()
            if clave in _IDIOMAS:
                resultado["idioma"] = _IDIOMAS[clave]
            elif clave in _ESTADOS:
                resultado["estado"] = _ESTADOS[clave]
            elif clave in _ACABADOS_FICHA:
                resultado["acabado"] = _ACABADOS_FICHA[clave]
        return resultado

    @staticmethod
    def _variante_en_stock(variante: Dict) -> bool:
        return variante["disponible"] and (variante["ilimitado"] or (variante["stock"] or 0) > 0)

    @staticmethod
    def _armar_titulo(info: Dict[str, str]) -> str:
        """Título en el formato canónico que consume `parsear_atributos_carta`."""
        titulo = f"{info['nombre']} [{info['edicion']}]" if info['edicion'] else info['nombre']
        titulo += f" - {info['idioma']} {info['estado']} {info['acabado']}"
        if info['variante']:
            titulo += f" {info['variante']}"
        return titulo

    # ---------- Extracción ----------

    async def _variantes_de_ficha(self, client: httpx.AsyncClient, url_ficha: str) -> List[Dict]:
        """Baja la ficha del producto y devuelve sus variantes ([] si no tiene o falló)."""
        await asyncio.sleep(self.delay)  # Pausa de cortesía: es una petición más
        response = await self._get_with_retry(client, url_ficha)
        if not response:
            return []
        return self._extraer_variantes(response.text)

    @staticmethod
    def _consulta_busqueda(carta_nombre: str) -> str:
        """Lo que se manda a `/search?q=` para buscar la carta.

        Búsqueda Amplia (CLAUDE.md #6): la raíz del nombre evita que el apóstrofe
        o la coma rompan el buscador interno. Un token se busca pelado ("Bird", no
        "Bird Token"): "token" solo agrega páginas de ruido y magic4ever además los
        publica sin esa palabra. Y sin palabras vacías (`_PALABRAS_VACIAS`), que
        son lo que hacía lenta la búsqueda; si el nombre no tiene otra cosa, se
        conserva tal cual.
        """
        nombre_busqueda = consulta_token(carta_nombre) if es_token(carta_nombre) else carta_nombre
        raiz = re.split(r"[',\/]", nombre_busqueda)[0].strip() or nombre_busqueda
        palabras = [p for p in raiz.split() if p.lower() not in _PALABRAS_VACIAS]
        return " ".join(palabras) or raiz

    async def _fetch_single_card(self, client: httpx.AsyncClient, tienda_url: str, carta_nombre: str) -> List[Dict]:
        raiz = self._consulta_busqueda(carta_nombre)
        base = tienda_url.rstrip('/')
        resultados: List[Dict] = []

        for pagina in range(1, self.MAX_PAGINAS + 1):
            url = f"{base}/search?q={urllib.parse.quote(raiz)}&page={pagina}"

            if pagina > 1:
                await asyncio.sleep(self.delay)  # Pausa de cortesía entre páginas

            response = await self._get_with_retry(client, url)
            if not response:
                break

            bloques = self._extraer_bloques(response.text)
            if not bloques:
                break

            ultima_coincidencia = -1
            for posicion, bloque in enumerate(bloques):
                info = self._descomponer_titulo(bloque['titulo'], bloque['sku'])

                # Filtro estricto local: igualdad exacta contra el nombre de la carta.
                if not self._nombre_coincide(carta_nombre, info['nombre']):
                    continue

                ultima_coincidencia = posicion

                if any(marca in bloque['etiqueta_estado'].lower() for marca in _SIN_STOCK):
                    continue

                url_oferta = self._url_absoluta(tienda_url, bloque.get('href'))

                # Título sin atributos (magic4ever): el idioma, el estado, el
                # precio y el stock reales están en las variantes de la ficha.
                # Cuesta una petición más por producto que calza, con su pausa.
                if not info['atributos_declarados'] and url_oferta:
                    variantes = await self._variantes_de_ficha(client, url_oferta)
                    if variantes:
                        for variante in variantes:
                            if not self._variante_en_stock(variante) or variante['precio'] <= 0:
                                continue
                            resultados.append(
                                self._construir_resultado(
                                    tienda_url, carta_nombre,
                                    self._armar_titulo(self._aplicar_variante(info, variante)),
                                    variante['precio'],
                                    stock=None if variante['ilimitado'] else variante['stock'],
                                    url_oferta=url_oferta,
                                )
                            )
                        continue

                if not bloque['precio'] or bloque['precio'] <= 0:
                    logger.debug(f"Sin precio publicado: '{bloque['titulo']}' en {base}")
                    continue

                resultados.append(
                    self._construir_resultado(
                        tienda_url, carta_nombre, self._armar_titulo(info), bloque['precio'],
                        # El listado no publica cantidades, solo la etiqueta de
                        # "agotado" que ya se filtró más arriba.
                        url_oferta=url_oferta,
                    )
                )

            if len(bloques) < self.RESULTADOS_POR_PAGINA:
                break  # Última página del listado

            # Los resultados vienen por relevancia: si las coincidencias se
            # acabaron antes de la cola de esta página, la siguiente no trae más.
            if ultima_coincidencia < len(bloques) - self.COLA_PARA_SEGUIR:
                break

        return resultados
