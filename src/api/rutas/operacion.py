"""
Operar el tracker: ¿están frescos los datos?, renovar el pase de Card Kingdom y
correr el pipeline, con su avance en vivo.

Es el flujo diario del usuario, en orden: mirar el carrito; si está viejo,
renovar el pase (si hace falta) y correr todas las tiendas activas. Por eso
`/api/estado` no solo informa: dice qué paso toca (`flujo`).

Los dos subprocesos se lanzan con los mismos ejecutores que usaba el dashboard
(`src/runner.py`): uno por proceso de Python, así que todas las pestañas del
navegador ven la misma corrida y el disparo es exclusivo (Reglas #6 y #8).
"""

import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from src.analytics import DIAS_BENCHMARK_VIEJO
from src.api.acceso import usuario_de
from src.api.cache import CacheDatos
from src.api.dependencias import obtener_cache
from src.api.rutas.whatsapp import estado_grupos
from src.api.serializar import valor_json
from src.cerrojo_sondeo import sondeo_vivo
from src.db import cerrar_corridas_cortadas, corrida_en_curso, listar_tiendas, listar_wishlist, normalizar_url
from src.extractors.cardkingdom import ARCHIVO_CLEARANCE, HORAS_VIDA_PASE, leer_pase
from src.programacion import LOG_CORRIDA_PROGRAMADA, NOMBRE_TAREA, estado_tarea
from src.progreso import ProgresoCorrida, analizar_log, marcar_pendientes
import src.runner as runner
from src.runner import (
    RAIZ_PROYECTO,
    HORAS_FRESCURA_CK,
    EstadoEjecucion,
    PipelineEnCurso,
    antiguedad_cache_ck,
    fecha_pricelist_cache,
    obtener_ejecutor,
    obtener_ejecutor_pase,
    obtener_ejecutor_sondeo,
    resumir_avance,
)
from src.utils.logger import get_logger

logger = get_logger(__name__)

router = APIRouter(prefix="/api", tags=["operacion"])

# A partir de cuántas horas los precios locales se consideran de ayer y la
# portada propone correr de nuevo. La corrida es diaria (Reglas #9).
HORAS_DATOS_VIEJOS = 20

# Tope de horas antes de avisar que una tienda quedó atrás (el dashboard viejo
# usaba el mismo número).
HORAS_TIENDA_ATRASADA = 48

LINEAS_LOG = 40

# Qué tiendas pidió la corrida que lanzó ESTA API: la selección vive acá y no
# en el navegador, para que otra pestaña dibuje el mismo tablero.
_seleccion: dict = {"nombres": None}

# Renovar el pase y correr suelen ir juntos. Si se pide, el servidor lanza la
# corrida apenas el asistente termina bien, aunque el navegador ya no esté.
_encadenada: dict = {"pendiente": False, "hilo": None, "cache": None}
# El hilo que espera al asistente y el sondeo del front pueden llegar juntos:
# sin candado, la corrida se intentaría lanzar dos veces.
_lock_encadenada = threading.Lock()

_cache_tarea: dict = {"momento": 0.0, "valor": None}
SEGUNDOS_CACHE_TAREA = 300


def _estado_tarea_cacheado():
    """El Programador de tareas se consulta por PowerShell (~1 s): 5 min de caché."""
    if time.monotonic() - _cache_tarea["momento"] > SEGUNDOS_CACHE_TAREA or _cache_tarea["valor"] is None:
        _cache_tarea["valor"] = estado_tarea()
        _cache_tarea["momento"] = time.monotonic()
    return _cache_tarea["valor"]


def _estado_pase() -> dict:
    pase = leer_pase()
    edad = pase.horas_desde_emision() if pase else None
    util = pase is not None and (edad is None or edad <= HORAS_VIDA_PASE)
    return {
        "existe": pase is not None,
        "archivo": ARCHIVO_CLEARANCE.name,
        "horas": edad,
        "util": util,
        "vida_horas": HORAS_VIDA_PASE,
    }


