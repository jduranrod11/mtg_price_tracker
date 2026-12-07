import asyncio
import httpx
import json
import os
import time
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

from curl_cffi import requests as curl_requests

from src.extractors.base import BaseExtractor
from src.utils.logger import get_logger
from src.utils.parsers import marcos_en_texto
from src.utils.tokens import caras_token, es_token, menciona_token

logger = get_logger(__name__)


def no_legal_en_torneo(item: dict) -> bool:
    """Si Card Kingdom marca la publicación como no legal en torneo (en la variación o la edición)."""
    return "not tournament legal" in f"{item.get('variation') or ''} {item.get('edition') or ''}".lower()


class BenchmarkNoDisponible(RuntimeError):
    """No hay índice de Card Kingdom con el que comparar.

    La Regla de Negocio #1 lo pide explícitamente: si el índice queda vacío, la
    corrida tiene que abortar ruidosamente. Sin esto se escribía un día entero
    sin benchmark —todas las cartas en "⚪ Sin Ref."— con el run marcado como
    exitoso, y el problema recién se veía al mirar el dashboard.
    """


class PaseVencido(RuntimeError):
    """El `cf_clearance` ya no sirve: hay que volver a mintearlo en el navegador."""


RAIZ_PROYECTO = Path(__file__).resolve().parent.parent.parent

# Credenciales del pase de Cloudflare, por máquina y fuera de git: la cookie va
# atada a la IP, así que no tiene sentido compartirla entre equipos.
ARCHIVO_CLEARANCE = RAIZ_PROYECTO / "ck_clearance.txt"

# Huella TLS con la que se pide el pricelist. No necesita coincidir exactamente
# con la versión del Chrome que minteó la cookie: está medido que un pase de
# Chrome 152 se acepta con la huella de Chrome 150. Lo que Cloudflare exige es
# que la huella sea la de un Chrome real, y por eso `httpx` no sirve acá por
# más headers que se le pongan (403 con y sin HTTP/2, con y sin sec-ch-ua).
# El alias "chrome" apunta al Chrome más nuevo que trae curl_cffi instalado.
PERFIL_TLS = "chrome"

# Pasadas estas horas un pase se da por vencido a efectos de avisar. Medido: el
# minteado el 2026-08-29 22:46 ya daba 403 el 2026-08-30 12:46, o sea que no
# llegó a las 14 h (CLAUDE.md, Deuda conocida).
HORAS_VIDA_PASE = 14


class PaseCloudflare:
    """Cookie de paso de Cloudflare más el User-Agent que la minteó.

    Cloudflare ata el `cf_clearance` a la terna **IP + User-Agent + huella
    TLS**: si cualquiera de los tres no calza, el pase se ignora y vuelve el
    desafío. Por eso el User-Agent se guarda junto a la cookie en lugar de
    inventar uno.
    """

    __slots__ = ("cf_clearance", "user_agent", "emitido_en")

    def __init__(
        self, cf_clearance: str, user_agent: str, emitido_en: Optional[datetime] = None
    ):
        self.cf_clearance = cf_clearance
        self.user_agent = user_agent
        # Cuándo lo minteó `scripts/renovar_pase.py` (UTC). Está medido que un
        # pase no llega a las 14 h, así que la edad dice si vale la pena
        # confiar en él antes de lanzar una corrida.
        self.emitido_en = emitido_en

    def horas_desde_emision(self) -> Optional[float]:
        """Edad del pase en horas, o None si el archivo no trae `emitido_en`."""
        if self.emitido_en is None:
            return None
        return (datetime.now(timezone.utc) - self.emitido_en).total_seconds() / 3600


def fecha_pricelist(datos_json: dict) -> Optional[date]:
    """El día en que Card Kingdom generó el pricelist (`meta.created_at`).

    Solo el día: la hora viene sin zona declarada (`"2026-08-30 12:08:06"`), y
    para saber de cuándo son los precios el día alcanza. None si el archivo no
    trae la marca o no se entiende.
    """
    marca = (datos_json.get("meta") or {}).get("created_at")
    if not marca:
        return None
    try:
        return datetime.fromisoformat(str(marca)).date()
    except ValueError:
        logger.warning(f"No se entiende `meta.created_at` del pricelist: {marca!r}")
        return None


