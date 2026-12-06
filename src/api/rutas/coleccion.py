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
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from src.analytics.valor_coleccion import cargar_indice, resumir, valorizar
from src.api.acceso import exigir_propia, persona_de, usuario_de
from src.api.cache import CacheDatos
from src.api.dependencias import obtener_cache
from src.api.serializar import valor_json
from src.coleccion import DUENOS_COLECCION, ORIGEN_MANABOX, importar_manabox
from src.db import catalogo as db_catalogo
from src.db import coleccion as db_coleccion
from src.db.modelos_catalogo import CartaOracle
from src.db.models import Copia
from src.db.personas import listar_personas
from src.db.wishlist import validar_dueno

router = APIRouter(prefix="/api/coleccion", tags=["coleccion"])

@router.get("")
def coleccion(request: Request, dueno: Optional[str] = None, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """Las colecciones: un resumen por persona y, para `dueno`, sus listas y copias valorizadas.
    Un amigo ve solo la suya (`cuentas.md`)."""
    usuario = usuario_de(request)
    dueno = persona_de(usuario, dueno)
    with cache.sesiones() as sesion:
        resumen = db_coleccion.resumen_por_dueno(sesion)
        # Las personas (`dim_persona`, `compras.md`): una recién creada aparece aunque no tenga nada.
        duenos = list(dict.fromkeys([*DUENOS_COLECCION, *(p["nombre"] for p in listar_personas(sesion)), *resumen]))
        if not usuario.admin:
            duenos = [usuario.persona]
            resumen = {k: v for k, v in resumen.items() if k == usuario.persona}
        elegido = dueno or duenos[0]
        # Copias físicas: una carta que el usuario mueve entre mazos armados cuenta una vez.
        copias = db_coleccion.fisicas(db_coleccion.copias_de(sesion, elegido))
        listas = db_coleccion.listas_de(sesion, elegido)
    tasa = cache.tasa()
    indice = cargar_indice()
    valorizadas = valorizar(copias, indice if tasa else None, tasa or 0.0)
    return valor_json({
        "duenos": duenos,
        "dueno": elegido,
        "resumen": resumen,
        "tasa": tasa,
        "pricelist": indice.fecha if indice else None,
        **resumir(valorizadas),
        "listas": listas,
        "copias": valorizadas,
    })


class Importacion(BaseModel):
    texto: str = Field(min_length=1, max_length=5_000_000, description="El CSV de colección exportado de ManaBox")
    dueno: str
    lista: str
    guardar: bool = False


@router.post("/importar")
def importar(pedido: Importacion, request: Request, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """Importa una lista de ManaBox. Sin `guardar`, es la vista previa: no escribe nada."""
    pedido.dueno = persona_de(usuario_de(request), pedido.dueno) or pedido.dueno   # `cuentas.md`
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
def borrar_lista(pedido: ListaABorrar, request: Request, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """Saca una lista importada entera (una importación equivocada se corrige así)."""
    pedido.dueno = persona_de(usuario_de(request), pedido.dueno) or pedido.dueno   # `cuentas.md`
    with cache.sesiones() as sesion:
        borradas = db_coleccion.borrar_lista(sesion, pedido.dueno, pedido.origen, pedido.lista)
    if not borradas:
        raise HTTPException(status_code=404, detail=f"{pedido.dueno} no tiene una lista '{pedido.lista}'.")
    cache.invalidar()
    return {"borradas": borradas}


# --- Una carta suelta (F3) ------------------------------------------------------------

def _catalogo_o_409() -> Session:
    sesion = db_catalogo.sesion_si_hay_catalogo()
    if sesion is None:
        raise HTTPException(status_code=409,
                            detail="El catálogo de Scryfall no está cargado: uv run scripts/actualizar_catalogo.py")
    return sesion


@router.get("/buscar")
def buscar_carta(q: str) -> dict:
    """Nombres de cartas para el buscador de una carta suelta (catálogo local, sin red)."""
    sesion = _catalogo_o_409()
    try:
        return {"cartas": db_catalogo.buscar_nombres(sesion, q)}
    finally:
        sesion.close()


@router.get("/impresiones")
def impresiones(nombre: str) -> dict:
    """Las impresiones de una carta, para elegir cuál es la copia."""
    sesion = _catalogo_o_409()
    try:
        filas = db_catalogo.impresiones_de(sesion, nombre)
        return valor_json({"impresiones": [{
            "scryfall_id": i.scryfall_id, "set_code": i.set_code, "set_nombre": i.set_nombre, "numero": i.numero,
            "acabados": [a for a in i.acabados.split(",") if a], "idioma": i.idioma, "lanzada": i.lanzada,
        } for i in filas]})
    finally:
        sesion.close()


class CartaSuelta(BaseModel):
    dueno: str
    scryfall_id: str
    acabado: str = Field("nonfoil", pattern="^(nonfoil|foil|etched)$")
    idioma: str = Field("en", min_length=2, max_length=3)
    estado: str = Field("NM", pattern="^(NM|LP|MP|HP|DM)$")
    cantidad: int = Field(1, ge=1, le=999)


@router.post("/carta")
def agregar_carta(pedido: CartaSuelta, request: Request, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """Suma una carta suelta a la lista "Sueltas" de una persona."""
    pedido.dueno = persona_de(usuario_de(request), pedido.dueno) or pedido.dueno   # `cuentas.md`
    sesion_catalogo = _catalogo_o_409()
    try:
        impresion = db_catalogo.impresion_por_id(sesion_catalogo, pedido.scryfall_id)
        if impresion is None:
            raise HTTPException(status_code=404, detail="Esa impresión no está en el catálogo de Scryfall.")
        acabados = [a for a in impresion.acabados.split(",") if a]
        if acabados and pedido.acabado not in acabados:
            raise HTTPException(status_code=422, detail=(
                f"{impresion.set_code.upper()} #{impresion.numero} no existe en {pedido.acabado}: "
                f"solo en {', '.join(acabados)}."))
        carta = sesion_catalogo.get(CartaOracle, impresion.oracle_id)
        copia = {
            "scryfall_id": impresion.scryfall_id, "oracle_id": impresion.oracle_id,
            "carta_nombre": carta.nombre if carta is not None else "", "set_code": impresion.set_code,
            "set_nombre": impresion.set_nombre, "numero": impresion.numero, "acabado": pedido.acabado,
            "idioma": pedido.idioma.lower(), "estado": pedido.estado, "cantidad": pedido.cantidad,
            "proxy": False, "firmada": False, "alterada": False, "mal_impresa": False,
            "precio_compra": None, "moneda_compra": None, "agregada_utc": datetime.now(timezone.utc),
        }
    finally:
        sesion_catalogo.close()
    try:
        dueno = validar_dueno(pedido.dueno)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    with cache.sesiones() as sesion:
        cantidad = db_coleccion.agregar_copia(sesion, dueno, copia)
    cache.invalidar()
    return {"carta": copia["carta_nombre"], "lista": db_coleccion.LISTA_SUELTAS, "cantidad": cantidad}


class CartaAQuitar(BaseModel):
    id: int
    cantidad: int = Field(1, ge=1, le=999)


@router.post("/carta/quitar")
def quitar_carta(pedido: CartaAQuitar, request: Request, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """Saca una carta suelta (se agregó por error, o ya no se tiene)."""
    with cache.sesiones() as sesion:
        copia = sesion.get(Copia, pedido.id)
        exigir_propia(usuario_de(request), copia.dueno if copia is not None else usuario_de(request).persona)
        try:
            quedan = db_coleccion.quitar_copia_suelta(sesion, pedido.id, pedido.cantidad)
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))
    cache.invalidar()
    return {"quedan": quedan}

