"""Bot de Telegram (`src/bot_telegram.py`): qué pide un mensaje, a quién se le
responde, cómo se cuenta el resultado y el bucle de long polling.

Sin red: Telegram es un `httpx.MockTransport` y la búsqueda se reemplaza por un
resultado armado con las ofertas reales de "Dwight Schrute, Hay King" (sondeo
del 2026-09-30, las mismas de `test_busqueda.py`).
"""
import json
from datetime import date, datetime, timezone

import httpx
import pandas as pd
import pytest

from src.alertas import ConfigTelegram
from src.bot_telegram import (
    AYUDA,
    ClienteTelegram,
    Pedido,
    TokenInvalido,
    atender,
    botones_busqueda,
    escuchar,
    formatear_resultado,
    interpretar,
    leyenda_busqueda,
)
from src.busqueda import (
    CartaNoEncontrada,
    CartaResuelta,
    Extraccion,
    ResultadoBusqueda,
    armar_ofertas,
    carta_desde_scryfall,
    dolar_efectivo_por_oferta,
    marcar_impresion,
)
from src.analytics.dolar_efectivo import calcular_benchmark_dolar_efectivo

CONFIG = ConfigTelegram("123:ABC", "42")
TASA = 800.0

DWIGHT = {
    "name": "Heliod, Sun-Crowned", "flavor_name": "Dwight Schrute, Hay King",
    "set": "sld", "set_name": "Secret Lair Drop", "collector_number": "2165",
}
IMPRESIONES = [
    {"name": "Heliod, Sun-Crowned", "set": "thb", "collector_number": "18"},
    DWIGHT,
    {"name": "Heliod, Sun-Crowned", "set": "sld", "collector_number": "214"},
]
CONDICIONES = pd.DataFrame([
    {"Tienda": "catlotus.cl", "_url": "https://www.catlotus.cl", "Comision_Pct": 0, "Costo_Entrega": 0.0},
    {"Tienda": "paytowin.cl", "_url": "https://www.paytowin.cl", "Comision_Pct": 0, "Costo_Entrega": 0.0},
    {"Tienda": "cardkingdom.com", "_url": "https://www.cardkingdom.com", "Comision_Pct": 0, "Costo_Entrega": 0.0},
])


def _registro(tienda, titulo, precio, url=None):
    return {"tienda_url": tienda, "carta_nombre": "Heliod, Sun-Crowned", "titulo_tienda": titulo,
            "precio_clp": precio, "stock": None, "url_oferta": url}


def _resultado(registros) -> ResultadoBusqueda:
    """Lo que devolvería `buscar_carta`, sin red ni base."""
    carta = carta_desde_scryfall("Dwight Schrute, Hay King", DWIGHT, IMPRESIONES)
    df, descartadas = armar_ofertas(registros, carta, CONDICIONES)
    if df.empty:
        return ResultadoBusqueda(carta, df, None, TASA, date(2026, 9, 30), descartadas)
    df["Elegible"] = True
    df["Motivo_Descarte"] = ""
    df = marcar_impresion(df, carta)
    ganadora = calcular_benchmark_dolar_efectivo(df, TASA, canasta=6, tolerancia=0.15)
    mejor = ganadora.iloc[0] if not ganadora.empty else None
    ofertas = dolar_efectivo_por_oferta(df, TASA, canasta=6, tolerancia=0.15)
    return ResultadoBusqueda(carta, ofertas, mejor, TASA, date(2026, 9, 30), descartadas)


REGISTROS_DWIGHT = [
    _registro("https://www.catlotus.cl",
              "Heliod, Sun-Crowned [Secret Lair] - Inglés NM No Foil #2165", 35850),
    _registro("https://www.paytowin.cl",
              "Heliod, Sun-Crowned [Secret Lair] - Inglés NM No Foil", 30000,
              "https://www.paytowin.cl/products/heliod-sun-crowned-secret-lair-drop-series"),
    _registro("https://www.catlotus.cl",
              "Heliod, Sun-Crowned [Theros Beyond Death] - Inglés NM No Foil", 9000),
    _registro("https://www.cardkingdom.com",
              "Heliod, Sun-Crowned [Secret Lair] - EN NM No Foil", 34.99 * TASA,
              "https://www.cardkingdom.com/mtg/secret-lair/heliod-sun-crowned-2165-dwight-schrute-hay-king-non-foil"),
]


# --- Qué pide un mensaje ---------------------------------------------------------

