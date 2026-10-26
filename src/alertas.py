"""
Alertas por Telegram al cerrar una corrida.

Lo que distingue a un tracker de una planilla es que avisa solo. Al terminar
la carga se manda un solo mensaje con dos mitades, y las dos hacen falta:

**Cómo está el mercado hoy** (`EstadoMercado`), que va siempre: cuántas cartas
de la wishlist tienen oferta, cómo queda el semáforo, cuánto cuesta el lote
completo y las mejores por Dólar Efectivo. Existe porque sin esto un día
tranquilo llegaba como una cabecera sola: las alertas eran **solo** el diff
contra ayer, así que la segunda y la tercera corrida del mismo día —que
comparan contra el mismo ayer— no tenían nada nuevo que contar y el mensaje se
quedaba en dos líneas de tiendas.

**Qué cambió** contra el snapshot anterior (la misma serie de
`src/analytics/historico.py` que muestra la pestaña *Evolución*):

* cartas que **cruzaron** a 🟢 Conveniente hoy y ayer no lo eran;
* **bajas** de costo real por encima de `UMBRAL_MOVIMIENTO`;
* cartas que **vuelven a tener oferta** y cartas que **se quedaron sin ella**;
* tiendas **caídas** o **en baja** (`src/analytics/salud.py`);
* el **benchmark viejo** de Card Kingdom, que es la señal de renovar el pase;
* los **chats de WhatsApp por exportar**: sus grupos borran los mensajes a los
  7 días, así que un chat sin exportar es oferta que se pierde;
* y cómo terminó la corrida, con qué tasa y contra qué día se está comparando.

Cuando hoy ya hubo otra corrida, el mensaje lo dice: la serie es diaria, así
que los cambios se miden igual contra ayer y pueden repetir lo ya avisado.

**Va como imagen** (`src/imagenes_telegram.py`), con una leyenda corta y
botones para comprar: el texto decía todo pero no se entendía, porque todas
las líneas pesaban lo mismo. La imagen no lleva enlaces, y por eso los botones.
El mensaje de texto (`formatear_mensaje`) sigue existiendo como respaldo: si
dibujar o mandar la foto falla, se manda el texto y la alerta no se pierde.

Nada de esto recalcula el indicador: la fuente sigue siendo
`calcular_benchmark_dolar_efectivo` con los parámetros por defecto (canasta,
tolerancia), que son los del ranking cuando nadie movió los sliders.

La configuración va en `telegram.env`, fuera de git y por máquina, con el mismo
formato clave=valor que `ck_clearance.txt`:

    bot_token=123456:ABC...
    chat_id=987654321

Sin archivo no se manda nada y se anota como INFO: correr sin Telegram es un
caso normal, no un error.
"""
import html
import json
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

import httpx
import pandas as pd
from sqlalchemy.engine import Engine

from src.analytics.dolar_efectivo import (
    DIAS_BENCHMARK_VIEJO,
    EVAL_CONVENIENTE,
    EVALUACIONES,
    solo_activas,
)
from src.analytics.historico import (
    DIAS_HISTORIAL,
    UMBRAL_MOVIMIENTO,
    cargar_historial,
    movimientos,
    resumen_historico,
    serie_mejor_oferta,
)
from src.analytics.whatsapp import (
    DIAS_MENSAJES_TEMPORALES,
    cargar_grupos,
    estado_exportaciones,
    grupos_por_exportar,
)
from src.analytics.salud import (
    DIAGNOSTICO_CAIDA,
    DIAGNOSTICO_EN_BAJA,
    cargar_cobertura,
    evaluar_salud,
)
from src.db.ejecuciones import SELECCION as MODO_ACOTADO
from src.db import (
    SessionLocal,
    ejecucion_anterior,
    listar_wishlist,
    obtener_ejecucion,
    obtener_tasa_vigente,
)
from src.utils.logger import get_logger

logger = get_logger(__name__)

RAIZ_PROYECTO = Path(__file__).resolve().parent.parent
ARCHIVO_CONFIG = RAIZ_PROYECTO / "telegram.env"

API_TELEGRAM = "https://api.telegram.org"
# Telegram corta los mensajes en 4096 caracteres; se deja margen.
LARGO_MAXIMO = 3900
# Cuántas cartas se listan por sección antes de resumir el resto en "y N más".
MAXIMO_POR_SECCION = 8

# Cuántas oportunidades vigentes se listan aunque no haya cambiado nada. Es la
# sección que hace que un día quieto siga siendo un mensaje útil; cinco filas
# alcanzan para decidir sin reproducir el ranking entero, que está en el tablero.
MAXIMO_MEJORES = 5

# A cuánto de su mínimo del período una carta cuenta como "en su mínimo". No es
# cero porque el mínimo se repite con diferencias de pesos según qué copia quedó
# primera, y decir "+1% sobre su mínimo" no informa nada.
MARGEN_MINIMO = 0.02

