"""Política de reintentos ante bloqueos (429/403).

Los casos vienen del log real de las dos últimas corridas completas: gamequest y
magic4ever devolvían 429 en racimos separados ~60 s y el backoff de entonces
—1 s, 2 s, 4 s— se gastaba entero dentro de la misma ventana, así que 10 y 11
búsquedas por corrida se perdían sin dejar rastro.

Nada de esto toca la red: el cliente es un doble que devuelve la secuencia de
respuestas que se le pida, y `asyncio.sleep` queda registrado en vez de dormir.
"""
import asyncio
import logging

import httpx
import pytest

from src.extractors.base import BaseExtractor
from src.extractors.jumpseller import JumpsellerExtractor
from src.extractors.shopify import ShopifyExtractor


class ExtractorDePrueba(BaseExtractor):
    """Extractor mínimo: solo existe para ejercitar `_get_with_retry`."""

    async def _fetch_single_card(self, client, tienda_url, carta_nombre):
        return []


class ClienteFalso:
    """Devuelve los códigos que se le pasan, en orden, y anota las URLs pedidas."""

    def __init__(self, *codigos: int, headers: dict | None = None, cuerpo: str = ""):
        self.codigos = list(codigos)
        self.headers = headers or {}
        self.cuerpo = cuerpo
        self.pedidos = []

    async def get(self, url, follow_redirects=False):
        self.pedidos.append(url)
        codigo = self.codigos.pop(0) if self.codigos else 200
        return httpx.Response(
            status_code=codigo,
            headers=self.headers,
            text=self.cuerpo if codigo == 200 else "",
            request=httpx.Request("GET", url),
        )

    async def post(self, url, json=None, headers=None):
        respuesta = await self.get(url)
        respuesta.request = httpx.Request("POST", url)
        return respuesta


# Una página vacía de la Storefront API de Shopify (sin errores).
STOREFRONT = "https://www.paytowin.cl/api/2026-10/graphql.json"
PAGINA_VACIA = '{"data": {"products": {"nodes": [], "pageInfo": {"hasNextPage": false, "endCursor": null}}}}'


@pytest.fixture
def dormidas(monkeypatch):
    """Registra cada `asyncio.sleep` sin esperar de verdad."""
    registradas = []

    async def falsa(segundos):
        registradas.append(segundos)

    monkeypatch.setattr(asyncio, "sleep", falsa)
    return registradas


@pytest.fixture
def sin_jitter(monkeypatch):
    """Fija el desfase aleatorio en 0 para poder afirmar valores exactos."""
    monkeypatch.setattr("src.extractors.base.random.uniform", lambda a, b: 0.0)


def _correr(corutina):
    return asyncio.run(corutina)


# --- Cálculo de la espera ---------------------------------------------------

def test_el_backoff_nunca_reintenta_mas_rapido_que_la_pausa_de_cortesia(sin_jitter):
    """Regresión: el primer reintento esperaba 1 s con un delay de cortesía de 2 s.

    Si la tienda tolera una petición cada 2 s, volver a los 1 s de un bloqueo es
    pedir el siguiente.
    """
    extractor = ExtractorDePrueba(delay_entre_peticiones=2.0)
    assert extractor._calcular_espera(0) >= 2.0


def test_la_espera_crece_de_forma_exponencial_y_topa_en_el_maximo(sin_jitter):
    extractor = ExtractorDePrueba(delay_entre_peticiones=1.0)
    extractor.BACKOFF_BASE, extractor.BACKOFF_MAX = 4.0, 20.0
    assert [extractor._calcular_espera(i) for i in range(5)] == [4.0, 8.0, 16.0, 20.0, 20.0]


def test_respeta_el_retry_after_que_declara_el_servidor(sin_jitter):
    extractor = ExtractorDePrueba(delay_entre_peticiones=2.0)
    assert extractor._calcular_espera(0, "17") == 17.0
    # Nunca por debajo de nuestro propio backoff, aunque el servidor pida menos.
    assert extractor._calcular_espera(2, "1") == 8.0


def test_el_retry_after_del_servidor_manda_sobre_el_techo_del_backoff(sin_jitter):
    """Regresión del 2026-11-07: Shopify pide `Retry-After: 60` y la espera se
    recortaba a `BACKOFF_MAX` (30 s). Se reintentaba a mitad de la ventana y el
    bloqueo no se levantaba: paytowin perdió 190 de 292 fichas bloqueadas."""
    extractor = ExtractorDePrueba(delay_entre_peticiones=1.5)
    assert extractor.BACKOFF_MAX < 60
    assert extractor._calcular_espera(0, "60") == 60.0
    # Sin Retry-After, nuestro propio backoff sigue topando en BACKOFF_MAX.
    assert extractor._calcular_espera(10) == extractor.BACKOFF_MAX


def test_un_retry_after_absurdo_no_cuelga_la_corrida(sin_jitter):
    extractor = ExtractorDePrueba(delay_entre_peticiones=1.5)
    assert extractor._calcular_espera(0, "3600") == extractor.RETRY_AFTER_MAX


def test_el_jitter_va_encima_del_retry_after(monkeypatch):
    """Reintentar justo al vencer la ventana es arriesgarse a caer dentro."""
    monkeypatch.setattr("src.extractors.base.random.uniform", lambda a, b: b)
    extractor = ExtractorDePrueba(delay_entre_peticiones=1.5)
    assert extractor._calcular_espera(0, "60") == 60.0 * (1 + extractor.BACKOFF_JITTER)