@pytest.mark.parametrize("texto, pedido", [
    ("Sol Ring", Pedido("buscar", "Sol Ring")),
    ("  Dwight   Schrute, Hay King ", Pedido("buscar", "Dwight Schrute, Hay King")),
    ("/buscar Sol Ring", Pedido("buscar", "Sol Ring")),
    ("/start", Pedido("ayuda")),
    ("/ayuda@mtg_tracker_bot", Pedido("ayuda")),
    ("/buscar", Pedido("ayuda")),
    ("/otra cosa", Pedido("ayuda")),
    ("x" * 200, Pedido("ayuda")),
    ("", None),
    (None, None),
])
def test_interpretar(texto, pedido):
    assert interpretar(texto) == pedido


# --- A quién se le responde --------------------------------------------------------

class TelegramFalso:
    def __init__(self, foto_rota=False):
        self.enviados = []
        self.fotos = []
        self.foto_rota = foto_rota

    def enviar(self, chat_id, texto, responder_a=None):
        self.enviados.append((chat_id, texto, responder_a))

    def enviar_foto(self, chat_id, png, leyenda, botones, responder_a=None):
        if self.foto_rota:
            raise httpx.HTTPStatusError("400", request=None, response=None)
        self.fotos.append((chat_id, png, leyenda, botones, responder_a))


@pytest.fixture(autouse=True)
def _sin_scryfall(monkeypatch):
    """La imagen de la carta se baja de Scryfall: en la suite no hay red."""
    monkeypatch.setattr("src.bot_telegram.imagen_de_busqueda", lambda resultado: None)


def _mensaje(texto, chat_id=42, fecha=None):
    return {"message_id": 7, "chat": {"id": chat_id}, "from": {"username": "alguien"},
            "date": fecha or int(datetime.now(timezone.utc).timestamp()), "text": texto}


def _no_buscar(nombre):
    raise AssertionError("no debió buscar")


def test_un_chat_ajeno_no_recibe_respuesta_ni_dispara_busquedas():
    """Cualquiera puede encontrar el bot: no puede usar el equipo contra las tiendas."""
    telegram = TelegramFalso()
    atender(_mensaje("Sol Ring", chat_id=999), CONFIG, telegram, buscar=_no_buscar)
    assert telegram.enviados == []


def test_la_ayuda_no_busca():
    telegram = TelegramFalso()
    atender(_mensaje("/start"), CONFIG, telegram, buscar=_no_buscar)
    assert telegram.enviados == [(42, AYUDA, 7)]


def test_una_busqueda_avisa_y_despues_responde_con_el_resultado():
    telegram = TelegramFalso()
    pedidos = []

    def buscar(nombre):
        pedidos.append(nombre)
        return _resultado(REGISTROS_DWIGHT)

    atender(_mensaje("Dwight Schrute, Hay King"), CONFIG, telegram, buscar=buscar)

    assert pedidos == ["Dwight Schrute, Hay King"]
    [(_, aviso, _)] = telegram.enviados
    assert "Buscando" in aviso
    [(chat_id, png, leyenda, _, responde_a)] = telegram.fotos
    assert (chat_id, responde_a) == (42, 7)
    assert png.startswith(b"\x89PNG")
    assert "$35.850 en catlotus.cl" in leyenda


def test_si_la_imagen_no_sale_responde_con_texto():
    """La imagen no puede costar la respuesta."""
    telegram = TelegramFalso(foto_rota=True)
    atender(_mensaje("Dwight Schrute, Hay King"), CONFIG, telegram, buscar=lambda n: _resultado(REGISTROS_DWIGHT))

    respuesta = telegram.enviados[-1][1]
    assert "Mejor compra" in respuesta and "catlotus.cl" in respuesta


def test_una_carta_que_scryfall_no_conoce_se_contesta():
    telegram = TelegramFalso()

    def buscar(nombre):
        raise CartaNoEncontrada(nombre)

    atender(_mensaje("Asdfgh"), CONFIG, telegram, buscar=buscar)
    assert "No encontré" in telegram.enviados[-1][1]


def test_una_busqueda_que_revienta_se_contesta_y_no_tumba_el_bot():
    telegram = TelegramFalso()

    def buscar(nombre):
        raise KeyError("Precio_CLP")

    atender(_mensaje("Sol Ring"), CONFIG, telegram, buscar=buscar)
    assert "Falló la búsqueda" in telegram.enviados[-1][1] and "KeyError" in telegram.enviados[-1][1]


# --- Cómo se cuenta -------------------------------------------------------------