# Telegram corta la leyenda de una foto en 1024 caracteres.
LARGO_MAXIMO_LEYENDA = 1000
# Botones para comprar bajo la imagen. Más de tres ya es reproducir la lista.
MAXIMO_BOTONES = 3

ICONO_ESTADO = {"ok": "✅", "parcial": "⚠️", "fallida": "❌", "en_curso": "⏳"}


@dataclass(frozen=True)
class ConfigTelegram:
    bot_token: str
    chat_id: str


@dataclass
class ResumenCorrida:
    ejecucion_id: str
    estado: Optional[str] = None
    tiendas_pedidas: Optional[int] = None
    tiendas_con_datos: Optional[int] = None
    duracion_min: Optional[float] = None
    benchmark_fecha: Optional[date] = None
    # `completa` o `seleccion`: una corrida acotada que trae dos tiendas no es
    # una corrida a la que le faltaron nueve, y el mensaje tiene que distinguirlo.
    modo: Optional[str] = None
    tasa_usd_clp: Optional[float] = None
    # La corrida inmediatamente anterior, para saber si hoy ya hubo otra.
    anterior_id: Optional[str] = None


@dataclass
class EstadoMercado:
    """La foto de hoy, cambie o no algo respecto de ayer.

    Es lo que convierte el aviso en un informe: sin esto, los días sin
    movimientos llegaban como una cabecera y nada más.
    """
    fecha: Optional[date] = None
    fecha_anterior: Optional[date] = None
    cartas_con_oferta: int = 0
    cartas_con_oferta_anterior: Optional[int] = None
    # Cartas activas en la wishlist: dice cuántas de las que se buscan no
    # aparecieron en ninguna tienda, que es lo que no se ve en la serie.
    cartas_seguidas: Optional[int] = None
    por_evaluacion: Dict[str, int] = field(default_factory=dict)
    # Suma de las mejores ofertas del día, con la entrega prorrateada como en el
    # ranking. No es lo que costaría el pedido real (eso lo totaliza el carrito
    # con la entrega una vez por pedido), sino la vara para compararse con ayer.
    costo_total: Optional[float] = None
    costo_total_anterior: Optional[float] = None
    dolar_efectivo_mediano: Optional[float] = None
    mejores: pd.DataFrame = field(default_factory=pd.DataFrame)

    @property
    def hay_datos(self) -> bool:
        return self.cartas_con_oferta > 0


@dataclass
class Alertas:
    """Lo que hay que contar, ya separado por sección.

    `mercado` va siempre; el resto es el diff contra el snapshot anterior, y
    puede venir vacío sin que el mensaje quede vacío (`hay_novedades` dice si
    hubo cambios, y es lo que mira `--solo-con-novedades`).
    """
    corrida: ResumenCorrida
    mercado: EstadoMercado = field(default_factory=EstadoMercado)
    nuevas_oportunidades: pd.DataFrame = field(default_factory=pd.DataFrame)
    bajas: pd.DataFrame = field(default_factory=pd.DataFrame)
    vuelven: pd.DataFrame = field(default_factory=pd.DataFrame)
    sin_oferta: pd.DataFrame = field(default_factory=pd.DataFrame)
    tiendas_caidas: List[str] = field(default_factory=list)
    tiendas_en_baja: Dict[str, float] = field(default_factory=dict)
    dias_benchmark: Optional[int] = None
    # Grupos de WhatsApp que toca exportar (`grupos_por_exportar`), el más atrasado primero.
    whatsapp_por_exportar: List[dict] = field(default_factory=list)

    @property
    def hay_novedades(self) -> bool:
        return bool(
            len(self.nuevas_oportunidades) or len(self.bajas) or len(self.vuelven)
            or len(self.sin_oferta) or self.tiendas_caidas or self.tiendas_en_baja
            or (self.dias_benchmark is not None and self.dias_benchmark > DIAS_BENCHMARK_VIEJO)
            or self.whatsapp_por_exportar
        )


# --- Configuración ----------------------------------------------------------

def leer_config(ruta: Path = ARCHIVO_CONFIG) -> Optional[ConfigTelegram]:
    """Lee `telegram.env`. None si no está o le falta algún campo."""
    if not ruta.exists():
        return None
    datos: Dict[str, str] = {}
    try:
        contenido = ruta.read_text(encoding="utf-8")
    except OSError as e:
        logger.error(f"No se pudo leer la configuración de Telegram en '{ruta}': {e}")
        return None
    for linea in contenido.splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#") or "=" not in linea:
            continue
        clave, valor = linea.split("=", 1)
        datos[clave.strip()] = valor.strip().strip("'\"")

    token, chat = datos.get("bot_token", ""), datos.get("chat_id", "")
    if not token or not chat:
        logger.error(
            f"La configuración de Telegram en '{ruta}' está incompleta: hacen falta "
            "'bot_token' y 'chat_id'."
        )
        return None
    return ConfigTelegram(token, chat)


# --- Qué contar -------------------------------------------------------------

