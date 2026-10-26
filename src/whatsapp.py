"""
Leer un chat exportado de WhatsApp y quedarse con las listas de cartas en venta.

Las cartas más baratas no siempre están en las tiendas: en los grupos de compra
y venta los vendedores publican su stock como una lista de **ManaBox** o
**Moxfield** con el precio en el mensaje, casi siempre como un factor sobre
Card Kingdom ("Vendo CK750" = $750 por cada dólar de CK). Medido el 2026-10-25
sobre una semana de un grupo: 24 listas de venta con factor declarado, 3.035
cartas, y 17 de las 93 cartas activas de la wishlist aparecían, casi todas por
debajo de la mejor tienda.

WhatsApp no tiene API para leer grupos con una cuenta personal, y las librerías
no oficiales arriesgan que baneen el número. Lo que sí hay es **"Exportar chat"**
(sin archivos) desde el teléfono: un `.txt` (a veces dentro de un `.zip`) con
una línea por mensaje. Este módulo lo lee; descargar las listas es de
`src/listas_venta.py` y guardarlas de `src/db/whatsapp.py`.

Qué se reconoce de cada enlace a una lista, mirando el texto que lo rodea:

* **El rol**: venta, cambio o busca. Gana la palabra clave más cercana *antes*
  del enlace ("busco X ... tengo para venta ck750 Y": X se busca, Y se vende);
  sin ninguna antes, la primera después. Solo se guardan las de venta: una lista
  de "busco" es la wishlist de otro.
* **El factor CK**: "CK750", "700CK", "800 CK", "dólar 750", "D750". Si el
  mensaje da tramos ("CK800, y sobre US$20 a CK750") se toma el **más alto**:
  es el de una carta suelta, que es lo que se compara.
* **Si es un mazo o lote completo** ("Base Chulane ck650", "Precon Urza 70k"),
  que se vende entero y no compite carta por carta.

El texto propio de un enlace es el que va entre el enlace anterior y él; si ahí
no dice nada (ni rol ni precio), el que viene después. Si el mensaje entero no
lo dice, se mira el mensaje anterior y el siguiente **del mismo autor** dentro de
`MINUTOS_ADYACENCIA`, porque es común mandar "Vendo a 800ck" y el enlace aparte.
"""
import io
import re
import unicodedata
import zipfile
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import PurePath
from typing import Dict, List, Optional, Tuple

from src.utils.logger import get_logger

logger = get_logger(__name__)

VENTA = "venta"
CAMBIO = "cambio"
BUSCA = "busca"

TIPO_CARTAS = "cartas"
TIPO_MAZO = "mazo"

MANABOX = "manabox"
MOXFIELD = "moxfield"

# Un enlace sin rol en su mensaje toma el de los mensajes vecinos del mismo
# autor dentro de esta ventana: "Vendo a 800ck" y el enlace en otro mensaje.
MINUTOS_ADYACENCIA = 15

# Rango creíble de un factor sobre CK. Medidos: 650, 700, 750 y 800; fuera de
# esto lo más probable es que el número sea otra cosa (un año, una cantidad).
FACTOR_MINIMO = 300
FACTOR_MAXIMO = 1500

# El id de ManaBox y Moxfield es [A-Za-z0-9_-]; un punto final es la puntuación
# de la frase ("...mlXLRw.") y no se lleva.
_LISTA = re.compile(r"https?://(?:www\.)?(manabox\.app|moxfield\.com)/decks/([A-Za-z0-9_-]+)")

# Cabecera de un mensaje: "10/20/26, 09:06 - Autor: texto". Con el teléfono en
# 12 horas la hora trae "a. m." / "PM", con un espacio angosto (U+202F) antes.
_CABECERA = re.compile(
    r"^(\d{1,2})/(\d{1,2})/(\d{2,4}),? (\d{1,2}):(\d{2})(?:\s*([ap])\.?\s*m\.?)? - (.*)$",
    re.IGNORECASE,
)
# Lo que WhatsApp agrega y no es texto del mensaje.
_SIN_TEXTO = {"<Media omitted>", "<Multimedia omitido>", "This message was deleted", "Se eliminó este mensaje"}
_EDITADO = re.compile(r"\s*<(?:This message was edited|Se editó este mensaje\.?)>\s*$")

