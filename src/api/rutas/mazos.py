"""
Los mazos como objeto de juego: su lista completa, qué tiene el dueño, cuánto cuesta
completarlos y la marca de "armado" (F3 de `.claude/rules/coleccion-mazos.md`).

La lógica vive en `src/coleccion.py` (armar), `src/analytics/costo_mazo.py` (el costo) y
`src/db/` (lo que se lee y escribe); acá se compone. El vínculo de los mazos con la
wishlist (encender, apagar, dueño, borrar) sigue en *Ajustes* (`ajustes.py`).
"""
from dataclasses import asdict
from typing import Dict, List

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from src.analytics.costo_mazo import costo_de_completar
from src.analytics.valor_coleccion import cargar_indice
from src.api.cache import CacheDatos
from src.api.dependencias import obtener_cache
from src.api.serializar import valor_json
from src.coleccion import SECCIONES_ARMADAS, armar_mazo, desarmar_mazo
from src.db import catalogo as db_catalogo
from src.db import mazos as db_mazos
from src.db.models import Mazo
from src.db.wishlist import quien_la_tiene
from src.mazos import MazoEnConflicto, MazoNoDisponible, descargar_mazo, es_tierra_basica, importar_a_wishlist

router = APIRouter(prefix="/api/mazos", tags=["mazos"])

_ORDEN_COLORES = "WUBRG"


def _identidad(nombres: List[str]) -> str:
    """La identidad de color de los comandantes, según el catálogo ("" si no está cargado)."""
    sesion = db_catalogo.sesion_si_hay_catalogo()
    if sesion is None:
        return ""
    try:
        colores = set()
        for nombre in nombres:
            carta = db_catalogo.carta_por_nombre(sesion, nombre)
            colores |= set(carta.identidad_color if carta is not None else "")
        return "".join(c for c in _ORDEN_COLORES if c in colores)
    finally:
        sesion.close()


def _resumen(mazo: Mazo, entradas: list, tiene: set) -> Dict:
    jugadas = [e for e in entradas if e.seccion in SECCIONES_ARMADAS]
    sin_basicas = [e for e in jugadas if not es_tierra_basica(e.carta_nombre)]
    faltan = [e for e in sin_basicas if (mazo.dueno, e.carta_nombre) not in tiene]
    comandantes = [e.carta_nombre for e in jugadas if e.seccion == "comandante"]
    return {
        "id": mazo.id,
        "nombre": mazo.nombre,
        "dueno": mazo.dueno,
        "activo": bool(mazo.activo),
        "fuente_url": mazo.fuente_url,
        "armado": mazo.armado_utc,
        "comandantes": comandantes,
        "cartas": sum(e.cantidad for e in jugadas),
        "distintas": len(sin_basicas),
        "faltan": len(faltan),
        # Un mazo de antes de la F3 no tiene su lista completa hasta volver a importarlo.
        "sin_lista": not entradas,
    }


@router.get("")
def listar(cache: CacheDatos = Depends(obtener_cache)) -> dict:
    with cache.sesiones() as sesion:
        tiene = quien_la_tiene(sesion)
        mazos = [_resumen(m, db_mazos.entradas_de(sesion, m.id), tiene)
                 for m in sesion.query(Mazo).order_by(Mazo.dueno, Mazo.nombre)]
    for m in mazos:
        m["identidad"] = _identidad(m["comandantes"])
    return valor_json({"mazos": mazos})


