"""
Buscar una carta suelta en todas las tiendas, sin la wishlist (`src/busqueda.py`).

La búsqueda tiene dos partes de costo muy distinto, y la API las separa igual
que hacía el dashboard viejo:

* **extraer** sale a las tiendas (10-60 s). Corre en un hilo propio —
  `extraer` abre su propio `asyncio.run`— y el resultado crudo queda guardado
  en memoria bajo un id;
* **medir** es local y rápida: se rehace en cada consulta, así que un
  veredicto («es esta» / «no es esta») o mover la canasta se ve al instante
  sin volver a las tiendas.

No escribe precios en la base ni toma el cerrojo de corridas: convive con una
corrida en curso. Lo único que escribe son los veredictos del usuario.
"""

import json
import threading
import uuid
from collections import OrderedDict
from datetime import date, datetime, timezone
from typing import Dict, List, Optional

import pandas as pd
import requests
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

import src.busqueda as busqueda_puntual
from src.analytics import (
    CANASTA_CARTAS,
    DIAS_BENCHMARK_VIEJO,
    MOTIVO_IMPRESION,
    MOTIVO_RECHAZADA,
    MOTIVO_SIN_EDICION,
    TOLERANCIA_PREFERENCIA,
)
from src.api.acceso import usuario_de
from src.api.cache import CacheDatos
from src.api.dependencias import obtener_cache
from src.api.rutas.mercado import CODIGO_EVALUACION, _tasa_o_409
from src.api.serializar import registros, valor_json
from src.db import guardar_veredicto, listar_busquedas, listar_tiendas, normalizar_url, obtener_busqueda
from src.utils.logger import get_logger

logger = get_logger(__name__)

router = APIRouter(prefix="/api", tags=["busqueda"])

# Las búsquedas viven en memoria: es una consulta de paso, no un registro.
MAXIMO_GUARDADAS = 20

# Una búsqueda a la vez, como el bot de Telegram: dos en paralelo duplican la
# carga sobre las mismas tiendas (Arquitectura #5).
_lock_extraccion = threading.Lock()
_guardadas: "OrderedDict[str, dict]" = OrderedDict()
_lock_guardadas = threading.Lock()

# Cómo se explica cada situación de una oferta. Código estable para el front.
SITUACIONES = {
    busqueda_puntual.MOTIVO_SIN_NUMERO: "sin_confirmar",
    busqueda_puntual.MOTIVO_NO_ES_SEGUN_TU: "no_es_segun_tu",
    MOTIVO_IMPRESION: "otra_impresion",
    MOTIVO_SIN_EDICION: "sin_edicion",
    MOTIVO_RECHAZADA: "rechazada",
}

COLUMNAS_OFERTA = {
    "Tienda": "tienda",
    "Edicion": "edicion",
    "Idioma": "idioma",
    "Estado": "estado",
    "Acabado": "acabado",
    "Precio_CLP": "precio",
    "Precio_Total_CLP": "precio_total",
    "CK_USD": "ck_usd",
    "Dolar_Efectivo": "dolar_efectivo",
    "Evaluacion": "evaluacion",
    "Stock": "stock",
    "URL_Oferta": "url",
    "Clave": "clave",
    "Titulo": "titulo",
    "Situacion": "situacion",
    "Veredicto": "veredicto",
}


class PedidoBusqueda(BaseModel):
    nombre: str = Field(min_length=1, max_length=200)
    # Nombres de `dim_tiendas`. None = todas las activas.
    tiendas: Optional[List[str]] = None


def _carta_json(carta) -> dict:
    impresion = carta.impresion
    return {
        "nombre": carta.nombre,
        "consultas": carta.consultas,
        "impresion": None if impresion is None else {
            "set_code": impresion.set_code,
            "set_nombre": impresion.set_nombre,
            "numero": impresion.numero,
            "nombre_alterno": impresion.nombre_alterno,
        },
    }


