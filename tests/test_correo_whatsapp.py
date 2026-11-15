"""Los chats de WhatsApp que el teléfono deja en un borrador de Gmail (`src/correo_whatsapp.py`).

Sin red: Gmail es un IMAP falso que responde como el real (carpetas con
nombre en español y atributos RFC 6154, adjunto con guiones bajos como el que
llegó el 2026-10-26).
"""
import imaplib
import io
import zipfile
from email.message import EmailMessage

import pytest

from src.alertas import ConfigTelegram
from src.bot_telegram import escuchar, revisor_de_correo
from src.correo_whatsapp import (
    BuzonGmail,
    ConfigGmail,
    CorreoNoDisponible,
    carpeta_especial,
    es_chat,
    leer_config,
    revisar_borradores,
)
from src.whatsapp import ExportacionInvalida

CONFIG = ConfigGmail("yo@gmail.com", "abcdabcdabcdabcd")
NOMBRE_ADJUNTO = "WhatsApp_Chat_with_Compra_y_Venta_Magic_The_Gathering_cerca_de_PiedraBruja.zip"
CARPETAS = [
    b'(\\HasNoChildren) "/" "INBOX"',
    b'(\\All \\HasNoChildren) "/" "[Gmail]/Todos"',
    b'(\\Drafts \\HasNoChildren) "/" "[Gmail]/Borradores"',
    b'(\\HasNoChildren \\Trash) "/" "[Gmail]/Papelera"',
]


def _zip_del_chat() -> bytes:
    contenido = io.BytesIO()
    # Fecha fija: con un nombre a secas `writestr` guarda la hora actual (resolución de
    # 2 s), y las dos llamadas de una prueba podían caer en lados distintos de ese tic y
    # dar bytes distintos. Fallaba de vez en cuando en la suite completa (2026-11-15).
    entrada = zipfile.ZipInfo("WhatsApp Chat with Compra y Venta.txt", date_time=(2026, 10, 20, 9, 6, 0))
    with zipfile.ZipFile(contenido, "w") as z:
        z.writestr(entrada, "10/20/26, 09:06 - +56 9 0000 0001: Vendo CK750\n")
    return contenido.getvalue()


def _borrador(asunto: str, adjunto: str, contenido: bytes, tipo=("application", "zip")) -> bytes:
    mensaje = EmailMessage()
    mensaje["Subject"] = asunto
    mensaje.set_content("")
    mensaje.add_attachment(contenido, maintype=tipo[0], subtype=tipo[1], filename=adjunto)
    return mensaje.as_bytes()


class ImapFalso:
    def __init__(self, borradores: dict, clave_correcta: bool = True):
        self.borradores = dict(borradores)
        self.clave_correcta = clave_correcta
        self.movidos = []
        self.seleccionada = None

    def __call__(self, servidor):
        assert servidor == "imap.gmail.com"
        return self

    def login(self, usuario, clave):
        if not self.clave_correcta:
            raise imaplib.IMAP4.error(b"[AUTHENTICATIONFAILED] Invalid credentials (Failure)")
        return "OK", [b"logged in"]

    def list(self):
        return "OK", CARPETAS

    def select(self, carpeta):
        self.seleccionada = carpeta
        return "OK", [str(len(self.borradores)).encode()]

    def uid(self, comando, *args):
        if comando == "SEARCH":
            return "OK", [b" ".join(self.borradores)]
        if comando == "FETCH":
            uid, que = args
            crudo = self.borradores[uid]
            if que == "(RFC822.SIZE)":
                return "OK", [b"1 (UID " + uid + b" RFC822.SIZE " + str(len(crudo)).encode() + b")"]
            return "OK", [(b"1 (UID " + uid + b" BODY[] {" + str(len(crudo)).encode() + b"}", crudo), b")"]
        if comando == "MOVE":
            uid, destino = args
            self.movidos.append((uid, destino))
            del self.borradores[uid]
            return "OK", [None]
        raise AssertionError(comando)

    def logout(self):
        return "BYE", [b""]


def test_las_carpetas_se_buscan_por_atributo_y_no_por_nombre():
    assert carpeta_especial(CARPETAS, "\\Drafts") == '"[Gmail]/Borradores"'
    assert carpeta_especial(CARPETAS, "\\Trash") == '"[Gmail]/Papelera"'
    assert carpeta_especial(CARPETAS, "\\Junk") is None


@pytest.mark.parametrize("asunto, adjunto, esperado", [
    ("WhatsApp Chat with Magic Chile", "WhatsApp Chat with Magic Chile.zip", True),
    ("", NOMBRE_ADJUNTO, True),
    ("Chat de WhatsApp con Magic Chile", "chat.txt", True),
    ("", "_chat.txt", True),
    ("WhatsApp Chat with Magic Chile", "foto.jpg", False),
    ("Presupuesto", "planilla.zip", False),
])
def test_que_es_un_chat(asunto, adjunto, esperado):
    assert es_chat(asunto, adjunto) is esperado