def _resumen_corrida(ejecucion, anterior_id: Optional[str] = None) -> ResumenCorrida:
    duracion = None
    if ejecucion.inicio_utc and ejecucion.fin_utc:
        duracion = (ejecucion.fin_utc - ejecucion.inicio_utc).total_seconds() / 60
    return ResumenCorrida(
        ejecucion_id=ejecucion.ejecucion_id,
        estado=ejecucion.estado,
        tiendas_pedidas=ejecucion.tiendas_pedidas,
        tiendas_con_datos=ejecucion.tiendas_con_datos,
        duracion_min=duracion,
        benchmark_fecha=ejecucion.benchmark_fecha,
        modo=ejecucion.modo,
        tasa_usd_clp=ejecucion.tasa_usd_clp,
        anterior_id=anterior_id,
    )


def _estado_mercado(
    serie: pd.DataFrame,
    hoy_df: pd.DataFrame,
    ayer_df: Optional[pd.DataFrame],
    fechas: List,
    cartas_seguidas: Optional[int],
) -> EstadoMercado:
    """La foto del último snapshot, con ayer al lado para dar escala.

    Las "mejores" se ordenan por Dólar Efectivo y no por precio: la pregunta es
    qué conviene comprar, no qué está barato en pesos. Se les pega el contexto
    histórico (`resumen_historico`) porque una carta bajo el umbral **y** en su
    mínimo del mes es una compra distinta de una que siempre estuvo ahí.
    """
    estado = EstadoMercado(
        fecha=fechas[-1],
        fecha_anterior=fechas[-2] if len(fechas) >= 2 else None,
        cartas_con_oferta=int(len(hoy_df)),
        cartas_con_oferta_anterior=None if ayer_df is None else int(len(ayer_df)),
        cartas_seguidas=cartas_seguidas,
    )

    if 'Evaluación' in hoy_df.columns:
        conteo = hoy_df['Evaluación'].value_counts()
        estado.por_evaluacion = {
            etiqueta: int(conteo[etiqueta]) for etiqueta in EVALUACIONES if etiqueta in conteo
        }

    estado.costo_total = float(hoy_df['Precio_Total_CLP'].sum())
    if ayer_df is not None:
        estado.costo_total_anterior = float(ayer_df['Precio_Total_CLP'].sum())

    con_referencia = hoy_df[hoy_df['Dolar_Efectivo'].notna()]
    if not con_referencia.empty:
        estado.dolar_efectivo_mediano = float(con_referencia['Dolar_Efectivo'].median())
        mejores = con_referencia.nsmallest(MAXIMO_MEJORES, 'Dolar_Efectivo').reset_index()
        contexto = resumen_historico(serie)[
            ['Carta', 'Vs_Minimo_Pct', 'Dias', 'Min_Periodo', 'Max_Periodo']
        ]
        estado.mejores = mejores.merge(contexto, on='Carta', how='left')

    return estado


def armar_alertas(
    serie: pd.DataFrame,
    salud: pd.DataFrame,
    corrida: ResumenCorrida,
    hoy: Optional[date] = None,
    umbral_movimiento: float = UMBRAL_MOVIMIENTO,
    cartas_seguidas: Optional[int] = None,
    whatsapp_por_exportar: Optional[List[dict]] = None,
) -> Alertas:
    """Separa en secciones lo que cambió entre los dos últimos snapshots.

    Función pura sobre la serie y la salud ya calculadas, para poder probarla
    con DataFrames armados a mano.
    """
    alertas = Alertas(corrida=corrida, whatsapp_por_exportar=list(whatsapp_por_exportar or []))

    if not serie.empty:
        fechas = sorted(serie['Fecha'].unique())
        hoy_df = serie[serie['Fecha'] == fechas[-1]].set_index('Carta')
        ayer_df = (
            serie[serie['Fecha'] == fechas[-2]].set_index('Carta') if len(fechas) >= 2 else None
        )
        alertas.mercado = _estado_mercado(serie, hoy_df, ayer_df, fechas, cartas_seguidas)

    if not serie.empty and len(fechas) >= 2:
        # Cruzaron a conveniente: hoy lo son y ayer no (o ayer no tenían oferta).
        convenientes_hoy = hoy_df[hoy_df['Evaluación'] == EVAL_CONVENIENTE]
        eran_ayer = ayer_df.index[ayer_df['Evaluación'] == EVAL_CONVENIENTE]
        nuevas = convenientes_hoy[~convenientes_hoy.index.isin(eran_ayer)].copy()
        nuevas['Dolar_Efectivo_Anterior'] = ayer_df['Dolar_Efectivo'].reindex(nuevas.index)
        alertas.nuevas_oportunidades = nuevas.sort_values('Dolar_Efectivo').reset_index()

        movs = movimientos(serie, umbral=umbral_movimiento)
        if not movs.empty:
            # Una baja que además es nueva oportunidad ya está arriba: no se repite.
            bajas = movs[(movs['Tipo_Movimiento'] == 'baja') & ~movs['Carta'].isin(nuevas.index)]
            alertas.bajas = bajas.reset_index(drop=True)
            alertas.vuelven = movs[movs['Tipo_Movimiento'] == 'nueva'].reset_index(drop=True)
            # Una carta que se quedó sin oferta es accionable al revés: se
            # agotó, y si estaba en la lista de compra hay que buscarla en otra
            # parte antes de que suba.
            alertas.sin_oferta = movs[movs['Tipo_Movimiento'] == 'sin oferta'].reset_index(drop=True)

    if not salud.empty:
        alertas.tiendas_caidas = salud.loc[salud['Diagnostico'] == DIAGNOSTICO_CAIDA, 'Tienda'].tolist()
        en_baja = salud[salud['Diagnostico'] == DIAGNOSTICO_EN_BAJA]
        alertas.tiendas_en_baja = dict(zip(en_baja['Tienda'], en_baja['Tendencia_Pct']))

    if corrida.benchmark_fecha is not None:
        hoy = hoy or datetime.now(timezone.utc).date()
        alertas.dias_benchmark = (hoy - corrida.benchmark_fecha).days

    return alertas