def test_la_mejor_compra_es_la_impresion_pedida_y_no_la_mas_barata():
    """paytowin publica el SLD sin número a $30.000: puede ser la #214."""
    mensaje = formatear_resultado(_resultado(REGISTROS_DWIGHT))

    mejor = mensaje.split("Mejor compra", 1)[1].split("\n\n", 1)[0]
    assert "catlotus.cl" in mejor and "$35.850" in mejor
    assert "SLD #2165 «Dwight Schrute, Hay King»" in mensaje
    assert "Puede ser esta impresión (1)" in mensaje and "paytowin.cl" in mensaje
    assert "1 oferta(s) más no compiten, 1 de otra impresión" in mensaje
    # El enlace de la oferta va en la tienda, escapado para el HTML de Telegram.
    assert '<a href="https://www.paytowin.cl/products/heliod-sun-crowned-secret-lair-drop-series">' in mensaje
    assert "Card Kingdom</b>: NM US$34,99" in mensaje
    assert "pricelist de CK del 30-09" in mensaje


def test_sin_ofertas_lo_dice():
    mensaje = formatear_resultado(_resultado([]))
    assert "Ninguna tienda la tiene en stock" in mensaje


def test_un_pedido_respondido_tarde_lo_avisa():
    """Con el equipo suspendido, Telegram guarda el mensaje y se responde al despertar."""
    resultado = _resultado(REGISTROS_DWIGHT)
    assert "Pedida hace 3,5 h" in formatear_resultado(resultado, pedido_hace_min=210)
    assert "Pedida hace" not in formatear_resultado(resultado, pedido_hace_min=1)


def test_el_nombre_se_escapa():
    carta = CartaResuelta(nombre="R&D's <Secret> Lair")
    resultado = ResultadoBusqueda(carta, pd.DataFrame(), None, TASA)
    assert "R&amp;D&#x27;s &lt;Secret&gt; Lair" in formatear_resultado(resultado)


def _resultado_con_enlaces() -> ResultadoBusqueda:
    """Rhystic Study en tres tiendas, cada una con su enlace."""
    carta = CartaResuelta(nombre="Rhystic Study")
    registros = [
        {"tienda_url": tienda, "carta_nombre": "Rhystic Study", "titulo_tienda": titulo,
         "precio_clp": precio, "stock": 1, "url_oferta": url}
        for tienda, titulo, precio, url in [
            ("https://www.catlotus.cl", "Rhystic Study [Prophecy] - Inglés NM No Foil", 66000,
             "https://www.catlotus.cl/rhystic-en"),
            ("https://www.catlotus.cl", "Rhystic Study [Prophecy] - Español NM No Foil", 60000,
             "https://www.catlotus.cl/rhystic-es"),
            ("https://www.paytowin.cl", "Rhystic Study [Prophecy] - Inglés LP No Foil", 70000,
             "https://www.paytowin.cl/rhystic"),
            ("https://www.cardkingdom.com", "Rhystic Study [Prophecy] - EN NM No Foil", 90 * TASA, None),
        ]
    ]
    df, _ = armar_ofertas(registros, carta, CONDICIONES)
    df["Elegible"] = True
    df["Motivo_Descarte"] = ""
    mejor = calcular_benchmark_dolar_efectivo(df, TASA, canasta=6, tolerancia=0.15).iloc[0]
    ofertas = dolar_efectivo_por_oferta(df, TASA, canasta=6, tolerancia=0.15)
    return ResultadoBusqueda(carta, ofertas, mejor, TASA, date(2026, 9, 30))


def test_los_botones_llevan_a_la_mejor_compra_primero():
    """La preferida (inglesa NM) va primero aunque la española sea más barata."""
    assert botones_busqueda(_resultado_con_enlaces()) == [
        ("🛒 $66.000 · catlotus.cl", "https://www.catlotus.cl/rhystic-en"),
        ("🛒 $60.000 · catlotus.cl", "https://www.catlotus.cl/rhystic-es"),
        ("🛒 $70.000 · paytowin.cl", "https://www.paytowin.cl/rhystic"),
    ]
    # Una oferta sin enlace no tiene a dónde llevar.
    assert botones_busqueda(_resultado(REGISTROS_DWIGHT)) == []


def test_la_leyenda_es_la_respuesta_en_una_linea():
    leyenda = leyenda_busqueda(_resultado_con_enlaces())
    assert leyenda.startswith("🔎 <b>Rhystic Study</b>")
    assert '$66.000 en <a href="https://www.catlotus.cl/rhystic-en">catlotus.cl</a>' in leyenda
    assert "pagas $733 por US$1" in leyenda
    assert "Ninguna tienda la tiene" in leyenda_busqueda(_resultado([]))


# --- El bucle ------------------------------------------------------------------

