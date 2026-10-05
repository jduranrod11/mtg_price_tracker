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

El proceso lo mantiene vivo una tarea del Programador de tareas
(`src/programacion.py`, `scripts/bot_telegram.py --instalar`).
"""
import html
import logging
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Dict, List, Optional

import httpx
import pandas as pd

from src.alertas import API_TELEGRAM, ConfigTelegram, _clp, _enlace, _recortar, leer_config
from src.analytics.dolar_efectivo import EVAL_SIN_REFERENCIA, MOTIVO_IMPRESION
from src.busqueda import (
    MOTIVO_SIN_NUMERO,
    CartaNoEncontrada,
    ResultadoBusqueda,
    extraer,
    medir,
    registrar_busqueda,
    resolver_carta,
)
from src.db import (
    SessionLocal,
    SinTiendasActivas,
    TasaCambioNoDisponible,
    engine,
    obtener_tasa_vigente,
    obtener_tiendas_activas,
)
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
LARGO_MAXIMO_NOMBRE = 150
# Un pedido más viejo que esto se respondió tarde (el equipo dormía) y se dice.
MINUTOS_PEDIDO_ATRASADO = 5

# Loggers que en una búsqueda puntual son ruido: el avance por carta es para el
# tablero de una corrida. Los WARNING (pase vencido, bloqueos) siguen saliendo.
LOGGERS_SILENCIADOS = ("src.extractors", "src.pipeline", "src.db")

AYUDA = (
    "Escríbeme el nombre de una carta y la busco en todas las tiendas.\n\n"
    "• <code>Sol Ring</code> — cualquier impresión\n"
    "• <code>Dwight Schrute, Hay King</code> — un nombre alternativo pide esa impresión\n"
    "• Acepto errores de tipeo: el nombre lo resuelve Scryfall.\n\n"
    "Tarda entre medio minuto y un par de minutos. No agrega nada a la wishlist."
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

    def _llamar(self, metodo: str, datos: dict) -> dict:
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
    """"SLD EN/NM Foil": edición, idioma/estado y el acabado solo si es foil."""
    idioma = {"Inglés": "EN", "Español": "ES"}.get(o["Idioma"], o["Idioma"])
    partes = [str(o["Edicion"])] if isinstance(o["Edicion"], str) and o["Edicion"] else []
    partes.append(f"{idioma}/{o['Estado']}")
    if o["Acabado"] == "Foil":
        partes.append("Foil")
    return html.escape(" ".join(partes))


def _linea_oferta(o: pd.Series, con_medida: bool) -> str:
    tienda = _enlace(o["Tienda"], o.get("URL_Oferta"))
    if not con_medida:
        return f"• {_clp(o['Precio_CLP'])} · {tienda} · {_impresion(o)}"
    return (
        f"{_icono(o['Evaluación'])} {_clp(o['Precio_Total_CLP'])} · {tienda} · {_impresion(o)} "
        f"· DE {_de(o['Dolar_Efectivo'])}"
    )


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
        partes.append(f"<i>Pedida hace {_duracion(pedido_hace_min)}: el equipo no estaba despierto.</i>")
    for error in resultado.errores:
        partes.append(f"⚠️ {html.escape(error)}")

    df = resultado.ofertas
    if df.empty:
        partes += ["", "Ninguna tienda la tiene en stock (EN/ES, NM/LP)."]
        return _recortar("\n".join(partes))

    es_ck = df["Tienda"].str.contains("cardkingdom", case=False)
    elegible = df["Elegible"].astype(bool)
    locales = df[~es_ck]
    candidatas = locales[elegible[~es_ck]].sort_values("Precio_Total_CLP")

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

    dudosas = locales[locales["Motivo_Descarte"] == MOTIVO_SIN_NUMERO].sort_values("Precio_CLP")
    if not dudosas.empty:
        partes += ["", f"<b>Puede ser esta impresión ({len(dudosas)})</b> — sin número, abre el enlace"]
        partes += [_linea_oferta(o, con_medida=False) for _, o in dudosas.head(MAXIMO_DUDOSAS).iterrows()]
        if len(dudosas) > MAXIMO_DUDOSAS:
            partes.append(f"  … y {len(dudosas) - MAXIMO_DUDOSAS} más")

    otras = locales[~elegible[~es_ck] & (locales["Motivo_Descarte"] != MOTIVO_SIN_NUMERO)]
    if not otras.empty:
        de_otra = int((otras["Motivo_Descarte"] == MOTIVO_IMPRESION).sum())
        detalle = f", {de_otra} de otra impresión" if de_otra else ""
        partes.append(f"<i>{len(otras)} oferta(s) más no compiten{detalle}.</i>")

    # La más barata por acabado y estado: contra esa mide el benchmark.
    ck = (
        df[es_ck & elegible].sort_values("Precio_CLP")
        .drop_duplicates(["Acabado", "Estado"]).sort_values(["Acabado", "Estado"])
    )
    if not ck.empty:
        referencias = " · ".join(
            f"{'Foil ' if o['Acabado'] == 'Foil' else ''}{o['Estado']} "
            f"US${_decimal(o['Precio_CLP'] / resultado.tasa_usd_clp)}"
            for _, o in ck.iterrows()
        )
        partes += ["", f"<b>Card Kingdom</b>: {referencias}"]
    else:
        partes += ["", "<b>Card Kingdom</b>: sin precio para esta impresión."]

    fecha = resultado.benchmark_fecha.strftime("%d-%m") if resultado.benchmark_fecha else "sin pricelist"
    partes.append(f"<i>Tasa {_decimal(resultado.tasa_usd_clp)} · pricelist de CK del {fecha}</i>")
    return _recortar("\n".join(partes))


def _decimal(valor: float) -> str:
    """Dos decimales en formato chileno: 1234.5 -> "1.234,50"."""
    return f"{valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _duracion(minutos: float) -> str:
    if minutos < 60:
        return f"{minutos:.0f} min"
    return f"{minutos / 60:.1f} h".replace(".", ",")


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
    extraccion = extraer(carta, tiendas, tasa)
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


def atender(
    mensaje: dict,
    config: ConfigTelegram,
    telegram: ClienteTelegram,
    buscar: Callable[[str], ResultadoBusqueda] = buscar_en_tiendas_activas,
    ahora: Optional[datetime] = None,
) -> None:
    """Responde un mensaje. Nunca levanta por culpa de la búsqueda: un error se
    contesta y se anota, y el bot sigue con el siguiente."""
    chat_id = (mensaje.get("chat") or {}).get("id")
    if str(chat_id) != str(config.chat_id):
        remitente = (mensaje.get("from") or {}).get("username") or "sin usuario"
        logger.warning(f"Mensaje de un chat no autorizado ({chat_id}, @{remitente}): se ignora.")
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
    logger.info(f"Bot: '{pedido.nombre}' respondida en {time.monotonic() - inicio:.0f} s.")
    telegram.enviar(chat_id, texto, responder_a=id_mensaje)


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
) -> None:
    """Escucha y responde hasta que lo maten.

    `vueltas` y `dormir` existen para las pruebas. El `offset` vive en memoria:
    al arrancar se pide sin él, así que llega lo que Telegram retuvo mientras
    el bot no corría, que es justo lo que se escribió con el equipo dormido.
    Un mensaje se confirma recién en el pedido siguiente, después de
    responderlo: si el proceso muere a mitad de una búsqueda, al volver la
    repite en vez de perderla.
    """
    config = config or leer_config()
    if config is None:
        raise RuntimeError("Falta `telegram.env` (bot_token y chat_id): el bot no tiene con qué escuchar.")
    telegram = telegram or ClienteTelegram(config)
    silenciar_avance()
    logger.info("Bot de Telegram escuchando.")

    offset: Optional[int] = None
    pausa = PAUSA_ERROR_INICIAL
    vuelta = 0
    while vueltas is None or vuelta < vueltas:
        vuelta += 1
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
                    atender(mensaje, config, telegram, buscar)
                except TokenInvalido:
                    raise
                except httpx.HTTPError as e:
                    # No se pudo responder (red caída a mitad): se anota y se
                    # sigue. Repetir la búsqueda no arregla la red.
                    logger.error(f"Bot: no se pudo responder un mensaje: {e}")
            offset = actualizacion["update_id"] + 1
