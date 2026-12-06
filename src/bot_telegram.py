"""
Bot de Telegram: buscar una carta escribiéndole su nombre al bot.

Es la búsqueda puntual de la pestaña *Buscar carta* (`src/busqueda.py`), pero
desde el teléfono: se le escribe "Sol Ring" o "Dwight Schrute, Hay King" al
mismo bot que manda las alertas, y responde con la mejor compra, las ofertas
por costo real y la referencia de Card Kingdom. Misma resolución en Scryfall,
mismos extractores, mismo Dólar Efectivo, y **no escribe nada en la base**.

**Escucha con long polling (`getUpdates`), no con webhook.** Un webhook exige
una URL pública con HTTPS apuntando a este equipo; el long polling solo sale
hacia Telegram, igual que las alertas. Hay una consecuencia que conviene tener
clara: el bot responde **solo mientras el equipo está despierto**. Con el
equipo suspendido el proceso está congelado; lo que se le escriba en ese rato
lo guarda Telegram (hasta 24 h) y se responde al despertar, avisando hace
cuánto se pidió.

**Solo atiende al chat de `telegram.env`.** Un bot de Telegram lo puede
encontrar cualquiera, y cada búsqueda sale a once tiendas con su pausa de
cortesía: un desconocido no puede usar este equipo para golpearlas. Los
mensajes de otros chats se ignoran sin respuesta y quedan en el log.

**Las búsquedas van de a una.** Cada una tarda lo que tarda la tienda más lenta
con esa carta; dos en paralelo serían el doble de peticiones simultáneas contra
las mismas tiendas, que es justo lo que el pipeline evita (Arquitectura #5).
Lo que llega mientras tanto espera su turno en la cola de Telegram.

**Responde con una imagen** (`src/imagenes_telegram.py`): la carta, la mejor
compra en grande y las ofertas con su semáforo, más una leyenda corta y botones
para ir a comprar, porque la imagen no lleva enlaces. Si dibujarla o mandarla
falla, responde con el texto de siempre (`formatear_resultado`).

**También recibe los chats exportados de WhatsApp** (`src/importar_whatsapp.py`):
se le manda el `.txt` (o `.zip`) de "Exportar chat" como **archivo**, y responde
con las cartas de la wishlist que aparecieron en las listas en venta. Ojo: si en
Telegram se elige *Importar chat*, los mensajes se copian a un chat de Telegram y
al bot no le llega nada; hay que adjuntarlo con 📎 → Archivo.

**Y los busca solo en los borradores de Gmail** (`src/correo_whatsapp.py`), que
es donde el teléfono deja el chat al exportarlo: cada `SEGUNDOS_ENTRE_REVISIONES`
mientras escucha, si hay `gmail.env`. Responde igual que con el archivo.

El proceso lo mantiene vivo una tarea del Programador de tareas
(`src/programacion.py`, `scripts/bot_telegram.py --instalar`).
"""
import html
import json
import logging
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Dict, List, Optional, Tuple

import httpx
import pandas as pd
from PIL import Image

from src.alertas import (
    API_TELEGRAM,
    ConfigTelegram,
    _clp,
    _corto,
    _enlace,
    _recortar,
    _recortar_leyenda,
    leer_config,
    teclado,
)
from src.analytics.dolar_efectivo import EVAL_SIN_REFERENCIA, MOTIVO_IMPRESION
from src.analytics.whatsapp import (
    DIAS_MENSAJES_TEMPORALES,
    cargar_grupos,
    estado_exportaciones,
    grupos_por_exportar,
)
from src.busqueda import (
    CartaNoEncontrada,
    ResultadoBusqueda,
    extraer_con_cache,
    medir,
    registrar_busqueda,
    resolver_carta,
)
from src.imagenes_telegram import (
    con_decimales,
    dibujar_busqueda,
    duracion,
    imagen_de_busqueda,
    impresion_corta,
    referencias_ck,
    separar_ofertas,
)
from src.db import (
    SessionLocal,
    SinTiendasActivas,
    TasaCambioNoDisponible,
    engine,
    obtener_tasa_vigente,
    obtener_tiendas_activas,
)
from src.correo_whatsapp import (
    SEGUNDOS_ENTRE_REVISIONES,
    CorreoNoDisponible,
    revisar_borradores,
)
from src.correo_whatsapp import leer_config as leer_config_gmail
from src.importar_whatsapp import ResumenImportacion, guardar_archivo, importar_chat
from src.whatsapp import ExportacionInvalida
from src.utils.logger import get_logger