class TelegramMock:
    """La Bot API detrás de un `MockTransport`: entrega `lotes` en orden."""

    def __init__(self, lotes):
        self.lotes = list(lotes)
        self.pedidos = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        metodo = request.url.path.rsplit("/", 1)[-1]
        # Las fotos van en multipart: se guarda el cuerpo crudo.
        es_json = request.headers.get("content-type", "").startswith("application/json")
        cuerpo = json.loads(request.content or b"{}") if es_json else request.content
        self.pedidos.append((metodo, cuerpo))
        if metodo == "getUpdates":
            lote = self.lotes.pop(0) if self.lotes else []
            if isinstance(lote, int):
                return httpx.Response(lote, json={"ok": False, "description": "x"})
            if isinstance(lote, Exception):
                raise lote
            return httpx.Response(200, json={"ok": True, "result": lote})
        return httpx.Response(200, json={"ok": True, "result": {}})

    def metodos(self, nombre):
        return [c for m, c in self.pedidos if m == nombre]


@pytest.fixture(autouse=True)
def _sin_silenciar(monkeypatch):
    """`escuchar` baja a WARNING los loggers de los extractores para todo el
    proceso; en la suite eso rompería las pruebas que leen el avance del log."""
    monkeypatch.setattr("src.bot_telegram.silenciar_avance", lambda: None)


def _escuchar(mock, vueltas, buscar=_no_buscar):
    pausas = []
    escuchar(CONFIG, ClienteTelegram(CONFIG, transporte=httpx.MockTransport(mock)),
             buscar=buscar, vueltas=vueltas, dormir=pausas.append)
    return pausas


def test_responde_y_confirma_el_mensaje_en_el_pedido_siguiente():
    mock = TelegramMock([[{"update_id": 500, "message": _mensaje("/ayuda")}], []])
    _escuchar(mock, vueltas=2)

    pedidos = mock.metodos("getUpdates")
    assert "offset" not in pedidos[0]  # al arrancar llega lo pendiente
    assert pedidos[1]["offset"] == 501
    assert pedidos[0]["timeout"] == 50
    assert [e["chat_id"] for e in mock.metodos("sendMessage")] == [42]


def test_una_busqueda_se_responde_con_una_foto_que_cita_el_mensaje():
    mock = TelegramMock([[{"update_id": 500, "message": _mensaje("Rhystic Study")}]])
    _escuchar(mock, vueltas=1, buscar=lambda nombre: _resultado_con_enlaces())

    [aviso] = mock.metodos("sendMessage")
    assert "Buscando" in aviso["text"]
    [foto] = mock.metodos("sendPhoto")
    assert b'filename="busqueda.png"' in foto and b"\x89PNG" in foto
    assert b'"message_id": 7' in foto  # responde citando el pedido
    assert b"inline_keyboard" in foto and b"https://www.catlotus.cl/rhystic-en" in foto


def test_un_error_de_red_espera_y_sigue():
    mock = TelegramMock([httpx.ConnectError("sin red"), httpx.ReadTimeout("dormido"), []])
    pausas = _escuchar(mock, vueltas=3)
    assert pausas == [5.0, 10.0]


def test_otra_instancia_escuchando_espera_un_minuto():
    mock = TelegramMock([409, []])
    assert _escuchar(mock, vueltas=2) == [60.0]


def test_un_token_invalido_no_se_reintenta():
    mock = TelegramMock([401])
    with pytest.raises(TokenInvalido):
        _escuchar(mock, vueltas=3)


def test_la_preferencia_se_explica_solo_si_le_gano_a_una_mas_barata():
    """La inglesa NM gana sobre una española NM 10% más barata (dentro del 15%)."""
    carta = CartaResuelta(nombre="Rhystic Study")
    registros = [
        {"tienda_url": "https://www.catlotus.cl", "carta_nombre": "Rhystic Study",
         "titulo_tienda": "Rhystic Study [Prophecy] - Inglés NM No Foil", "precio_clp": 66000,
         "stock": 1, "url_oferta": None},
        {"tienda_url": "https://www.catlotus.cl", "carta_nombre": "Rhystic Study",
         "titulo_tienda": "Rhystic Study [Prophecy] - Español NM No Foil", "precio_clp": 60000,
         "stock": 1, "url_oferta": None},
    ]
    df, _ = armar_ofertas(registros, carta, CONDICIONES)
    df["Elegible"] = True
    df["Motivo_Descarte"] = ""
    mejor = calcular_benchmark_dolar_efectivo(df, TASA, canasta=6, tolerancia=0.15).iloc[0]
    ofertas = dolar_efectivo_por_oferta(df, TASA, canasta=6, tolerancia=0.15)

    mensaje = formatear_resultado(ResultadoBusqueda(carta, ofertas, mejor, TASA))
    assert "$66.000" in mensaje.split("Mejor compra", 1)[1].split("\n\n", 1)[0]
    assert "preferida sobre una más barata" in mensaje
    assert "preferida" not in formatear_resultado(_resultado(REGISTROS_DWIGHT))