def leer_pase(ruta: Path = ARCHIVO_CLEARANCE) -> Optional[PaseCloudflare]:
    """Lee `ck_clearance.txt`. None si no está o le falta algún campo."""
    if not ruta.exists():
        return None

    datos: Dict[str, str] = {}
    try:
        contenido = ruta.read_text(encoding="utf-8")
    except OSError as e:
        logger.error(f"No se pudo leer el pase de Cloudflare en '{ruta}': {e}")
        return None

    for linea in contenido.splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#") or "=" not in linea:
            continue
        clave, valor = linea.split("=", 1)
        # La consola de Chrome imprime los strings entrecomillados: si el
        # User-Agent se copia de ahí, las comillas viajan dentro del valor y el
        # pase deja de calzar, con un 403 idéntico al de una cookie vencida.
        datos[clave.strip()] = valor.strip().strip("'\"")

    clearance = datos.get("cf_clearance", "")
    user_agent = datos.get("user_agent", "")
    if not clearance or not user_agent:
        logger.error(
            f"El pase de Cloudflare en '{ruta}' está incompleto: hacen falta "
            "las claves 'cf_clearance' y 'user_agent'."
        )
        return None

    emitido_en = None
    if datos.get("emitido_en"):
        try:
            emitido_en = datetime.fromisoformat(datos["emitido_en"])
            if emitido_en.tzinfo is None:
                emitido_en = emitido_en.replace(tzinfo=timezone.utc)
        except ValueError:
            logger.warning(f"No se entiende `emitido_en` del pase: {datos['emitido_en']!r}")

    return PaseCloudflare(clearance, user_agent, emitido_en)