def test_lee_el_chat_del_borrador():
    imap = ImapFalso({
        b"7": _borrador("WhatsApp Chat with Compra y Venta", NOMBRE_ADJUNTO, _zip_del_chat()),
        b"8": _borrador("Lista del supermercado", "foto.jpg", b"jpg", ("image", "jpeg")),
    })
    with BuzonGmail(CONFIG, conectar=imap) as buzon:
        (chat,) = buzon.chats()
    assert imap.seleccionada == '"[Gmail]/Borradores"'
    assert (chat.uid, chat.nombre) == (b"7", NOMBRE_ADJUNTO)
    assert chat.contenido == _zip_del_chat()


def test_importa_y_manda_a_la_papelera_solo_el_chat():
    imap = ImapFalso({
        b"7": _borrador("WhatsApp Chat with Compra y Venta", NOMBRE_ADJUNTO, _zip_del_chat()),
        b"8": _borrador("Lista del supermercado", "foto.jpg", b"jpg", ("image", "jpeg")),
    })
    importados = []
    resultado = revisar_borradores(CONFIG, lambda n, c: importados.append(n) or "resumen", set(), conectar=imap)
    assert importados == [NOMBRE_ADJUNTO] and resultado == ["resumen"]
    # El borrador cualquiera no se toca.
    assert imap.movidos == [(b"7", '"[Gmail]/Papelera"')]
    assert list(imap.borradores) == [b"8"]


def test_un_chat_ilegible_se_queda_y_no_se_reintenta():
    imap = ImapFalso({b"7": _borrador("WhatsApp Chat with X", "WhatsApp Chat with X.txt", b"nada", ("text", "plain"))})
    vistos = set()

    def importar(nombre, contenido):
        raise ExportacionInvalida("No encontré mensajes de WhatsApp en el archivo.")

    assert revisar_borradores(CONFIG, importar, vistos, conectar=imap) == []
    assert imap.movidos == [] and vistos == {b"7"}
    # En la vuelta siguiente no se vuelve a intentar.
    assert revisar_borradores(CONFIG, lambda n, c: pytest.fail("no debía reintentar"), vistos, conectar=imap) == []


def test_una_clave_rechazada_se_explica():
    with pytest.raises(CorreoNoDisponible, match="yo@gmail.com"):
        revisar_borradores(CONFIG, lambda n, c: None, set(), conectar=ImapFalso({}, clave_correcta=False))


def test_la_configuracion(tmp_path):
    ruta = tmp_path / "gmail.env"
    assert leer_config(ruta) is None
    ruta.write_text("usuario=yo@gmail.com\nclave_app=abcd efgh ijkl mnop\n", encoding="utf-8")
    # Google muestra la contraseña de aplicación con espacios; se aceptan tal cual.
    assert leer_config(ruta) == ConfigGmail("yo@gmail.com", "abcdefghijklmnop")
    ruta.write_text("usuario=yo@gmail.com\n", encoding="utf-8")
    assert leer_config(ruta) is None


# --- En el bot ------------------------------------------------------------------

TELEGRAM = ConfigTelegram("123:ABC", "42")


class TelegramFalso:
    def __init__(self):
        self.enviados = []

    def enviar(self, chat_id, texto, responder_a=None):
        self.enviados.append((chat_id, texto))

    def actualizaciones(self, offset, espera=50):
        return []


def test_sin_gmail_env_el_bot_no_revisa_nada():
    assert revisor_de_correo(TELEGRAM, TelegramFalso()) is None


def test_el_bot_revisa_al_arrancar_y_despues_cada_tanto(monkeypatch):
    # `escuchar` baja los loggers de los extractores para todo el proceso; sin
    # esto se rompen las pruebas que leen el avance del log.
    monkeypatch.setattr("src.bot_telegram.silenciar_avance", lambda: None)
    llamadas = []
    reloj = iter([0.0, 0.0, 10.0, 400.0, 400.0])
    escuchar(TELEGRAM, TelegramFalso(), vueltas=3, dormir=lambda s: None,
             revisar_correo=lambda: llamadas.append(1), reloj=lambda: next(reloj))
    # Vuelta 1 (t=0): revisa; vuelta 2 (t=10): todavía no; vuelta 3 (t=400): pasaron 5 minutos.
    assert len(llamadas) == 2


def test_el_revisor_avisa_por_telegram_lo_importado_y_una_sola_vez_un_error(monkeypatch):
    import src.bot_telegram as bot

    monkeypatch.setattr(bot, "leer_config_gmail", lambda: CONFIG)
    monkeypatch.setattr(bot, "formatear_importacion", lambda resumen, pendientes: f"📥 {resumen}")
    respuestas = iter([[("Magic Chile", [])], CorreoNoDisponible("clave revocada"), CorreoNoDisponible("clave revocada")])

    def revisar_falso(config, importar, vistos):
        r = next(respuestas)
        if isinstance(r, Exception):
            raise r
        return r

    monkeypatch.setattr(bot, "revisar_borradores", revisar_falso)
    telegram = TelegramFalso()
    revisar = revisor_de_correo(TELEGRAM, telegram)
    revisar()
    revisar()
    revisar()
    textos = [t for _, t in telegram.enviados]
    assert textos[0].startswith("📧") and "📥 Magic Chile" in textos[0]
    assert sum("No pude revisar tus borradores" in t for t in textos) == 1