@pytest.mark.parametrize("valor", [None, "", "Wed, 21 Oct 2026 07:28:00 GMT", "cero"])
def test_ignora_un_retry_after_que_no_sea_numerico(valor):
    """La variante con fecha HTTP depende del reloj del servidor: se descarta."""
    assert BaseExtractor._leer_retry_after(valor) is None


def test_el_jitter_desfasa_las_esperas_sin_desbordar():
    """Dos tiendas bloqueadas a la vez no deben reintentar en lockstep."""
    extractor = ExtractorDePrueba(delay_entre_peticiones=2.0)
    esperas = {extractor._calcular_espera(1) for _ in range(20)}
    assert len(esperas) > 1
    assert all(4.0 <= e <= 4.0 * (1 + extractor.BACKOFF_JITTER) for e in esperas)


# --- Ciclo de reintentos ----------------------------------------------------

def test_devuelve_la_respuesta_cuando_el_bloqueo_cede(dormidas):
    extractor = ExtractorDePrueba(delay_entre_peticiones=2.0)
    cliente = ClienteFalso(429, 429, 200)

    respuesta = _correr(extractor._get_with_retry(cliente, "https://x.cl/a"))

    assert respuesta is not None and respuesta.status_code == 200
    assert len(cliente.pedidos) == 3
    assert len(dormidas) == 2


def test_agota_los_intentos_y_lo_deja_escrito_como_error(dormidas, caplog):
    """Regresión: antes devolvía None en silencio y la carta desaparecía."""
    extractor = ExtractorDePrueba(delay_entre_peticiones=2.0)
    cliente = ClienteFalso(429, 429, 429)

    with caplog.at_level(logging.ERROR):
        respuesta = _correr(extractor._get_with_retry(cliente, "https://x.cl/a"))

    assert respuesta is None
    assert "tras 3 intentos" in caplog.text
    assert "se pierde" in caplog.text


def test_no_duerme_despues_del_ultimo_intento(dormidas):
    """Regresión: el tercer 429 dormía 4 s y recién ahí se rendía."""
    extractor = ExtractorDePrueba(delay_entre_peticiones=2.0)
    _correr(extractor._get_with_retry(ClienteFalso(429, 429, 429), "https://x.cl/a"))
    assert len(dormidas) == 2  # tres intentos, dos esperas


def test_tambien_pausa_entre_reintentos_por_excepcion(dormidas, monkeypatch):
    """Regresión: un timeout reintentaba al instante, tres golpes seguidos."""
    extractor = ExtractorDePrueba(delay_entre_peticiones=2.0)

    class ClienteQueFalla:
        async def get(self, url, follow_redirects=False):
            raise httpx.ConnectTimeout("timeout")

    assert _correr(extractor._get_with_retry(ClienteQueFalla(), "https://x.cl/a")) is None
    assert len(dormidas) == 2
    assert all(d >= 2.0 for d in dormidas)


def test_un_403_se_reintenta_igual_que_un_429(dormidas):
    """Las tiendas Shopify bloquean con 403, no con 429."""
    cliente = ClienteFalso(403, 200)
    respuesta = _correr(
        ExtractorDePrueba(delay_entre_peticiones=1.5)._get_with_retry(cliente, "https://x.cl/a")
    )
    assert respuesta.status_code == 200
    assert len(cliente.pedidos) == 2


def test_un_404_no_se_reintenta(dormidas):
    """Un recurso ausente no mejora insistiendo, y el reintento le come cupo
    a la carta siguiente en una tienda que limita por tasa."""
    cliente = ClienteFalso(404, 200)
    assert _correr(
        ExtractorDePrueba(delay_entre_peticiones=2.0)._get_with_retry(cliente, "https://x.cl/a")
    ) is None
    assert len(cliente.pedidos) == 1
    assert dormidas == []


def test_un_500_si_se_reintenta(dormidas):
    """Un error del servidor sí es transitorio."""
    cliente = ClienteFalso(500, 200)
    respuesta = _correr(
        ExtractorDePrueba(delay_entre_peticiones=2.0)._get_with_retry(cliente, "https://x.cl/a")
    )
    assert respuesta.status_code == 200
    assert len(cliente.pedidos) == 2
    assert dormidas and dormidas[0] >= 2.0


# --- Shopify: un bloqueo frena a todas las tiendas de la plataforma ----------

def test_un_429_en_una_shopify_frena_a_las_demas(dormidas):
    """Regresión del 2026-11-07: las cinco Shopify se bloquearon con 8 s de
    diferencia, y mientras una esperaba las otras mantenían caliente la IP."""
    extractor = ShopifyExtractor()

    async def escenario():
        await extractor._al_bloquearse("https://www.paytowin.cl/products/x.js", 60.0)
        await extractor._antes_de_pedir("https://www.oasisgames.cl/search/suggest.json?q=y")

    _correr(escenario())

    assert len(dormidas) == 1
    assert 59.0 < dormidas[0] <= 60.0


def test_las_shopify_comparten_un_solo_ritmo(dormidas):
    """Regresión del 2026-11-07: cinco tiendas a 1,5 s cada una (~2,5 peticiones/s
    en total) ya no caben en el límite de la plataforma. Pedidas a la vez, cada
    una espera su hueco, en orden de llegada."""
    extractor = ShopifyExtractor()
    intervalo = extractor.INTERVALO_PLATAFORMA

    async def escenario():
        for url in ("https://www.paytowin.cl/a.js", "https://www.oasisgames.cl/b.js", "https://reino-eldrazi.cl/c.js"):
            await extractor._antes_de_pedir(url)

    _correr(escenario())

    assert len(dormidas) == 2
    assert intervalo - 0.1 < dormidas[0] <= intervalo
    assert 2 * intervalo - 0.1 < dormidas[1] <= 2 * intervalo