def construir_alertas(engine: Engine, ejecucion_id: str, dias: int = DIAS_HISTORIAL) -> Alertas:
    """Arma las alertas de una corrida leyendo la base (serie, salud y corrida)."""
    with SessionLocal() as session:
        ejecucion = obtener_ejecucion(session, ejecucion_id)
        if ejecucion is None:
            raise ValueError(f"No existe la corrida {ejecucion_id} en dim_ejecucion.")
        anterior = ejecucion_anterior(session, ejecucion_id)
        corrida = _resumen_corrida(ejecucion, anterior.ejecucion_id if anterior else None)
        tasa_ref = obtener_tasa_vigente(session)
        # Las cartas que se buscan salen de la wishlist y no de la serie: las
        # que no aparecieron en ninguna tienda no dejan fila, y son justamente
        # las que hay que poder contar.
        cartas_seguidas = len(listar_wishlist(session, solo_activas=True))

    # Solo las cartas activas, en los DOS snapshots: una carta desactivada al
    # comprarla llegaba al día siguiente como "se quedó sin oferta", y contaba en
    # "N de M con oferta" contra un M que ya no la incluye.
    serie = serie_mejor_oferta(solo_activas(cargar_historial(engine, dias=dias)), tasa_ref=tasa_ref)
    salud = evaluar_salud(cargar_cobertura(engine, dias=dias))
    por_exportar = grupos_por_exportar(estado_exportaciones(cargar_grupos(engine)))
    return armar_alertas(serie, salud, corrida, cartas_seguidas=cartas_seguidas,
                         whatsapp_por_exportar=por_exportar)


# --- Cómo contarlo ----------------------------------------------------------

def _clp(valor) -> str:
    return f"${valor:,.0f}".replace(",", ".")


def _enlace(texto: str, url) -> str:
    texto = html.escape(str(texto))
    if isinstance(url, str) and url.startswith("http"):
        return f'<a href="{html.escape(url, quote=True)}">{texto}</a>'
    return texto


def _momento_corrida(ejecucion_id: str) -> Optional[datetime]:
    """El id de corrida (`YYYYMMDD_HHMMSS`, UTC) como hora local. None si no parsea."""
    try:
        marca = datetime.strptime(ejecucion_id, "%Y%m%d_%H%M%S")
    except ValueError:
        return None
    return marca.replace(tzinfo=timezone.utc).astimezone()


def _fecha_corrida(ejecucion_id: str) -> str:
    momento = _momento_corrida(ejecucion_id)
    return momento.strftime("%d-%m %H:%M") if momento else ejecucion_id


def _fecha_corta(fecha) -> str:
    """Un día de la serie como '17-09'. Acepta `date` o `Timestamp`."""
    try:
        return fecha.strftime("%d-%m")
    except AttributeError:
        return str(fecha)


def _seccion(titulo: str, lineas: List[str]) -> List[str]:
    if not lineas:
        return []
    visibles = lineas[:MAXIMO_POR_SECCION]
    if len(lineas) > MAXIMO_POR_SECCION:
        visibles.append(f"  … y {len(lineas) - MAXIMO_POR_SECCION} más")
    return ["", f"<b>{titulo} ({len(lineas)})</b>", *visibles]


def _recortar(mensaje: str) -> str:
    """Deja el mensaje bajo el tope de Telegram cortando por líneas enteras.

    Cortar por caracteres partía una etiqueta HTML al medio y Telegram rechaza
    el mensaje completo con 400, o sea que el aviso se perdía entero justo los
    días con más para contar.
    """
    if len(mensaje) <= LARGO_MAXIMO:
        return mensaje
    aviso = "… (mensaje recortado)"
    lineas = mensaje.split("\n")
    while lineas and len("\n".join(lineas)) + len(aviso) + 2 > LARGO_MAXIMO:
        lineas.pop()
    return "\n".join([*lineas, "", aviso])


