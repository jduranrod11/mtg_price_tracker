"""
Tomar los chats exportados de WhatsApp desde los borradores de Gmail.

Exportar un chat en el teléfono no deja guardarlo como archivo: el menú de
compartir ofrece apps, y la que el usuario tenía a mano era Gmail, que lo deja
en un **borrador**. Desde ahí llegarlo al bot pedía abrir el borrador en el PC,
descomprimir y arrastrar el archivo (2026-10-26: "son muchos pasos y manuales").
Se descartaron OneDrive (es la cuenta del trabajo) y Quick Share (no logró
conectar con el PC en dos días de intentos).

Gmail deja leer los borradores por **IMAP**, con la biblioteca estándar: el bot
los revisa cada `SEGUNDOS_ENTRE_REVISIONES`, importa los que traen un chat
adjunto (`importar_exportacion`, lo mismo que si se lo mandaran por Telegram) y
manda el borrador a la papelera, donde Gmail lo guarda 30 días. En el teléfono
el flujo termina al elegir Gmail: no hay que enviar nada.

Decisiones:

* **Solo borradores.** Es donde el teléfono deja el chat, y leer la bandeja de
  entrada sería mirar correo ajeno a esto.
* **Un borrador es un chat si su asunto o su adjunto dicen "WhatsApp"** y el
  adjunto es `.txt` o `.zip`. Así se exporta desde Android ("WhatsApp Chat with
  X", también con guiones bajos en el adjunto); un borrador cualquiera no se toca.
* **Las carpetas se buscan por su atributo** (`\\Drafts`, `\\Trash`, RFC 6154),
  no por nombre: Gmail las nombra en el idioma de la cuenta ("[Gmail]/Borradores").
* **La contraseña es una "contraseña de aplicación"** de Google (pide la
  verificación en dos pasos), en `gmail.env` fuera de git, como `telegram.env`.
  Da acceso al correo completo: no sale de esta máquina.
* Un chat que no se puede leer (`ExportacionInvalida`) no se manda a la
  papelera —puede ser otra cosa con "WhatsApp" en el asunto—, pero se anota para
  no avisarlo en cada revisión.
"""
import email
import email.policy
import imaplib
import re
from dataclasses import dataclass
from email.message import Message
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from src.utils.logger import get_logger

logger = get_logger(__name__)

RAIZ_PROYECTO = Path(__file__).resolve().parent.parent
ARCHIVO_CONFIG = RAIZ_PROYECTO / "gmail.env"
SERVIDOR = "imap.gmail.com"

# Cada cuánto el bot revisa los borradores. El plazo que importa es el de los
# mensajes temporales (7 días): cinco minutos no cambian nada y no molestan a Gmail.
SEGUNDOS_ENTRE_REVISIONES = 300
# Un chat exportado sin archivos pesa decenas de KB; un borrador de megas es otra cosa.
MAXIMO_BYTES_BORRADOR = 10 * 1024 * 1024

_LISTA = re.compile(r'^\((?P<atributos>[^)]*)\) "(?P<separador>[^"]*)" (?P<nombre>.+)$')
_UID = re.compile(rb"UID (\d+)")
_TAMANO = re.compile(rb"RFC822\.SIZE (\d+)")


class CorreoNoDisponible(RuntimeError):
    """No se pudo entrar a Gmail (contraseña, red, IMAP apagado)."""


@dataclass(frozen=True)
class ConfigGmail:
    usuario: str
    clave_app: str


@dataclass(frozen=True)
class ChatEnBorrador:
    uid: bytes
    asunto: str
    nombre: str
    contenido: bytes


def leer_config(ruta: Optional[Path] = None) -> Optional[ConfigGmail]:
    """Lee `gmail.env` (`usuario=` y `clave_app=`). None si no está o le falta algo.

    La ruta se resuelve al llamar y no en la firma, para que las pruebas puedan
    apuntar `ARCHIVO_CONFIG` a otro lado (`tests/conftest.py`): la suite no sale a Gmail.
    """
    ruta = ruta or ARCHIVO_CONFIG
    if not ruta.exists():
        return None
    datos: Dict[str, str] = {}
    for linea in ruta.read_text(encoding="utf-8").splitlines():
        linea = linea.strip()
        if linea and not linea.startswith("#") and "=" in linea:
            clave, valor = linea.split("=", 1)
            datos[clave.strip()] = valor.strip().strip("'\"")
    usuario, clave_app = datos.get("usuario", ""), datos.get("clave_app", "")
    if not usuario or not clave_app:
        logger.error(f"'{ruta}' necesita `usuario=` y `clave_app=` para leer los borradores de Gmail.")
        return None
    # Google muestra la contraseña de aplicación en grupos de cuatro con espacios.
    return ConfigGmail(usuario, clave_app.replace(" ", ""))


def carpeta_especial(respuesta_list: List[bytes], atributo: str) -> Optional[str]:
    """El nombre (entre comillas, listo para SELECT) de la carpeta con ese atributo."""
    for linea in respuesta_list:
        texto = linea.decode("utf-8", errors="replace") if isinstance(linea, bytes) else str(linea)
        m = _LISTA.match(texto)
        if m and atributo.lower() in m.group("atributos").lower().split():
            nombre = m.group("nombre").strip()
            return nombre if nombre.startswith('"') else f'"{nombre}"'
    return None