def test_al_vencer_una_pausa_las_shopify_salen_de_a_una(dormidas):
    """Regresión del 2026-11-07: al vencer cada pausa las cinco salían juntas, y
    esa ráfaga provocaba el 429 siguiente."""
    extractor = ShopifyExtractor()

    async def escenario():
        await extractor._al_bloquearse("https://www.paytowin.cl/a.js", 60.0)
        for url in ("https://www.oasisgames.cl/b.js", "https://reino-eldrazi.cl/c.js"):
            await extractor._antes_de_pedir(url)

    _correr(escenario())

    assert 59.0 < dormidas[0] <= 60.0
    assert 59.0 + extractor.INTERVALO_PLATAFORMA < dormidas[1] <= 60.0 + extractor.INTERVALO_PLATAFORMA


def test_shopify_espera_el_retry_after_completo(monkeypatch, sin_jitter):
    """De punta a punta: un 429 con `Retry-After: 60` se reintenta a los 60 s,
    no a los 30 de antes, y la pausa no se duerme dos veces."""
    reloj = [1000.0]
    dormidas = []

    async def dormir(segundos):
        dormidas.append(segundos)
        reloj[0] += segundos

    monkeypatch.setattr(asyncio, "sleep", dormir)
    monkeypatch.setattr("src.extractors.plataforma.time.monotonic", lambda: reloj[0])
    extractor = ShopifyExtractor()
    cliente = ClienteFalso(429, 200, headers={"retry-after": "60"}, cuerpo=PAGINA_VACIA)

    respuesta = _correr(extractor._get_with_retry(cliente, STOREFRONT, cuerpo_json={"query": "{}"}))

    assert respuesta is not None and respuesta.status_code == 200
    assert dormidas == [60.0]
    assert len(cliente.pedidos) == 2


# --- Jumpseller: límite compartido por la plataforma ------------------------

def test_las_esperas_de_jumpseller_cubren_la_ventana_de_un_minuto(sin_jitter):
    """Los 429 vienen en racimos separados ~60 s: el backoff tiene que alcanzarla."""
    extractor = JumpsellerExtractor(delay_entre_peticiones=2.0)
    esperas = [extractor._calcular_espera(i) for i in range(extractor.MAX_REINTENTOS - 1)]
    assert esperas == [4.0, 8.0, 16.0, 32.0]
    assert sum(esperas) >= 60


def test_un_bloqueo_en_una_tienda_frena_tambien_a_la_otra(dormidas):
    """El límite es de la plataforma: gamequest y magic4ever se bloquean juntas."""
    extractor = JumpsellerExtractor(delay_entre_peticiones=2.0)

    async def escenario():
        await extractor._al_bloquearse("https://gamequest.cl/search?q=x", 30.0)
        await extractor._antes_de_pedir("https://www.magic4ever.cl/search?q=y")

    _correr(escenario())

    assert len(dormidas) == 1
    assert 29.0 < dormidas[0] <= 30.0


def test_sin_bloqueo_las_tiendas_no_se_esperan_entre_si(dormidas):
    """Fuera de un bloqueo ambas siguen en paralelo, sin cerrojo permanente."""
    extractor = JumpsellerExtractor(delay_entre_peticiones=2.0)
    _correr(extractor._antes_de_pedir("https://gamequest.cl/search?q=x"))
    assert dormidas == []


def test_las_tiendas_de_la_plataforma_comparten_un_solo_ritmo(dormidas):
    """Con tres tiendas la plataforma recibe lo mismo que con dos.

    El `delay` es por tienda, así que cada tienda nueva sumaba su ritmo al total
    contra un límite que es de Jumpseller (medido el 2026-10-06: dos tiendas ya
    sumaban 0,39 peticiones/s y 16 respuestas 429 en 40 cartas). Pedidas a la
    vez, la segunda y la tercera esperan su hueco, en orden de llegada.
    """
    extractor = JumpsellerExtractor(delay_entre_peticiones=2.0)
    intervalo = extractor.INTERVALO_PLATAFORMA

    async def escenario():
        for url in ("https://www.magic4ever.cl/search?q=x", "https://gamequest.cl/search?q=x",
                    "https://www.cartaslafortaleza.cl/search?q=x"):
            await extractor._antes_de_pedir(url)

    _correr(escenario())

    # El reloj de la prueba no avanza al dormir: la espera de cada una es la
    # distancia a su hueco reservado.
    assert len(dormidas) == 2
    assert intervalo - 0.1 < dormidas[0] <= intervalo
    assert 2 * intervalo - 0.1 < dormidas[1] <= 2 * intervalo


def test_un_bloqueo_corre_tambien_los_turnos_ya_reservados(dormidas):
    """Tras un 429 el próximo turno no puede caer dentro de la pausa."""
    extractor = JumpsellerExtractor(delay_entre_peticiones=2.0)

    async def escenario():
        await extractor._antes_de_pedir("https://gamequest.cl/search?q=x")
        await extractor._al_bloquearse("https://gamequest.cl/search?q=x", 30.0)
        await extractor._antes_de_pedir("https://www.cartaslafortaleza.cl/search?q=y")
        await extractor._antes_de_pedir("https://www.magic4ever.cl/search?q=z")

    _correr(escenario())

    assert len(dormidas) == 2
    assert 29.0 < dormidas[0] <= 30.0
    assert 29.0 + extractor.INTERVALO_PLATAFORMA < dormidas[1] <= 30.0 + extractor.INTERVALO_PLATAFORMA


