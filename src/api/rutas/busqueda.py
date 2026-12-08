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
from collections import OrderedDict, deque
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
from src.api.acceso import persona_configura, persona_de, usuario_de
from src.db.wishlist import DUENO_POR_DEFECTO
from src.api.cache import CacheDatos
from src.api.dependencias import obtener_cache
from src.api.rutas.mercado import CODIGO_EVALUACION, _tasa_o_409
from src.api.serializar import registros, valor_json
from src.db import guardar_veredicto, listar_busquedas, listar_tiendas, normalizar_url, obtener_busqueda
from src.utils.logger import get_logger
from src.utils.parsers import marco_de

logger = get_logger(__name__)

router = APIRouter(prefix="/api", tags=["busqueda"])

# Las búsquedas viven en memoria: es una consulta de paso, no un registro.
MAXIMO_GUARDADAS = 20

# Cuántas búsquedas de amigos pueden esperar turno hacia las tiendas. Más allá se les pide
# volver en un rato: cada una puede tardar un minuto (`busqueda.md`).
MAXIMO_EN_FILA = 8


class FilaTiendas:
    """Una búsqueda a la vez sale a las tiendas, en orden de llegada (2026-12-06).

    Dos en paralelo duplican la carga sobre las mismas tiendas (Arquitectura #5). Antes era un
    `Lock` y a un amigo se le respondía 409 si había otra en curso; con la app abierta a varios,
    esperan su turno y ven cuántas tienen adelante. Un `Lock` no garantiza el orden de llegada
    ni dice la posición: por eso la fila es explícita. Solo se entra si hay que salir a la red
    (`extraer_con_cache`): lo que ya está en la memoria no hace fila.
    """

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._fila: deque = deque()

    def turno(self, id_busqueda: str) -> "_Turno":
        return _Turno(self, id_busqueda)

    def posicion(self, id_busqueda: str) -> Optional[int]:
        """0 = es su turno; N = tiene N adelante; None = no está en la fila."""
        with self._cond:
            return self._fila.index(id_busqueda) if id_busqueda in self._fila else None

    def esperando(self) -> int:
        with self._cond:
            return max(len(self._fila) - 1, 0)

    def _entrar(self, id_busqueda: str) -> None:
        with self._cond:
            self._fila.append(id_busqueda)
            self._cond.wait_for(lambda: self._fila[0] == id_busqueda)

    def _salir(self, id_busqueda: str) -> None:
        with self._cond:
            self._fila.remove(id_busqueda)
            self._cond.notify_all()


class _Turno:
    def __init__(self, fila: FilaTiendas, id_busqueda: str) -> None:
        self._fila, self._id = fila, id_busqueda

    def __enter__(self) -> None:
        self._fila._entrar(self._id)

    def __exit__(self, *_: object) -> None:
        self._fila._salir(self._id)


_fila_tiendas = FilaTiendas()
_guardadas: "OrderedDict[str, dict]" = OrderedDict()


def _recortar_guardadas() -> None:
    """Deja `MAXIMO_GUARDADAS`, sacando las terminadas más viejas: una que espera turno no se
    saca nunca (todavía no está en el historial, y su GET daría 404). Con `_lock_guardadas` tomado."""
    terminadas = [i for i, g in _guardadas.items() if g["fin"] is not None or g["error"] is not None]
    for i in terminadas[:max(len(_guardadas) - MAXIMO_GUARDADAS, 0)]:
        del _guardadas[i]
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
    # Contra qué se midió (y por qué no, si quedó sin referencia) y el marco declarado
    # (benchmark por marco, Reglas #4, 2026-12-07).
    "Comparabilidad": "comparabilidad",
    "Marco": "marco",
}


class PedidoBusqueda(BaseModel):
    nombre: str = Field(min_length=1, max_length=200)
    # Nombres de `dim_tiendas`. None = todas las activas.
    tiendas: Optional[List[str]] = None
    # Sin la memoria de la búsqueda: preguntarle de nuevo a cada tienda. Solo el administrador.
    actualizar: bool = False


def _carta_json(carta) -> dict:
    impresion = carta.impresion
    return {
        "nombre": carta.nombre,
        "consultas": carta.consultas,
        "grupo": carta.grupo,
        "impresion": None if impresion is None else {
            "set_code": impresion.set_code,
            "set_nombre": impresion.set_nombre,
            "numero": impresion.numero,
            "nombre_alterno": impresion.nombre_alterno,
        },
    }