def _ejecucion_json(estado: EstadoEjecucion) -> dict:
    return {
        "corriendo": estado.corriendo,
        "hubo": estado.hubo_corrida,
        "inicio": valor_json(estado.inicio),
        "fin": valor_json(estado.fin),
        "duracion_s": estado.duracion_segundos,
        "codigo_salida": estado.codigo_salida,
        "cancelada": estado.cancelada,
        "exitosa": estado.exitosa,
        "fallida": estado.fallida,
    }


def calcular_frescura(df: pd.DataFrame) -> dict:
    """Cuándo se actualizó cada tienda, con Card Kingdom por la fecha de su pricelist."""
    if df.empty:
        return {"tiendas": [], "datos_horas": None, "benchmark_fecha": None, "benchmark_dias": None}

    ahora = pd.Timestamp.now(tz="UTC")
    ultima = df.groupby("Tienda")["Fecha_Registro"].max()
    es_ck = ultima.index.str.contains("cardkingdom")

    fechas_ck = df.loc[df["Tienda"].str.contains("cardkingdom"), "Benchmark_Fecha"].dropna()
    benchmark_fecha = pd.Timestamp(fechas_ck.iloc[0]).date() if not fechas_ck.empty else None
    benchmark_dias = (ahora.date() - benchmark_fecha).days if benchmark_fecha else None

    tiendas = []
    for tienda, fecha in ultima.items():
        es_benchmark = "cardkingdom" in tienda
        # Para CK la fecha que importa es la del pricelist con que se midió, no
        # la de la corrida (Reglas #1: con el pase vencido sigue con el caché).
        if es_benchmark and benchmark_fecha is not None:
            fecha = pd.Timestamp(benchmark_fecha, tz="UTC")
        horas = (ahora - fecha).total_seconds() / 3600
        tiendas.append({
            "tienda": tienda,
            "ultima": valor_json(fecha),
            "horas": horas,
            "benchmark": es_benchmark,
            "atrasada": horas > HORAS_TIENDA_ATRASADA,
        })

    locales = ultima[~es_ck]
    datos_horas = (ahora - locales.max()).total_seconds() / 3600 if not locales.empty else None
    return {
        "tiendas": sorted(tiendas, key=lambda t: t["tienda"]),
        "datos_horas": datos_horas,
        "benchmark_fecha": valor_json(benchmark_fecha),
        "benchmark_dias": benchmark_dias,
    }


def promociones_vigentes(df: pd.DataFrame) -> List[dict]:
    """Tiendas con descuento vigente: el precio de la etiqueta no lo muestra (Reglas #7)."""
    promociones = []
    if not df.empty and "Descuento_Pct" in df.columns:
        con_promo = df.loc[df["Descuento_Pct"].fillna(0) > 0, ["Tienda", "Descuento_Pct", "Descuento_Nota"]]
        for _, fila in con_promo.drop_duplicates("Tienda").iterrows():
            promociones.append({
                "tienda": fila["Tienda"], "pct": valor_json(fila["Descuento_Pct"]),
                "nota": valor_json(fila["Descuento_Nota"]),
            })
    return promociones


def _corrida_externa(cache: CacheDatos) -> Optional[dict]:
    """Una corrida viva que no lanzó esta API: la programada u otra consola."""
    if obtener_ejecutor().esta_corriendo():
        return None
    with cache.sesiones() as sesion:
        viva = corrida_en_curso(sesion)
        if viva is None:
            return None
        return {"ejecucion_id": viva.ejecucion_id, "inicio": valor_json(viva.inicio_utc), "modo": viva.modo}


