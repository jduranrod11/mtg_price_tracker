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

import threading
import uuid
from collections import OrderedDict
from datetime import date, datetime, timezone
from typing import Dict, List, Optional

import pandas as pd
import requests
from fastapi import APIRouter, Depends, HTTPException, Query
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
from src.api.cache import CacheDatos
from src.api.dependencias import obtener_cache
from src.api.rutas.mercado import CODIGO_EVALUACION, _tasa_o_409
from src.api.serializar import registros, valor_json
from src.db import guardar_veredicto, listar_tiendas, normalizar_url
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


def _extraer_en_hilo(id_busqueda: str, carta, urls: List[str], tasa: float) -> None:
    guardada = _guardadas[id_busqueda]
    try:
        with _lock_extraccion:
            guardada["extraccion"] = busqueda_puntual.extraer(carta, urls, tasa)
    except Exception as e:  # Una búsqueda que revienta se informa, no tumba el servidor.
        logger.error(f"La búsqueda de '{carta.nombre}' falló: {e}", exc_info=True)
        guardada["error"] = f"{type(e).__name__}: {e}"
    finally:
        guardada["fin"] = datetime.now(timezone.utc)


@router.post("/busquedas", status_code=202)
def iniciar_busqueda(pedido: PedidoBusqueda, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    tasa = _tasa_o_409(cache)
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
            "inicio": datetime.now(timezone.utc), "fin": None,
        }
        while len(_guardadas) > MAXIMO_GUARDADAS:
            _guardadas.popitem(last=False)
    threading.Thread(
        target=_extraer_en_hilo, args=(id_busqueda, carta, [activas[t] for t in elegidas], tasa),
        name=f"busqueda-{id_busqueda}", daemon=True,
    ).start()
    return {"id": id_busqueda, "carta": _carta_json(carta), "tiendas": len(elegidas)}


def _situacion(fila: pd.Series) -> str:
    if fila.get("Elegible"):
        return "confirmada" if fila.get("Veredicto") is True else "compite"
    return SITUACIONES.get(fila.get("Motivo_Descarte"), "descartada")


def _guardada_o_404(id_busqueda: str) -> dict:
    with _lock_guardadas:
        guardada = _guardadas.get(id_busqueda)
    if guardada is None:
        raise HTTPException(404, "Esa búsqueda ya no está: vuelve a buscar la carta.")
    return guardada


@router.get("/busquedas/{id_busqueda}")
def resultado_busqueda(
    id_busqueda: str,
    canasta: int = Query(CANASTA_CARTAS, ge=1, le=50),
    tolerancia: float = Query(TOLERANCIA_PREFERENCIA, ge=0, le=1),
    cache: CacheDatos = Depends(obtener_cache),
) -> dict:
    guardada = _guardada_o_404(id_busqueda)
    carta = guardada["carta"]
    base = {
        "id": id_busqueda,
        "carta": _carta_json(carta),
        "tiendas": guardada["tiendas"],
        "inicio": valor_json(guardada["inicio"]),
        "error": guardada["error"],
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
    carta = _guardada_o_404(id_busqueda)["carta"]
    if carta.impresion is None:
        raise HTTPException(409, "Se pidió cualquier impresión: no hay una impresión que confirmar.")
    with cache.sesiones() as sesion:
        guardar_veredicto(
            sesion, carta.nombre, carta.impresion.set_code, carta.impresion.numero,
            veredicto.tienda, veredicto.clave, veredicto.es_la_impresion, etiqueta=veredicto.titulo,
        )
    return {"ok": True}