def _cabecera(alertas: Alertas) -> List[str]:
    """Qué corrida fue, cómo le fue y con qué vara midió."""
    c = alertas.corrida
    lineas = [f"🃏 <b>MTG Price Tracker</b> · corrida del {_fecha_corrida(c.ejecucion_id)}"]

    detalles = []
    if c.estado:
        detalles.append(f"{ICONO_ESTADO.get(c.estado, '•')} {c.estado}")
    if c.tiendas_pedidas:
        acotada = " (acotada)" if c.modo == MODO_ACOTADO else ""
        detalles.append(f"{c.tiendas_con_datos or 0}/{c.tiendas_pedidas} tiendas{acotada}")
    if c.duracion_min is not None:
        detalles.append(f"{c.duracion_min:.0f} min")
    if c.tasa_usd_clp:
        detalles.append(f"tasa {_clp(c.tasa_usd_clp)}")
    if c.benchmark_fecha is not None:
        detalles.append(f"benchmark {_fecha_corta(c.benchmark_fecha)}")
    if detalles:
        lineas.append(" · ".join(detalles))
    return lineas


def _notas_de_contexto(alertas: Alertas) -> List[str]:
    """Por qué la parte de cambios puede venir vacía o repetida.

    Las dos notas responden a la misma pregunta —"¿y por qué este mensaje dice
    tan poco?"— y las dos se contestan con datos de la corrida, no del mercado.
    """
    c, m = alertas.corrida, alertas.mercado
    contra = f" contra el {_fecha_corta(m.fecha_anterior)}" if m.fecha_anterior else ""
    notas = []

    anterior = _momento_corrida(c.anterior_id) if c.anterior_id else None
    actual = _momento_corrida(c.ejecucion_id)
    if anterior and actual and anterior.date() == actual.date():
        notas.append(
            f"ℹ️ Hoy ya hubo otra corrida ({anterior:%H:%M}). Los snapshots son diarios, "
            f"así que los cambios se siguen midiendo{contra} y pueden repetir lo ya avisado."
        )
    if c.modo == MODO_ACOTADO:
        notas.append(
            "ℹ️ Corrida acotada: las tiendas que no se consultaron conservan su último "
            "snapshot sano, así que no aportan cambios."
        )
    return notas


def _bloque_mercado(m: EstadoMercado) -> List[str]:
    """Cómo está el mercado hoy. Es la parte que va siempre."""
    if not m.hay_datos:
        return ["", "📊 Ninguna carta de la wishlist tiene oferta en el último snapshot."]

    seguidas = f" de {m.cartas_seguidas}" if m.cartas_seguidas else ""
    diferencia_cartas = ""
    if m.cartas_con_oferta_anterior is not None:
        delta = m.cartas_con_oferta - m.cartas_con_oferta_anterior
        if delta:
            diferencia_cartas = f" ({delta:+d} vs. {_fecha_corta(m.fecha_anterior)})"

    lineas = [
        "",
        f"<b>📊 Hoy {_fecha_corta(m.fecha)}</b> · {m.cartas_con_oferta}{seguidas} cartas "
        f"con oferta{diferencia_cartas}",
    ]
    if m.por_evaluacion:
        lineas.append(" · ".join(f"{etiqueta} {n}" for etiqueta, n in m.por_evaluacion.items()))

    if m.costo_total is not None:
        # El lote de hoy y el de ayer no siempre tienen las mismas cartas, por
        # eso la línea de arriba muestra el cambio de cuántas hay: sin ese dato,
        # una carta que reaparece se leería como una subida de precios.
        delta_costo = ""
        if m.costo_total_anterior:
            diferencia = m.costo_total - m.costo_total_anterior
            if abs(diferencia) >= 1:
                signo = "+" if diferencia > 0 else "-"
                delta_costo = (
                    f" ({signo}{_clp(abs(diferencia))} vs. {_fecha_corta(m.fecha_anterior)})"
                )
        resumen = f"💰 Lote completo {_clp(m.costo_total)}{delta_costo}"
        if m.dolar_efectivo_mediano is not None:
            resumen += f" · DE mediano {_clp(m.dolar_efectivo_mediano)}"
        lineas.append(resumen)

    return lineas


def _linea_oferta(fila, sufijo: str = "") -> str:
    """'• Carta — $1.900 en tienda · DE $980 🟢', con enlace si la tienda lo publica."""
    de = f" · DE {_clp(fila['Dolar_Efectivo'])}" if pd.notna(fila.get('Dolar_Efectivo')) else ""
    evaluacion = html.escape(str(fila.get('Evaluación') or ''))
    return (
        f"• {_enlace(fila['Carta'], fila.get('URL_Oferta'))} — "
        f"{_clp(fila['Precio_Total_CLP'])} en {html.escape(str(fila['Tienda']))}{de} "
        f"{evaluacion}{sufijo}".rstrip()
    )