_PALABRAS_ROL: Dict[str, re.Pattern] = {
    VENTA: re.compile(r"\b(?:vendo|vende|venden|vendemos|vendiendo|venta|ventas)\b", re.IGNORECASE),
    CAMBIO: re.compile(r"\b(?:cambio|cambios|cambiar|cambiaria|trade|tradeo|tradear|tengo)\b", re.IGNORECASE),
    BUSCA: re.compile(r"\b(?:busco|buscamos|busca|buscan|buscando|compro|necesito)\b", re.IGNORECASE),
}
# "Vendo o cambio", "venta/cambio": la venta manda aunque el cambio quede más cerca.
_VENTA_JUNTO_A_CAMBIO = 12

_FACTORES = [
    re.compile(r"\bck\s*[:=]?\s*(\d{3,4})\b", re.IGNORECASE),           # CK750, ck 750
    re.compile(r"\b(\d{3,4})\s*ck\b", re.IGNORECASE),                    # 700CK, 800 ck
    re.compile(r"\bd[oó]lar(?:es)?\s*(?:a\s*)?(\d{3,4})\b", re.IGNORECASE),  # dólar 750
    re.compile(r"(?<![\w$])d(\d{3})\b", re.IGNORECASE),                   # D750
]
# Montos por un lote: "$75.000", "70k", "45 k", "100mil", "70 lucas".
_MONTOS = [
    (re.compile(r"\$\s?(\d{1,3}(?:\.\d{3})+|\d{4,})(?![\d.])"), 1),
    (re.compile(r"\b(\d{1,3})\s?(?:k|mil|lucas?|lukas?)\b", re.IGNORECASE), 1000),
]
_PALABRAS_MAZO = re.compile(r"\b(?:mazos?|bases?|precons?|decks?|lotes?|packs?)\b", re.IGNORECASE)

_NOMBRE_ARCHIVO = [
    re.compile(r"^WhatsApp Chat (?:with|-) (.+?)(?:\.txt|\.zip)?$", re.IGNORECASE),
    re.compile(r"^Chat de WhatsApp con (.+?)(?:\.txt|\.zip)?$", re.IGNORECASE),
]
_GRUPO_CREADO = re.compile(r'(?:created group|creó el grupo) [“"](.+?)[”"]')


class ExportacionInvalida(ValueError):
    """El archivo no es un chat exportado de WhatsApp (o no trae ningún mensaje)."""


@dataclass(frozen=True)
class Mensaje:
    momento: datetime  # UTC
    autor: str
    texto: str


@dataclass
class Exportacion:
    grupo: str
    mensajes: List[Mensaje]
    lineas_sistema: int = 0

    @property
    def ultimo_mensaje(self) -> Optional[datetime]:
        return max((m.momento for m in self.mensajes), default=None)


@dataclass
class Publicacion:
    """Un enlace a una lista, con lo que dice el mensaje que lo publicó."""
    url: str
    fuente: str
    autor: str
    momento: datetime
    rol: Optional[str]
    tipo: str = TIPO_CARTAS
    factor_ck: Optional[float] = None
    precio_clp: Optional[float] = None
    texto: str = ""
    # Todas las veces que se publicó (la consolidación junta las repetidas).
    primera_vez: Optional[datetime] = None
    veces: int = 1

    def __post_init__(self):
        if self.primera_vez is None:
            self.primera_vez = self.momento


# --- El archivo -------------------------------------------------------------

def _limpiar(texto: str) -> str:
    # Marcas de dirección (U+200E/F) que WhatsApp mete antes de "<Media omitted>",
    # y el espacio angosto (U+202F) de las horas en 12 h.
    return texto.replace("‎", "").replace("‏", "").replace(" ", " ").replace("\xa0", " ")


def _texto_de_zip(contenido: bytes) -> Tuple[str, Optional[str]]:
    """El `.txt` del chat dentro de un `.zip`, y su nombre. Nada se escribe a disco."""
    try:
        with zipfile.ZipFile(io.BytesIO(contenido)) as archivo:
            textos = [i for i in archivo.infolist() if i.filename.lower().endswith(".txt")]
            if not textos:
                raise ExportacionInvalida("El .zip no trae ningún .txt: no parece un chat exportado.")
            elegido = max(textos, key=lambda i: i.file_size)
            return archivo.read(elegido).decode("utf-8-sig", errors="replace"), PurePath(elegido.filename).name
    except zipfile.BadZipFile as e:
        raise ExportacionInvalida(f"El .zip está dañado: {e}") from e