def _extraer_en_hilo(id_busqueda: str, carta, urls: List[str], tasa: float, cache: CacheDatos) -> None:
    guardada = _guardadas[id_busqueda]
    extraccion, error = None, None
    try:
        with _lock_extraccion:
            extraccion = busqueda_puntual.extraer(carta, urls, tasa)
    except Exception as e:  # Una búsqueda que revienta se informa, no tumba el servidor.
        logger.error(f"La búsqueda de '{carta.nombre}' falló: {e}", exc_info=True)
        error = f"{type(e).__name__}: {e}"
    guardada["fin"] = datetime.now(timezone.utc)
    # Primero al historial y recién después "lista": quien vea la búsqueda
    # terminada tiene que encontrarla también en el historial.
    _al_historial(id_busqueda, {**guardada, "extraccion": extraccion, "error": error}, cache)
    guardada["error"], guardada["extraccion"] = error, extraccion


def _al_historial(id_busqueda: str, guardada: dict, cache: CacheDatos) -> None:
    """Deja la búsqueda en `fact_busqueda`. Si falla, la búsqueda igual sirve."""
    try:
        resultado = None
        if guardada["extraccion"] is not None:
            resultado = busqueda_puntual.medir(guardada["carta"], guardada["extraccion"], guardada["tasa"], cache.engine)
        with cache.sesiones() as sesion:
            busqueda_puntual.registrar_busqueda(
                sesion, id_busqueda, guardada["origen"], guardada["pedido"], guardada["carta"],
                guardada["tasa"], guardada["tiendas"], guardada["inicio"],
                extraccion=guardada["extraccion"], resultado=resultado, error=guardada["error"],
            )
    except Exception as e:
        logger.error(f"No se pudo guardar la búsqueda {id_busqueda} en el historial: {e}", exc_info=True)