def _contexto_minimo(fila) -> str:
    """Dónde está el precio de hoy respecto de su propia historia.

    Es lo que separa "está barata" de "está barata como siempre" (ver
    `historico.py`): el umbral es estático, el mínimo es su historia. Y una
    carta que nunca se movió se distingue de una que bajó hasta su mínimo,
    porque "mínimo de 16 días" en un precio que jamás cambió no dice nada.
    """
    vs_minimo = fila.get('Vs_Minimo_Pct')
    if pd.isna(vs_minimo):
        return ""

    dias = int(fila['Dias']) if pd.notna(fila.get('Dias')) else 0
    minimo, maximo = fila.get('Min_Periodo'), fila.get('Max_Periodo')
    quieta = (
        dias > 1 and pd.notna(minimo) and pd.notna(maximo) and minimo > 0
        and (maximo - minimo) / minimo <= MARGEN_MINIMO
    )
    if quieta:
        return f" · sin cambios en {dias} días"
    if vs_minimo <= MARGEN_MINIMO:
        return f" · mínimo en {dias} días" if dias > 1 else " · primer día con oferta"
    return f" · +{vs_minimo * 100:.0f}% sobre su mínimo"


def formatear_mensaje(alertas: Alertas) -> str:
    """El mensaje en HTML de Telegram: cómo está el mercado y qué cambió."""
    c, m = alertas.corrida, alertas.mercado
    contra = f" vs. {_fecha_corta(m.fecha_anterior)}" if m.fecha_anterior else ""

    partes = _cabecera(alertas) + _notas_de_contexto(alertas) + _bloque_mercado(m)

    lineas = []
    for _, r in alertas.nuevas_oportunidades.iterrows():
        antes = (
            f" (antes {_clp(r['Dolar_Efectivo_Anterior'])})"
            if pd.notna(r.get('Dolar_Efectivo_Anterior')) else " (ayer sin oferta)"
        )
        lineas.append(
            f"• {_enlace(r['Carta'], r.get('URL_Oferta'))} — {_clp(r['Precio_Total_CLP'])} en "
            f"{html.escape(str(r['Tienda']))} · DE {_clp(r['Dolar_Efectivo'])}{antes}"
        )
    partes += _seccion(f"🟢 Nuevas oportunidades{contra}", lineas)

    lineas = []
    for _, r in alertas.bajas.iterrows():
        de = f" · DE {_clp(r['Dolar_Efectivo'])}" if pd.notna(r.get('Dolar_Efectivo')) else ""
        lineas.append(
            f"• {_enlace(r['Carta'], r.get('URL_Oferta'))} {r['Variacion_Pct'] * 100:+.0f}% → "
            f"{_clp(r['Precio_Total_CLP'])} en {html.escape(str(r['Tienda']))}{de} "
            f"{html.escape(str(r.get('Evaluación') or ''))}"
        )
    partes += _seccion(f"📉 Bajas{contra}", lineas)

    partes += _seccion(
        "🆕 Vuelven a tener oferta",
        [_linea_oferta(r) for _, r in alertas.vuelven.iterrows()],
    )

    lineas = []
    for _, r in alertas.sin_oferta.iterrows():
        tenia = html.escape(str(r['Tienda_Anterior'])) if pd.notna(r.get('Tienda_Anterior')) else "?"
        lineas.append(
            f"• {html.escape(str(r['Carta']))} — la tenía {tenia} a {_clp(r['Precio_Anterior'])}"
        )
    partes += _seccion("🚫 Se quedaron sin oferta", lineas)

    partes += _seccion(
        "⭐ Mejor dólar efectivo hoy",
        [_linea_oferta(r, _contexto_minimo(r)) for _, r in m.mejores.iterrows()],
    )

    tiendas = []
    if alertas.tiendas_caidas:
        tiendas.append("🚨 caídas: " + ", ".join(html.escape(t) for t in alertas.tiendas_caidas))
    if alertas.tiendas_en_baja:
        tiendas.append("📉 en baja: " + ", ".join(
            f"{html.escape(t)} ({v * 100:+.0f}%)" for t, v in alertas.tiendas_en_baja.items()
        ))
    if tiendas:
        partes += ["", "<b>🩺 Tiendas</b>", *tiendas]

    if alertas.dias_benchmark is not None and alertas.dias_benchmark > DIAS_BENCHMARK_VIEJO:
        partes += [
            "",
            f"📅 El benchmark de Card Kingdom es del {c.benchmark_fecha:%d-%m} "
            f"({alertas.dias_benchmark} días): renueva el pase desde <b>Actualizar precios</b> "
            "en el tablero, o con <code>uv run scripts/renovar_pase.py</code>.",
        ]

    for e in alertas.whatsapp_por_exportar:
        partes += ["", f"💬 {html.escape(aviso_exportar(e))}"]

    if not alertas.hay_novedades:
        partes += [
            "",
            f"😴 Sin cambios{contra.replace(' vs.', ' contra el')}: nada cruzó el umbral ni se "
            f"movió más del {UMBRAL_MOVIMIENTO * 100:.0f}%.",
        ]

    return _recortar("\n".join(partes))