def nombre_del_grupo(nombre_archivo: str, texto: str) -> str:
    """El grupo por el nombre del archivo ("WhatsApp Chat with X.txt"), que
    WhatsApp repite igual en cada exportación; si no lo trae (el `_chat.txt` del
    iPhone), por la línea "created group" del propio chat."""
    base = PurePath(nombre_archivo).name
    base = re.sub(r"^\d{4}-\d{2}-\d{2}[ _]", "", base)  # la fecha con que lo guarda el bot
    # Por correo el adjunto llega con guiones bajos en vez de espacios
    # ("WhatsApp_Chat_with_Compra_y_Venta...", medido el 2026-10-26).
    base = base.replace("_", " ")
    for patron in _NOMBRE_ARCHIVO:
        if m := patron.match(base):
            return m.group(1).strip()
    if m := _GRUPO_CREADO.search(texto):
        return m.group(1).strip()
    return PurePath(base).stem


def clave_grupo(nombre: str) -> str:
    """El grupo sin mayúsculas, tildes, puntuación ni espacios: su identidad.

    El mismo grupo llega escrito distinto según de dónde salga el nombre: el
    archivo no admite ":" ("Magic The Gathering") pero la línea "created group"
    sí ("Magic: The Gathering"), y por correo los espacios son guiones bajos.
    Sin esta clave cada variante era un grupo nuevo, y el recordatorio pedía
    exportar para siempre el que había quedado atrás.
    """
    sin_tildes = "".join(c for c in unicodedata.normalize("NFKD", nombre) if not unicodedata.combining(c))
    return re.sub(r"[^0-9a-z]", "", sin_tildes.lower())


def _orden_de_fecha(cabeceras: List[Tuple[int, int]]) -> str:
    """'mdy' o 'dmy' según el idioma del teléfono que exportó.

    La fecha va sin nombre de mes, así que se decide por los números: si alguno
    de los primeros pasa de 12, es el día. Si nada lo delata, mes primero, que es
    el formato medido (teléfono en inglés).
    """
    if any(a > 12 for a, _ in cabeceras):
        return "dmy"
    return "mdy"


def parsear_chat(texto: str) -> Tuple[List[Mensaje], int]:
    """Los mensajes con autor, y cuántas líneas del sistema se saltaron.

    Una línea sin cabecera continúa el mensaje anterior (los mensajes de varias
    líneas). Las de sistema ("X joined", "X added Y") no tienen ": " después del
    autor y se cuentan aparte. La hora es la local del teléfono que exportó, que
    es la de este equipo.
    """
    lineas = _limpiar(texto).splitlines()
    crudas = [(_CABECERA.match(linea), linea) for linea in lineas]
    orden = _orden_de_fecha([(int(m.group(1)), int(m.group(2))) for m, _ in crudas if m])

    crudos: List[dict] = []
    sistema = 0
    actual: Optional[dict] = None
    for m, linea in crudas:
        if m is None:
            if actual is not None:
                actual["texto"] += "\n" + linea
            continue
        a, b, anio, hora, minuto, meridiano, resto = m.groups()
        mes, dia = (int(a), int(b)) if orden == "mdy" else (int(b), int(a))
        anio = int(anio) + (2000 if len(anio) == 2 else 0)
        hora = int(hora)
        if meridiano:
            hora = hora % 12 + (12 if meridiano.lower() == "p" else 0)
        try:
            # Hora local de este equipo (naive -> astimezone), convertida a UTC.
            momento = datetime(anio, mes, dia, hora, int(minuto)).astimezone().astimezone(timezone.utc)
        except ValueError:
            actual = None
            continue
        autor, separador, cuerpo = resto.partition(": ")
        # Las líneas del sistema no tienen ": " después de un autor... salvo las
        # que citan un nombre que lo trae (created group "Venta Magic: The
        # Gathering"). Un autor (teléfono o contacto) nunca va entre comillas.
        if not separador or any(c in autor for c in '"“”'):
            sistema += 1
            actual = None
            continue
        actual = {"momento": momento, "autor": autor.strip(), "texto": cuerpo}
        crudos.append(actual)

    resultado = []
    for crudo in crudos:
        cuerpo = _EDITADO.sub("", crudo["texto"]).strip()
        if not cuerpo or cuerpo in _SIN_TEXTO:
            continue
        resultado.append(Mensaje(crudo["momento"], crudo["autor"], cuerpo))
    return resultado, sistema


