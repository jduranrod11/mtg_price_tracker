"""
La colección de cada persona: qué tiene, cuánto vale y cómo se importa de ManaBox.

F2b de `.claude/rules/coleccion-mazos.md`. La lógica vive en `src/coleccion.py` (leer e
importar el CSV) y `src/analytics/valor_coleccion.py` (el valor en CLP); acá solo se
compone. Las escrituras pasan por los helpers de `src/db/` y cada una invalida el caché
(Reglas #6).

El CSV llega como texto en un JSON, no como archivo multipart: el front lo lee con
`File.text()`, pesa ~100 KB para 600 filas, y así no hace falta una dependencia nueva
para formularios.
"""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from src.analytics.valor_coleccion import cargar_indice, valorizar
from src.api.cache import CacheDatos
from src.api.dependencias import obtener_cache
from src.api.serializar import valor_json
from src.coleccion import ORIGEN_MANABOX, importar_manabox
from src.db import catalogo as db_catalogo
from src.db import coleccion as db_coleccion
from src.db.tasas import TasaCambioNoDisponible, obtener_tasa_vigente
from src.db.wishlist import DUENO_POR_DEFECTO, listar_duenos

router = APIRouter(prefix="/api/coleccion", tags=["coleccion"])

# Los dueños con nombre de la colección (decisión del usuario, 2026-11-15): aparecen
# aunque todavía no tengan nada, para poder importarles la primera lista.
DUENOS_COLECCION = (DUENO_POR_DEFECTO, "Mari")


@router.get("")
def coleccion(dueno: Optional[str] = None, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """Las colecciones: un resumen por persona y, para `dueno`, sus listas y copias valorizadas."""
    with cache.sesiones() as sesion:
        resumen = db_coleccion.resumen_por_dueno(sesion)
        duenos = list(dict.fromkeys([*DUENOS_COLECCION, *listar_duenos(sesion), *resumen]))
        elegido = dueno or duenos[0]
        copias = db_coleccion.copias_de(sesion, elegido)
        listas = db_coleccion.listas_de(sesion, elegido)
        try:
            tasa: Optional[float] = obtener_tasa_vigente(sesion)
        except TasaCambioNoDisponible:
            tasa = None
    indice = cargar_indice()
    valorizadas = valorizar(copias, indice if tasa else None, tasa or 0.0)
    con_valor = [c for c in valorizadas if c["valor_clp"] is not None]
    return valor_json({
        "duenos": duenos,
        "dueno": elegido,
        "resumen": resumen,
        "tasa": tasa,
        "pricelist": indice.fecha if indice else None,
        "valor_clp": sum(c["valor_clp"] for c in con_valor),
        "copias_sin_precio": sum(c["cantidad"] for c in valorizadas if c["valor_clp"] is None),
        "listas": listas,
        "copias": valorizadas,
    })


class Importacion(BaseModel):
    texto: str = Field(min_length=1, description="El CSV de colección exportado de ManaBox")
    dueno: str
    lista: str
    guardar: bool = False


@router.post("/importar")
def importar(pedido: Importacion, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """Importa una lista de ManaBox. Sin `guardar`, es la vista previa: no escribe nada."""
    sesion_catalogo = db_catalogo.sesion_si_hay_catalogo()
    try:
        with cache.sesiones() as sesion:
            resultado = importar_manabox(sesion, pedido.texto, pedido.dueno, pedido.lista,
                                         sesion_catalogo, guardar=pedido.guardar)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    finally:
        if sesion_catalogo is not None:
            sesion_catalogo.close()
    if pedido.guardar:
        cache.invalidar()
    return valor_json({
        "guardado": pedido.guardar,
        "catalogo": sesion_catalogo is not None,
        **resultado.__dict__,
        "errores": [{"linea": linea, "motivo": motivo} for linea, motivo in resultado.errores],
    })


class ListaABorrar(BaseModel):
    dueno: str
    lista: str
    origen: str = ORIGEN_MANABOX


@router.post("/borrar-lista")
def borrar_lista(pedido: ListaABorrar, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """Saca una lista importada entera (una importación equivocada se corrige así)."""
    with cache.sesiones() as sesion:
        borradas = db_coleccion.borrar_lista(sesion, pedido.dueno, pedido.origen, pedido.lista)
    if not borradas:
        raise HTTPException(status_code=404, detail=f"{pedido.dueno} no tiene una lista '{pedido.lista}'.")
    cache.invalidar()
    return {"borradas": borradas}