def test_la_carta_sobrevive_a_un_bloqueo_y_no_desaparece_de_la_tienda(dormidas):
    """La regresión completa, de punta a punta.

    Con el backoff viejo estos dos 429 agotaban los tres intentos dentro de la
    misma ventana y `Sol Ring` se perdía de gamequest sin dejar rastro. Ahora el
    tercer intento la recupera y la oferta llega igual.
    """
    # Título con atributos, como los publica gamequest: sin ellos el extractor
    # pediría además la ficha del producto (magic4ever) y serían cuatro pedidos.
    html = """
    <article class="theme-block product-block">
      <span class="product-block__sku">C19221NENNM</span>
      <h2 class="product-block__title">
        <a href="/sol-ring-25" class="product-block__name">Sol Ring | Inglés | NM | C19</a>
      </h2>
      <div class="product-block__pricing"><div class="product-block__price">$2.000</div></div>
    </article>
    """
    extractor = JumpsellerExtractor(delay_entre_peticiones=2.0)
    cliente = ClienteFalso(429, 429, 200, cuerpo=html)

    ofertas = _correr(
        extractor._fetch_single_card(cliente, "https://gamequest.cl", "Sol Ring")
    )

    assert len(cliente.pedidos) == 3  # dos bloqueos y la buena
    assert ofertas == [{
        "tienda_url": "https://gamequest.cl",
        "carta_nombre": "Sol Ring",
        "titulo_tienda": "Sol Ring [C19] - Inglés NM No Foil",
        "precio_clp": 2000.0,
        # Jumpseller no publica cantidades: el stock queda en None ("no lo
        # sabemos"), nunca en 0, que significaría agotado.
        "stock": None,
        "url_oferta": "https://gamequest.cl/sol-ring-25",
    }]


def test_la_pausa_compartida_se_queda_con_la_mas_larga(dormidas):
    """Dos bloqueos encadenados no acortan la espera ya acordada."""
    extractor = JumpsellerExtractor(delay_entre_peticiones=2.0)

    async def escenario():
        await extractor._al_bloquearse("https://gamequest.cl/a", 40.0)
        await extractor._al_bloquearse("https://www.magic4ever.cl/b", 5.0)
        await extractor._antes_de_pedir("https://www.magic4ever.cl/c")

    _correr(escenario())

    assert 39.0 < dormidas[0] <= 40.0


# --------------------------------------------------------------------------
# Cortacircuitos: abandonar una tienda caída sin frenar la corrida
# --------------------------------------------------------------------------
#
# Del 2026-08-30: cardnexus devolvía ReadTimeout en TODAS las cartas (44 fallos
# definitivos seguidos, cero ofertas) y agotaba la escalera de reintentos por
# cada una, a 1m25s la carta. Las otras diez tiendas ya habían terminado y la
# corrida no podía cargar nada hasta que esa terminara de fallar.