def _extraer_en_hilo(
    id_busqueda: str, carta, urls: List[str], tasa: float, cache: CacheDatos, forzar: bool = False,
) -> None:
    guardada = _guardadas[id_busqueda]
    extraccion, error = None, None
    try:
        extraccion = busqueda_puntual.extraer_con_cache(
            carta, urls, tasa, cache.engine, cerrojo=_fila_tiendas.turno(id_busqueda), forzar=forzar,
        )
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
    usuario = usuario_de(request)
    persona = persona_de(usuario, None)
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

    urls = [activas[t] for t in elegidas]
    forzar = pedido.actualizar and usuario.admin
    id_busqueda = uuid.uuid4().hex[:12]
    with _lock_guardadas:
        en_curso = [(i, g) for i, g in _guardadas.items() if g["fin"] is None and g["error"] is None]
        # La misma pregunta ya va camino a las tiendas: se suma a esa en vez de hacer fila.
        igual = next(
            (i for i, g in en_curso
             if (g["carta"].nombre, g["carta"].impresion, sorted(g.get("urls") or [])) == (carta.nombre, carta.impresion, sorted(urls))),
            None,
        )
        if not usuario.admin and any(persona in g.get("personas", ()) for _, g in en_curso):
            raise HTTPException(429, "Ya tienes una búsqueda en curso: espera a que termine.")
        if igual is not None and not forzar:
            # Quien se suma también la tiene en curso: cuenta para su tope de una a la vez.
            _guardadas[igual].setdefault("personas", set()).add(persona)
            return {"id": igual, "carta": _carta_json(carta), "tiendas": len(elegidas), "unida": True}
        if not usuario.admin:
            if _fila_tiendas.esperando() >= MAXIMO_EN_FILA:
                raise HTTPException(503, "Hay muchas búsquedas esperando turno: prueba de nuevo en unos minutos.")
        _guardadas[id_busqueda] = {
            "carta": carta, "tasa": tasa, "tiendas": len(elegidas), "extraccion": None, "error": None,
            "inicio": datetime.now(timezone.utc), "fin": None, "origen": "web", "pedido": pedido.nombre.strip(),
            "urls": urls, "personas": {persona},
        }
        _recortar_guardadas()
    threading.Thread(
        target=_extraer_en_hilo, args=(id_busqueda, carta, urls, tasa, cache, forzar),
        name=f"busqueda-{id_busqueda}", daemon=True,
    ).start()
    return {"id": id_busqueda, "carta": _carta_json(carta), "tiendas": len(elegidas), "unida": False}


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
        _recortar_guardadas()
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
        # El de la tienda, arriba en la app (Fase 3: el precio publicado grande, el costo real abajo).
        "precio": valor_json(m.get("Precio_CLP")),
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

    columnas = LLAVE_OFERTA + ["Edicion", "Precio_CLP", "Precio_Total_CLP", "URL_Oferta", "Titulo"]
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
            # Lo publicado por la tienda: lo que se muestra grande. La variación es del costo real.
            "publicado_antes": valor_json(f["Precio_CLP_antes"]), "publicado_ahora": valor_json(f["Precio_CLP_ahora"]),
        })
    orden = {"baja": 0, "nueva": 1, "alza": 2, "ya_no_esta": 3, "igual": 4}
    filas.sort(key=lambda f: (orden[f["cambio"]], f["precio_ahora"] or f["precio_antes"] or 0))
    return {
        "antes": {"id": antes, "fecha": valor_json(vieja["inicio"]), "mejor": _mejor_json(resultado_viejo)},
        "ahora": {"id": despues, "fecha": valor_json(nueva["inicio"]), "mejor": _mejor_json(resultado_nuevo)},
        "ofertas": filas,
    }


def _con_version(carta: "busqueda_puntual.CartaResuelta", version: Optional[str]) -> "busqueda_puntual.CartaResuelta":
    """La carta con la versión elegida en el front (Fase 2, 2026-12-07); 422 si no es suya."""
    try:
        return busqueda_puntual.carta_para_version(carta, version)
    except ValueError as e:
        raise HTTPException(422, str(e))


def _versiones_json(carta: "busqueda_puntual.CartaResuelta") -> List[dict]:
    return [
        {"set_code": v.set_code, "set_nombre": v.set_nombre, "numero": v.numero, "ub": v.ub,
         "nombre": v.nombre, "lanzada": v.lanzada}
        for v in carta.versiones
    ]


