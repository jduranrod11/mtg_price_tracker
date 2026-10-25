"""El chat de WhatsApp por Telegram: el bot recibe el archivo exportado, y la
alerta de cada corrida recuerda exportar los grupos antes de que sus mensajes
temporales se borren.

Sin red: Telegram es un `httpx.MockTransport` o un cliente falso, y la
importación se reemplaza por un resumen armado a mano.
"""
import io
from datetime import datetime, timezone

import httpx
import pandas as pd
from PIL import Image

from src.alertas import (
    Alertas,
    ConfigTelegram,
    ResumenCorrida,
    armar_alertas,
    formatear_mensaje,
    leyenda_corrida,
)
from src.bot_telegram import ClienteTelegram, atender, formatear_importacion
from src.imagenes_telegram import dibujar_corrida
from src.importar_whatsapp import ResumenImportacion
from src.whatsapp import ExportacionInvalida

CONFIG = ConfigTelegram("123:ABC", "42")
CORRIDA = ResumenCorrida("20260925_120000", estado="ok")
PENDIENTE = {"grupo": "Magic the Gathering Chile", "dias": 5.2, "exportar": True, "perdiendo": False,
             "vence": datetime(2026, 10, 27, tzinfo=timezone.utc)}
PERDIENDO = {**PENDIENTE, "dias": 9.0, "perdiendo": True}


def _resumen() -> ResumenImportacion:
    cartas = pd.DataFrame([
        {"Carta": "Smothering Tithe", "URL": "https://manabox.app/decks/A", "Precio_CLP": 52_492.0,
         "Factor_CK": 750.0, "Precio_Tienda": 59_118.0, "Ahorro_CLP": 6_626.0},
        {"Carta": "Squirrel Mob", "URL": "https://manabox.app/decks/B", "Precio_CLP": 4_392.0,
         "Factor_CK": 800.0, "Precio_Tienda": 2_600.0, "Ahorro_CLP": -1_792.0},
        {"Carta": "Demonic Tutor", "URL": "https://moxfield.com/decks/C", "Precio_CLP": float("nan"),
         "Factor_CK": float("nan"), "Precio_Tienda": 74_868.0, "Ahorro_CLP": float("nan")},
    ])
    return ResumenImportacion(
        grupo="Compra y Venta cerca de PiedraBruja", mensajes=281,
        ultimo_mensaje=datetime(2026, 10, 25, 16, 16, tzinfo=timezone.utc),
        en_venta=35, mazos=7, nuevas=35, bajadas=34,
        fallidas=[("https://moxfield.com/decks/X", "404")], cartas=cartas,
    )


# --- El bot recibe el archivo -------------------------------------------------

class TelegramFalso:
    def __init__(self, contenido=b"chat"):
        self.enviados = []
        self.pedidos_archivo = []
        self.contenido = contenido

    def enviar(self, chat_id, texto, responder_a=None):
        self.enviados.append(texto)

    def bajar_archivo(self, file_id):
        self.pedidos_archivo.append(file_id)
        return self.contenido


def _mensaje_con_archivo(nombre="WhatsApp Chat with Magic Chile.txt", tamano=50_000, chat=42):
    return {"message_id": 7, "chat": {"id": chat}, "date": 0,
            "document": {"file_id": "F1", "file_name": nombre, "file_size": tamano}}


def test_importa_el_archivo_y_responde_con_las_cartas():
    telegram = TelegramFalso(b"contenido del chat")
    recibidos = []

    def importar(nombre, contenido):
        recibidos.append((nombre, contenido))
        return _resumen(), [PENDIENTE]

    atender(_mensaje_con_archivo(), CONFIG, telegram, importar=importar)

    assert recibidos == [("WhatsApp Chat with Magic Chile.txt", b"contenido del chat")]
    assert telegram.enviados[0].startswith("📥 Importando")
    respuesta = telegram.enviados[-1]
    assert "Compra y Venta cerca de PiedraBruja" in respuesta
    assert "35 lista(s) en venta" in respuesta and "7 de mazos completos" in respuesta
    assert "1 más barata(s) que la mejor tienda" in respuesta
    assert '🟢 <a href="https://manabox.app/decks/A">Smothering Tithe</a> $52.492 (CK750)' in respuesta
    assert "ahorras $6.626" in respuesta
    assert "Demonic Tutor</a> precio a consultar" in respuesta
    assert "Falta exportar <b>Magic the Gathering Chile</b>" in respuesta