@router.get("/estado")
def estado(request: Request, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """Todo lo que la portada necesita para decir si los datos sirven y qué hacer. A un amigo no se
    le propone correr ni renovar el pase (es del administrador) y no ve los grupos de WhatsApp."""
    datos = _estado(cache)
    if usuario_de(request).admin:
        return datos
    # Lista blanca: un campo nuevo de la operación no le llega a un amigo sin decidirlo acá.
    return {
        **{c: datos[c] for c in CAMPOS_ESTADO_DE_AMIGO},
        "flujo": {"pase": "ok", "corrida": "ok"},
        "corrida": {"corriendo": False}, "corrida_externa": None, "renovacion": {"corriendo": False},
        "whatsapp": [],
    }


# Lo que la portada de un amigo usa: la frescura de los precios, la tasa y las promociones.
CAMPOS_ESTADO_DE_AMIGO = ("ahora", "tasa", "frescura", "benchmark_viejo", "dias_benchmark_viejo", "datos_viejos",
                          "horas_datos_viejos", "promociones")


def _estado(cache: CacheDatos) -> dict:
    _revisar_encadenada()
    df = cache.snapshot()
    frescura = calcular_frescura(df)
    pase = _estado_pase()
    horas_cache = antiguedad_cache_ck()
    corrida = obtener_ejecutor().estado()
    renovacion = obtener_ejecutor_pase().estado()
    externa = _corrida_externa(cache)

    promociones = promociones_vigentes(df)

    cache_desactualizada = horas_cache is None or horas_cache > HORAS_FRESCURA_CK
    benchmark_viejo = frescura["benchmark_dias"] is not None and frescura["benchmark_dias"] > DIAS_BENCHMARK_VIEJO
    datos_viejos = frescura["datos_horas"] is None or frescura["datos_horas"] > HORAS_DATOS_VIEJOS

    # El flujo diario, paso a paso. El pase solo hace falta si el pricelist en
    # caché pasó las 12 h: con un caché fresco la corrida no lo usa.
    if renovacion.corriendo:
        paso_pase = "renovando"
    elif cache_desactualizada and not pase["util"]:
        paso_pase = "renovar"
    else:
        paso_pase = "ok"
    if corrida.corriendo or externa is not None:
        paso_corrida = "en_curso"
    elif datos_viejos or benchmark_viejo or cache_desactualizada:
        paso_corrida = "recomendada"
    else:
        paso_corrida = "ok"

    tarea = _estado_tarea_cacheado()
    return {
        "ahora": datetime.now(timezone.utc).isoformat(),
        "tasa": cache.tasa(),
        # Sin cartas activas o sin tasa, el pipeline aborta: se avisa antes de lanzarlo.
        "cartas_activas": _cartas_activas(cache),
        "frescura": frescura,
        "benchmark_viejo": benchmark_viejo,
        "dias_benchmark_viejo": DIAS_BENCHMARK_VIEJO,
        "datos_viejos": datos_viejos,
        "horas_datos_viejos": HORAS_DATOS_VIEJOS,
        "cache_ck": {
            "horas": horas_cache,
            "fecha_pricelist": valor_json(fecha_pricelist_cache()),
            "desactualizada": cache_desactualizada,
            "horas_frescura": HORAS_FRESCURA_CK,
        },
        "pase": pase,
        "corrida": _ejecucion_json(corrida),
        "corrida_externa": externa,
        "renovacion": _ejecucion_json(renovacion),
        "encadenada": {"pendiente": _encadenada["pendiente"]},
        "promociones": promociones,
        "tarea": {
            "nombre": NOMBRE_TAREA,
            "existe": tarea.existe,
            "estado": tarea.estado,
            "hora": tarea.hora,
            "proxima": valor_json(tarea.proxima),
            "ultima": valor_json(tarea.ultima),
            "ultima_fallo": tarea.ultima_fallo,
            "ultimo_resultado": tarea.ultimo_resultado,
        },
        "flujo": {"pase": paso_pase, "corrida": paso_corrida},
        # Los grupos de WhatsApp que toca exportar antes de que sus mensajes se borren.
        "whatsapp": [g for g in estado_grupos(cache) if g["exportar"]],
    }


def _cartas_activas(cache: CacheDatos) -> int:
    def _contar() -> int:
        with cache.sesiones() as sesion:
            return len(listar_wishlist(sesion, solo_activas=True))
    return cache.obtener("cartas_activas", _contar)


# --- Tiendas ----------------------------------------------------------------

def _tiendas(cache: CacheDatos) -> List[dict]:
    with cache.sesiones() as sesion:
        return [
            {"nombre": t.nombre, "url": normalizar_url(t.url_base), "activa": bool(t.activa)}
            for t in listar_tiendas(sesion)
        ]


@router.get("/tiendas")
def tiendas(cache: CacheDatos = Depends(obtener_cache)) -> List[dict]:
    return _tiendas(cache)


# --- Corrida ----------------------------------------------------------------

class PedidoCorrida(BaseModel):
    # Nombres de `dim_tiendas`. None = todas las activas, como `uv run main.py`.
    tiendas: Optional[List[str]] = None


def _lanzar_corrida(cache: CacheDatos, nombres: Optional[List[str]]) -> None:
    activas = [t for t in _tiendas(cache) if t["activa"]]
    if not activas:
        raise HTTPException(409, "Todas las tiendas están desactivadas: no hay nada que consultar.")
    if nombres is not None:
        desconocidas = set(nombres) - {t["nombre"] for t in activas}
        if desconocidas:
            raise HTTPException(422, f"Tiendas desconocidas o inactivas: {', '.join(sorted(desconocidas))}")
        if not nombres:
            raise HTTPException(422, "Elige al menos una tienda.")
    acotada = nombres is not None and len(set(nombres)) < len(activas)
    urls = [t["url"] for t in activas if t["nombre"] in set(nombres)] if acotada else None
    try:
        obtener_ejecutor().iniciar(tiendas=urls)
    except PipelineEnCurso as e:
        raise HTTPException(409, str(e))
    _seleccion["nombres"] = [t["nombre"] for t in activas if not acotada or t["nombre"] in set(nombres)]


@router.post("/corridas", status_code=202)
def iniciar_corrida(pedido: PedidoCorrida, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    if obtener_ejecutor_pase().esta_corriendo():
        # El extractor de CK lee el pase al arrancar: lanzarla ahora usaría el viejo.
        raise HTTPException(409, "Se está renovando el pase de Card Kingdom: espera a que termine.")
    if _corrida_externa(cache) is not None:
        raise HTTPException(409, "Ya hay una corrida en curso (programada o de otra consola).")
    if obtener_ejecutor_sondeo().esta_corriendo() or sondeo_vivo() is not None:
        # No se pisan datos, pero sería el doble de carga sobre las mismas tiendas
        # (Arquitectura #5), y los límites de Jumpseller y Shopify son de la
        # plataforma. `sondeo_vivo` ve también un sondeo lanzado por consola.
        raise HTTPException(409, "Hay un sondeo de un set en curso: espera a que termine o cancélalo.")
    _lanzar_corrida(cache, pedido.tiendas)
    return avance_corrida(cache)


@router.get("/corridas/actual")
def avance_corrida(cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """Avance por tienda, leído del log de la corrida (el contrato de `src/progreso.py`).

    Si la corrida viva no es de esta API sino la programada, se lee su log:
    el formato de las líneas es el mismo.
    """
    _revisar_encadenada()
    ejecutor = obtener_ejecutor()
    estado_corrida = ejecutor.estado()
    externa = _corrida_externa(cache)

    if externa is not None:
        lineas = _leer_lineas(_log_de_corrida_externa())
        nombres = [t["nombre"] for t in _tiendas(cache) if t["activa"]]
        origen = "externa"
    else:
        lineas = ejecutor.leer_log()
        nombres = _seleccion["nombres"] or [t["nombre"] for t in _tiendas(cache) if t["activa"]]
        origen = "interfaz" if estado_corrida.hubo_corrida else None

    progreso = analizar_log(lineas)
    if estado_corrida.corriendo or externa is not None:
        progreso = marcar_pendientes(progreso, nombres)

    return {
        **_ejecucion_json(estado_corrida),
        "corriendo": estado_corrida.corriendo or externa is not None,
        "origen": origen,
        "externa": externa,
        **tablero_json(progreso),
        "avance": resumir_avance(lineas),
        "log": lineas[-LINEAS_LOG:],
        "lineas_log": len(lineas),
    }


def tablero_json(progreso: ProgresoCorrida) -> dict:
    """El tablero por tienda, igual para la corrida y para el sondeo de un set."""
    return {
        "tiendas": [
            {
                "nombre": t.nombre, "estado": t.estado, "buscadas": t.buscadas, "total": t.total,
                "fraccion": t.fraccion, "cartas_con_stock": t.cartas_con_stock,
                "ofertas": t.ofertas, "bloqueos": t.bloqueos, "ultima_carta": t.ultima_carta,
            }
            for t in sorted(progreso.tiendas.values(), key=lambda t: t.nombre)
        ],
        "resumen": {
            "terminadas": progreso.terminadas,
            "total": len(progreso.tiendas),
            "cartas_con_stock": progreso.cartas_con_stock,
            "ofertas": progreso.ofertas,
        },
    }


def _log_de_corrida_externa():
    """El log que está escribiendo la corrida viva que esta API no lanzó.

    Suele ser la programada, pero también puede ser una que lanzó esta misma
    API antes de reiniciarse (sigue viva: es otro proceso) y que escribe en el
    log de la interfaz. Manda el que se modificó más recientemente.
    """
    candidatos = [r for r in (LOG_CORRIDA_PROGRAMADA, runner.LOG_ULTIMA_EJECUCION) if r.exists()]
    if not candidatos:
        return LOG_CORRIDA_PROGRAMADA
    return max(candidatos, key=lambda r: r.stat().st_mtime)


def _leer_lineas(ruta) -> List[str]:
    try:
        texto = ruta.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    return [linea for linea in texto.splitlines() if linea.strip()]


@router.get("/corridas/actual/registro", response_class=PlainTextResponse)
def registro_completo(cache: CacheDatos = Depends(obtener_cache)) -> PlainTextResponse:
    """Todas las líneas de la corrida, para descargar (el avance trae solo las últimas)."""
    externa = _corrida_externa(cache) is not None
    lineas = _leer_lineas(_log_de_corrida_externa()) if externa else obtener_ejecutor().leer_log()
    return PlainTextResponse(
        "\n".join(lineas),
        headers={"Content-Disposition": 'attachment; filename="registro_corrida.log"'},
    )


@router.delete("/corridas/actual")
def cancelar_corrida(cache: CacheDatos = Depends(obtener_cache)) -> dict:
    ejecutor = obtener_ejecutor()
    if not ejecutor.cancelar():
        raise HTTPException(409, "No hay una corrida lanzada desde la interfaz que cancelar.")
    # El proceso murió sin cerrar su corrida (Windows no deja correr el
    # `finally`): sin esto queda `en_curso` y se ve como una corrida ajena viva.
    inicio = ejecutor.estado().inicio
    if inicio is not None:
        with cache.sesiones() as sesion:
            cerrar_corridas_cortadas(sesion, inicio)
        cache.invalidar()
    return avance_corrida(cache)


# --- Pase de Card Kingdom ---------------------------------------------------

class PedidoRenovacion(BaseModel):
    # Lanzar la corrida de todas las tiendas activas apenas el pase quede bien.
    luego_correr: bool = False


def _revisar_encadenada() -> None:
    """Lanza la corrida encadenada si la renovación ya terminó bien.

    Lo hace también el hilo de `_esperar_y_correr`; esto cubre el caso de que el
    servidor se haya reiniciado entre medio y el hilo ya no exista.
    """
    with _lock_encadenada:
        if not _encadenada["pendiente"] or obtener_ejecutor_pase().esta_corriendo():
            return
        _encadenada["pendiente"] = False
    estado_pase = obtener_ejecutor_pase().estado()
    if not estado_pase.exitosa:
        logger.info("La renovación del pase no terminó bien: la corrida encadenada no se lanza.")
        return
    cache = _encadenada.get("cache")
    if cache is None:
        return
    try:
        _lanzar_corrida(cache, None)
        logger.info("Corrida de todas las tiendas lanzada tras renovar el pase.")
    except HTTPException as e:
        logger.warning(f"No se pudo lanzar la corrida encadenada: {e.detail}")


def _esperar_y_correr() -> None:
    while obtener_ejecutor_pase().esta_corriendo():
        time.sleep(2)
    _revisar_encadenada()


@router.post("/pase/renovacion", status_code=202)
def renovar_pase(pedido: PedidoRenovacion, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """Abre Chrome en el equipo del servidor para mintear el pase (Reglas #1).

    Sigue siendo semiasistido: el clic es la garantía de que hay alguien
    mirando la pantalla, que era el motivo de no encadenarlo a la corrida
    programada.
    """
    if obtener_ejecutor().esta_corriendo():
        raise HTTPException(409, "Hay una corrida en marcha: el pase nuevo no le serviría hasta la próxima.")
    try:
        obtener_ejecutor_pase().iniciar()
    except PipelineEnCurso as e:
        raise HTTPException(409, str(e))
    _encadenada["pendiente"] = pedido.luego_correr
    _encadenada["cache"] = cache
    if pedido.luego_correr:
        hilo = threading.Thread(target=_esperar_y_correr, name="pase-luego-corrida", daemon=True)
        _encadenada["hilo"] = hilo
        hilo.start()
    return estado_renovacion()


@router.get("/pase/renovacion")
def estado_renovacion() -> dict:
    ejecutor = obtener_ejecutor_pase()
    return {
        **_ejecucion_json(ejecutor.estado()),
        "luego_correr": _encadenada["pendiente"],
        "log": ejecutor.leer_log(ultimas_lineas=12),
        "pase": _estado_pase(),
    }


@router.delete("/pase/renovacion")
def cancelar_renovacion() -> dict:
    _encadenada["pendiente"] = False
    if not obtener_ejecutor_pase().cancelar():
        raise HTTPException(409, "No hay una renovación en curso.")
    return estado_renovacion()


# --- Reporte del día ----------------------------------------------------------
# El mismo Markdown que deja cada corrida (`reporte_oportunidades.py`): se puede
# regenerar a mano, por ejemplo después de cambiar la tasa o una comisión.

def _reporte_de_hoy() -> Path:
    return RAIZ_PROYECTO / "reportes" / f"oportunidades_{datetime.now():%Y-%m-%d}.md"


@router.get("/reporte")
def reporte(cache: CacheDatos = Depends(obtener_cache)) -> dict:
    ruta = _reporte_de_hoy()
    return {"existe": ruta.exists(), "archivo": ruta.name}


@router.post("/reporte", status_code=201)
def generar(cache: CacheDatos = Depends(obtener_cache)) -> dict:
    import reporte_oportunidades

    ruta = reporte_oportunidades.generar_reporte(engine=cache.engine, output_dir=str(RAIZ_PROYECTO / "reportes"))
    if ruta is None:
        raise HTTPException(409, "No hay datos suficientes todavía para generar el reporte.")
    return {"existe": True, "archivo": Path(ruta).name}


@router.get("/reporte/descarga", response_class=PlainTextResponse)
def descargar_reporte() -> PlainTextResponse:
    ruta = _reporte_de_hoy()
    if not ruta.exists():
        raise HTTPException(404, "Todavía no hay reporte de hoy: genéralo primero.")
    return PlainTextResponse(
        ruta.read_text(encoding="utf-8"), media_type="text/markdown",
        headers={"Content-Disposition": f'attachment; filename="{ruta.name}"'},
    )