class ExtractorQueCuenta(BaseExtractor):
    """Pide una URL por carta y devuelve una oferta si la respuesta llegó."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.cartas_pedidas = []

    async def _fetch_single_card(self, client, tienda_url, carta_nombre):
        self.cartas_pedidas.append(carta_nombre)
        r = await self._get_with_retry(client, f"{tienda_url}/buscar?q={carta_nombre}")
        return [] if r is None else [{"carta": carta_nombre}]


class ClienteCaido:
    """Siempre falla, como una tienda que dejó de responder."""

    def __init__(self, excepcion=None):
        self.excepcion = excepcion or httpx.ReadTimeout("")
        self.pedidos = []

    async def get(self, url, follow_redirects=False):
        self.pedidos.append(url)
        raise self.excepcion


def test_una_tienda_caida_se_abandona_y_no_se_recorre_entera(dormidas, caplog):
    ext = ExtractorQueCuenta(delay_entre_peticiones=0)
    cliente = ClienteCaido()
    cartas = [f"Carta {n}" for n in range(40)]

    with caplog.at_level(logging.ERROR):
        resultados = asyncio.run(
            ext._procesar_tienda(cliente, "https://cardnexus.cl", cartas)
        )

    assert resultados == []
    # Se corta en el umbral en vez de recorrer las 40.
    assert len(ext.cartas_pedidas) == BaseExtractor.FALLOS_PARA_ABANDONAR
    assert any("Tienda abandonada" in r.getMessage() for r in caplog.records)


def test_al_abandonar_se_dice_cuantas_cartas_quedaron_sin_buscar(dormidas, caplog):
    ext = ExtractorQueCuenta(delay_entre_peticiones=0)
    cartas = [f"Carta {n}" for n in range(40)]

    with caplog.at_level(logging.ERROR):
        asyncio.run(ext._procesar_tienda(ClienteCaido(), "https://cardnexus.cl", cartas))

    restantes = 40 - BaseExtractor.FALLOS_PARA_ABANDONAR
    assert any(f"se saltan las {restantes} cartas" in r.getMessage() for r in caplog.records)


def test_la_tienda_abandonada_igual_cierra_su_linea_para_el_tablero(dormidas, caplog):
    """Si no, la tarjeta del dashboard se queda girando para siempre."""
    ext = ExtractorQueCuenta(delay_entre_peticiones=0)

    with caplog.at_level(logging.INFO):
        asyncio.run(
            ext._procesar_tienda(ClienteCaido(), "https://cardnexus.cl", [f"C{n}" for n in range(40)])
        )

    assert any("[cardnexus.cl] Tienda terminada:" in r.getMessage() for r in caplog.records)


def test_una_respuesta_buena_reinicia_la_racha(dormidas):
    """Fallos salteados no son una tienda caída: solo cuentan los SEGUIDOS."""
    ext = ExtractorQueCuenta(delay_entre_peticiones=0)

    class ClienteIntermitente:
        """Falla varias veces, responde bien, y vuelve a fallar."""

        def __init__(self):
            self.n = 0

        async def get(self, url, follow_redirects=False):
            self.n += 1
            # Una de cada cuatro peticiones sale bien.
            if self.n % 4 == 0:
                return httpx.Response(200, text="{}", request=httpx.Request("GET", url))
            raise httpx.ReadTimeout("")

    cartas = [f"Carta {n}" for n in range(20)]
    asyncio.run(ext._procesar_tienda(ClienteIntermitente(), "https://cardnexus.cl", cartas))

    # Nunca se abandona: la tienda responde de a ratos.
    assert len(ext.cartas_pedidas) == 20


def test_que_una_tienda_se_caiga_no_abandona_a_la_otra_del_mismo_motor(dormidas):
    """Un mismo extractor atiende varias tiendas (Shopify tres, Jumpseller dos):
    el contador va por host y no por instancia."""
    ext = ExtractorQueCuenta(delay_entre_peticiones=0)

    class ClienteSelectivo:
        async def get(self, url, follow_redirects=False):
            if "cardnexus" in url:
                raise httpx.ReadTimeout("")
            return httpx.Response(200, text="{}", request=httpx.Request("GET", url))

    cartas = [f"Carta {n}" for n in range(20)]
    cliente = ClienteSelectivo()

    caidos = asyncio.run(ext._procesar_tienda(cliente, "https://cardnexus.cl", cartas))
    sanos = asyncio.run(ext._procesar_tienda(cliente, "https://catlotus.cl", cartas))

    assert caidos == []
    assert len(sanos) == 20  # la sana se recorre entera


def test_un_404_no_cuenta_como_tienda_caida(dormidas):
    """Un 404 es una respuesta legítima de una tienda viva: la carta no está."""
    ext = ExtractorQueCuenta(delay_entre_peticiones=0)
    cliente = ClienteFalso(*([404] * 20))

    resultados = asyncio.run(
        ext._procesar_tienda(cliente, "https://cardnexus.cl", [f"C{n}" for n in range(20)])
    )

    assert resultados == []
    assert len(ext.cartas_pedidas) == 20  # se recorre entera, no se abandona


# --- Shopify: la Storefront API frenada ---------------------------------------

class ClienteStorefrontFrenado:
    """La Storefront API responde 429 salvo en las cartas que se indiquen."""

    def __init__(self, cartas_buenas=()):
        self.cartas_buenas = set(cartas_buenas)
        self.consultas = 0

    async def post(self, url, json=None, headers=None):
        self.consultas += 1
        peticion = httpx.Request("POST", url)
        if self.consultas in self.cartas_buenas:
            return httpx.Response(200, text=PAGINA_VACIA, request=peticion)
        return httpx.Response(429, request=peticion)


def test_shopify_se_abandona_si_la_api_frena_todas_las_cartas(dormidas, caplog):
    """El cortacircuitos de siempre: 8 cartas perdidas seguidas abandonan la tienda."""
    ext = ShopifyExtractor(delay_entre_peticiones=0)
    cliente = ClienteStorefrontFrenado()

    with caplog.at_level(logging.ERROR):
        asyncio.run(ext._procesar_tienda(cliente, "https://www.paytowin.cl", ["Sol Ring"] * 30))

    assert cliente.consultas == BaseExtractor.FALLOS_PARA_ABANDONAR * ext.MAX_REINTENTOS
    assert any("Tienda abandonada" in r.getMessage() for r in caplog.records)


def test_shopify_una_consulta_buena_reinicia_la_racha(dormidas):
    """Un freno intermitente no abandona la tienda: cuentan las cartas perdidas SEGUIDAS."""
    ext = ShopifyExtractor(delay_entre_peticiones=0)
    # Cada carta perdida gasta 3 intentos: una buena cada 10 consultas corta la racha.
    cliente = ClienteStorefrontFrenado(cartas_buenas=range(10, 400, 10))

    asyncio.run(ext._procesar_tienda(cliente, "https://www.paytowin.cl", ["Sol Ring"] * 30))

    assert cliente.consultas > BaseExtractor.FALLOS_PARA_ABANDONAR * ext.MAX_REINTENTOS  # no se abandonó


def test_shopify_lleva_una_sola_racha_por_tienda():
    """Con la Storefront API toda petición es la misma consulta: no hay fichas aparte."""
    assert ShopifyExtractor()._familia_peticion(STOREFRONT) == ""
    assert ExtractorDePrueba()._familia_peticion("https://cardnexus.cl/wp-json/x") == ""


def test_un_error_de_graphql_cuenta_para_el_cortacircuitos(dormidas, caplog):
    """Una tienda que corta el acceso público responde 200 con `errors`: tiene que
    abandonarse, no devolver cero cartas como si no tuviera stock."""
    ext = ShopifyExtractor(delay_entre_peticiones=0)
    cuerpo = '{"errors": [{"message": "Access denied", "extensions": {"code": "ACCESS_DENIED"}}]}'
    cliente = ClienteFalso(*([200] * 50), cuerpo=cuerpo)

    with caplog.at_level(logging.ERROR):
        asyncio.run(ext._procesar_tienda(cliente, "https://www.paytowin.cl", ["Sol Ring"] * 30))

    assert len(cliente.pedidos) == BaseExtractor.FALLOS_PARA_ABANDONAR  # sin reintentos: no mejora insistiendo
    assert any("Respuesta con error" in r.getMessage() for r in caplog.records)
    assert any("Tienda abandonada" in r.getMessage() for r in caplog.records)


def test_throttled_se_reintenta_como_un_429(dormidas):
    ext = ShopifyExtractor(delay_entre_peticiones=0)
    frenada = '{"errors": [{"message": "Throttled", "extensions": {"code": "THROTTLED"}}]}'

    class Cliente:
        def __init__(self):
            self.cuerpos = [frenada, PAGINA_VACIA]

        async def post(self, url, json=None, headers=None):
            return httpx.Response(200, text=self.cuerpos.pop(0), request=httpx.Request("POST", url))

    respuesta = _correr(ext._get_with_retry(Cliente(), STOREFRONT, cuerpo_json={"query": "{}"}))
    assert respuesta is not None and "products" in respuesta.text
    assert dormidas  # esperó antes de reintentar


# --- Pausa que escala y tope de tiempo por tienda -----------------------------

@pytest.fixture
def reloj_plataforma(monkeypatch):
    """Un reloj que solo avanza a mano, para el mixin de plataforma."""
    reloj = [1000.0]
    monkeypatch.setattr("src.extractors.plataforma.time.monotonic", lambda: reloj[0])
    return reloj


def _pausa_restante(extractor, reloj) -> float:
    return extractor._pausa_hasta - reloj[0]


def test_si_el_bloqueo_sigue_al_vencer_la_pausa_la_siguiente_dura_el_doble(reloj_plataforma):
    """Regresión del 2026-11-07 a las 20:53: cada reintento tras 60-72 s de
    silencio total volvía a recibir 429; una vez bastaron ~2 min."""
    ext = ShopifyExtractor()
    pausas = []
    for _ in range(5):
        _correr(ext._al_bloquearse("https://www.paytowin.cl/a.js", 60.0))
        pausas.append(_pausa_restante(ext, reloj_plataforma))
        reloj_plataforma[0] = ext._pausa_hasta  # vence la pausa y el bloqueo sigue
    assert pausas == [60.0, 120.0, 240.0, ext.PAUSA_MAXIMA, ext.PAUSA_MAXIMA]


def test_los_429_durante_la_pausa_no_la_escalan(reloj_plataforma):
    """Las otras tiendas que chocan durante la pausa ven el MISMO bloqueo."""
    ext = ShopifyExtractor()
    _correr(ext._al_bloquearse("https://www.paytowin.cl/a.js", 60.0))
    reloj_plataforma[0] += 5
    _correr(ext._al_bloquearse("https://www.oasisgames.cl/b.js", 60.0))
    assert ext._bloqueos_seguidos == {"": 1}
    assert _pausa_restante(ext, reloj_plataforma) == 60.0


def test_una_respuesta_buena_vuelve_la_pausa_a_lo_que_pide_el_servidor(reloj_plataforma):
    ext = ShopifyExtractor()
    for _ in range(3):
        _correr(ext._al_bloquearse("https://www.paytowin.cl/a.js", 60.0))
        reloj_plataforma[0] = ext._pausa_hasta
    _correr(ext._al_responder_bien("https://www.paytowin.cl/b.js"))
    _correr(ext._al_bloquearse("https://www.paytowin.cl/c.js", 60.0))
    assert _pausa_restante(ext, reloj_plataforma) == 60.0


FICHA = "https://www.paytowin.cl/products/city-of-brass-double-masters-2022.js"
BUSQUEDA = "https://www.paytowin.cl/search/suggest.json?q=City%20of%20Brass"


class PlataformaConFamilias(ShopifyExtractor):
    """La cuenta por familia sigue en el mixin, aunque Shopify ya no la use: la
    ejercita una plataforma con búsqueda y fichas aparte, como fue Shopify hasta
    el 2026-11-08."""

    def _familia_peticion(self, url):
        return "ficha" if "/products/" in url else "busqueda"


def test_la_busqueda_sana_no_reinicia_la_escalada_de_las_fichas(reloj_plataforma):
    """Regresión del 2026-11-08 10:53: con la IP castigada, cada `suggest.json`
    con 200 entre dos fichas en 429 devolvía la pausa a 60 s, y el log nunca pasó
    de "2 pausas seguidas" mientras las fichas seguían todas bloqueadas."""
    ext = PlataformaConFamilias()
    pausas = []
    for _ in range(3):
        _correr(ext._al_responder_bien(BUSQUEDA))
        _correr(ext._al_bloquearse(FICHA, 60.0))
        pausas.append(_pausa_restante(ext, reloj_plataforma))
        reloj_plataforma[0] = ext._pausa_hasta
    assert pausas == [60.0, 120.0, 240.0]


def test_una_ficha_buena_si_reinicia_la_escalada(reloj_plataforma):
    ext = PlataformaConFamilias()
    for _ in range(2):
        _correr(ext._al_bloquearse(FICHA, 60.0))
        reloj_plataforma[0] = ext._pausa_hasta
    _correr(ext._al_responder_bien(FICHA))
    _correr(ext._al_bloquearse(FICHA, 60.0))
    assert _pausa_restante(ext, reloj_plataforma) == 60.0


@pytest.fixture
def reloj_que_duerme(monkeypatch):
    """`asyncio.sleep` adelanta el reloj del mixin en vez de esperar."""
    reloj = [1000.0]
    monkeypatch.setattr("src.extractors.plataforma.time.monotonic", lambda: reloj[0])

    async def falsa(segundos):
        reloj[0] += segundos

    monkeypatch.setattr(asyncio, "sleep", falsa)
    return reloj


def test_con_la_ip_castigada_se_abandonan_todas_las_shopify(reloj_que_duerme, sin_jitter, caplog):
    """Regresión del 2026-11-08: con las fichas en 429 tras 60 + 120 + 240 s de
    silencio, las cinco seguían a una carta por minuto hasta su tope de ~1 h. El
    corte vale igual para la Storefront API si algún día también frena."""
    ext = ShopifyExtractor(delay_entre_peticiones=0)
    clientes = {t: ClienteStorefrontFrenado() for t in ("https://www.paytowin.cl", "https://oasisgames.cl")}

    async def correr():
        return await asyncio.gather(*[ext._procesar_tienda(c, t, ["Sol Ring"] * 30) for t, c in clientes.items()])

    with caplog.at_level(logging.WARNING):
        _correr(correr())

    assert ext._plataforma_caida
    mensajes = [r.getMessage() for r in caplog.records]
    assert sum("se abandonan todas sus tiendas" in m for m in mensajes) == 1
    assert sum("abandonada porque su plataforma sigue bloqueada" in m for m in mensajes) == 2
    for c in clientes.values():
        # antes que el cortacircuitos de cada tienda
        assert c.consultas < BaseExtractor.FALLOS_PARA_ABANDONAR * ext.MAX_REINTENTOS


def test_tras_abandonar_la_plataforma_no_sale_ninguna_peticion(dormidas):
    """Las peticiones que esperaban turno o pausa no golpean igual al despertar."""
    ext = ShopifyExtractor(delay_entre_peticiones=0)
    ext._plataforma_caida = True
    cliente = ClienteFalso(200)
    assert _correr(ext._get_with_retry(cliente, STOREFRONT, cuerpo_json={"query": "{}"})) is None
    assert cliente.pedidos == []
    assert ext._fallos_seguidos == {}  # no suma a ninguna racha


def test_jumpseller_nunca_abandona_la_plataforma(reloj_plataforma):
    ext = JumpsellerExtractor(delay_entre_peticiones=2.0)
    for _ in range(10):
        _correr(ext._al_bloquearse("https://gamequest.cl/search?q=x", 30.0))
        reloj_plataforma[0] = ext._pausa_hasta
    assert not ext._plataforma_caida
    assert not ext._tienda_caida("https://gamequest.cl")


def test_jumpseller_no_escala_la_pausa(reloj_plataforma):
    """Su escalera de reintentos está medida contra ventanas de un minuto."""
    ext = JumpsellerExtractor(delay_entre_peticiones=2.0)
    for _ in range(3):
        _correr(ext._al_bloquearse("https://gamequest.cl/search?q=x", 30.0))
        assert _pausa_restante(ext, reloj_plataforma) == 30.0
        reloj_plataforma[0] = ext._pausa_hasta


def test_una_tienda_lenta_pero_viva_se_abandona_por_tiempo(dormidas, caplog, monkeypatch):
    """Regresión del 2026-11-07: las Shopify avanzaban de a una carta por minuto,
    intercalando fichas buenas y perdidas, sin la racha que dispara el
    cortacircuitos, y retenían la corrida entera."""
    reloj = [0.0]

    def avanzar():
        reloj[0] += 100.0  # cada consulta del reloj: 100 s más
        return reloj[0]

    monkeypatch.setattr("src.extractors.base.time.monotonic", avanzar)
    ext = ExtractorQueCuenta(delay_entre_peticiones=0)
    ext.SEGUNDOS_MAXIMOS_POR_CARTA = 30.0  # 10 cartas: 300 s de tope

    with caplog.at_level(logging.INFO):
        resultados = asyncio.run(
            ext._procesar_tienda(ClienteFalso(*([200] * 10)), "https://www.paytowin.cl", [f"C{n}" for n in range(10)])
        )

    # Reloj: inicio en 100; tras cada carta van 100, 200, 300, 400 s → la cuarta
    # pasa el tope de 300 y se dejan las 6 restantes.
    assert len(ext.cartas_pedidas) == 4
    assert len(resultados) == 4  # lo traído se conserva
    assert any("se saltan las 6 cartas" in r.getMessage() for r in caplog.records)
    mensajes = [r.getMessage() for r in caplog.records]
    assert any("abandonada por tiempo" in m for m in mensajes)
    assert any("[paytowin.cl] Tienda terminada:" in m for m in mensajes)


# --- La tienda se mudó ------------------------------------------------------
#
# El 2026-11-14 reino-eldrazi.cl se mudó a `www.` y dejó Shopify. El POST a su
# Storefront API respondía 301, la base lo trataba como un 5xx (tres intentos
# por carta) y el log decía "Fallo definitivo" ocho cartas seguidas sin decir
# nunca adónde apuntaba la redirección.

REINO = "https://reino-eldrazi.cl"
REINO_API = f"{REINO}/api/2026-10/graphql.json"


class ExtractorQuePostea(ExtractorQueCuenta):
    """Como `ExtractorQueCuenta`, pero por POST: el caso de las API GraphQL."""

    async def _fetch_single_card(self, client, tienda_url, carta_nombre):
        self.cartas_pedidas.append(carta_nombre)
        r = await self._get_with_retry(client, REINO_API, cuerpo_json={"query": carta_nombre})
        return [] if r is None else [{"carta": carta_nombre}]


def test_una_redireccion_en_un_post_abandona_la_tienda_a_la_primera(dormidas, caplog):
    ext = ExtractorQuePostea(delay_entre_peticiones=0)
    cliente = ClienteFalso(*([301] * 20), headers={"location": "https://www.reino-eldrazi.cl/api/2026-10/graphql.json"})

    with caplog.at_level(logging.ERROR):
        asyncio.run(ext._procesar_tienda(cliente, REINO, [f"Carta {n}" for n in range(158)]))

    # Un solo pedido: reintentar una redirección no la cambia.
    assert cliente.pedidos == [REINO_API]
    assert ext.cartas_pedidas == ["Carta 0"]
    assert dormidas == []
    mensajes = [r.getMessage() for r in caplog.records]
    assert any("responde 301 hacia https://www.reino-eldrazi.cl/api" in m for m in mensajes)
    assert any(
        "Tienda abandonada porque su dirección redirige a https://www.reino-eldrazi.cl" in m
        for m in mensajes
    )


def test_la_redireccion_de_una_tienda_no_abandona_a_las_demas(dormidas):
    ext = ExtractorQuePostea(delay_entre_peticiones=0)
    asyncio.run(ext._get_with_retry(
        ClienteFalso(301, headers={"location": "https://otro.cl/x"}), REINO_API, cuerpo_json={}
    ))
    assert ext._tienda_caida(REINO)
    assert ext._tienda_caida("https://www.reino-eldrazi.cl")  # el contador no distingue `www.`
    assert not ext._tienda_caida("https://www.paytowin.cl")


class ClienteQueRedirige:
    """Un GET que llega a otro dominio, como lo deja `follow_redirects=True`."""

    def __init__(self, destino: str):
        self.destino = destino
        self.pedidos = []

    async def get(self, url, follow_redirects=False):
        self.pedidos.append(url)
        salto = httpx.Response(301, headers={"location": self.destino}, request=httpx.Request("GET", url))
        final = httpx.Response(200, text="ok", request=httpx.Request("GET", self.destino))
        final.history = [salto]
        return final


def test_un_get_que_cambia_de_dominio_sigue_y_avisa_una_vez(dormidas, caplog):
    ext = ExtractorQueCuenta(delay_entre_peticiones=0)
    cliente = ClienteQueRedirige("https://www.reino-eldrazi.cl/search?q=x")

    with caplog.at_level(logging.WARNING):
        resultados = asyncio.run(ext._procesar_tienda(cliente, REINO, ["A", "B", "C"]))

    assert len(resultados) == 3  # la respuesta sirve: no se abandona
    avisos = [r.getMessage() for r in caplog.records if "cambió de dominio" in r.getMessage()]
    assert len(avisos) == 1
    assert "reino-eldrazi.cl redirige a www.reino-eldrazi.cl" in avisos[0]


def test_un_get_que_solo_cambia_de_ruta_no_avisa(dormidas, caplog):
    ext = ExtractorQueCuenta(delay_entre_peticiones=0)
    with caplog.at_level(logging.WARNING):
        asyncio.run(ext._get_with_retry(ClienteQueRedirige(f"{REINO}/otra"), f"{REINO}/buscar"))
    assert not any("cambió de dominio" in r.getMessage() for r in caplog.records)


# --- La tienda cambió de formato ---------------------------------------------

def test_el_formato_lleva_su_propia_racha_que_un_200_no_reinicia():
    """Cada página irreconocible llega con 200: con una sola racha, el 200 la
    reiniciaba y la tienda devolvía cero cartas sin abandonarse nunca."""
    ext = ExtractorDePrueba(delay_entre_peticiones=0)
    url = "https://marketplace.scry.cl/filtros?nombre_carta=Sol&pagina=1"
    for _ in range(BaseExtractor.FALLOS_PARA_ABANDONAR - 1):
        ext._anotar_exito(url)  # lo que hace `_get_with_retry` con el 200
        ext._formato_no_reconocido(url, "el listado")
    assert not ext._tienda_caida(url)

    ext._anotar_exito(url)
    ext._formato_no_reconocido(url, "el listado")
    assert ext._tienda_caida(url)
    assert "sin el formato esperado" in ext._motivo_caida(url)


def test_una_pagina_reconocida_reinicia_la_racha_de_formato():
    ext = ExtractorDePrueba(delay_entre_peticiones=0)
    url = "https://www.cartasmagicsur.cl/catalogo?q=x&page=1"
    for _ in range(BaseExtractor.FALLOS_PARA_ABANDONAR - 1):
        ext._formato_no_reconocido(url, "el listado")
    ext._formato_reconocido(url)
    ext._formato_no_reconocido(url, "el listado")
    assert not ext._tienda_caida(url)