@router.get("/{mazo_id}")
def detalle(mazo_id: int, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """Un mazo: comandante(s), indicadores, el costo de completarlo y su lista con lo que falta."""
    with cache.sesiones() as sesion:
        try:
            mazo = db_mazos.obtener_mazo(sesion, mazo_id)
        except ValueError as e:
            raise HTTPException(status_code=404, detail=str(e))
        entradas = db_mazos.entradas_de(sesion, mazo_id)
        tiene = quien_la_tiene(sesion)
        resumen = _resumen(mazo, entradas, tiene)
        lista = [{
            "seccion": e.seccion, "carta_nombre": e.carta_nombre, "cantidad": e.cantidad,
            "scryfall_id": e.scryfall_id, "set_code": e.set_code, "numero": e.numero,
            "acabado": e.acabado, "idioma": e.idioma, "proxy": e.proxy,
            "basica": es_tierra_basica(e.carta_nombre),
            "la_tiene": (mazo.dueno, e.carta_nombre) in tiene,
        } for e in entradas]
    resumen["identidad"] = _identidad(resumen["comandantes"])
    faltantes = [
        {k: f[k] for k in ("carta_nombre", "cantidad", "scryfall_id", "acabado")}
        for f in lista if f["seccion"] in SECCIONES_ARMADAS and not f["basica"] and not f["la_tiene"]
    ]
    tasa = cache.tasa()
    costo = costo_de_completar(faltantes, cache.snapshot(), tasa, cargar_indice())
    precios = {c["carta_nombre"]: c for c in costo["cartas"]}
    for fila in lista:
        precio = precios.get(fila["carta_nombre"]) if not fila["la_tiene"] else None
        fila["precio_clp"] = precio["precio_clp"] if precio else None
        fila["origen_precio"] = precio["origen_precio"] if precio else None
        fila["tienda"] = precio["tienda"] if precio else None
    return valor_json({**resumen, "tasa": tasa, "costo": {k: v for k, v in costo.items() if k != "cartas"},
                       "entradas": lista})


class Armado(BaseModel):
    armado: bool
    guardar: bool = True


@router.post("/{mazo_id}/armado")
def cambiar_armado(mazo_id: int, pedido: Armado, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """Marca el mazo como armado (sus cartas pasan a la colección del dueño) o lo vuelve a diseño.

    Con `armado` y sin `guardar` es la vista previa: dice qué entraría, sin escribir nada.
    """
    sesion_catalogo = db_catalogo.sesion_si_hay_catalogo()
    try:
        with cache.sesiones() as sesion:
            if pedido.armado:
                resultado = armar_mazo(sesion, mazo_id, sesion_catalogo, guardar=pedido.guardar)
                respuesta = {**resultado.__dict__,
                             "errores": [{"linea": l, "motivo": m} for l, m in resultado.errores]}
            else:
                respuesta = {"sacadas": desarmar_mazo(sesion, mazo_id)}
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    finally:
        if sesion_catalogo is not None:
            sesion_catalogo.close()
    if pedido.guardar or not pedido.armado:
        cache.invalidar()
    return valor_json({"armado": pedido.armado, "guardado": pedido.guardar, **respuesta})


@router.post("/{mazo_id}/reimportar")
def reimportar(mazo_id: int, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """Vuelve a bajar el mazo de su URL (Moxfield, Archidekt) y lo sincroniza.

    Para los mazos de antes de la F3, que no tienen su lista completa, y para traer los
    cambios de Moxfield. Usa las secciones por defecto (comandante y principal), las mismas
    que propone el importador de *Ajustes*. Un mazo armado no cambia su colección: es una
    foto hasta que se vuelva a armar.
    """
    with cache.sesiones() as sesion:
        try:
            mazo = db_mazos.obtener_mazo(sesion, mazo_id)
        except ValueError as e:
            raise HTTPException(status_code=404, detail=str(e))
        nombre, dueno, url = mazo.nombre, mazo.dueno, mazo.fuente_url
    if not url:
        raise HTTPException(status_code=422, detail="Este mazo no tiene URL de origen: impórtalo de nuevo desde Ajustes.")
    try:
        descargado = descargar_mazo(url)
    except MazoNoDisponible as e:
        raise HTTPException(status_code=502, detail=str(e))
    with cache.sesiones() as sesion:
        try:
            resultado = importar_a_wishlist(sesion, descargado, nombre_mazo=nombre, dueno=dueno)
        except MazoEnConflicto as e:
            raise HTTPException(status_code=409, detail=str(e))
    cache.invalidar()
    return asdict(resultado)
