import asyncio
import httpx
import random
import re
import time
import unicodedata
import urllib.parse
from abc import ABC, abstractmethod
from typing import List, Dict, Optional, Tuple
from src.utils.logger import get_logger
from src.utils.tokens import es_token, token_coincide

logger = get_logger(__name__)

_ESPACIOS = re.compile(r"\s+")

# Racha propia de las páginas que llegan bien (200) pero sin el formato esperado.
# Va aparte de la familia de cada petición porque esa la reinicia cualquier 200:
# con una sola racha, una tienda que cambió de diseño respondería "bien" a cada
# pedido y no se abandonaría nunca, devolviendo cero cartas en silencio.
FAMILIA_FORMATO = "formato"


class BaseExtractor(ABC):
    """
    Clase base abstracta para extractores de precios.

    Centraliza los reintentos con Exponential Backoff, la normalización
    de resultados y el patrón de concurrencia "tiendas en paralelo /
    cartas en serie" exigido por CLAUDE.md (Arquitectura de Extractores,
    puntos 2 y 3). Cada tienda solo debe implementar `_fetch_single_card`
    con su propia estrategia de búsqueda amplia y parseo (punto 4).
    """

    # Spoofing hiper-realista de un Chrome 124 real (CLAUDE.md #3): Cloudflare
    # compara los headers declarados contra el fingerprint del cliente, así que
    # los sec-ch-ua / sec-fetch-* deben ir completos y coherentes entre sí.
    DEFAULT_HEADERS = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36',
        'Accept': 'application/json, text/javascript, */*; q=0.01',
        'Accept-Language': 'es-ES,es;q=0.9,en;q=0.8',
        'sec-ch-ua': '"Chromium";v="124", "Google Chrome";v="124", "Not-A.Brand";v="99"',
        'sec-ch-ua-mobile': '?0',
        'sec-ch-ua-platform': '"Windows"',
        'sec-fetch-dest': 'empty',
        'sec-fetch-mode': 'cors',
        'sec-fetch-site': 'same-origin',
        'Connection': 'keep-alive',
    }
    RETRY_STATUS_CODES = {403, 429}
    HTTP_TIMEOUT = 25.0

    # Política de reintentos. Cada extractor la ajusta a lo que tolera su tienda:
    # la espera del intento N es `BACKOFF_BASE * 2**N`, con piso en `self.delay`
    # y techo en `BACKOFF_MAX`. Con los valores por defecto son 2 s y 4 s antes de
    # rendirse; una tienda que limita por ventanas largas necesita más (ver
    # `JumpsellerExtractor`).
    MAX_REINTENTOS = 3
    BACKOFF_BASE = 2.0
    BACKOFF_MAX = 30.0
    BACKOFF_JITTER = 0.25  # Fracción aleatoria que se suma para romper el lockstep

    # Techo de la espera que DECLARA el servidor (`Retry-After`), aparte del de
    # nuestro backoff: `BACKOFF_MAX` acota lo que adivinamos, no lo que la tienda
    # pide. Shopify manda `Retry-After: 60` desde el 2026-11-03 y la espera se
    # recortaba a 30 s: reintentábamos a mitad de la ventana y el bloqueo no se
    # levantaba nunca (paytowin perdió 190 de 292 fichas bloqueadas, el 65%).
    # Dejando de pedir, dos minutos después respondió 30 de 30 al primer intento.
    # El techo solo existe para que un valor absurdo no cuelgue la corrida.
    RETRY_AFTER_MAX = 120.0

    # Cortacircuitos: fallos definitivos SEGUIDOS tras los cuales se abandona la
    # tienda y se sigue con las demás. Una tienda caída si no se lleva la corrida
    # entera de rehén: cardnexus, el 2026-08-30, gastó 1m25s por carta agotando la
    # escalera de reintentos —44 fallos seguidos, cero ofertas— y le habría sumado
    # casi una hora a una corrida que ya tenía todo lo demás listo.
    #
    # El 8 está medido sobre `tracker.log`: la racha más larga de fallos seguidos
    # en una tienda que igual terminó aportando ofertas fue de **2**, contra 44 de
    # cardnexus caída y 7 de huntercardtcg. Deja un margen de 4x sobre lo peor
    # visto en una tienda sana, que es lo que evita abandonar por un bache. Se
    # sube por extractor si una tienda tolera peor: Jumpseller ya se bloquea en
    # ventanas de un minuto y se recupera sola.
    #
    # Un 4xx que no es bloqueo (un 404) NO cuenta: es una respuesta legítima de
    # una tienda viva, no un síntoma de que esté caída.
    FALLOS_PARA_ABANDONAR = 8

    # Tope de tiempo por tienda, proporcional a las cartas que se le buscan.
    # El cortacircuitos de arriba no ve una tienda lenta pero viva: el
    # 2026-11-07 las cinco Shopify avanzaban de a una carta por minuto con un
    # 429 cada pocos, intercalando fichas buenas y perdidas, sin una racha de 8.
    # Como la carga ocurre al final, una tienda así retiene la corrida entera, y
    # si la tarea programada la mata a las 3 h (`LIMITE_HORAS`) se pierden
    # también los datos de las tiendas que ya terminaron. Medido sobre las
    # corridas completas del 2026-10-06 al 11-02: la tienda sana más lenta fue
    # magic4ever, 30,1 min para 177 cartas (~10 s por carta). 30 s por carta es
    # 3x eso, y 2x lo proyectado para Shopify con su ritmo de plataforma.
    SEGUNDOS_MAXIMOS_POR_CARTA = 30.0

    # HTTP/1.1 forzado a propósito: el handshake HTTP/2 de httpx delata el TLS
    # fingerprint del cliente Python y Cloudflare responde 403 en las tiendas
    # Shopify. Bajando a HTTP/1.1 el filtrado es mucho menos estricto.
    HTTP2 = False

    def __init__(self, delay_entre_peticiones: float = 2.0, headers: Optional[Dict] = None):
        """
        :param delay_entre_peticiones: Segundos de pausa de cortesía entre cartas de una misma tienda.
        :param headers: Headers adicionales/override sobre los DEFAULT_HEADERS de la clase.
        """
        self.delay = delay_entre_peticiones
        self.headers = {**self.DEFAULT_HEADERS, **(headers or {})}
        # Fallos definitivos seguidos por (host, familia de petición). Va por host
        # y no por instancia porque un mismo extractor atiende varias tiendas
        # (Jumpseller tres, Shopify cinco) y que una se caiga no dice nada de las
        # otras. La familia está en `_familia_peticion`.
        self._fallos_seguidos: Dict[Tuple[str, str], int] = {}
        # Hosts cuya dirección redirige a otra parte, con el destino (ver
        # `_registrar_redireccion`), y los que ya avisaron que cambiaron de dominio.
        self._redirigidas: Dict[str, str] = {}
        self._dominios_avisados: set = set()
        # Hosts que perdieron algo en esta instancia (un fallo definitivo, una página sin
        # formato, un abandono). Lo lee la búsqueda puntual para no guardar en su memoria
        # una respuesta incompleta como si fuera "sin stock" (`quedo_incompleta`).
        self._incompletas: set = set()

    @staticmethod
    def _host(url: str) -> str:
        """El dominio de una URL, sin `www.`. Clave del contador de fallos."""
        return urllib.parse.urlparse(url).netloc.replace("www.", "")

    def _familia_peticion(self, url: str) -> str:
        """A qué racha de fallos cuenta esta petición, dentro de su tienda.

        Por defecto hay una sola por tienda. Un extractor que pide dos cosas
        distintas puede separarlas, porque una tienda puede estar sana para una y
        bloqueada para la otra: Shopify responde la búsqueda y limita las fichas,
        y con una sola racha cada búsqueda buena la reiniciaba (ver
        `ShopifyExtractor._familia_peticion`).
        """
        return ""

    def _clave_racha(self, url: str) -> Tuple[str, str]:
        return self._host(url), self._familia_peticion(url)

    def _anotar_fallo(self, url: str) -> None:
        """Suma un fallo definitivo a la racha de esta URL."""
        clave = self._clave_racha(url)
        self._fallos_seguidos[clave] = self._fallos_seguidos.get(clave, 0) + 1
        self._incompletas.add(self._host(url))

    def _anotar_exito(self, url: str) -> None:
        """Una respuesta buena reinicia su racha: esa parte de la tienda está viva."""
        self._fallos_seguidos[self._clave_racha(url)] = 0

    def _tienda_caida(self, tienda: str) -> bool:
        """True si alguna racha de esta tienda ya agotó el cortacircuitos.

        Basta una: si las fichas fallan todas, que la búsqueda responda no trae
        ninguna oferta, y seguir le cuesta a cada carta la escalera de reintentos.
        """
        host = self._host(tienda)
        if host in self._redirigidas:
            return True
        return any(
            n >= self.FALLOS_PARA_ABANDONAR for (h, _), n in self._fallos_seguidos.items() if h == host
        )

    def _marcar_incompleta(self, url: str) -> None:
        """Se perdió algo de esta tienda sin que cuente para el cortacircuitos (un 404, un JSON
        ilegible, un tope de páginas): la búsqueda puntual no lo guarda como "sin stock"."""
        self._incompletas.add(self._host(url))

    def quedo_incompleta(self, tienda: str) -> bool:
        """True si a esta tienda se le perdió algo en esta instancia: lo que trajo puede no ser todo."""
        return self._host(tienda) in self._incompletas or self._tienda_caida(tienda)

    def _motivo_caida(self, tienda: str) -> str:
        """Por qué se abandonó la tienda, para el log. Un extractor con otro corte lo cambia."""
        host = self._host(tienda)
        if host in self._redirigidas:
            return f"porque su dirección redirige a {self._redirigidas[host]}"
        if self._fallos_seguidos.get((host, FAMILIA_FORMATO), 0) >= self.FALLOS_PARA_ABANDONAR:
            return (
                f"tras {self.FALLOS_PARA_ABANDONAR} páginas seguidas sin el formato esperado "
                f"(¿cambió de diseño o de plataforma?)"
            )
        return f"tras {self.FALLOS_PARA_ABANDONAR} fallos definitivos seguidos"

    # --- Señales de que la tienda cambió --------------------------------------
    #
    # Las dos fallas que no son bloqueos ni caídas: la tienda sigue viva, pero ya
    # no está donde la buscamos o ya no tiene la forma que sabemos leer. Ninguna
    # mejora reintentando, y las dos tienen que decir qué pasó en vez de quedar
    # como "cero cartas" o como un fallo genérico.

    def _registrar_redireccion(self, url: str, response: httpx.Response) -> None:
        """Una redirección que no se sigue: la dirección dejó de servir.

        Solo llega acá un POST (las API GraphQL): el GET sigue las redirecciones
        solo. El 2026-11-14 reino-eldrazi.cl se mudó a `www.` y dejó Shopify;
        su `/api/.../graphql.json` respondía 301 y la base lo trataba como un
        5xx: tres intentos por carta y "Fallo definitivo" hasta el cortacircuitos,
        sin decir nunca adónde apuntaba. Reintentar una redirección no la cambia,
        así que se abandona la tienda a la primera, con el destino en el log.
        """
        host = self._host(url)
        destino = urllib.parse.urljoin(url, response.headers.get("location", ""))
        if host not in self._redirigidas:
            logger.error(
                f"[{host}] {url} responde {response.status_code} hacia {destino}: esa dirección "
                f"dejó de servir. Si la tienda se mudó de dominio o de plataforma, hay que "
                f"actualizar su URL (`cambiar_url_tienda`) y revisar su extractor."
            )
        self._redirigidas[host] = destino

    def _avisar_cambio_de_dominio(self, url: str, response: httpx.Response) -> None:
        """Un GET que terminó en otro dominio: funciona, pero hay que actualizar la URL.

        El GET sigue la redirección y la extracción no se entera, pero cada
        petición paga un salto de más, los enlaces de las ofertas se arman con el
        dominio viejo y, si la tienda además cambió de plataforma, lo que llega es
        otro sitio. Se avisa una vez por corrida y tienda.
        """
        origen = urllib.parse.urlparse(url).netloc
        final = response.url.host
        if not final or final == origen or origen in self._dominios_avisados:
            return
        self._dominios_avisados.add(origen)
        logger.warning(
            f"[{self._host(url)}] {origen} redirige a {final}: la tienda cambió de dominio. "
            f"Conviene actualizar su URL (`cambiar_url_tienda`) y revisar que siga en la misma plataforma."
        )

    def _formato_no_reconocido(self, url: str, que: str) -> None:
        """La página llegó bien pero sin el formato que el extractor sabe leer.

        Es un fallo definitivo de esa búsqueda y suma a su propia racha
        (`FAMILIA_FORMATO`), que solo reinicia una página reconocida. Así una
        tienda que cambió de diseño se abandona con el motivo a la vista, en vez
        de devolver cero cartas como si no tuviera stock: le pasó al marketplace
        el 2026-09-18, una semana en cero sin un solo error en el log.
        """
        clave = (self._host(url), FAMILIA_FORMATO)
        self._fallos_seguidos[clave] = self._fallos_seguidos.get(clave, 0) + 1
        self._incompletas.add(self._host(url))
        logger.error(
            f"No se reconoce {que} en {url}: la tienda cambió de formato o de plataforma. "
            f"La búsqueda se pierde en esta corrida."
        )

    def _formato_reconocido(self, url: str) -> None:
        """Una página con el formato esperado reinicia la racha de formato."""
        self._fallos_seguidos[(self._host(url), FAMILIA_FORMATO)] = 0

    @staticmethod
    def _leer_retry_after(valor: Optional[str]) -> Optional[float]:
        """Segundos declarados por el servidor en `Retry-After`, si los declara.

        Solo se interpreta la forma numérica: la variante con fecha HTTP es rara
        y depende del reloj del servidor. Jumpseller no lo manda (OpenResty no lo
        emite con `limit_req`); Shopify sí, desde el 2026-11-03 (`60` en las
        fichas `.js`). Cuando llega es mejor dato que cualquier backoff que
        adivinemos.
        """
        try:
            segundos = float((valor or "").strip())
        except ValueError:
            return None
        return segundos if segundos > 0 else None

    def _calcular_espera(self, intento: int, retry_after: Optional[str] = None) -> float:
        """Cuánto esperar antes del próximo intento.

        Tres correcciones sobre el backoff original (`2 ** intento`, o sea 1 s,
        2 s, 4 s), que en la práctica reintentaba **más rápido** que la propia
        pausa de cortesía de la tienda y volvía a chocar contra el mismo bloqueo:

        * **Piso en `self.delay`:** si entre cartas esperamos 2 s porque es el
          ritmo que la tienda tolera, reintentar a 1 s de un bloqueo es pedir
          otro. El backoff nunca puede ser más agresivo que el ritmo normal.
        * **Techo en `BACKOFF_MAX`:** deja subir la espera hasta cubrir ventanas
          de limitación largas, en vez de rendirse a los 4 s.
        * **Jitter:** dos tiendas de la misma plataforma que se bloquean juntas
          reintentaban en lockstep, porque la espera era una constante. Un
          desfase aleatorio evita que vuelvan a colisionar.

        Un `Retry-After` del servidor manda sobre el techo de nuestro backoff,
        hasta `RETRY_AFTER_MAX`. El jitter se suma encima: reintentar justo al
        vencer la ventana es arriesgarse a caer todavía dentro.
        """
        espera = min(max(self.delay, self.BACKOFF_BASE * (2 ** intento)), self.BACKOFF_MAX)
        declarada = self._leer_retry_after(retry_after)
        if declarada is not None:
            espera = max(espera, min(declarada, self.RETRY_AFTER_MAX))
        return espera * (1 + random.uniform(0, self.BACKOFF_JITTER))

    @staticmethod
    def _describir_error(e: Exception) -> str:
        """Texto legible de una excepción de httpx, con su tipo por delante.

        Las excepciones de red de httpx que más aparecen (`ReadTimeout`,
        `ConnectTimeout`, `RemoteProtocolError`) traen el mensaje VACÍO, así que
        el log quedaba como "Error consultando <url>: ." y no se distinguía un
        timeout de una conexión caída. El tipo es el dato que falta.
        """
        detalle = str(e).strip()
        return f"{type(e).__name__}: {detalle}" if detalle else type(e).__name__

    async def _antes_de_pedir(self, url: str) -> None:
        """Gancho previo a cada petición. Por defecto no hace nada.

        Existe para que un extractor pueda imponer su propio ritmo (por ejemplo,
        una pausa compartida entre varias tiendas de la misma plataforma) sin
        reescribir el algoritmo de reintentos, que vive solo acá.
        """

    async def _al_bloquearse(self, url: str, espera: float) -> None:
        """Gancho para reaccionar a un bloqueo, antes de dormir la espera."""

    async def _al_responder_bien(self, url: str) -> None:
        """Gancho tras una respuesta buena. Por defecto no hace nada."""

    def _bloqueo_en_el_cuerpo(self, response: httpx.Response) -> bool:
        """Si una respuesta 200 es en realidad un bloqueo. Por defecto, nunca.

        Una API GraphQL responde 200 aunque limite: el freno viene en el cuerpo
        (Shopify Storefront: `errors[].extensions.code == "THROTTLED"`). Se trata
        igual que un 429: pausa, reintento y racha.
        """
        return False

    def _error_en_el_cuerpo(self, response: httpx.Response) -> Optional[str]:
        """El error que trae una respuesta 200, si trae uno que no es un bloqueo.

        Es un fallo definitivo: una consulta mal armada o un permiso que la
        tienda no da no mejoran insistiendo, pero tampoco son una búsqueda vacía.
        Cuenta para el cortacircuitos, así que una tienda que corta su API se
        abandona en vez de devolver cero cartas como si no tuviera stock.
        """
        return None

    async def _get_with_retry(
        self,
        client: httpx.AsyncClient,
        url: str,
        max_retries: Optional[int] = None,
        cuerpo_json: Optional[Dict] = None,
    ) -> Optional[httpx.Response]:
        """GET con Exponential Backoff ante bloqueos (429/403). Ver CLAUDE.md #3.

        Con `cuerpo_json` es un POST con ese cuerpo (las API GraphQL), con el
        mismo ritmo, los mismos reintentos y el mismo cortacircuitos.
        """
        intentos = max_retries or self.MAX_REINTENTOS

        for intento in range(intentos):
            ultimo = intento == intentos - 1
            await self._antes_de_pedir(url)
            # Mientras esta petición esperaba su turno (o la pausa de un bloqueo),
            # la tienda pudo quedar abandonada: pedir igual sería golpear de nuevo
            # una plataforma que ya se dio por bloqueada. No suma a la racha.
            if self._tienda_caida(url):
                return None

            try:
                if cuerpo_json is None:
                    response = await client.get(url, follow_redirects=True)
                else:
                    response = await client.post(
                        url, json=cuerpo_json, headers={"Accept": "application/json"}
                    )

                if response.is_redirect:
                    self._registrar_redireccion(url, response)
                    return None
                if response.history:
                    self._avisar_cambio_de_dominio(url, response)

                if response.status_code in self.RETRY_STATUS_CODES or self._bloqueo_en_el_cuerpo(response):
                    if ultimo:
                        # Antes se devolvía None sin decir nada: la carta
                        # desaparecía de esa tienda sin dejar rastro en el log.
                        logger.error(
                            f"Bloqueo HTTP {response.status_code} en {url} tras {intentos} intentos. "
                            f"La búsqueda se pierde en esta corrida."
                        )
                        self._anotar_fallo(url)
                        return None

                    espera = self._calcular_espera(intento, response.headers.get("retry-after"))
                    logger.warning(
                        f"Bloqueo HTTP {response.status_code} en {url}. "
                        f"Reintentando en {espera:.1f}s ({intento + 1}/{intentos})..."
                    )
                    await self._al_bloquearse(url, espera)
                    await asyncio.sleep(espera)
                    continue

                response.raise_for_status()
                error = self._error_en_el_cuerpo(response)
                if error is not None:
                    logger.error(f"Respuesta con error en {url}: {error}. La búsqueda se pierde en esta corrida.")
                    self._anotar_fallo(url)
                    return None
                self._anotar_exito(url)
                await self._al_responder_bien(url)
                return response

            except httpx.HTTPStatusError as e:
                # Un 4xx que no es bloqueo (404, 410...) no mejora insistiendo, y
                # contra una tienda que limita por tasa cada reintento inútil le
                # come cupo a la carta siguiente. Los 5xx sí se reintentan.
                if 400 <= e.response.status_code < 500:
                    logger.debug(f"Sin reintento para HTTP {e.response.status_code} en {url}")
                    # No es un fallo para el cortacircuitos, pero la respuesta no está: un 404 de un
                    # `wp-json` movido no es "sin stock" (y donde el 404 es "sin resultados", solo
                    # se pierde la memoria de esa carta, el lado seguro).
                    self._marcar_incompleta(url)
                    return None

                if ultimo:
                    logger.error(f"Fallo definitivo consultando {url}: {self._describir_error(e)}")
                    self._anotar_fallo(url)
                    return None

                espera = self._calcular_espera(intento)
                logger.warning(
                    f"Error consultando {url}: {self._describir_error(e)}. "
                    f"Reintentando en {espera:.1f}s..."
                )
                await asyncio.sleep(espera)

            except httpx.HTTPError as e:
                if ultimo:
                    logger.error(f"Fallo definitivo consultando {url}: {self._describir_error(e)}")
                    self._anotar_fallo(url)
                    return None

                # Antes el reintento tras una excepción salía disparado sin pausa
                # alguna: un timeout o un 500 se convertían en tres golpes
                # seguidos a un servidor que ya estaba sufriendo.
                espera = self._calcular_espera(intento)
                logger.warning(
                    f"Error consultando {url}: {self._describir_error(e)}. "
                    f"Reintentando en {espera:.1f}s..."
                )
                await asyncio.sleep(espera)

        return None

    @staticmethod
    def _normalizar_nombre(texto: str) -> str:
        """Minúsculas, sin acentos y con apóstrofes/espacios unificados.

        Permite que 'Lim-Dul's Vault' calce con "Lim-Dûl’s Vault".
        """
        texto = texto.replace("’", "'").replace("`", "'")
        texto = unicodedata.normalize("NFKD", texto)
        texto = "".join(c for c in texto if not unicodedata.combining(c))
        return _ESPACIOS.sub(" ", texto).strip().lower()

    @classmethod
    def _nombre_coincide(cls, carta_nombre: str, nombre_tienda: str) -> bool:
        """Filtro estricto local para APIs que exponen el nombre de carta limpio.

        Complementa la Búsqueda Amplia (CLAUDE.md #4): la consulta a la API va
        con la raíz del nombre, y acá se exige igualdad EXACTA, nunca subcadena.
        Así 'Defile' deja de calzar con 'Dread Defiler' o 'Defiler of Flesh'.

        Para cartas dobles/split la tienda guarda "Cara A // Cara B", y un
        nombre de una sola cara valida la carta solo si es la **primera**: es
        la forma corta con la que se nombra una doble ("Agadeem's Awakening").
        La segunda cara no, porque puede llamarse igual que otra carta: Secrets
        of Strixhaven trae "Emeritus of Woe // Demonic Tutor" y "Studious
        First-Year // Rampant Growth", y buscando 'Demonic Tutor' cardnexus
        cargaba el Emeritus a $13.990 como si fuera el tutor (2026-09-22).

        Un **token** de la wishlist (nombre con la marca "Token"/"Emblem", ver
        `src/utils/tokens.py`) se compara con su propio filtro: sigue siendo
        igualdad exacta cara por cara, pero tolera que la tienda lo publique
        pelado ("Bird"), con la marca ("Bird Token (002)") o como doble cara
        ("Wolf // Bird Double-sided Token"). Va acá y no en cada extractor
        porque todos —salvo Shopify, que tiene su propio helper— filtran con
        este método, y así heredan también el normalizador de cada uno.
        """
        if es_token(carta_nombre):
            return token_coincide(carta_nombre, nombre_tienda, cls._normalizar_nombre)

        carta = cls._normalizar_nombre(carta_nombre)
        nombre = cls._normalizar_nombre(nombre_tienda)

        if not carta or not nombre:
            return False

        if carta == nombre:
            return True

        return "//" in nombre and "//" not in carta and carta == nombre.split("//")[0].strip()

    @staticmethod
    def _normalizar_precio_clp(precio_raw, unidad_menor: int = 2) -> float:
        """Convierte un precio expresado en unidades menores a CLP reales.

        `unidad_menor` es cuántos decimales usa la API, y cada tienda lo declara:
        WooCommerce lo publica en `prices.currency_minor_unit` (0 para CLP) y la
        API `.js` de Shopify siempre entrega centésimas ($39.500 -> 3950000).

        NO se infiere del valor. La heurística anterior ("divide por 100 si es
        mayor a 1.000 y múltiplo de 100") convertía un precio real de $25.000 en
        $250 y uno de $1.500 en $15 apenas una tienda cotizara en cifras redondas.
        """
        return float(precio_raw) / (10 ** unidad_menor)

    @staticmethod
    def _url_absoluta(tienda_url: str, href: Optional[str]) -> Optional[str]:
        """Convierte el enlace de una oferta en una URL navegable.

        Las tiendas mezclan enlaces relativos ("/carta/sol-ring") y absolutos
        según de dónde se lea el HTML, y algunas cuelgan un fragmento al final
        ("#scry-card-image") que no aporta nada al guardarlo.
        """
        if not href:
            return None
        absoluta = urllib.parse.urljoin(tienda_url if tienda_url.endswith("/") else tienda_url + "/", href)
        return absoluta.split("#", 1)[0] or None

    @staticmethod
    def _construir_resultado(
        tienda_url: str,
        carta_nombre: str,
        titulo_tienda: str,
        precio_clp: float,
        stock: Optional[int] = None,
        url_oferta: Optional[str] = None,
    ) -> Dict:
        """Arma el registro plano que consume la carga del pipeline.

        `stock` y `url_oferta` son opcionales porque no todas las tiendas los
        publican: quedan en None, que en `fact_precios` significa "no lo
        sabemos" y no "cero" ni "no hay enlace". Nunca se inventan a partir de
        un booleano de disponibilidad — una tienda que solo dice "disponible" no
        está diciendo que haya una copia.
        """
        return {
            'tienda_url': tienda_url.rstrip('/'),
            'carta_nombre': carta_nombre,
            'titulo_tienda': titulo_tienda,
            'precio_clp': precio_clp,
            'stock': stock,
            'url_oferta': url_oferta,
        }

    @abstractmethod
    async def _fetch_single_card(self, client: httpx.AsyncClient, tienda_url: str, carta_nombre: str) -> List[Dict]:
        """Busca una carta en una tienda puntual. Cada extractor implementa su propia
        Búsqueda Amplia + filtro estricto local (CLAUDE.md #4)."""
        raise NotImplementedError

    # --- Líneas de avance: contrato con el tablero del dashboard -------------
    #
    # Estas tres líneas son la única fuente del tablero de avance
    # (`src/progreso.py` las parsea), porque el pipeline corre en otro proceso
    # y lo único compartido es su salida de texto. Si cambian los corchetes de
    # la tienda, el `(i/N)` o el texto "ofertas", el tablero deja de contar y
    # no falla: simplemente muestra ceros. Hay pruebas que lo fijan.
    #
    # Viven como helpers y no sueltas dentro de `_procesar_tienda` porque hay
    # un extractor que no pasa por el template method y las necesita igual:
    # Card Kingdom resuelve contra un índice en RAM y sin emitirlas su tarjeta
    # se quedaba en "Conectando…" toda la corrida, aunque terminara en un
    # segundo.

    @staticmethod
    def _nombre_tablero(tienda: str) -> str:
        """El nombre con el que el tablero identifica a la tienda.

        Tiene que coincidir con `dim_tiendas.nombre`, que es de donde el
        dashboard saca las tarjetas en espera.
        """
        return tienda.replace("https://", "").replace("www.", "").rstrip('/')

    @staticmethod
    def _log_buscando(tienda_nombre: str, i: int, total: int, carta: str) -> None:
        logger.info(f"[{tienda_nombre}] Buscando ({i}/{total}): '{carta}'")

    @staticmethod
    def _log_encontradas(tienda_nombre: str, ofertas: int, carta: str) -> None:
        logger.info(f"[{tienda_nombre}] Encontradas {ofertas} ofertas de '{carta}'")

    @staticmethod
    def _log_tienda_terminada(
        tienda_nombre: str, cartas_con_oferta: int, total: int, ofertas: int
    ) -> None:
        logger.info(
            f"[{tienda_nombre}] Tienda terminada: {cartas_con_oferta}/{total} cartas "
            f"con stock, {ofertas} ofertas en total."
        )

    async def _procesar_tienda(self, client: httpx.AsyncClient, tienda: str, cartas: List[str]) -> List[Dict]:
        """Procesa todas las cartas de UNA SOLA tienda de forma secuencial."""
        resultados_tienda = []
        total_cartas = len(cartas)
        cartas_con_oferta = 0
        tienda_nombre = self._nombre_tablero(tienda)
        inicio = time.monotonic()
        presupuesto = self.SEGUNDOS_MAXIMOS_POR_CARTA * total_cartas

        for i, carta in enumerate(cartas, 1):
            self._log_buscando(tienda_nombre, i, total_cartas, carta)
            res = await self._fetch_single_card(client, tienda, carta)
            resultados_tienda.extend(res)

            if res:
                cartas_con_oferta += 1
                self._log_encontradas(tienda_nombre, len(res), carta)

            # Cortacircuitos: si la tienda viene fallando de corrido, seguir
            # preguntándole cuesta la escalera de reintentos por cada carta que
            # queda y no va a traer nada. Se abandona ESTA tienda; las demás
            # siguen, porque corren en tareas aparte.
            if self._tienda_caida(tienda):
                logger.error(
                    f"[{tienda_nombre}] Tienda abandonada {self._motivo_caida(tienda)}: se "
                    f"saltan las {total_cartas - i} cartas restantes. Lo que alcanzó "
                    f"a traer se carga igual, y su cobertura baja queda registrada."
                )
                self._incompletas.add(self._host(tienda))
                break

            # Tope de tiempo (`SEGUNDOS_MAXIMOS_POR_CARTA`): una tienda lenta pero
            # viva no puede retener la corrida entera. Lo traído se carga igual.
            transcurrido = time.monotonic() - inicio
            if i < total_cartas and transcurrido > presupuesto:
                logger.error(
                    f"[{tienda_nombre}] Tienda abandonada por tiempo: {transcurrido / 60:.0f} min, "
                    f"sobre un tope de {presupuesto / 60:.0f}; se saltan las {total_cartas - i} "
                    f"cartas restantes. Lo que alcanzó a traer se carga igual."
                )
                self._incompletas.add(self._host(tienda))
                break

            if i < total_cartas:
                await asyncio.sleep(self.delay)

        self._log_tienda_terminada(
            tienda_nombre, cartas_con_oferta, total_cartas, len(resultados_tienda)
        )
        return resultados_tienda

    async def extraer_precios_batch(self, tiendas: List[str], cartas: List[str]) -> List[Dict]:
        """Template method: tiendas concurrentes, cartas en serie dentro de cada tienda."""
        logger.info(f"Iniciando extracción asíncrona {self.__class__.__name__}: {len(cartas)} cartas en {len(tiendas)} tiendas.")

        async with httpx.AsyncClient(headers=self.headers, http2=self.HTTP2, timeout=self.HTTP_TIMEOUT) as client:
            tareas = [self._procesar_tienda(client, tienda, cartas) for tienda in tiendas]
            resultados_brutos = await asyncio.gather(*tareas)
            return [item for sublist in resultados_brutos for item in sublist]