def _resumen_cambios(alertas: Alertas) -> str:
    """'1 nueva a buen precio · 3 bajaron desde el 21-10', o que no hubo cambios."""
    m = alertas.mercado
    if m.fecha_anterior is None:
        return ""
    conteos = [
        (len(alertas.nuevas_oportunidades), "nueva a buen precio", "nuevas a buen precio"),
        (len(alertas.bajas), "bajó", "bajaron"),
        (len(alertas.vuelven), "volvió a tener oferta", "volvieron a tener oferta"),
        (len(alertas.sin_oferta), "se agotó", "se agotaron"),
    ]
    partes = [f"{n} {uno if n == 1 else varios}" for n, uno, varios in conteos if n]
    desde = f"desde el {_fecha_corta(m.fecha_anterior)}"
    return f"{' · '.join(partes)} {desde}" if partes else f"Sin cambios {desde}"


def leyenda_corrida(alertas: Alertas) -> str:
    """El texto bajo la imagen: lo que se lee en la notificación, sin abrirla.

    Por eso dice la respuesta (cuántas convienen) y lo que pide hacer algo; el
    resto está en la imagen.
    """
    c, m = alertas.corrida, alertas.mercado
    lineas = [f"🃏 <b>Corrida del {_fecha_corrida(c.ejecucion_id)}</b>"]
    if m.hay_datos:
        n = m.por_evaluacion.get(EVAL_CONVENIENTE, 0)
        if n:
            lineas.append(f"🟢 {n} carta{'s' if n != 1 else ''} a buen precio hoy")
        else:
            lineas.append("Ninguna carta a buen precio hoy")
    cambios = _resumen_cambios(alertas)
    if cambios:
        lineas.append(cambios)
    if alertas.tiendas_caidas:
        lineas.append("🚨 Tienda caída: " + ", ".join(html.escape(t) for t in alertas.tiendas_caidas))
    if alertas.dias_benchmark is not None and alertas.dias_benchmark > DIAS_BENCHMARK_VIEJO:
        lineas.append(
            f"📅 Card Kingdom tiene {alertas.dias_benchmark} días: renueva el pase desde <b>Actualizar</b>."
        )
    for e in alertas.whatsapp_por_exportar:
        lineas.append(f"💬 Exporta el chat de WhatsApp <b>{html.escape(e['grupo'])}</b> a un borrador de Gmail.")
    return _recortar_leyenda("\n".join(lineas))


def aviso_exportar(estado: dict) -> str:
    """La frase del recordatorio de un grupo: cuánto lleva y qué se pierde."""
    dias = estado["dias"]
    if estado["perdiendo"]:
        plazo = f"ya se están borrando mensajes (duran {DIAS_MENSAJES_TEMPORALES} días)"
    else:
        plazo = f"los mensajes se borran a los {DIAS_MENSAJES_TEMPORALES}"
    return (f"Exporta el chat de WhatsApp «{estado['grupo']}» a un borrador de Gmail: se importó hace "
            f"{dias:.0f} días y {plazo}.")


def botones_corrida(alertas: Alertas, url_movil: Optional[str] = None) -> List[Tuple[str, str]]:
    """(texto, url) de los botones: comprar las mejores de hoy y abrir el carrito.

    Primero las que cruzaron a conveniente hoy (son la noticia) y después las
    mejores por Dólar Efectivo; solo las que la tienda publica con enlace.
    """
    candidatas = [df for df in (alertas.nuevas_oportunidades, alertas.mercado.mejores) if not df.empty]
    botones: List[Tuple[str, str]] = []
    vistas = set()
    for _, fila in (pd.concat(candidatas, ignore_index=True) if candidatas else pd.DataFrame()).iterrows():
        url = fila.get('URL_Oferta')
        if fila['Carta'] in vistas or not (isinstance(url, str) and url.startswith("http")):
            continue
        vistas.add(fila['Carta'])
        botones.append((f"🛒 {_corto(fila['Carta'])} · {_clp(fila['Precio_Total_CLP'])}", url))
        if len(botones) == MAXIMO_BOTONES:
            break
    if url_movil:
        botones.append(("📱 Abrir el carrito", url_movil))
    return botones


def _corto(texto, largo: int = 28) -> str:
    """Un botón de Telegram corta el texto largo sin avisar; mejor cortarlo acá."""
    texto = str(texto)
    return texto if len(texto) <= largo else texto[: largo - 1].rstrip() + "…"


def _recortar_leyenda(leyenda: str) -> str:
    """La leyenda de una foto tiene su propio tope, más corto que el de un mensaje."""
    lineas = leyenda.split("\n")
    while len("\n".join(lineas)) > LARGO_MAXIMO_LEYENDA and len(lineas) > 1:
        lineas.pop()
    return "\n".join(lineas)


# --- Envío ------------------------------------------------------------------

