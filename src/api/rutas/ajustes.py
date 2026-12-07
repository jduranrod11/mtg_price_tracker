"""
Ajustes: lo que alimenta al pipeline y a la analítica.

Wishlist (y mazos importados), identidad de los tokens, ofertas rechazadas,
tiendas con sus condiciones, entregas, vendedores del marketplace y tasa de
cambio. Es la única parte de la API que escribe configuración, y lo hace
**solo** a través de los helpers de `src/db/` (Reglas #6), con una sesión por
operación.

Los helpers `aplicar_cambios_*` se escribieron para la grilla de Streamlit:
reciben `{posición: {columna: valor}}` más las filas dibujadas. Acá se los
llama con una sola fila (posición 0), que es lo que edita un pedido REST: así
la validación de rangos y el mapeo a la fila correcta siguen viviendo en un
solo lugar.

Toda esta configuración re-evalúa también las corridas ya cargadas (es
configuración, no historial), así que cada escritura invalida el caché.
"""

import re
from dataclasses import asdict
import threading
import uuid
from collections import OrderedDict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from src.api.acceso import persona_de, recortar_importacion, usuario_de
from src.db.mazos import mazo_ajeno
from src.api.cache import CacheDatos
from src.api.dependencias import obtener_cache
from src.api.serializar import valor_json
from src.db import (
    MODALIDADES,
    TIPO_CARTA,
    TIPO_TOKEN,
    TasaCambioNoDisponible,
    agregar_a_wishlist,
    aplicar_cambios_activa,
    aplicar_cambios_activa_tiendas,
    aplicar_cambios_condiciones_tiendas,
    aplicar_cambios_entregas,
    aplicar_cambios_exclusiones,
    aplicar_cambios_impresiones,
    aplicar_cambios_vendedores,
    MembresiaCarta,
    borrar_mazo,
    cambiar_dueno_mazo,
    cambiar_mazo_activo,
    coleccion_de,
    eliminar_entrega,
    eliminar_vendedor,
    guardar_entrega,
    guardar_identidad,
    historial_tasas,
    listar_entregas,
    listar_exclusiones,
    listar_impresiones,
    listar_duenos,
    listar_mazos,
    listar_tiendas,
    listar_vendedores,
    listar_wishlist,
    marcar_en_coleccion,
    mazos_apagados,
    mazos_de,
    membresias,
    obtener_tasa_vigente,
    registrar_tasa,
    se_busca,
    tiendas_sin_entrega,
    tokens_sin_identidad,
)
from src.db.models import OfertaExcluida, Tienda, TiendaEntrega, TokenImpresion, Wishlist
from src.db.wishlist import DUENO_POR_DEFECTO
from src.identidad_tokens import identificar_varios
from src.mazos import (
    SECCIONES,
    SECCIONES_POR_DEFECTO,
    MazoEnConflicto,
    MazoNoDisponible,
    descargar_mazo,
    importar_a_wishlist,
    parsear_texto,
)
from src.utils.logger import get_logger

logger = get_logger(__name__)

router = APIRouter(prefix="/api/ajustes", tags=["ajustes"])

# Una sola barra suelta es el error que hace desaparecer una carta del
# seguimiento sin aviso: las dobles y split se escriben con ` // `.
_BARRA_SIMPLE = re.compile(r"(?<!/)/(?!/)")


def _hoy_utc():
    """La misma vara con la que `obtener_tasa_vigente` resuelve la vigencia."""
    return datetime.now(timezone.utc).date()


# --- Wishlist ---------------------------------------------------------------

def _fila_wishlist(
    w: Wishlist,
    suyas: Optional[List[MembresiaCarta]] = None,
    coleccion: Optional[Dict[str, set]] = None,
) -> Dict[str, Any]:
    suyas = suyas or []
    return {
        "id": w.id, "carta_nombre": w.carta_nombre, "tipo": w.tipo,
        # Los mazos que la piden, en una línea (como la muestra Comprar).
        "mazo": mazos_de(suyas) or "",
        "mazos": [
            {"mazo": m.mazo, "dueno": m.dueno, "en_mazo": m.en_mazo, "mazo_activo": m.mazo_activo,
             "pendiente": m.pendiente}
            for m in suyas
        ],
        # Quiénes ya la tienen (el "ya la compré" de cada persona).
        "la_tienen": sorted((coleccion or {}).get(w.carta_nombre, set())),
        "generado_por": w.generado_por or "", "activa": bool(w.activa), "ficha": w.ficha,
        # `activa` es el interruptor de las cartas sueltas y los tokens (2026-12-07): una de
        # mazo se busca mientras a alguien le falte, esté como esté (`se_busca`).
        "buscada": se_busca(w, suyas),
    }