logger = get_logger(__name__)

# Segundos que Telegram retiene la petición esperando un mensaje. Es el máximo
# razonable: una petición cada 50 s mientras no pasa nada.
ESPERA_LONG_POLL = 50
# El cliente espera algo más que Telegram, o cortaría la espera él primero.
TIEMPO_LIMITE_HTTP = ESPERA_LONG_POLL + 15
# Pausas ante un error de red (sin conexión, el equipo recién despierta):
# crecen hasta un minuto y se reinician con la primera respuesta buena.
PAUSA_ERROR_INICIAL = 5.0
PAUSA_ERROR_MAXIMA = 60.0
# Un 409 es otra instancia escuchando con el mismo token (la tarea y una
# consola a la vez). Telegram entrega cada mensaje a una sola: se reintenta
# despacio por si la otra termina.
PAUSA_CONFLICTO = 60.0

# Ofertas que se listan; el resto se cuenta. El mensaje es para el teléfono.
MAXIMO_OFERTAS = 6
MAXIMO_DUDOSAS = 3
# Botones para ir a comprar bajo la imagen: la mejor y las que le siguen.
MAXIMO_BOTONES = 3
LARGO_MAXIMO_NOMBRE = 150
# Un pedido más viejo que esto se respondió tarde (el equipo dormía) y se dice.
MINUTOS_PEDIDO_ATRASADO = 5

# Un chat exportado sin archivos pesa decenas de KB; un archivo de megas no lo es.
MAXIMO_BYTES_CHAT = 10 * 1024 * 1024
# Cartas de la wishlist que se listan al importar un chat; el resto se cuenta.
MAXIMO_CARTAS_CHAT = 12

# Loggers que en una búsqueda puntual son ruido: el avance por carta es para el
# tablero de una corrida. Los WARNING (pase vencido, bloqueos) siguen saliendo.
LOGGERS_SILENCIADOS = ("src.extractors", "src.pipeline", "src.db")

AYUDA = (
    "Escríbeme el nombre de una carta y la busco en todas las tiendas.\n\n"
    "• <code>Sol Ring</code> — cualquier impresión\n"
    "• <code>Dwight Schrute, Hay King</code> — un nombre alternativo pide esa impresión\n"
    "• Acepto errores de tipeo: el nombre lo resuelve Scryfall.\n\n"
    "Tarda entre medio minuto y un par de minutos. No agrega nada a la wishlist.\n\n"
    "<b>Chats de WhatsApp</b>: en el grupo, ⋮ → Más → Exportar chat → <i>Sin archivos</i> → "
    "<b>Gmail</b>, y déjalo como borrador: lo tomo solo en unos minutos. También puedes "
    "mandármelo acá con 📎 → <i>Archivo</i> (si Telegram ofrece «Importar chat», no lo uses)."
)


class TokenInvalido(RuntimeError):
    """Telegram rechazó el token (401): reintentar no lo arregla."""


@dataclass(frozen=True)
class Pedido:
    """Qué pidió un mensaje: `ayuda` o `buscar` (con el nombre)."""
    accion: str
    nombre: str = ""


# --- Telegram ---------------------------------------------------------------