def leer_exportacion(nombre_archivo: str, contenido: bytes) -> Exportacion:
    """Un chat exportado (`.txt` o `.zip`) a sus mensajes. Levanta `ExportacionInvalida`."""
    nombre_interno = None
    if contenido[:4] == b"PK\x03\x04":
        texto, nombre_interno = _texto_de_zip(contenido)
    else:
        texto = contenido.decode("utf-8-sig", errors="replace")
    mensajes, sistema = parsear_chat(texto)
    if not mensajes and not sistema:
        raise ExportacionInvalida(
            "No encontré mensajes de WhatsApp en el archivo: ¿es el .txt de «Exportar chat»?"
        )
    # El nombre del .zip manda sobre el del .txt de adentro: en el iPhone el de
    # adentro es "_chat.txt" y no dice el grupo.
    grupo = nombre_del_grupo(nombre_archivo, texto)
    if grupo == PurePath(nombre_archivo).stem and nombre_interno:
        grupo = nombre_del_grupo(nombre_interno, texto)
    return Exportacion(grupo=grupo, mensajes=mensajes, lineas_sistema=sistema)


# --- Lo que dice el texto ---------------------------------------------------

def _rol_mas_cercano(texto: str, antes: bool) -> Optional[str]:
    """El rol de la palabra clave más cercana al final (antes) o al inicio (después)."""
    encontradas = [(m.start(), m.end(), rol) for rol, p in _PALABRAS_ROL.items() for m in p.finditer(texto)]
    if not encontradas:
        return None
    encontradas.sort()
    inicio, _, rol = encontradas[-1] if antes else encontradas[0]
    if rol == CAMBIO:
        # "Vendo o cambio" / "venta/cambio": la venta está pegada al cambio.
        if any(r == VENTA and 0 <= inicio - fin <= _VENTA_JUNTO_A_CAMBIO for _, fin, r in encontradas):
            return VENTA
        if any(r == VENTA and 0 <= ini - inicio <= _VENTA_JUNTO_A_CAMBIO + 6 for ini, _, r in encontradas):
            return VENTA
    return rol


def factor_ck(texto: str) -> Optional[float]:
    """El factor sobre Card Kingdom que declara el texto; el más alto si hay tramos."""
    valores = [
        int(m.group(1)) for patron in _FACTORES for m in patron.finditer(texto)
    ]
    valores = [v for v in valores if FACTOR_MINIMO <= v <= FACTOR_MAXIMO]
    return float(max(valores)) if valores else None


def monto_clp(texto: str) -> Optional[float]:
    """El monto en pesos de un lote ("$75.000", "70k"); el primero que aparezca."""
    encontrados = []
    for patron, escala in _MONTOS:
        for m in patron.finditer(texto):
            valor = int(m.group(1).replace(".", "")) * escala
            if valor >= 1000:
                encontrados.append((m.start(), valor))
    return float(min(encontrados)[1]) if encontrados else None


def _dice_algo(texto: str) -> bool:
    return bool(_rol_mas_cercano(texto, antes=True) or factor_ck(texto) or monto_clp(texto))


def _vecinos(mensajes: List[Mensaje], i: int) -> str:
    """El texto de los mensajes del mismo autor justo antes y después, en la ventana."""
    m = mensajes[i]
    ventana = timedelta(minutes=MINUTOS_ADYACENCIA)
    partes = []
    for j in (i - 1, i + 1):
        if 0 <= j < len(mensajes):
            otro = mensajes[j]
            if otro.autor == m.autor and abs(otro.momento - m.momento) <= ventana and not _LISTA.search(otro.texto):
                partes.append(otro.texto)
    return "\n".join(partes)