@router.get("/wishlist")
def wishlist(cache: CacheDatos = Depends(obtener_cache)) -> dict:
    with cache.sesiones() as sesion:
        suyas = membresias(sesion)
        coleccion = coleccion_de(sesion)
        filas = [_fila_wishlist(w, suyas.get(w.carta_nombre), coleccion) for w in listar_wishlist(sesion)]
        mazos = listar_mazos(sesion)
        duenos = listar_duenos(sesion)
    return {
        "cartas": filas,
        "mazos": [m["nombre"] for m in mazos],
        "estado_mazos": mazos,
        "duenos": duenos,
        # Las que de verdad se buscan.
        "activas": sum(1 for f in filas if f["buscada"]),
        # Las que le faltan a más de una persona: hay que comprar una por cada una.
        "compartidas": sum(1 for f in filas if len({m["dueno"] for m in f["mazos"] if m["pendiente"]}) > 1),
    }


class AltaCarta(BaseModel):
    nombre: str = Field(min_length=1, max_length=200)
    tipo: str = TIPO_CARTA
    mazo: Optional[str] = None
    dueno: Optional[str] = None
    generado_por: Optional[str] = None


@router.post("/wishlist", status_code=201)
def agregar_carta(alta: AltaCarta, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    nombre = alta.nombre.strip()
    if alta.tipo not in (TIPO_CARTA, TIPO_TOKEN):
        raise HTTPException(422, "El tipo es 'carta' o 'token'.")
    if _BARRA_SIMPLE.search(nombre):
        raise HTTPException(
            422,
            f"'{nombre}' tiene una barra simple. Las cartas dobles y split se escriben con ' // ' "
            "(doble barra con espacios), como en Scryfall; con una sola no calza con ninguna tienda.",
        )
    mazo = (alta.mazo or "").strip() or None
    with cache.sesiones() as sesion:
        existentes = {w.carta_nombre for w in listar_wishlist(sesion)}
        try:
            entrada = agregar_a_wishlist(
                sesion, nombre, mazo, activa=True, tipo=alta.tipo,
                generado_por=(alta.generado_por or "").strip() or None, dueno=alta.dueno,
            )
        except ValueError as e:
            raise HTTPException(422, str(e))
        guardado = entrada.carta_nombre
        # Una carta que entra a un mazo apagado, o que su dueño ya tiene, no se
        # busca: el front lo avisa en vez de prometer que "entra en la próxima corrida".
        buscada = se_busca(entrada, membresias(sesion).get(guardado))
        mazo_apagado = bool(mazo) and mazo in mazos_apagados(sesion)
    cache.invalidar()
    logger.info(f"Entrada agregada a la wishlist desde la app web: '{guardado}' ({alta.tipo}).")
    return {"nombre": guardado, "ya_estaba": guardado in existentes, "buscada": buscada, "mazo_apagado": mazo_apagado}


class CambioMazo(BaseModel):
    mazo: str = Field(min_length=1, max_length=200)
    activo: Optional[bool] = None
    dueno: Optional[str] = Field(default=None, max_length=100)


# Va antes que `/wishlist/{id_carta}`: si no, FastAPI toma "mazos" por un id.
@router.patch("/wishlist/mazos")
def cambiar_mazo(cambio: CambioMazo, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """Encender o apagar un mazo entero (sin tocar sus cartas), o cambiarle el dueño."""
    if cambio.activo is None and cambio.dueno is None:
        raise HTTPException(422, "Indica `activo` o `dueno`.")
    cartas = None
    with cache.sesiones() as sesion:
        try:
            if cambio.dueno is not None:
                cambiar_dueno_mazo(sesion, cambio.mazo, cambio.dueno)
            if cambio.activo is not None:
                cartas = cambiar_mazo_activo(sesion, cambio.mazo, cambio.activo)
        except ValueError as e:
            raise HTTPException(404 if str(e).startswith("No hay") else 422, str(e))
    cache.invalidar()
    return {"mazo": cambio.mazo, "activo": cambio.activo, "dueno": cambio.dueno, "cartas": cartas}


@router.delete("/wishlist/mazos/{id_mazo}")
def eliminar_mazo(id_mazo: int, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """Borra un mazo y su lista (no las cartas). Las que quedan sin mazo se dejan de seguir."""
    with cache.sesiones() as sesion:
        try:
            resultado = borrar_mazo(sesion, id_mazo)
        except ValueError as e:
            raise HTTPException(404, str(e))
    cache.invalidar()
    return resultado


class CambioActiva(BaseModel):
    activa: bool


@router.patch("/wishlist/{id_carta}")
def cambiar_carta(id_carta: int, cambio: CambioActiva, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """Seguir o dejar de seguir una carta suelta o un token. "Ya la tengo" de una persona es `/coleccion`.

    Una carta de mazo no tiene interruptor (2026-12-07): se busca si a alguien le falta en un
    mazo encendido, y cada persona decide por la suya ("ya la tengo", pausar el mazo).
    """
    with cache.sesiones() as sesion:
        fila = sesion.get(Wishlist, id_carta)
        if fila is None:
            raise HTTPException(404, "Esa carta ya no está en la wishlist.")
        if membresias(sesion).get(fila.carta_nombre):
            raise HTTPException(409, "Esta carta la piden mazos: se busca mientras a alguien le falte. "
                                     "Márcala «ya la tengo» para quien la tenga, o pausa el mazo.")
        activadas, desactivadas = aplicar_cambios_activa(sesion, {0: {"activa": cambio.activa}}, [_fila_wishlist(fila)])
    cache.invalidar()
    return {"activadas": activadas, "desactivadas": desactivadas}


class CambioColeccion(BaseModel):
    dueno: str = Field(min_length=1, max_length=100)
    la_tiene: bool


@router.put("/wishlist/{id_carta}/coleccion")
def cambiar_coleccion(id_carta: int, cambio: CambioColeccion, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """La tiene o no una persona: sale (o vuelve) a lo que piden SUS mazos, no los de otros."""
    with cache.sesiones() as sesion:
        fila = sesion.get(Wishlist, id_carta)
        if fila is None:
            raise HTTPException(404, "Esa carta ya no está en la wishlist.")
        try:
            hubo_cambio = marcar_en_coleccion(sesion, cambio.dueno, fila.carta_nombre, cambio.la_tiene)
        except ValueError as e:
            raise HTTPException(422, str(e))
        nombre = fila.carta_nombre
        buscada = se_busca(fila, membresias(sesion).get(nombre))
    cache.invalidar()
    return {"carta": nombre, "dueno": cambio.dueno, "la_tiene": cambio.la_tiene,
            "cambio": hubo_cambio, "buscada": buscada}


# --- Importar un mazo -------------------------------------------------------
# Bajar el mazo y darlo de alta son dos pasos —en el medio se eligen las
# secciones—, así que lo bajado se guarda un rato en memoria.
_mazos: "OrderedDict[str, Any]" = OrderedDict()
_lock_mazos = threading.Lock()


class PedidoMazo(BaseModel):
    url: Optional[str] = None
    # Una lista pegada: un mazo pesa unos KB; el tope evita llenar la wishlist común de un golpe.
    texto: Optional[str] = Field(default=None, max_length=100_000)
    nombre: Optional[str] = None


@router.post("/mazos")
def cargar_mazo(pedido: PedidoMazo) -> dict:
    try:
        if pedido.url and pedido.url.strip():
            mazo = descargar_mazo(pedido.url.strip())
        elif pedido.texto and pedido.texto.strip():
            mazo = parsear_texto(pedido.texto, nombre=(pedido.nombre or "").strip() or "Mazo pegado")
        else:
            raise HTTPException(422, "Pega un enlace de Moxfield o Archidekt, o la lista.")
    except MazoNoDisponible as e:
        raise HTTPException(422, str(e))
    id_mazo = uuid.uuid4().hex[:12]
    with _lock_mazos:
        _mazos[id_mazo] = mazo
        while len(_mazos) > 10:
            _mazos.popitem(last=False)
    por_seccion = mazo.por_seccion()
    return {
        "id": id_mazo,
        "nombre": mazo.nombre,
        "fuente": mazo.fuente,
        "secciones": [
            {"clave": clave, "etiqueta": etiqueta, "por_defecto": clave in SECCIONES_POR_DEFECTO,
             "cartas": [{"nombre": c.nombre, "cantidad": c.cantidad} for c in por_seccion.get(clave, [])]}
            for clave, etiqueta in SECCIONES.items()
        ],
    }


class ImportacionMazo(BaseModel):
    secciones: List[str]
    nombre_mazo: str = Field(min_length=1, max_length=200)
    dueno: Optional[str] = Field(default=None, max_length=100)


@router.post("/mazos/{id_mazo}/importar")
def importar_mazo(id_mazo: str, pedido: ImportacionMazo, request: Request,
                  cache: CacheDatos = Depends(obtener_cache)) -> dict:
    # Un amigo importa a su nombre (`cuentas.md`).
    usuario = usuario_de(request)
    pedido.dueno = persona_de(usuario, pedido.dueno) or pedido.dueno
    with _lock_mazos:
        mazo = _mazos.get(id_mazo)
    if mazo is None:
        raise HTTPException(404, "Ese mazo ya no está cargado: vuelve a pegarlo.")
    if not usuario.admin:
        # `importar_a_wishlist` reusa el mazo que encuentre por URL o por nombre, de quien sea, y le
        # cambia el dueño (con sus copias armadas): un amigo no puede pisar uno ajeno (lo encontró
        # `revisor-reglas`). El mensaje no dice de quién es ni su URL.
        with cache.sesiones() as sesion:
            if mazo_ajeno(sesion, pedido.nombre_mazo.strip(), mazo.url, usuario.persona):
                raise HTTPException(409, "Ya hay un mazo con ese nombre o ese enlace: ponle otro nombre.")
    desconocidas = set(pedido.secciones) - set(SECCIONES)
    if desconocidas or not pedido.secciones:
        raise HTTPException(422, "Elige al menos una sección válida.")
    with cache.sesiones() as sesion:
        try:
            resultado = importar_a_wishlist(
                sesion, mazo, secciones=pedido.secciones, nombre_mazo=pedido.nombre_mazo.strip(), dueno=pedido.dueno,
            )
        except MazoEnConflicto as e:
            # A un amigo no se le muestra la URL del mazo ajeno que trae el mensaje.
            raise HTTPException(409, str(e) if usuario.admin else "Ya hay un mazo con ese nombre: ponle otro.")
        except ValueError as e:
            raise HTTPException(422, str(e))
    with _lock_mazos:
        _mazos.pop(id_mazo, None)
    cache.invalidar()
    return recortar_importacion(usuario, asdict(resultado))


# --- Tokens -----------------------------------------------------------------

@router.get("/tokens")
def tokens(cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """Qué impresión es cada token: el problema de los Plant 0/1, 0/2 y 1/1."""
    with cache.sesiones() as sesion:
        activos = [w for w in listar_wishlist(sesion, solo_activas=True) if w.tipo == TIPO_TOKEN]
        impresiones = listar_impresiones(sesion)
        faltantes = [w.carta_nombre for w in tokens_sin_identidad(sesion)]
        filas_impresiones = [
            {"id": i.id, "carta_nombre": i.carta_nombre, "set_code": i.set_code, "set_nombre": i.set_nombre or "",
             "padre": i.padre_code or "", "numero": i.numero or "", "aceptada": bool(i.aceptada)}
            for i in impresiones
        ]
        filas_tokens = [
            {"carta_nombre": w.carta_nombre, "generado_por": w.generado_por or "", "ficha": w.ficha or "",
             "homonimo": bool(getattr(w, "token_homonimo", False))}
            for w in activos
        ]
    for fila in filas_tokens:
        propias = [i for i in filas_impresiones if i["carta_nombre"] == fila["carta_nombre"]]
        fila["impresiones_aceptadas"] = sum(1 for i in propias if i["aceptada"])
        fila["impresiones_total"] = len(propias)
    return {"tokens": filas_tokens, "impresiones": filas_impresiones, "faltantes": faltantes}


class PedidoIdentificar(BaseModel):
    # None = los que todavía no tienen identidad.
    nombres: Optional[List[str]] = None


@router.post("/tokens/identificar")
def identificar_tokens(pedido: PedidoIdentificar, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """Le pregunta a Scryfall quién es cada token (no corre en el pipeline)."""
    with cache.sesiones() as sesion:
        if pedido.nombres is None:
            candidatos = [(w.carta_nombre, w.generado_por) for w in tokens_sin_identidad(sesion)]
        else:
            por_nombre = {w.carta_nombre: w for w in listar_wishlist(sesion) if w.tipo == TIPO_TOKEN}
            candidatos = [(n, por_nombre[n].generado_por) for n in pedido.nombres if n in por_nombre]
    if not candidatos:
        return {"identificados": [], "fallidos": []}
    identificados, fallidos = identificar_varios(candidatos)
    with cache.sesiones() as sesion:
        for identidad in identificados:
            guardar_identidad(sesion, identidad)
    if identificados:
        cache.invalidar()
    return {
        "identificados": [
            {"carta_nombre": i.carta_nombre, "ficha": i.ficha, "impresiones": len(i.impresiones), "homonima": i.homonima}
            for i in identificados
        ],
        "fallidos": [{"carta_nombre": n, "motivo": m} for n, m in fallidos],
    }


class CambioAceptada(BaseModel):
    aceptada: bool


@router.patch("/tokens/impresiones/{id_impresion}")
def cambiar_impresion(id_impresion: int, cambio: CambioAceptada, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    with cache.sesiones() as sesion:
        if sesion.get(TokenImpresion, id_impresion) is None:
            raise HTTPException(404, "Esa impresión ya no está declarada.")
        aceptadas, apagadas = aplicar_cambios_impresiones(sesion, {0: {"aceptada": cambio.aceptada}}, [{"id": id_impresion}])
    cache.invalidar()
    return {"aceptadas": aceptadas, "apagadas": apagadas}


# --- Ofertas rechazadas -----------------------------------------------------

@router.get("/rechazos")
def rechazos(cache: CacheDatos = Depends(obtener_cache)) -> List[dict]:
    with cache.sesiones() as sesion:
        return [
            {"id": e.id, "carta_nombre": e.carta_nombre, "tienda": e.tienda, "etiqueta": e.etiqueta or "",
             "motivo": e.motivo or "", "activa": bool(e.activa)}
            # Los del administrador: desde el 2026-12-07 cada persona rechaza para sí.
            for e in listar_exclusiones(sesion, persona=DUENO_POR_DEFECTO)
        ]


@router.patch("/rechazos/{id_rechazo}")
def cambiar_rechazo(id_rechazo: int, cambio: CambioActiva, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """`activa=False` deshace el rechazo: la oferta vuelve a competir, también hacia atrás."""
    with cache.sesiones() as sesion:
        fila = sesion.get(OfertaExcluida, id_rechazo)
        if fila is None or fila.persona != DUENO_POR_DEFECTO:
            raise HTTPException(404, "Ese rechazo ya no existe.")
        reactivadas, rechazadas = aplicar_cambios_exclusiones(sesion, {0: {"activa": cambio.activa}}, [{"id": id_rechazo}])
    cache.invalidar()
    return {"reactivadas": reactivadas, "rechazadas": rechazadas}


# --- Tiendas ----------------------------------------------------------------

def _fila_tienda(t: Tienda) -> Dict[str, Any]:
    return {
        "id": t.id, "nombre": t.nombre, "url_base": t.url_base, "activa": bool(t.activa),
        "comision_pct": float(t.comision_pct or 0), "descuento_pct": float(t.descuento_pct or 0),
        "descuento_nota": t.descuento_nota or "",
    }


@router.get("/tiendas")
def tiendas(cache: CacheDatos = Depends(obtener_cache)) -> List[dict]:
    with cache.sesiones() as sesion:
        return [_fila_tienda(t) for t in listar_tiendas(sesion)]


class CambioTienda(BaseModel):
    activa: Optional[bool] = None
    comision_pct: Optional[float] = None
    descuento_pct: Optional[float] = None
    descuento_nota: Optional[str] = None


@router.patch("/tiendas/{id_tienda}")
def cambiar_tienda(id_tienda: int, cambio: CambioTienda, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    campos = cambio.model_dump(exclude_unset=True)
    with cache.sesiones() as sesion:
        tienda = sesion.get(Tienda, id_tienda)
        if tienda is None:
            raise HTTPException(404, "Esa tienda no existe.")
        filas = [_fila_tienda(tienda)]
        aplicar_cambios_activa_tiendas(sesion, {0: campos}, filas)
        _, errores = aplicar_cambios_condiciones_tiendas(sesion, {0: campos}, filas)
    cache.invalidar()
    if errores:
        raise HTTPException(422, "; ".join(errores))
    with cache.sesiones() as sesion:
        return _fila_tienda(sesion.get(Tienda, id_tienda))


# --- Entregas ---------------------------------------------------------------

@router.get("/entregas")
def entregas(cache: CacheDatos = Depends(obtener_cache)) -> dict:
    with cache.sesiones() as sesion:
        nombres = {t.id: t.nombre for t in listar_tiendas(sesion)}
        filas = [
            {"id": e.id, "tienda_id": e.tienda_id, "tienda": nombres.get(e.tienda_id, str(e.tienda_id)),
             "modalidad": e.modalidad, "costo": float(e.costo or 0), "gratis_desde": valor_json(e.gratis_desde),
             "plazo_dias": e.plazo_dias, "comuna": e.comuna or "", "preferida": bool(e.preferida)}
            for e in listar_entregas(sesion)
        ]
        pendientes = tiendas_sin_entrega(sesion)
    return {"entregas": filas, "modalidades": MODALIDADES, "sin_entrega": pendientes}


class Entrega(BaseModel):
    tienda_id: int
    modalidad: str
    costo: float = Field(0, ge=0)
    gratis_desde: Optional[float] = Field(None, ge=0)
    plazo_dias: Optional[int] = Field(None, ge=0, le=365)
    comuna: Optional[str] = None
    preferida: bool = False


@router.post("/entregas", status_code=201)
def agregar_entrega(entrega: Entrega, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    if entrega.modalidad not in MODALIDADES:
        raise HTTPException(422, f"Modalidad desconocida. Opciones: {', '.join(MODALIDADES)}.")
    with cache.sesiones() as sesion:
        if sesion.get(Tienda, entrega.tienda_id) is None:
            raise HTTPException(404, "Esa tienda no existe.")
        guardar_entrega(
            sesion, entrega.tienda_id, entrega.modalidad, costo=entrega.costo,
            gratis_desde=entrega.gratis_desde or None, plazo_dias=entrega.plazo_dias or None,
            comuna=entrega.comuna, preferida=entrega.preferida,
        )
    cache.invalidar()
    return {"ok": True}


class CambioEntrega(BaseModel):
    costo: Optional[float] = None
    gratis_desde: Optional[float] = None
    plazo_dias: Optional[int] = None
    comuna: Optional[str] = None
    preferida: Optional[bool] = None


@router.patch("/entregas/{id_entrega}")
def cambiar_entrega(id_entrega: int, cambio: CambioEntrega, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    campos = cambio.model_dump(exclude_unset=True)
    with cache.sesiones() as sesion:
        if sesion.get(TiendaEntrega, id_entrega) is None:
            raise HTTPException(404, "Esa modalidad ya no existe.")
        _, errores = aplicar_cambios_entregas(sesion, {0: campos}, [{"id": id_entrega}])
    cache.invalidar()
    if errores:
        raise HTTPException(422, "; ".join(errores))
    return {"ok": True}


@router.delete("/entregas/{id_entrega}")
def borrar_entrega(id_entrega: int, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    with cache.sesiones() as sesion:
        entrega = sesion.get(TiendaEntrega, id_entrega)
        if entrega is None:
            raise HTTPException(404, "Esa modalidad ya no existe.")
        eliminar_entrega(sesion, entrega.tienda_id, entrega.modalidad)
    cache.invalidar()
    return {"ok": True}


# --- Vendedores del marketplace ---------------------------------------------

@router.get("/vendedores")
def vendedores(cache: CacheDatos = Depends(obtener_cache)) -> List[dict]:
    """Los guardados más los vistos en el snapshot vigente sin condición propia.

    Los vistos van con `id` vacío y la condición de la tienda que hoy se les
    aplica: guardar uno es darlo de alta.
    """
    df = cache.snapshot()
    with cache.sesiones() as sesion:
        nombres = {t.id: t.nombre for t in listar_tiendas(sesion)}
        guardados = {
            (v.tienda_id, v.vendedor): {
                "id": v.id, "tienda_id": v.tienda_id, "tienda": nombres.get(v.tienda_id), "vendedor": v.vendedor,
                "modalidad": v.modalidad, "costo": float(v.costo or 0), "gratis_desde": valor_json(v.gratis_desde),
                "plazo_dias": v.plazo_dias, "comuna": v.comuna or "", "nota": v.nota or "", "cartas": 0, "propia": True,
            }
            for v in listar_vendedores(sesion)
        }
    ids = {nombre: tid for tid, nombre in nombres.items()}
    if not df.empty and "Vendedor" in df.columns:
        vistos = df[df["Vendedor"].notna()]
        for (tienda, vendedor), grupo in vistos.groupby(["Tienda", "Vendedor"]):
            tid = ids.get(tienda)
            if tid is None:
                continue
            cartas = int(grupo["Carta"].nunique())
            if (tid, vendedor) in guardados:
                guardados[(tid, vendedor)]["cartas"] = cartas
                continue
            fila = grupo.iloc[0]
            guardados[(tid, vendedor)] = {
                "id": None, "tienda_id": tid, "tienda": tienda, "vendedor": vendedor,
                "modalidad": valor_json(fila.get("Modalidad_Entrega")),
                "costo": valor_json(pd.to_numeric(fila.get("Costo_Entrega"), errors="coerce")) or 0.0,
                "gratis_desde": valor_json(fila.get("Entrega_Gratis_Desde")),
                "plazo_dias": valor_json(fila.get("Plazo_Dias")), "comuna": valor_json(fila.get("Comuna")) or "",
                "nota": "", "cartas": cartas, "propia": False,
            }
    return sorted(guardados.values(), key=lambda f: (not f["propia"], -f["cartas"], f["vendedor"]))


class Vendedor(BaseModel):
    tienda_id: int
    vendedor: str = Field(min_length=1)
    modalidad: str
    costo: Optional[float] = 0
    gratis_desde: Optional[float] = None
    plazo_dias: Optional[int] = None
    comuna: Optional[str] = None
    nota: Optional[str] = None


@router.put("/vendedores")
def guardar_vendedor_api(vendedor: Vendedor, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """Condición propia de un vendedor: reemplaza al peor caso de la tienda."""
    campos = vendedor.model_dump(exclude={"tienda_id", "vendedor"})
    fila = {"id": None, "tienda_id": vendedor.tienda_id, "vendedor": vendedor.vendedor}
    with cache.sesiones() as sesion:
        _, errores = aplicar_cambios_vendedores(sesion, {0: campos}, [fila])
    if errores:
        raise HTTPException(422, "; ".join(errores))
    cache.invalidar()
    return {"ok": True}


@router.delete("/vendedores/{tienda_id}/{vendedor}")
def quitar_vendedor(tienda_id: int, vendedor: str, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """Vuelve a la condición de la tienda."""
    with cache.sesiones() as sesion:
        if not eliminar_vendedor(sesion, tienda_id, vendedor):
            raise HTTPException(404, "Ese vendedor no tenía condición propia.")
    cache.invalidar()
    return {"ok": True}


# --- Tasa de cambio ---------------------------------------------------------

@router.get("/tasa")
def tasa(cache: CacheDatos = Depends(obtener_cache)) -> dict:
    with cache.sesiones() as sesion:
        historial = [{"fecha": valor_json(t.fecha_vigencia), "valor": t.valor_clp} for t in historial_tasas(sesion)]
        try:
            vigente = float(obtener_tasa_vigente(sesion))
        except TasaCambioNoDisponible:
            vigente = None
    hoy = _hoy_utc()
    return {
        "vigente": vigente,
        "hoy": hoy.isoformat(),
        "hay_de_hoy": any(h["fecha"] == hoy.isoformat() for h in historial),
        "historial": list(reversed(historial)),
    }


class NuevaTasa(BaseModel):
    valor: float = Field(ge=1, le=10_000)


@router.post("/tasa", status_code=201)
def guardar_tasa(nueva: NuevaTasa, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """Registra la tasa de hoy (UTC). Una fila nueva por fecha, nunca editar el pasado (Reglas #3)."""
    hoy = _hoy_utc()
    with cache.sesiones() as sesion:
        registrar_tasa(sesion, hoy, float(nueva.valor))
    cache.invalidar()
    logger.info(f"Tasa CLP/USD registrada desde la app web: {nueva.valor} vigente {hoy}.")
    return {"fecha": hoy.isoformat(), "valor": nueva.valor}