def teclado(botones: List[Tuple[str, str]]) -> Optional[str]:
    """Los botones como `reply_markup` de Telegram: uno por fila, con su URL."""
    if not botones:
        return None
    return json.dumps({"inline_keyboard": [[{"text": texto, "url": url}] for texto, url in botones]})


def enviar_foto(
    config: ConfigTelegram, png: bytes, leyenda: str, botones: List[Tuple[str, str]], transporte=None,
) -> None:
    """Manda una imagen con su leyenda HTML y sus botones. Levanta si Telegram la rechaza."""
    datos = {"chat_id": config.chat_id, "caption": leyenda, "parse_mode": "HTML"}
    marcado = teclado(botones)
    if marcado:
        datos["reply_markup"] = marcado
    with httpx.Client(base_url=API_TELEGRAM, timeout=60, transport=transporte) as cliente:
        respuesta = cliente.post(
            f"/bot{config.bot_token}/sendPhoto", data=datos,
            files={"photo": ("corrida.png", png, "image/png")},
        )
    if respuesta.status_code != 200:
        raise RuntimeError(f"Telegram respondió {respuesta.status_code}: {respuesta.text[:200]}")


def enviar_telegram(config: ConfigTelegram, texto: str, transporte=None) -> None:
    """Manda un mensaje HTML al chat configurado. Levanta si Telegram lo rechaza.

    `transporte` existe para las pruebas (`httpx.MockTransport`); en producción
    es una sola petición síncrona al final de la corrida, no extracción.
    """
    with httpx.Client(base_url=API_TELEGRAM, timeout=20, transport=transporte) as cliente:
        respuesta = cliente.post(
            f"/bot{config.bot_token}/sendMessage",
            json={
                "chat_id": config.chat_id,
                "text": texto,
                "parse_mode": "HTML",
                "disable_web_page_preview": True,
            },
        )
    if respuesta.status_code != 200:
        raise RuntimeError(f"Telegram respondió {respuesta.status_code}: {respuesta.text[:200]}")


def url_app_movil() -> Optional[str]:
    """Dónde está publicada la foto para el móvil (`url=` de `cloudflare.env`), si se sabe."""
    from src.movil import leer_config as leer_config_movil

    config = leer_config_movil()
    return config.url if config else None


def mandar_alerta(
    config: ConfigTelegram, alertas: Alertas, url_movil: Optional[str] = None,
    dibujar: Optional[Callable[[Alertas], bytes]] = None, transporte=None,
) -> str:
    """Manda la alerta como imagen; si no se puede, como texto. Devuelve cómo salió.

    La imagen es lo que se quiere mandar, pero no puede costar la alerta: si
    dibujarla o mandarla falla, se manda el texto de siempre. Si también eso
    falla (sin red), el error se propaga.
    """
    if dibujar is None:
        # Import diferido: el módulo de imágenes importa este.
        from src.imagenes_telegram import dibujar_corrida, imagenes_de_cartas

        def dibujar(a: Alertas) -> bytes:
            return dibujar_corrida(a, imagenes_de_cartas(a.mercado.mejores))

    try:
        png = dibujar(alertas)
        enviar_foto(config, png, leyenda_corrida(alertas), botones_corrida(alertas, url_movil), transporte)
        return "imagen"
    except Exception as e:  # noqa: BLE001 — la alerta sale igual, como texto
        logger.error(f"No se pudo mandar la alerta como imagen; va como texto: {e}", exc_info=True)
    enviar_telegram(config, formatear_mensaje(alertas), transporte)
    return "texto"


def enviar_alertas_de_corrida(
    engine: Engine, ejecucion_id: str, config: Optional[ConfigTelegram] = None,
    solo_con_novedades: bool = False, url_movil: Optional[str] = None,
) -> Optional[Alertas]:
    """Arma y manda las alertas de una corrida. Devuelve las alertas enviadas, o
    None si no había configuración (o no había novedades y no se quería ruido).

    `url_movil` es la dirección de la foto recién publicada, para el botón del
    carrito; sin ella se usa la de `cloudflare.env`, si la dice.

    Es lo que llama el pipeline al cerrar. Los errores se propagan: quien lo
    llama decide si tumban algo (el pipeline no deja que tumben la corrida).
    """
    config = config or leer_config()
    if config is None:
        logger.info(f"Sin `{ARCHIVO_CONFIG.name}`: la corrida no manda alertas por Telegram.")
        return None

    alertas = construir_alertas(engine, ejecucion_id)
    if solo_con_novedades and not alertas.hay_novedades:
        logger.info("Sin novedades para avisar por Telegram.")
        return None

    como = mandar_alerta(config, alertas, url_movil or url_app_movil())
    logger.info(
        f"Alertas enviadas por Telegram ({como}): {len(alertas.nuevas_oportunidades)} oportunidad(es) "
        f"nueva(s), {len(alertas.bajas)} baja(s), {len(alertas.vuelven)} con oferta nueva, "
        f"{len(alertas.sin_oferta)} sin oferta, sobre {alertas.mercado.cartas_con_oferta} "
        "carta(s) con oferta hoy."
    )
    return alertas