class CardKingdomExtractor(BaseExtractor):
    """
    CLAUDE.md (Reglas de Negocio Críticas #1): Card Kingdom tiene protección
    Cloudflare extrema. Este extractor NO debe hacer web scraping directo ni
    peticiones a la web para BUSCAR cartas: resuelve todas las búsquedas contra
    un índice en RAM construido desde `ck_pricelist_cache.json`.

    La única salida a la red es la descarga de ese pricelist desde la API
    pública oficial, y necesita un pase de Cloudflare (`ck_clearance.txt`) que
    se mintea una vez en el navegador. Sin pase, o con el pase vencido, se sigue
    usando el caché anterior.
    """

    # Condiciones del pricelist que se cargan como benchmark, con la columna de
    # precio y de cantidad de cada una: (estado del proyecto, precio, cantidad).
    #
    # EX (Excellent) es el equivalente de LP en la escala del proyecto, el mismo
    # criterio que ya usan Jumpseller, cartasmagicsur y el marketplace. Existe
    # porque sin él una copia local LP no tenía contra qué compararse: se medía
    # contra el precio NM de Card Kingdom y su Dólar Efectivo salía
    # artificialmente bajo, o sea que aparecía como oportunidad por estar
    # gastada. VG y G no se cargan porque el pipeline no acepta MP ni peor
    # (`ESTADOS_ACEPTADOS`), así que serían filas muertas.
    CONDICIONES = (
        ("NM", "nm_price", "nm_qty"),
        ("LP", "ex_price", "ex_qty"),
    )

    # Desde cuándo se considera que el caché quedó viejo y conviene refrescarlo.
    # No es un vencimiento: pasado ese plazo se intenta descargar, pero si la
    # descarga falla se sigue usando (ver `_descargar_base_datos`).
    HORAS_CACHE_FRESCA = 12

    def __init__(self, delay_entre_peticiones: float, tasa_usd_clp: float):
        super().__init__(delay_entre_peticiones=delay_entre_peticiones)
        # La API Oficial Pública de Card Kingdom
        self.api_url = "https://api.cardkingdom.com/api/v2/pricelist"
        self.tasa_usd_clp = tasa_usd_clp
        self.cache_file = "ck_pricelist_cache.json"

        # Diccionario para búsquedas ultrarrápidas en memoria
        self.ck_data_index = {}
        self.ck_nombres = set()
        # De cuándo es el pricelist indexado (`meta.created_at`). Es lo que la
        # corrida guarda como `benchmark_fecha`: con el pase vencido se sigue
        # con el caché viejo, y la fecha de extracción no lo delata.
        self.pricelist_fecha: Optional[date] = None
        # Índice aparte para tokens y emblemas, por cara pelada ("bird"),
        # porque CK los nombra con decoraciones que el índice exacto no
        # resuelve: "Copy Token // Otter Token", "Zombie Token (03)".
        self.ck_token_index: Dict[str, List[Dict]] = {}

    def _cargar_cache(self) -> bool:
        """Indexa el caché local. False si no existe o no se puede leer."""
        if not os.path.exists(self.cache_file):
            return False

        try:
            with open(self.cache_file, 'r', encoding='utf-8') as f:
                datos = json.load(f)
        except (OSError, json.JSONDecodeError) as e:
            logger.error(f"El caché de Card Kingdom existe pero no se pudo leer: {e}")
            return False

        self._indexar_datos(datos)
        return bool(self.ck_data_index)

    def _antiguedad_cache_horas(self) -> Optional[float]:
        if not os.path.exists(self.cache_file):
            return None
        return (time.time() - os.path.getmtime(self.cache_file)) / 3600

    def _descargar_pricelist(self, pase: PaseCloudflare) -> dict:
        """Baja el pricelist con el pase de Cloudflare. Síncrono a propósito.

        `httpx` no sirve para este endpoint: Cloudflare le pone un Managed
        Challenge a todo cliente cuya huella TLS no sea la de un navegador real,
        y está medido que responde 403 con HTTP/2 y con HTTP/1.1, con headers de
        Chrome coherentes y sin ellos, y también desde una IP de EE.UU. La única
        biblioteca que reproduce el handshake de Chrome es `curl_cffi`, que es
        síncrona; por eso el llamador la corre en un hilo aparte en vez de
        bloquear el bucle de eventos.
        """
        respuesta = curl_requests.get(
            self.api_url,
            impersonate=PERFIL_TLS,
            headers={
                'User-Agent': pase.user_agent,
                'Accept': 'application/json, text/plain, */*',
                'Accept-Language': 'en-US,en;q=0.9',
                'Referer': 'https://www.cardkingdom.com/',
            },
            cookies={'cf_clearance': pase.cf_clearance},
            timeout=300,
        )

        # Un pase vencido no da un error de red: devuelve 403 con la página del
        # desafío, que es HTML. Distinguirlo importa porque el remedio es
        # renovar la cookie, no reintentar.
        if respuesta.status_code == 403:
            raise PaseVencido(
                f"Cloudflare respondió 403 (cf-mitigated="
                f"{respuesta.headers.get('cf-mitigated', '-')}): el pase de "
                f"'{ARCHIVO_CLEARANCE.name}' venció o cambió tu IP."
            )
        respuesta.raise_for_status()

        datos_json = json.loads(respuesta.content)
        if not datos_json.get("data"):
            raise ValueError("El pricelist llegó sin la clave 'data' o vacío.")
        return datos_json

    def _guardar_cache(self, datos_json: dict) -> None:
        """Escribe el caché de forma atómica.

        Son ~65 MB: escribir sobre el archivo definitivo deja un JSON truncado e
        ilegible si la corrida se corta a mitad de camino, y ahí se pierde
        también el caché viejo, que era perfectamente utilizable.
        """
        parcial = f"{self.cache_file}.parcial"
        with open(parcial, 'w', encoding='utf-8') as f:
            json.dump(datos_json, f)
        os.replace(parcial, self.cache_file)

    def _respaldo_cache(self, antiguedad: Optional[float]) -> None:
        """Cae al caché local cuando la descarga no salió (Regla de Negocio #1).

        Un caché viejo es mucho mejor que ninguno: los precios de referencia no
        se mueven en unas horas, y quedarse sin benchmark deja el día entero en
        "⚪ Sin Ref.".
        """
        if self._cargar_cache():
            edad = f"de {antiguedad:.1f} h de antigüedad" if antiguedad is not None else "existente"
            logger.warning(
                f"Se usa el caché local, {edad}. Para refrescarlo hay que renovar "
                f"el pase en '{ARCHIVO_CLEARANCE.name}' (ver CLAUDE.md, Regla #1)."
            )

    async def _descargar_base_datos(self):
        # 1. Comprobar si tenemos un caché reciente (menos de 12 horas)
        antiguedad = self._antiguedad_cache_horas()
        if antiguedad is not None and antiguedad < self.HORAS_CACHE_FRESCA:
            logger.info("Cargando lista de precios de Card Kingdom desde caché local...")
            self._cargar_cache()
            return

        # 2. Refrescarlo, si hay pase con el que pedirlo
        pase = leer_pase()
        if pase is None:
            logger.warning(
                f"No hay pase de Cloudflare en '{ARCHIVO_CLEARANCE.name}': no se "
                "intenta bajar el pricelist."
            )
            self._respaldo_cache(antiguedad)
            return

        logger.info("Descargando base de datos completa de Card Kingdom. Esto tomará unos segundos...")
        try:
            # `curl_cffi` es síncrona y la descarga son ~65 MB: en un hilo
            # aparte para no congelar el bucle de eventos del pipeline.
            datos_json = await asyncio.to_thread(self._descargar_pricelist, pase)
        except PaseVencido as e:
            logger.error(f"{e} Renuévalo y vuelve a correr.")
            self._respaldo_cache(antiguedad)
            return
        except Exception as e:
            logger.error(f"Error crítico conectando a la API de Card Kingdom: {e}")
            self._respaldo_cache(antiguedad)
            return

        self._guardar_cache(datos_json)
        self._indexar_datos(datos_json)
        logger.info("Base de datos de Card Kingdom descargada e indexada con éxito.")

    def _indexar_datos(self, datos_json: dict):
        # Lo que Card Kingdom marca "Not Tournament Legal" (World Championships, 30th Anniversary,
        # Collectors' Edition, playtest de Mystery Booster: 2.924 publicaciones el 2026-11-17) no es
        # la carta que se compra para jugar, y era el benchmark más barato: Chrome Mox de World
        # Championships a US$59,99 contra US$199,99 de las legales. Fuera del índice (Reglas #1 y
        # #4; autorizado por el usuario el 2026-11-17).
        catalogo = datos_json.get("data", [])
        self.ck_data_index = {}
        self.ck_token_index = {}
        # Todos los nombres del pricelist, también los que no son legales en torneo: el respaldo por
        # la primera cara de una doble solo vale si el nombre completo no existe en Card Kingdom.
        self.ck_nombres = set()
        self.pricelist_fecha = fecha_pricelist(datos_json)

        # Creamos un índice agrupando todas las ediciones y variantes de una misma carta
        for item in catalogo:
            self.ck_nombres.add(item.get("name", "").lower().replace("’", "'"))
            if no_legal_en_torneo(item):
                continue
            nombre = item.get("name", "")
            self.ck_data_index.setdefault(nombre.lower(), []).append(item)

            # Tokens y emblemas van además indexados por cada cara pelada, con
            # el mismo normalizador que usa el filtro: así "Otter Token" llega a
            # "Copy Token // Otter Token" y "Zombie Token" a "Zombie Token (03)".
            if menciona_token(nombre):
                for cara, _tipo in caras_token(nombre, self._normalizar_nombre):
                    self.ck_token_index.setdefault(cara, []).append(item)

    def _candidatos_token(self, carta_nombre: str) -> List[Dict]:
        """Impresiones del pricelist que podrían ser este token, ya filtradas.

        El índice por cara trae de más a propósito (la búsqueda amplia del
        resto de las tiendas): la igualdad exacta cara por cara la pone
        `_nombre_coincide`, que para un token delega en `token_coincide`.
        """
        vistos = set()
        candidatos = []
        for cara, _tipo in caras_token(carta_nombre, self._normalizar_nombre):
            for item in self.ck_token_index.get(cara, []):
                if id(item) in vistos:
                    continue
                vistos.add(id(item))
                if self._nombre_coincide(carta_nombre, item.get("name", "")):
                    candidatos.append(item)
        return candidatos

    async def _fetch_single_card(self, client: httpx.AsyncClient, tienda_url: str, carta_nombre: str) -> List[Dict]:
        """Resuelve una carta contra el índice en RAM (sin red). `client` no se usa:
        se mantiene solo para respetar el contrato de BaseExtractor."""
        resultados = []

        # Limpieza para que "Ugin's Labyrinth" o "ugin's labyrinth" hagan match
        nombre_buscado = carta_nombre.lower().replace("’", "'")

        # Consultamos la memoria RAM (Tiempo de respuesta: ~0.001 milisegundos)
        if es_token(carta_nombre):
            coincidencias = self._candidatos_token(carta_nombre)
        else:
            coincidencias = self.ck_data_index.get(nombre_buscado, [])
            # Card Kingdom nombra con las dos caras solo las cartas *split* («Dusk // Dawn»); las
            # dobles, las de aventura y las modales, solo por su cara de adelante («Malakir
            # Rebirth»), medido en el pricelist del 2026-12-07. La wishlist las trae con su nombre
            # completo (Moxfield, Scryfall): sin esto, ninguna tenía benchmark. Es igualdad exacta
            # con la primera cara, la misma regla que `_nombre_coincide` para las tiendas.
            # Solo si Card Kingdom no publica el nombre completo en ninguna parte: «Bind //
            # Liberate» existe solo como "Not Tournament Legal" (fuera del índice), y su primera cara
            # es otra carta («Bind», de Invasion); caer en ella daba el benchmark de otra carta
            # (lo encontró `revisor-reglas`, 2026-12-07).
            if not coincidencias and " // " in nombre_buscado and nombre_buscado not in self.ck_nombres:
                coincidencias = self.ck_data_index.get(nombre_buscado.split(" // ")[0].strip(), [])

        for item in coincidencias:
            edicion = item.get("edition", "Unknown")
            es_foil = item.get("is_foil", "false") == "true"
            acabado = "Foil" if es_foil else "No Foil"
            nombre_real = item.get("name", carta_nombre)
            condiciones = item.get("condition_values") or {}
            url_oferta = self._url_absoluta(tienda_url, item.get("url"))

            for estado, clave_precio, clave_cantidad in self.CONDICIONES:
                precio_usd = self._precio(condiciones, clave_precio, item)

                # Omitimos si no tiene precio definido
                if precio_usd <= 0:
                    continue

                # Construir Título fingiendo ser el scraping para no romper el parser.
                # El marco va al final, solo con su palabra (`marcos_en_texto`): la `variation`
                # entera no, porque "0362 - Japan Showcase" se leería como japonesa. Sin él, una
                # Showcase de CK salía "Normal" y no había contra qué medir la Showcase de una
                # tienda (benchmark por marco, Reglas #4, 2026-12-07).
                marcos = " ".join(marcos_en_texto(item.get("variation")))
                titulo_armado = f"{nombre_real} [{edicion}] - EN {estado} {acabado}" + (f" {marcos}" if marcos else "")

                cantidad = condiciones.get(clave_cantidad)

                resultados.append(
                    self._construir_resultado(
                        tienda_url, carta_nombre, titulo_armado,
                        precio_usd * self.tasa_usd_clp,
                        stock=int(cantidad) if cantidad is not None else None,
                        # `url` viene como ruta relativa
                        # ("mtg/4th-edition/abomination"), del propio pricelist:
                        # no requiere salir a la red (Reglas de Negocio #1).
                        url_oferta=url_oferta,
                    )
                )

        return resultados

    @staticmethod
    def _precio(condiciones: Dict, clave: str, item: Dict) -> float:
        """Precio de una condición, en USD. Cero si no está publicada.

        `price_retail` es el respaldo del precio NM: en el pricelist coincide con
        `nm_price`, pero es el campo que existía antes de que se leyeran las
        condiciones y no todas las impresiones traen `condition_values` completo.
        """
        try:
            valor = float(condiciones.get(clave) or 0)
        except (TypeError, ValueError):
            valor = 0.0

        if valor <= 0 and clave == "nm_price":
            try:
                valor = float(item.get("price_retail") or 0)
            except (TypeError, ValueError):
                valor = 0.0

        return valor

    async def extraer_precios_batch(self, tiendas: List[str], cartas: List[str]) -> List[Dict]:
        logger.info(f"Iniciando extracción de Card Kingdom ({len(cartas)} cartas).")

        # Cargar los datos antes de buscar
        if not self.ck_data_index:
            await self._descargar_base_datos()

        # Regla de Negocio #1: sin índice no hay benchmark, y sin benchmark la
        # corrida no vale. Se corta acá, antes de escribir nada.
        if not self.ck_data_index:
            raise BenchmarkNoDisponible(
                "El índice de Card Kingdom quedó vacío: la API respondió mal y no hay "
                f"caché utilizable en '{self.cache_file}'. Descarga el pricelist a mano "
                "antes de volver a correr el pipeline."
            )

        # Este extractor no pasa por el template method de la base (resuelve
        # contra el índice en RAM, sin red ni concurrencia), pero igual emite
        # las tres líneas de avance: son el único canal hacia el tablero del
        # dashboard, y sin ellas la tarjeta de Card Kingdom se quedaba en
        # "Conectando…" toda la corrida aunque terminara en un segundo.
        tienda_url = tiendas[0] if tiendas else 'https://www.cardkingdom.com'
        tienda_nombre = self._nombre_tablero(tienda_url)

        resultados_totales = []
        total_cartas = len(cartas)
        cartas_con_oferta = 0

        for i, carta_nombre in enumerate(cartas, 1):
            self._log_buscando(tienda_nombre, i, total_cartas, carta_nombre)
            res = await self._fetch_single_card(None, tienda_url, carta_nombre)
            resultados_totales.extend(res)

            if res:
                cartas_con_oferta += 1
                self._log_encontradas(tienda_nombre, len(res), carta_nombre)

        self._log_tienda_terminada(
            tienda_nombre, cartas_con_oferta, total_cartas, len(resultados_totales)
        )
        logger.info(f"Card Kingdom listo. Se procesaron {len(resultados_totales)} variantes desde la API.")
        return resultados_totales