@router.post("/busquedas", status_code=202)
def iniciar_busqueda(pedido: PedidoBusqueda, request: Request, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    tasa = _tasa_o_409(cache)
    if not usuario_de(request).admin:
        # Cada búsqueda recorre todas las tiendas desde este PC: un amigo no las encola (Arquitectura #5).
        with _lock_guardadas:
            en_curso = any(g["fin"] is None and g["error"] is None for g in _guardadas.values())
        if en_curso:
            raise HTTPException(409, "Hay una búsqueda en curso: espera a que termine (tarda un par de minutos).")
    with cache.sesiones() as sesion:
        activas = {t.nombre: normalizar_url(t.url_base) for t in listar_tiendas(sesion, solo_activas=True)}
    elegidas = list(activas) if pedido.tiendas is None else pedido.tiendas
    desconocidas = set(elegidas) - set(activas)
    if desconocidas:
        raise HTTPException(422, f"Tiendas desconocidas o inactivas: {', '.join(sorted(desconocidas))}")
    if not elegidas:
        raise HTTPException(422, "Elige al menos una tienda.")

    try:
        carta = busqueda_puntual.resolver_carta(pedido.nombre.strip())
    except busqueda_puntual.CartaNoEncontrada as e:
        raise HTTPException(404, str(e))
    except requests.RequestException as e:
        raise HTTPException(502, f"No se pudo consultar Scryfall: {e}")

    id_busqueda = uuid.uuid4().hex[:12]
    with _lock_guardadas:
        _guardadas[id_busqueda] = {
            "carta": carta, "tasa": tasa, "tiendas": len(elegidas), "extraccion": None, "error": None,
            "inicio": datetime.now(timezone.utc), "fin": None, "origen": "web", "pedido": pedido.nombre.strip(),
        }
        while len(_guardadas) > MAXIMO_GUARDADAS:
            _guardadas.popitem(last=False)
    threading.Thread(
        target=_extraer_en_hilo, args=(id_busqueda, carta, [activas[t] for t in elegidas], tasa, cache),
        name=f"busqueda-{id_busqueda}", daemon=True,
    ).start()
    return {"id": id_busqueda, "carta": _carta_json(carta), "tiendas": len(elegidas)}


def _situacion(fila: pd.Series) -> str:
    if fila.get("Elegible"):
        return "confirmada" if fila.get("Veredicto") is True else "compite"
    return SITUACIONES.get(fila.get("Motivo_Descarte"), "descartada")


def _guardada_o_404(id_busqueda: str, cache: CacheDatos) -> dict:
    """La búsqueda en memoria o, si ya no está (otro día, servidor reiniciado), del historial."""
    with _lock_guardadas:
        guardada = _guardadas.get(id_busqueda)
    if guardada is not None:
        return guardada
    with cache.sesiones() as sesion:
        fila = obtener_busqueda(sesion, id_busqueda)
        if fila is None:
            raise HTTPException(404, "Esa búsqueda no existe: vuelve a buscar la carta.")
        carta, extraccion = busqueda_puntual.restaurar_busqueda(fila)
        guardada = {
            "carta": carta, "tasa": fila.tasa_usd_clp, "tiendas": fila.tiendas, "extraccion": extraccion,
            "error": fila.error if extraccion is None else None, "inicio": _con_zona(fila.creada_utc),
            "fin": _con_zona(fila.terminada_utc), "origen": fila.origen, "pedido": fila.pedido,
        }
    with _lock_guardadas:
        _guardadas[id_busqueda] = guardada
        while len(_guardadas) > MAXIMO_GUARDADAS:
            _guardadas.popitem(last=False)
    return guardada


def _con_zona(marca: Optional[datetime]) -> Optional[datetime]:
    """SQLite devuelve la marca sin zona aunque se haya guardado en UTC."""
    if marca is not None and marca.tzinfo is None:
        return marca.replace(tzinfo=timezone.utc)
    return marca


def _resumen_historial(fila) -> dict:
    return {
        "id": fila.id,
        "creada": valor_json(_con_zona(fila.creada_utc)),
        "origen": fila.origen,
        "pedido": fila.pedido,
        "carta": fila.carta_nombre,
        "set_code": fila.set_code,
        "numero": fila.numero,
        "nombre_alterno": (json.loads(fila.carta_json).get("impresion") or {}).get("nombre_alterno"),
        "estado": fila.estado,
        "tiendas": fila.tiendas,
        "mejor_tienda": fila.mejor_tienda,
        "mejor_precio_total": fila.mejor_precio_total,
        "mejor_dolar_efectivo": fila.mejor_dolar_efectivo,
        "ofertas": fila.ofertas,
    }


@router.get("/busquedas/historial")
def historial(
    carta: Optional[str] = None,
    set_code: Optional[str] = None,
    numero: Optional[str] = None,
    misma_impresion: bool = False,
    limite: int = Query(50, ge=1, le=500),
    cache: CacheDatos = Depends(obtener_cache),
) -> List[dict]:
    """Las búsquedas guardadas, la más reciente primero.

    Con `misma_impresion` solo las de esa carta e impresión pedida: son las
    que tiene sentido comparar entre sí.
    """
    with cache.sesiones() as sesion:
        filas = listar_busquedas(
            sesion, limite=limite, carta_nombre=carta, set_code=set_code, numero=numero,
            misma_impresion=misma_impresion,
        )
        return [_resumen_historial(f) for f in filas]


# Lo que identifica a una oferta entre dos búsquedas: la publicación (`Clave`,
# la URL sin query o el título) y la variante idioma/estado/acabado.
LLAVE_OFERTA = ["Tienda", "Clave", "Idioma", "Estado", "Acabado"]


def _medidas(guardada: dict, canasta: int, tolerancia: float, cache: CacheDatos):
    if guardada["extraccion"] is None:
        raise HTTPException(409, "Una de las dos búsquedas falló: no hay ofertas que comparar.")
    resultado = busqueda_puntual.medir(
        guardada["carta"], guardada["extraccion"], guardada["tasa"], cache.engine, canasta=canasta, tolerancia=tolerancia,
    )
    ofertas = resultado.ofertas
    if not ofertas.empty:
        ofertas = ofertas[~ofertas["Tienda"].str.contains("cardkingdom", case=False)]
        ofertas = ofertas[ofertas["Elegible"].astype(bool)]
        # La misma publicación puede aparecer dos veces (dos consultas): la más barata.
        ofertas = ofertas.sort_values("Precio_Total_CLP").drop_duplicates(LLAVE_OFERTA)
    return resultado, ofertas


def _mejor_json(resultado) -> Optional[dict]:
    m = resultado.mejor
    if m is None:
        return None
    return {
        "tienda": m.get("Tienda"), "precio_total": valor_json(m.get("Precio_Total_CLP")),
        "dolar_efectivo": valor_json(m.get("Dolar_Efectivo")), "idioma": m.get("Idioma"), "estado": m.get("Estado"),
        "acabado": m.get("Acabado"), "evaluacion": CODIGO_EVALUACION.get(m.get("Evaluación")),
    }


@router.get("/busquedas/{antes}/comparar/{despues}")
def comparar(
    antes: str,
    despues: str,
    canasta: int = Query(CANASTA_CARTAS, ge=1, le=50),
    tolerancia: float = Query(TOLERANCIA_PREFERENCIA, ge=0, le=1),
    cache: CacheDatos = Depends(obtener_cache),
) -> dict:
    """Las ofertas que compiten en dos búsquedas, una al lado de la otra.

    Las dos se miden **con la configuración de hoy** (veredictos, comisión,
    entrega, canasta), así que la diferencia es del mercado y no de la vara.
    """
    vieja, nueva = _guardada_o_404(antes, cache), _guardada_o_404(despues, cache)
    if (vieja["carta"].nombre, vieja["carta"].impresion) != (nueva["carta"].nombre, nueva["carta"].impresion):
        raise HTTPException(422, "Solo se comparan búsquedas de la misma carta e impresión.")
    resultado_viejo, ofertas_viejas = _medidas(vieja, canasta, tolerancia, cache)
    resultado_nuevo, ofertas_nuevas = _medidas(nueva, canasta, tolerancia, cache)

    columnas = LLAVE_OFERTA + ["Edicion", "Precio_Total_CLP", "URL_Oferta", "Titulo"]
    izquierda = ofertas_viejas[columnas] if not ofertas_viejas.empty else pd.DataFrame(columns=columnas)
    derecha = ofertas_nuevas[columnas] if not ofertas_nuevas.empty else pd.DataFrame(columns=columnas)
    unidas = izquierda.merge(derecha, on=LLAVE_OFERTA, how="outer", suffixes=("_antes", "_ahora"))

    filas = []
    for _, f in unidas.iterrows():
        precio_antes, precio_ahora = valor_json(f["Precio_Total_CLP_antes"]), valor_json(f["Precio_Total_CLP_ahora"])
        if precio_antes is None:
            cambio, variacion = "nueva", None
        elif precio_ahora is None:
            cambio, variacion = "ya_no_esta", None
        else:
            variacion = (precio_ahora - precio_antes) / precio_antes if precio_antes else None
            cambio = "igual" if abs(variacion or 0) < 0.005 else ("baja" if precio_ahora < precio_antes else "alza")
        filas.append({
            "tienda": f["Tienda"], "idioma": f["Idioma"], "estado": f["Estado"], "acabado": f["Acabado"],
            "edicion": valor_json(f["Edicion_ahora"]) or valor_json(f["Edicion_antes"]),
            "titulo": valor_json(f["Titulo_ahora"]) or valor_json(f["Titulo_antes"]),
            "url": valor_json(f["URL_Oferta_ahora"]) or valor_json(f["URL_Oferta_antes"]),
            "precio_antes": precio_antes, "precio_ahora": precio_ahora, "variacion": variacion, "cambio": cambio,
        })
    orden = {"baja": 0, "nueva": 1, "alza": 2, "ya_no_esta": 3, "igual": 4}
    filas.sort(key=lambda f: (orden[f["cambio"]], f["precio_ahora"] or f["precio_antes"] or 0))
    return {
        "antes": {"id": antes, "fecha": valor_json(vieja["inicio"]), "mejor": _mejor_json(resultado_viejo)},
        "ahora": {"id": despues, "fecha": valor_json(nueva["inicio"]), "mejor": _mejor_json(resultado_nuevo)},
        "ofertas": filas,
    }


@router.get("/busquedas/{id_busqueda}")
def resultado_busqueda(
    id_busqueda: str,
    canasta: int = Query(CANASTA_CARTAS, ge=1, le=50),
    tolerancia: float = Query(TOLERANCIA_PREFERENCIA, ge=0, le=1),
    cache: CacheDatos = Depends(obtener_cache),
) -> dict:
    guardada = _guardada_o_404(id_busqueda, cache)
    carta = guardada["carta"]
    base = {
        "id": id_busqueda,
        "carta": _carta_json(carta),
        "tiendas": guardada["tiendas"],
        "inicio": valor_json(guardada["inicio"]),
        "error": guardada["error"],
        "origen": guardada.get("origen"),
        "pedido": guardada.get("pedido"),
        "tasa": guardada["tasa"],
    }
    if guardada["error"] is not None:
        return {**base, "estado": "fallida"}
    if guardada["extraccion"] is None:
        return {**base, "estado": "buscando"}

    resultado = busqueda_puntual.medir(
        carta, guardada["extraccion"], guardada["tasa"], cache.engine, canasta=canasta, tolerancia=tolerancia,
    )
    ofertas = resultado.ofertas
    if not ofertas.empty:
        ofertas = ofertas.assign(
            Evaluacion=ofertas["Evaluación"].map(CODIGO_EVALUACION) if "Evaluación" in ofertas.columns else None,
            Situacion=ofertas.apply(_situacion, axis=1),
        )
    es_ck = ofertas["Tienda"].str.contains("cardkingdom", case=False) if not ofertas.empty else pd.Series(dtype=bool)
    locales = ofertas[~es_ck] if not ofertas.empty else ofertas
    referencia = (
        ofertas[es_ck & ofertas["Elegible"].astype(bool)].sort_values("Precio_CLP").drop_duplicates(["Acabado", "Estado"])
        if not ofertas.empty else ofertas
    )

    mejor = None
    if resultado.mejor is not None:
        m = resultado.mejor
        mejor = {
            "tienda": m.get("Tienda"), "precio_total": valor_json(m.get("Precio_Total_CLP")),
            "precio": valor_json(m.get("Precio_CLP")), "idioma": m.get("Idioma"), "estado": m.get("Estado"),
            "acabado": m.get("Acabado"), "edicion": valor_json(m.get("Edicion")),
            "dolar_efectivo": valor_json(m.get("Dolar_Efectivo")), "ck_usd": valor_json(m.get("CK_USD")),
            "evaluacion": CODIGO_EVALUACION.get(m.get("Evaluación")), "url": valor_json(m.get("URL_Oferta")),
        }
    benchmark = resultado.benchmark_fecha
    return {
        **base,
        "estado": "lista",
        "fin": valor_json(guardada["fin"]),
        "mejor": mejor,
        "ofertas": registros(locales, COLUMNAS_OFERTA),
        "referencia": [
            {"acabado": f["Acabado"], "estado": f["Estado"], "usd": f["Precio_CLP"] / guardada["tasa"],
             "precio": valor_json(f["Precio_CLP"]), "stock": valor_json(f.get("Stock")), "url": valor_json(f.get("URL_Oferta"))}
            for _, f in referencia.sort_values(["Acabado", "Estado"]).iterrows()
        ] if not referencia.empty else [],
        "errores": resultado.errores,
        "benchmark_fecha": valor_json(benchmark),
        "benchmark_viejo": benchmark is not None and (date.today() - benchmark).days > DIAS_BENCHMARK_VIEJO,
        "descartadas_idioma_estado": resultado.descartadas_idioma_estado,
        "editable": carta.impresion is not None,
    }


class Veredicto(BaseModel):
    tienda: str
    clave: str
    titulo: Optional[str] = None
    # True = es esta impresión, False = no es, None = volver a automático.
    es_la_impresion: Optional[bool] = None


@router.post("/busquedas/{id_busqueda}/veredictos")
def anotar_veredicto(
    id_busqueda: str, veredicto: Veredicto, cache: CacheDatos = Depends(obtener_cache)
) -> Dict[str, bool]:
    """Lo que dice el usuario manda sobre la clasificación (`dim_oferta_impresion`)."""
    carta = _guardada_o_404(id_busqueda, cache)["carta"]
    if carta.impresion is None:
        raise HTTPException(409, "Se pidió cualquier impresión: no hay una impresión que confirmar.")
    with cache.sesiones() as sesion:
        guardar_veredicto(
            sesion, carta.nombre, carta.impresion.set_code, carta.impresion.numero,
            veredicto.tienda, veredicto.clave, veredicto.es_la_impresion, etiqueta=veredicto.titulo,
        )
    return {"ok": True}