class ClienteTelegram:
    """Las tres llamadas de la Bot API que usa el bot, síncronas.

    `transporte` existe para las pruebas (`httpx.MockTransport`), como en
    `enviar_telegram`.
    """

    def __init__(self, config: ConfigTelegram, transporte=None):
        self._config = config
        self._cliente = httpx.Client(
            base_url=f"{API_TELEGRAM}/bot{config.bot_token}",
            timeout=TIEMPO_LIMITE_HTTP,
            transport=transporte,
        )

    def cerrar(self) -> None:
        self._cliente.close()

    def _llamar(self, metodo: str, datos: dict, archivos: Optional[dict] = None) -> dict:
        if archivos:
            # Una foto va en multipart: los campos van como texto y los
            # objetos (botones, a quién responde) como JSON.
            campos = {k: v if isinstance(v, str) else json.dumps(v) for k, v in datos.items()}
            respuesta = self._cliente.post(f"/{metodo}", data=campos, files=archivos)
        else:
            respuesta = self._cliente.post(f"/{metodo}", json=datos)
        if respuesta.status_code == 401:
            raise TokenInvalido("Telegram rechazó el token del bot (401): revisa `telegram.env`.")
        cuerpo = respuesta.json() if respuesta.headers.get("content-type", "").startswith("application/json") else {}
        if respuesta.status_code != 200 or not cuerpo.get("ok"):
            raise httpx.HTTPStatusError(
                f"Telegram respondió {respuesta.status_code} a {metodo}: {respuesta.text[:200]}",
                request=respuesta.request, response=respuesta,
            )
        return cuerpo

    def actualizaciones(self, offset: Optional[int], espera: int = ESPERA_LONG_POLL) -> List[dict]:
        """Los mensajes nuevos. Pedir con `offset` confirma todos los anteriores."""
        datos: Dict = {"timeout": espera, "allowed_updates": ["message"]}
        if offset is not None:
            datos["offset"] = offset
        return self._llamar("getUpdates", datos).get("result", [])

    def bajar_archivo(self, file_id: str) -> bytes:
        """El contenido de un archivo que mandaron al bot (`getFile` y su descarga)."""
        ruta = self._llamar("getFile", {"file_id": file_id})["result"]["file_path"]
        respuesta = self._cliente.get(f"{API_TELEGRAM}/file/bot{self._config.bot_token}/{ruta}")
        respuesta.raise_for_status()
        return respuesta.content

    def enviar(self, chat_id, texto: str, responder_a: Optional[int] = None) -> None:
        datos = {
            "chat_id": chat_id,
            "text": texto,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        if responder_a is not None:
            datos["reply_parameters"] = {"message_id": responder_a, "allow_sending_without_reply": True}
        self._llamar("sendMessage", datos)

    def enviar_foto(
        self, chat_id, png: bytes, leyenda: str, botones: List[Tuple[str, str]],
        responder_a: Optional[int] = None,
    ) -> None:
        datos: Dict = {"chat_id": str(chat_id), "caption": leyenda, "parse_mode": "HTML"}
        marcado = teclado(botones)
        if marcado:
            datos["reply_markup"] = marcado
        if responder_a is not None:
            datos["reply_parameters"] = {"message_id": responder_a, "allow_sending_without_reply": True}
        self._llamar("sendPhoto", datos, archivos={"photo": ("busqueda.png", png, "image/png")})


# --- Qué pidió --------------------------------------------------------------

def interpretar(texto: Optional[str]) -> Optional[Pedido]:
    """Del texto del mensaje a un pedido. None si no hay nada que hacer.

    Cualquier texto suelto es un nombre de carta, que es el uso normal. Los
    comandos son solo `/start` y `/ayuda`, más `/buscar <nombre>` por si alguien
    lo escribe así.
    """
    texto = (texto or "").strip()
    if not texto:
        return None
    if texto.startswith("/"):
        comando, _, resto = texto.partition(" ")
        comando = comando.split("@", 1)[0].lower()  # "/ayuda@mi_bot" en un grupo
        if comando == "/buscar" and resto.strip():
            texto = resto.strip()
        else:
            return Pedido("ayuda")
    if len(texto) > LARGO_MAXIMO_NOMBRE:
        return Pedido("ayuda")
    return Pedido("buscar", " ".join(texto.split()))


# --- Cómo contarlo ----------------------------------------------------------

def _icono(evaluacion) -> str:
    """"🟢 Conveniente" -> "🟢". En la lista larga basta el semáforo."""
    return str(evaluacion).split(" ", 1)[0] if isinstance(evaluacion, str) and evaluacion else "⚪"


def _de(valor) -> str:
    return "—" if valor is None or pd.isna(valor) else f"{valor:,.0f}".replace(",", ".")


def _impresion(o: pd.Series) -> str:
    return html.escape(impresion_corta(o))


def _linea_oferta(o: pd.Series, con_medida: bool) -> str:
    tienda = _enlace(o["Tienda"], o.get("URL_Oferta"))
    if not con_medida:
        return f"• {_clp(o['Precio_CLP'])} · {tienda} · {_impresion(o)}"
    return (
        f"{_icono(o['Evaluación'])} {_clp(o['Precio_Total_CLP'])} · {tienda} · {_impresion(o)} "
        f"· DE {_de(o['Dolar_Efectivo'])}"
    )


def nota_memoria(resultado: ResultadoBusqueda, ahora: Optional[datetime] = None) -> Optional[str]:
    """De cuándo son los precios, si alguna tienda salió de la memoria de búsquedas (hasta 6 h)."""
    if not resultado.tiendas_en_memoria or resultado.consultada_utc is None:
        return None
    minutos = ((ahora or datetime.now(timezone.utc)) - resultado.consultada_utc).total_seconds() / 60
    return f"<i>Precios de hace {duracion(max(minutos, 1))}: la carta se había buscado hace poco.</i>"


def formatear_resultado(resultado: ResultadoBusqueda, pedido_hace_min: Optional[float] = None) -> str:
    """El resultado de una búsqueda como mensaje HTML de Telegram.

    Mismo contenido que `scripts/buscar_carta.py`, ordenado para leerlo en el
    teléfono: primero la respuesta (la mejor compra), después el detalle.
    """
    carta = resultado.carta
    if carta.impresion:
        i = carta.impresion
        alcance = f"{html.escape(i.set_code.upper())} #{html.escape(i.numero)} «{html.escape(i.nombre_alterno or '')}»"
    else:
        alcance = "cualquier impresión"
    partes = [f"🔎 <b>{html.escape(carta.nombre)}</b> — {alcance}"]
    if pedido_hace_min is not None and pedido_hace_min >= MINUTOS_PEDIDO_ATRASADO:
        partes.append(f"<i>Pedida hace {duracion(pedido_hace_min)}: el equipo no estaba despierto.</i>")
    if nota := nota_memoria(resultado):
        partes.append(nota)
    for error in resultado.errores:
        partes.append(f"⚠️ {html.escape(error)}")

    df = resultado.ofertas
    if df.empty:
        partes += ["", "Ninguna tienda la tiene en stock (EN/ES, NM/LP)."]
        return _recortar("\n".join(partes))

    partes_ofertas = separar_ofertas(resultado)
    candidatas = partes_ofertas["candidatas"]

    mejor = resultado.mejor
    if mejor is not None:
        notas = []
        # La preferencia de compra (idioma y estado) solo se nombra cuando le
        # ganó a una más barata: si además es la más barata, no hay qué explicar.
        if not candidatas.empty and mejor["Precio_Total_CLP"] > candidatas["Precio_Total_CLP"].min():
            notas.append("preferida sobre una más barata (idioma o estado)")
        if mejor.get("Comparabilidad") not in (None, "exacta"):
            notas.append(f"comparación: {mejor['Comparabilidad']}")
        partes += [
            "",
            f"🏆 <b>Mejor compra</b>: {_enlace(mejor['Tienda'], mejor.get('URL_Oferta'))} · {_impresion(mejor)}",
            f"{_clp(mejor['Precio_CLP'])} (total {_clp(mejor['Precio_Total_CLP'])}) · "
            f"DE {_de(mejor['Dolar_Efectivo'])} {html.escape(str(mejor['Evaluación'] or EVAL_SIN_REFERENCIA))}",
        ]
        if notas:
            partes.append(f"<i>{html.escape(' · '.join(notas))}</i>")
    else:
        partes += ["", "Ninguna oferta de esta impresión en las tiendas."]

    if not candidatas.empty:
        partes += ["", f"<b>Ofertas ({len(candidatas)})</b> — total con comisión y entrega"]
        partes += [_linea_oferta(o, con_medida=True) for _, o in candidatas.head(MAXIMO_OFERTAS).iterrows()]
        if len(candidatas) > MAXIMO_OFERTAS:
            partes.append(f"  … y {len(candidatas) - MAXIMO_OFERTAS} más")

    dudosas = partes_ofertas["dudosas"]
    if not dudosas.empty:
        partes += ["", f"<b>Puede ser esta impresión ({len(dudosas)})</b> — sin número, abre el enlace"]
        partes += [_linea_oferta(o, con_medida=False) for _, o in dudosas.head(MAXIMO_DUDOSAS).iterrows()]
        if len(dudosas) > MAXIMO_DUDOSAS:
            partes.append(f"  … y {len(dudosas) - MAXIMO_DUDOSAS} más")

    otras = partes_ofertas["otras"]
    if not otras.empty:
        de_otra = int((otras["Motivo_Descarte"] == MOTIVO_IMPRESION).sum())
        detalle = f", {de_otra} de otra impresión" if de_otra else ""
        partes.append(f"<i>{len(otras)} oferta(s) más no compiten{detalle}.</i>")

    referencias = referencias_ck(resultado, partes_ofertas["ck"])
    if referencias:
        partes += ["", f"<b>Card Kingdom</b>: {referencias}"]
    else:
        partes += ["", "<b>Card Kingdom</b>: sin precio para esta impresión."]

    fecha = resultado.benchmark_fecha.strftime("%d-%m") if resultado.benchmark_fecha else "sin pricelist"
    partes.append(f"<i>Tasa {con_decimales(resultado.tasa_usd_clp)} · pricelist de CK del {fecha}</i>")
    return _recortar("\n".join(partes))


def leyenda_busqueda(resultado: ResultadoBusqueda) -> str:
    """El texto bajo la imagen: la respuesta en una línea, para leerla en la notificación."""
    partes = [f"🔎 <b>{html.escape(resultado.carta.nombre)}</b>"]
    mejor = resultado.mejor
    if mejor is not None:
        de = mejor.get("Dolar_Efectivo")
        medida = f" · pagas {_clp(de)} por US$1" if de is not None and pd.notna(de) else ""
        partes.append(
            f"{_icono(mejor['Evaluación'])} {_clp(mejor['Precio_Total_CLP'])} en "
            f"{_enlace(mejor['Tienda'], mejor.get('URL_Oferta'))}{medida}"
        )
    elif resultado.ofertas.empty:
        partes.append("Ninguna tienda la tiene en stock.")
    else:
        partes.append("Ninguna oferta de esta impresión en las tiendas.")
    if nota := nota_memoria(resultado):
        partes.append(nota)
    return _recortar_leyenda("\n".join(partes))


def botones_busqueda(resultado: ResultadoBusqueda) -> List[Tuple[str, str]]:
    """(texto, url) para ir a comprar: la mejor compra primero y después las que
    compiten, de la más barata en costo real hacia arriba."""
    candidatas = separar_ofertas(resultado)["candidatas"]
    mejor = resultado.mejor
    if mejor is not None:
        candidatas = pd.concat([mejor.to_frame().T, candidatas], ignore_index=True)
    botones: List[Tuple[str, str]] = []
    for _, o in candidatas.iterrows():
        url = o.get("URL_Oferta")
        if not (isinstance(url, str) and url.startswith("http")) or url in {u for _, u in botones}:
            continue
        botones.append((f"🛒 {_clp(o['Precio_Total_CLP'])} · {_corto(o['Tienda'])}", url))
        if len(botones) == MAXIMO_BOTONES:
            break
    return botones


# --- Un chat de WhatsApp ---------------------------------------------------

def _fecha_hora(momento: Optional[datetime]) -> str:
    return momento.astimezone().strftime("%d-%m %H:%M") if momento else "—"


def _ahorra(c: pd.Series) -> bool:
    return pd.notna(c.get("Ahorro_CLP")) and c["Ahorro_CLP"] > 0


def formatear_importacion(resumen: ResumenImportacion, por_exportar: List[dict]) -> str:
    """El resultado de importar un chat: qué tenía y qué cartas de la wishlist están en venta."""
    mazos = f", {resumen.mazos} de mazos completos" if resumen.mazos else ""
    partes = [
        f"📥 <b>{html.escape(resumen.grupo)}</b> importado",
        f"{resumen.mensajes} mensajes, hasta el {_fecha_hora(resumen.ultimo_mensaje)}. "
        f"{resumen.en_venta} lista(s) en venta ({resumen.nuevas} nueva(s)){mazos}.",
    ]
    if resumen.fallidas:
        partes.append(f"⚠️ {len(resumen.fallidas)} lista(s) no se pudieron bajar (privadas o borradas).")

    cartas = resumen.cartas
    if cartas.empty:
        partes += ["", "Ninguna carta de tu wishlist en estas listas."]
    else:
        partes += ["", f"<b>Tu wishlist en venta ({len(cartas)})</b> — "
                       f"{resumen.mas_baratas} más barata(s) que la mejor tienda"]
        for _, c in cartas.head(MAXIMO_CARTAS_CHAT).iterrows():
            if pd.notna(c["Precio_CLP"]):
                precio = f"{_clp(c['Precio_CLP'])} (CK{c['Factor_CK']:.0f})"
            else:
                precio = "precio a consultar"
            if pd.notna(c.get("Precio_Tienda")):
                tienda = f"tienda {_clp(c['Precio_Tienda'])}"
                if _ahorra(c):
                    tienda += f", ahorras {_clp(c['Ahorro_CLP'])}"
            else:
                tienda = "ninguna tienda la tiene"
            icono = "🟢" if _ahorra(c) else "•"
            partes.append(f"{icono} {_enlace(c['Carta'], c.get('URL'))} {precio} · {tienda}")
        if len(cartas) > MAXIMO_CARTAS_CHAT:
            partes.append(f"  … y {len(cartas) - MAXIMO_CARTAS_CHAT} más en la app")

    for e in por_exportar:
        partes += ["", f"💬 Falta exportar <b>{html.escape(e['grupo'])}</b>: se importó hace "
                       f"{e['dias']:.0f} días y los mensajes se borran a los {DIAS_MENSAJES_TEMPORALES}."]
    return _recortar("\n".join(partes))


def importar_exportacion(nombre: str, contenido: bytes) -> Tuple[ResumenImportacion, List[dict]]:
    """Guarda el archivo, lo importa y dice qué otros grupos faltan por exportar."""
    guardar_archivo(nombre, contenido)
    resumen = importar_chat(nombre, contenido)
    pendientes = [
        e for e in grupos_por_exportar(estado_exportaciones(cargar_grupos(engine)))
        if e["grupo"] != resumen.grupo
    ]
    return resumen, pendientes


def atender_chat(
    mensaje: dict, telegram: "ClienteTelegram",
    importar: Callable[[str, bytes], Tuple[ResumenImportacion, List[dict]]] = importar_exportacion,
) -> None:
    """Importa el chat de WhatsApp que llegó como archivo y responde con lo encontrado."""
    chat_id = mensaje["chat"]["id"]
    id_mensaje = mensaje.get("message_id")
    documento = mensaje["document"]
    nombre = documento.get("file_name") or "chat.txt"
    if not nombre.lower().endswith((".txt", ".zip")):
        telegram.enviar(
            chat_id, "Ese archivo no es un chat exportado. Mándame el <code>.txt</code> (o <code>.zip</code>) "
                     "de WhatsApp → Exportar chat → Sin archivos.", responder_a=id_mensaje,
        )
        return
    if (documento.get("file_size") or 0) > MAXIMO_BYTES_CHAT:
        telegram.enviar(
            chat_id, "El archivo es demasiado grande para un chat sin archivos: al exportar elige "
                     "<i>Sin archivos</i>.", responder_a=id_mensaje,
        )
        return

    telegram.enviar(chat_id, "📥 Importando el chat y bajando sus listas en venta… tarda un par de minutos.",
                    responder_a=id_mensaje)
    logger.info(f"Bot: chat de WhatsApp recibido ('{nombre}').")
    try:
        resumen, pendientes = importar(nombre, telegram.bajar_archivo(documento["file_id"]))
        texto = formatear_importacion(resumen, pendientes)
    except TokenInvalido:
        raise
    except ExportacionInvalida as e:
        texto = f"⚠️ {html.escape(str(e))}"
    except Exception as e:  # noqa: BLE001 — el bot no puede morir por un archivo
        logger.exception(f"Bot: falló la importación de '{nombre}'.")
        texto = f"❌ No se pudo importar el chat: {html.escape(type(e).__name__)}."
    telegram.enviar(chat_id, texto, responder_a=id_mensaje)


def revisor_de_correo(
    config: ConfigTelegram, telegram: "ClienteTelegram",
    importar: Callable[[str, bytes], Tuple[ResumenImportacion, List[dict]]] = importar_exportacion,
) -> Optional[Callable[[], None]]:
    """La revisión de los borradores de Gmail, o None si no hay `gmail.env`.

    Un chat importado se responde por Telegram como si hubiera llegado de archivo.
    Si Gmail no deja entrar (contraseña revocada, IMAP apagado) se avisa una sola
    vez por proceso: la revisión se repite cada pocos minutos y no hay que llenar
    el chat de lo mismo.
    """
    gmail = leer_config_gmail()
    if gmail is None:
        logger.info("Sin `gmail.env`: el bot no revisa borradores de Gmail.")
        return None
    vistos: set = set()
    avisado = {"error": False}

    def revisar() -> None:
        try:
            resultados = revisar_borradores(gmail, importar, vistos)
        except CorreoNoDisponible as e:
            logger.error(f"Bot: {e}")
            if not avisado["error"]:
                avisado["error"] = True
                telegram.enviar(config.chat_id, f"⚠️ No pude revisar tus borradores de Gmail: {html.escape(str(e))}")
            return
        avisado["error"] = False
        for resumen, pendientes in resultados:
            telegram.enviar(config.chat_id, "📧 <i>Desde tus borradores de Gmail</i>\n"
                            + formatear_importacion(resumen, pendientes))

    return revisar


# --- Atender un mensaje -----------------------------------------------------

def buscar_en_tiendas_activas(nombre: str) -> ResultadoBusqueda:
    """La búsqueda del bot: Scryfall, todas las tiendas activas y la tasa de hoy.

    Levanta `CartaNoEncontrada`, `SinTiendasActivas` o
    `TasaCambioNoDisponible`, que `atender` traduce a una respuesta.
    """
    carta = resolver_carta(nombre)
    with SessionLocal() as session:
        tiendas = obtener_tiendas_activas(session)
        tasa = obtener_tasa_vigente(session)
    inicio = datetime.now(timezone.utc)
    # La misma memoria que la app web (`extraer_con_cache`): si alguien buscó la carta hace
    # poco, no se le vuelve a preguntar a cada tienda.
    extraccion = extraer_con_cache(carta, tiendas, tasa, engine)
    resultado = medir(carta, extraccion, tasa, engine)
    # Queda en el mismo historial que las búsquedas de la app web, para poder
    # comparar desde ahí. Si guardarla falla, la respuesta igual sale.
    try:
        with SessionLocal() as session:
            registrar_busqueda(
                session, uuid.uuid4().hex[:12], "telegram", nombre, carta, tasa, len(tiendas), inicio,
                extraccion=extraccion, resultado=resultado,
            )
    except Exception as e:
        logger.error(f"No se pudo guardar la búsqueda de '{nombre}' en el historial: {e}", exc_info=True)
    return resultado


def _responder_con_imagen(
    telegram: ClienteTelegram, chat_id, resultado: ResultadoBusqueda, hace_min: Optional[float],
    responder_a: Optional[int], portada: Callable[[ResultadoBusqueda], Optional[Image.Image]],
) -> bool:
    """Manda el resultado como imagen. False si no se pudo, para responder con texto."""
    try:
        png = dibujar_busqueda(resultado, portada(resultado), hace_min, MINUTOS_PEDIDO_ATRASADO)
        telegram.enviar_foto(
            chat_id, png, leyenda_busqueda(resultado), botones_busqueda(resultado), responder_a=responder_a,
        )
        return True
    except TokenInvalido:
        raise
    except Exception as e:  # noqa: BLE001 — la respuesta sale igual, como texto
        logger.error(f"Bot: no se pudo responder con imagen; va como texto: {e}", exc_info=True)
        return False


def atender(
    mensaje: dict,
    config: ConfigTelegram,
    telegram: ClienteTelegram,
    buscar: Callable[[str], ResultadoBusqueda] = buscar_en_tiendas_activas,
    ahora: Optional[datetime] = None,
    portada: Optional[Callable[[ResultadoBusqueda], Optional[Image.Image]]] = None,
    importar: Callable[[str, bytes], Tuple[ResumenImportacion, List[dict]]] = importar_exportacion,
) -> None:
    """Responde un mensaje. Nunca levanta por culpa de la búsqueda: un error se
    contesta y se anota, y el bot sigue con el siguiente.

    `portada` baja la imagen de la carta (por defecto, `imagen_de_busqueda`) e
    `importar` importa un chat de WhatsApp; existen para que las pruebas no
    salgan a Scryfall ni a ManaBox.
    """
    portada = portada or imagen_de_busqueda
    chat_id = (mensaje.get("chat") or {}).get("id")
    if str(chat_id) != str(config.chat_id):
        remitente = (mensaje.get("from") or {}).get("username") or "sin usuario"
        logger.warning(f"Mensaje de un chat no autorizado ({chat_id}, @{remitente}): se ignora.")
        return

    if mensaje.get("document"):
        atender_chat(mensaje, telegram, importar)
        return

    pedido = interpretar(mensaje.get("text"))
    if pedido is None:
        return
    id_mensaje = mensaje.get("message_id")
    if pedido.accion == "ayuda":
        telegram.enviar(chat_id, AYUDA, responder_a=id_mensaje)
        return

    ahora = ahora or datetime.now(timezone.utc)
    enviado = mensaje.get("date")
    hace_min = (ahora.timestamp() - enviado) / 60 if enviado else None

    telegram.enviar(chat_id, f"🔎 Buscando <b>{html.escape(pedido.nombre)}</b> en las tiendas…", responder_a=id_mensaje)

    logger.info(f"Bot: búsqueda de '{pedido.nombre}'.")
    inicio = time.monotonic()
    resultado = None
    try:
        resultado = buscar(pedido.nombre)
        texto = formatear_resultado(resultado, hace_min)
    except CartaNoEncontrada:
        texto = f"No encontré ninguna carta llamada <b>{html.escape(pedido.nombre)}</b> en Scryfall."
    except (SinTiendasActivas, TasaCambioNoDisponible) as e:
        texto = f"⚠️ No se puede buscar: {html.escape(str(e))}"
    except Exception as e:  # noqa: BLE001 — el bot no puede morir por una búsqueda
        logger.exception(f"Bot: falló la búsqueda de '{pedido.nombre}'.")
        texto = f"❌ Falló la búsqueda de <b>{html.escape(pedido.nombre)}</b>: {html.escape(type(e).__name__)}."
    if resultado is None or not _responder_con_imagen(
        telegram, chat_id, resultado, hace_min, id_mensaje, portada,
    ):
        telegram.enviar(chat_id, texto, responder_a=id_mensaje)
    logger.info(f"Bot: '{pedido.nombre}' respondida en {time.monotonic() - inicio:.0f} s.")


# --- El bucle ---------------------------------------------------------------

def silenciar_avance() -> None:
    """Baja a WARNING los loggers del avance de una corrida (ver `LOGGERS_SILENCIADOS`)."""
    for nombre in list(logging.root.manager.loggerDict):
        if nombre.startswith(LOGGERS_SILENCIADOS):
            logging.getLogger(nombre).setLevel(logging.WARNING)


def escuchar(
    config: Optional[ConfigTelegram] = None,
    telegram: Optional[ClienteTelegram] = None,
    buscar: Callable[[str], ResultadoBusqueda] = buscar_en_tiendas_activas,
    vueltas: Optional[int] = None,
    dormir: Callable[[float], None] = time.sleep,
    portada: Optional[Callable[[ResultadoBusqueda], Optional[Image.Image]]] = None,
    revisar_correo: Optional[Callable[[], None]] = None,
    reloj: Callable[[], float] = time.monotonic,
) -> None:
    """Escucha y responde hasta que lo maten.

    Entre una espera y otra revisa los borradores de Gmail cada
    `SEGUNDOS_ENTRE_REVISIONES` (`revisar_correo`; por defecto, la de
    `revisor_de_correo`, que no hace nada sin `gmail.env`).

    `vueltas`, `dormir` y `portada` existen para las pruebas. El `offset` vive
    en memoria: al arrancar se pide sin él, así que llega lo que Telegram
    retuvo mientras el bot no corría, que es justo lo que se escribió con el equipo dormido.
    Un mensaje se confirma recién en el pedido siguiente, después de
    responderlo: si el proceso muere a mitad de una búsqueda, al volver la
    repite en vez de perderla.
    """
    config = config or leer_config()
    if config is None:
        raise RuntimeError("Falta `telegram.env` (bot_token y chat_id): el bot no tiene con qué escuchar.")
    telegram = telegram or ClienteTelegram(config)
    silenciar_avance()
    if revisar_correo is None:
        revisar_correo = revisor_de_correo(config, telegram)
    logger.info("Bot de Telegram escuchando.")
    proxima_revision = 0.0

    offset: Optional[int] = None
    pausa = PAUSA_ERROR_INICIAL
    vuelta = 0
    while vueltas is None or vuelta < vueltas:
        vuelta += 1
        if revisar_correo is not None and reloj() >= proxima_revision:
            proxima_revision = reloj() + SEGUNDOS_ENTRE_REVISIONES
            try:
                revisar_correo()
            except TokenInvalido:
                raise
            except Exception:  # noqa: BLE001 — el correo no puede botar al bot
                logger.exception("Bot: falló la revisión de los borradores de Gmail.")
        try:
            actualizaciones = telegram.actualizaciones(offset)
            pausa = PAUSA_ERROR_INICIAL
        except TokenInvalido:
            raise
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 409:
                logger.error(
                    "Telegram responde 409: hay otra instancia del bot escuchando con el mismo "
                    f"token. Reintento en {PAUSA_CONFLICTO:.0f} s."
                )
                dormir(PAUSA_CONFLICTO)
            else:
                logger.warning(f"{e}. Reintento en {pausa:.0f} s.")
                dormir(pausa)
                pausa = min(pausa * 2, PAUSA_ERROR_MAXIMA)
            continue
        except (httpx.HTTPError, ValueError) as e:
            # Sin red, o el equipo recién despierta y la conexión vieja murió.
            logger.warning(f"Sin respuesta de Telegram ({type(e).__name__}). Reintento en {pausa:.0f} s.")
            dormir(pausa)
            pausa = min(pausa * 2, PAUSA_ERROR_MAXIMA)
            continue

        for actualizacion in actualizaciones:
            mensaje = actualizacion.get("message")
            if mensaje:
                try:
                    atender(mensaje, config, telegram, buscar, portada=portada)
                except TokenInvalido:
                    raise
                except httpx.HTTPError as e:
                    # No se pudo responder (red caída a mitad): se anota y se
                    # sigue. Repetir la búsqueda no arregla la red.
                    logger.error(f"Bot: no se pudo responder un mensaje: {e}")
            offset = actualizacion["update_id"] + 1