def publicaciones_del_mensaje(mensajes: List[Mensaje], i: int) -> List[Publicacion]:
    """Cada enlace a una lista de ManaBox o Moxfield del mensaje `i`, con su rol y precio."""
    m = mensajes[i]
    enlaces = list(_LISTA.finditer(m.texto))
    if not enlaces:
        return []
    vecinos = None
    publicaciones = []
    for k, enlace in enumerate(enlaces):
        desde = enlaces[k - 1].end() if k else 0
        hasta = enlaces[k + 1].start() if k + 1 < len(enlaces) else len(m.texto)
        antes, despues = m.texto[desde:enlace.start()], m.texto[enlace.end():hasta]
        propio = antes if _dice_algo(antes) else despues

        rol = _rol_mas_cercano(antes, antes=True) or _rol_mas_cercano(despues, antes=False)
        if rol is None:
            # El mensaje entero: lo más cercano antes del enlace, o lo primero después.
            rol = (_rol_mas_cercano(m.texto[:enlace.start()], antes=True)
                   or _rol_mas_cercano(m.texto[enlace.end():], antes=False))
        monto = monto_clp(propio)
        # Un lote con monto propio ("Precon Urza 70k") no hereda el factor de
        # los otros enlaces del mensaje ("Base Chulane ck650").
        factor = factor_ck(propio) or (None if monto else factor_ck(m.texto))
        if rol is None or factor is None:
            if vecinos is None:
                vecinos = _vecinos(mensajes, i)
            rol = rol or _rol_mas_cercano(vecinos, antes=True)
            factor = factor or factor_ck(vecinos)

        es_mazo = bool(_PALABRAS_MAZO.search(propio)) or (monto is not None and factor_ck(propio) is None)
        sitio, identificador = enlace.group(1), enlace.group(2)
        fuente = MANABOX if sitio == "manabox.app" else MOXFIELD
        publicaciones.append(Publicacion(
            url=f"https://{sitio}/decks/{identificador}",
            fuente=fuente,
            autor=m.autor,
            momento=m.momento,
            rol=rol,
            tipo=TIPO_MAZO if es_mazo else TIPO_CARTAS,
            factor_ck=factor,
            precio_clp=monto if es_mazo else None,
            texto=m.texto,
        ))
    return publicaciones


def extraer_publicaciones(mensajes: List[Mensaje]) -> List[Publicacion]:
    """Todas las publicaciones de listas del chat, en orden, con cualquier rol."""
    mensajes = sorted(mensajes, key=lambda m: m.momento)
    publicaciones: List[Publicacion] = []
    for i in range(len(mensajes)):
        publicaciones += publicaciones_del_mensaje(mensajes, i)
    return publicaciones


def consolidar(publicaciones: List[Publicacion]) -> List[Publicacion]:
    """Una por URL: la del mensaje más reciente (precio y rol vigentes), con la
    primera vez que se vio y cuántas veces se publicó.

    Los vendedores republican la misma lista casi a diario; la más reciente es
    la que vale, porque el vendedor puede haber cambiado el factor.
    """
    por_url: Dict[str, Publicacion] = {}
    for p in sorted(publicaciones, key=lambda p: p.momento):
        anterior = por_url.get(p.url)
        if anterior is not None:
            p.primera_vez = min(anterior.primera_vez, p.primera_vez)
            p.veces = anterior.veces + 1
            # Un republicado sin precio (o sin rol: "vengo ck750") no borra lo
            # que ya se conocía.
            p.rol = p.rol or anterior.rol
            p.factor_ck = p.factor_ck or anterior.factor_ck
            p.precio_clp = p.precio_clp or anterior.precio_clp
        por_url[p.url] = p
    return list(por_url.values())


def listas_en_venta(exportacion: Exportacion) -> List[Publicacion]:
    """Las listas que el chat ofrece en venta, una por URL."""
    return [p for p in consolidar(extraer_publicaciones(exportacion.mensajes)) if p.rol == VENTA]


def contacto(autor: str) -> Optional[str]:
    """Enlace para escribirle por WhatsApp, si el autor es un teléfono ("+56 9 1234 5678")."""
    digitos = re.sub(r"\D", "", autor)
    if autor.strip().startswith("+") and 8 <= len(digitos) <= 15:
        return f"https://wa.me/{digitos}"
    return None