def es_chat(asunto: str, nombre_adjunto: str) -> bool:
    nombre = nombre_adjunto.lower()
    if not nombre.endswith((".txt", ".zip")):
        return False
    return "whatsapp" in asunto.lower() or "whatsapp" in nombre or nombre == "_chat.txt"


def chats_del_mensaje(mensaje: Message) -> List[Tuple[str, bytes]]:
    """Los adjuntos de un borrador que son un chat exportado: (nombre, contenido)."""
    asunto = str(mensaje.get("Subject") or "")
    chats = []
    for parte in mensaje.walk():
        nombre = parte.get_filename()
        if nombre and es_chat(asunto, nombre):
            contenido = parte.get_payload(decode=True)
            if contenido:
                chats.append((nombre, contenido))
    return chats


class BuzonGmail:
    """Los borradores de una cuenta de Gmail, por IMAP. Úsese con `with`.

    `conectar` existe para las pruebas, que no salen a la red.
    """

    def __init__(self, config: ConfigGmail, conectar: Callable[[str], imaplib.IMAP4] = imaplib.IMAP4_SSL):
        self._config = config
        self._conectar = conectar
        self._imap: Optional[imaplib.IMAP4] = None
        self._papelera: Optional[str] = None

    def __enter__(self) -> "BuzonGmail":
        try:
            self._imap = self._conectar(SERVIDOR)
            self._imap.login(self._config.usuario, self._config.clave_app)
            _, carpetas = self._imap.list()
        except (imaplib.IMAP4.error, OSError) as e:
            self.__exit__(None, None, None)
            raise CorreoNoDisponible(f"No se pudo entrar a Gmail como {self._config.usuario}: {e}") from e
        borradores = carpeta_especial(carpetas, "\\Drafts")
        self._papelera = carpeta_especial(carpetas, "\\Trash")
        if borradores is None:
            self.__exit__(None, None, None)
            raise CorreoNoDisponible("Gmail no informó la carpeta de borradores.")
        self._imap.select(borradores)
        return self

    def __exit__(self, *_) -> None:
        if self._imap is not None:
            try:
                self._imap.logout()
            except (imaplib.IMAP4.error, OSError):
                pass
            self._imap = None

    def chats(self) -> List[ChatEnBorrador]:
        """Los chats exportados que hay en los borradores."""
        _, datos = self._imap.uid("SEARCH", None, "ALL")
        uids = (datos[0] or b"").split()
        encontrados = []
        for uid in uids:
            _, cabecera = self._imap.uid("FETCH", uid, "(RFC822.SIZE)")
            tamano = _TAMANO.search(cabecera[0] if isinstance(cabecera[0], bytes) else cabecera[0][0])
            if tamano and int(tamano.group(1)) > MAXIMO_BYTES_BORRADOR:
                continue
            _, partes = self._imap.uid("FETCH", uid, "(BODY.PEEK[])")
            crudo = next((p[1] for p in partes if isinstance(p, tuple)), None)
            if crudo is None:
                continue
            mensaje = email.message_from_bytes(crudo, policy=email.policy.compat32)
            asunto = str(mensaje.get("Subject") or "")
            for nombre, contenido in chats_del_mensaje(mensaje):
                encontrados.append(ChatEnBorrador(uid, asunto, nombre, contenido))
        return encontrados

    def a_la_papelera(self, uid: bytes) -> None:
        """Manda el borrador a la papelera (Gmail lo guarda 30 días)."""
        if self._papelera is None:
            logger.warning("Gmail no informó la papelera: el borrador importado se queda donde está.")
            return
        self._imap.uid("MOVE", uid, self._papelera)


def revisar_borradores(
    config: ConfigGmail,
    importar: Callable[[str, bytes], object],
    vistos: set,
    conectar: Callable[[str], imaplib.IMAP4] = imaplib.IMAP4_SSL,
) -> List[object]:
    """Importa los chats que haya en los borradores y los manda a la papelera.

    Devuelve lo que devolvió `importar` por cada chat importado. Un chat que no
    se pudo leer queda en `vistos` (por uid) para no reintentarlo en cada vuelta.
    Levanta `CorreoNoDisponible` si no se pudo entrar.
    """
    from src.whatsapp import ExportacionInvalida

    resultados = []
    with BuzonGmail(config, conectar) as buzon:
        for chat in buzon.chats():
            if chat.uid in vistos:
                continue
            logger.info(f"Gmail: chat de WhatsApp en un borrador ('{chat.nombre}').")
            try:
                resultados.append(importar(chat.nombre, chat.contenido))
            except ExportacionInvalida as e:
                logger.warning(f"Gmail: el borrador '{chat.asunto}' no trae un chat legible: {e}")
                vistos.add(chat.uid)
                continue
            buzon.a_la_papelera(chat.uid)
    return resultados