def test_un_archivo_que_no_es_chat_no_se_baja():
    telegram = TelegramFalso()
    atender(_mensaje_con_archivo("foto.jpg"), CONFIG, telegram, importar=lambda n, c: (_ for _ in ()).throw(AssertionError))
    assert telegram.pedidos_archivo == []
    assert "no es un chat exportado" in telegram.enviados[-1]


def test_un_archivo_enorme_no_se_baja():
    telegram = TelegramFalso()
    atender(_mensaje_con_archivo(tamano=50 * 1024 * 1024), CONFIG, telegram, importar=lambda n, c: None)
    assert telegram.pedidos_archivo == []
    assert "Sin archivos" in telegram.enviados[-1]


def test_un_txt_que_no_es_de_whatsapp_se_explica():
    telegram = TelegramFalso()

    def importar(nombre, contenido):
        raise ExportacionInvalida("No encontré mensajes de WhatsApp en el archivo.")

    atender(_mensaje_con_archivo(), CONFIG, telegram, importar=importar)
    assert telegram.enviados[-1] == "⚠️ No encontré mensajes de WhatsApp en el archivo."


def test_un_archivo_de_otro_chat_se_ignora():
    telegram = TelegramFalso()
    atender(_mensaje_con_archivo(chat=999), CONFIG, telegram, importar=lambda n, c: None)
    assert telegram.enviados == [] and telegram.pedidos_archivo == []


def test_el_cliente_baja_el_archivo_por_getfile():
    pedidos = []

    def responder(pedido: httpx.Request) -> httpx.Response:
        pedidos.append(str(pedido.url))
        if pedido.url.path.endswith("/getFile"):
            return httpx.Response(200, json={"ok": True, "result": {"file_path": "documents/file_1.txt"}})
        return httpx.Response(200, content=b"10/20/26, 09:06 - +56 9: hola")

    cliente = ClienteTelegram(CONFIG, transporte=httpx.MockTransport(responder))
    assert cliente.bajar_archivo("F1") == b"10/20/26, 09:06 - +56 9: hola"
    assert pedidos[-1] == "https://api.telegram.org/file/bot123:ABC/documents/file_1.txt"


def test_sin_cartas_de_la_wishlist_lo_dice():
    resumen = _resumen()
    resumen.cartas = pd.DataFrame()
    assert "Ninguna carta de tu wishlist" in formatear_importacion(resumen, [])


# --- El recordatorio en la alerta ---------------------------------------------

def test_la_alerta_recuerda_exportar():
    alertas = armar_alertas(pd.DataFrame(), pd.DataFrame(), CORRIDA, whatsapp_por_exportar=[PENDIENTE])
    assert alertas.hay_novedades
    assert "Exporta el chat de WhatsApp «Magic the Gathering Chile»" in formatear_mensaje(alertas)
    assert "hace 5 días y los mensajes se borran a los 7" in formatear_mensaje(alertas)
    assert "💬 Exporta el chat de WhatsApp <b>Magic the Gathering Chile</b>" in leyenda_corrida(alertas)


def test_pasado_el_plazo_dice_que_se_estan_borrando():
    alertas = Alertas(corrida=CORRIDA, whatsapp_por_exportar=[PERDIENDO])
    assert "ya se están borrando mensajes" in formatear_mensaje(alertas)


def test_sin_grupos_por_exportar_no_hay_aviso():
    alertas = Alertas(corrida=CORRIDA)
    assert "WhatsApp" not in formatear_mensaje(alertas) and "WhatsApp" not in leyenda_corrida(alertas)
    assert not alertas.hay_novedades


def test_la_imagen_crece_con_el_aviso():
    sin = Image.open(io.BytesIO(dibujar_corrida(Alertas(corrida=CORRIDA))))
    con = Image.open(io.BytesIO(dibujar_corrida(Alertas(corrida=CORRIDA, whatsapp_por_exportar=[PENDIENTE]))))
    assert con.height > sin.height