@router.get("/busquedas/{id_busqueda}")
def resultado_busqueda(
    id_busqueda: str,
    request: Request,
    canasta: int = Query(CANASTA_CARTAS, ge=1, le=50),
    tolerancia: float = Query(TOLERANCIA_PREFERENCIA, ge=0, le=1),
    # "cualquiera", "uw", "ub" o "set:número". Sin ella, la que se pidió al buscar.
    version: Optional[str] = Query(None, max_length=40),
    cache: CacheDatos = Depends(obtener_cache),
) -> dict:
    guardada = _guardada_o_404(id_busqueda, cache)
    pedida = guardada["carta"]
    carta = _con_version(pedida, version)
    base = {
        "id": id_busqueda,
        "carta": _carta_json(carta),
        "versiones": _versiones_json(pedida),
        "version": busqueda_puntual.codigo_version(carta),
        "version_pedida": busqueda_puntual.codigo_version(pedida),
        "tiendas": guardada["tiendas"],
        "inicio": valor_json(guardada["inicio"]),
        "error": guardada["error"],
        "origen": guardada.get("origen"),
        # Lo que se escribió es de quien buscó: a un amigo que se sumó no se le muestra (`cuentas.md`).
        "pedido": guardada.get("pedido") if usuario_de(request).admin else None,
        "tasa": guardada["tasa"],
    }
    if guardada["error"] is not None:
        return {**base, "estado": "fallida"}
    if guardada["extraccion"] is None:
        posicion = _fila_tiendas.posicion(id_busqueda)
        if posicion:
            return {**base, "estado": "en_cola", "posicion": posicion}
        return {**base, "estado": "buscando"}

    # Con la entrega, los rechazos y los veredictos de quien mira (2026-12-07).
    resultado = busqueda_puntual.medir(
        carta, guardada["extraccion"], guardada["tasa"], cache.engine, canasta=canasta, tolerancia=tolerancia,
        persona=_quien_mira(request),
    )
    ofertas = resultado.ofertas
    if not ofertas.empty:
        ofertas = ofertas.assign(
            Evaluacion=ofertas["Evaluación"].map(CODIGO_EVALUACION) if "Evaluación" in ofertas.columns else None,
            Situacion=ofertas.apply(_situacion, axis=1),
            Marco=ofertas["Variantes"].map(marco_de) if "Variantes" in ofertas.columns else "",
        )
    es_ck = ofertas["Tienda"].str.contains("cardkingdom", case=False) if not ofertas.empty else pd.Series(dtype=bool)
    locales = ofertas[~es_ck] if not ofertas.empty else ofertas
    referencia = (
        ofertas[es_ck & ofertas["Elegible"].astype(bool)].sort_values("Precio_CLP").drop_duplicates(["Acabado", "Estado", "Marco"])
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
        # De cuándo son los precios: lo más viejo que salió de la memoria (`extraer_con_cache`).
        "consultada": valor_json(guardada["extraccion"].consultada_utc or guardada["fin"]),
        "tiendas_en_memoria": guardada["extraccion"].tiendas_en_memoria,
        "mejor": mejor,
        "ofertas": registros(locales, COLUMNAS_OFERTA),
        "referencia": [
            {"acabado": f["Acabado"], "estado": f["Estado"], "marco": f["Marco"], "usd": f["Precio_CLP"] / guardada["tasa"],
             # Del set elegido pero sin el número: Card Kingdom casi nunca lo publica (`_referencia_aproximada`).
             "aproximada": bool(f.get("Referencia_Aproximada") == True),  # noqa: E712 (NaN en las demás)
             "precio": valor_json(f["Precio_CLP"]), "stock": valor_json(f.get("Stock")), "url": valor_json(f.get("URL_Oferta"))}
            for _, f in referencia.sort_values(["Marco", "Acabado", "Estado"]).iterrows()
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
    # La versión que se está mirando ("set:número"), si no es la pedida al buscar.
    version: Optional[str] = Field(None, max_length=40)


def _quien_mira(request: Request) -> Optional[str]:
    """La persona con cuya configuración se mide: un amigo (o «ver como»); None, el administrador."""
    return persona_configura(usuario_de(request))


@router.post("/busquedas/{id_busqueda}/veredictos")
def anotar_veredicto(
    id_busqueda: str, veredicto: Veredicto, request: Request, cache: CacheDatos = Depends(obtener_cache)
) -> Dict[str, bool]:
    """Lo que dice la persona manda sobre la clasificación **para ella** (`dim_oferta_impresion`,
    de cada persona desde el 2026-12-07)."""
    carta = _con_version(_guardada_o_404(id_busqueda, cache)["carta"], veredicto.version)
    if carta.impresion is None:
        raise HTTPException(409, "Se pidió cualquier impresión: no hay una impresión que confirmar.")
    with cache.sesiones() as sesion:
        guardar_veredicto(
            sesion, carta.nombre, carta.impresion.set_code, carta.impresion.numero,
            veredicto.tienda, veredicto.clave, veredicto.es_la_impresion, etiqueta=veredicto.titulo,
            persona=_quien_mira(request) or DUENO_POR_DEFECTO,
        )
    return {"ok": True}
