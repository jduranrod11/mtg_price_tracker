"""
"La compré" y las personas (`compras.md`, 2026-11-21).

Registrar una compra parte de una oferta del snapshot vigente: el servidor la vuelve a
encontrar y la mide con `dolar_efectivo.medir_oferta` (Reglas #4: el número no lo calcula ni el
front ni esta ruta), resuelve la impresión contra el catálogo y escribe por los helpers de
`src/db/` (Reglas #6). Las estadísticas suman lo guardado (`src/analytics/compras.py`).
"""
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from src.analytics import compras as analitica_compras
from src.analytics.dolar_efectivo import CANASTA_CARTAS, dolar_efectivo_de, medir_oferta
from src.api.acceso import exigir_propia, persona_de, usuario_de
from src.api.cache import CacheDatos
from src.api.dependencias import obtener_cache
from src.api.serializar import valor_json
from src.db import catalogo as db_catalogo
from src.db import compras as db_compras
from src.db import personas as db_personas
from src.db.modelos_catalogo import CartaOracle, Impresion
from src.db.models import Compra

router = APIRouter(prefix="/api", tags=["compras"])


# --- Personas -------------------------------------------------------------------------

@router.get("/personas")
def personas(request: Request, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    usuario = usuario_de(request)
    with cache.sesiones() as sesion:
        lista = db_personas.listar_personas(sesion)
    # Un amigo se ve solo a sí mismo (`cuentas.md`): ni los nombres ni los correos de los demás.
    return {"personas": lista if usuario.admin else [p for p in lista if p["nombre"] == usuario.persona]}


class NuevaPersona(BaseModel):
    nombre: str = Field(min_length=1, max_length=40)
    correo: Optional[str] = Field(None, max_length=120)


@router.post("/personas", status_code=201)
def crear_persona(pedido: NuevaPersona, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    with cache.sesiones() as sesion:
        try:
            fila = db_personas.crear_persona(sesion, pedido.nombre, pedido.correo)
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))
        respuesta = {"nombre": fila.nombre, "correo": fila.correo}
    cache.invalidar()
    return respuesta


# --- La impresión de una oferta -------------------------------------------------------

def _impresion_json(i: Impresion, carta: str) -> dict:
    return {"scryfall_id": i.scryfall_id, "carta": carta, "set_code": i.set_code, "set_nombre": i.set_nombre,
            "numero": i.numero, "idioma": i.idioma, "acabados": [a for a in i.acabados.split(",") if a],
            "lanzada": i.lanzada}


@router.get("/compras/impresiones")
def impresiones_de_oferta(carta: str, edicion: Optional[str] = None) -> dict:
    """Las impresiones de la carta, con las que calzan con la edición de la oferta primero: el
    formulario propone la primera y deja cambiarla. Sin catálogo (o un token), la lista vacía:
    la compra deja la marca "ya la tengo" en vez de una copia."""
    sesion = db_catalogo.sesion_si_hay_catalogo()
    if sesion is None:
        return {"impresiones": [], "calzan": 0, "catalogo": False}
    try:
        lista, calzan = db_catalogo.impresiones_para_edicion(sesion, carta, edicion)
        return valor_json({"impresiones": [_impresion_json(i, carta) for i in lista[:60]], "calzan": calzan,
                           "catalogo": True})
    finally:
        sesion.close()


# --- Registrar, anular y listar ---------------------------------------------------------

ACABADO_COPIA = {"foil": "foil", "etched": "etched"}   # el resto, nonfoil (como Scryfall)


class NuevaCompra(BaseModel):
    persona: str = Field(min_length=1, max_length=40)
    carta: str
    # La oferta, como la mostró el panel (`/api/cartas/{carta}/ofertas`).
    tienda: str
    url: Optional[str] = None
    edicion: Optional[str] = None
    idioma: Optional[str] = None
    estado: Optional[str] = None
    acabado: Optional[str] = None
    precio: float = Field(ge=0)
    canasta: int = Field(CANASTA_CARTAS, ge=1, le=50)
    cantidad: int = Field(1, ge=1, le=99)
    pagado: Optional[float] = Field(None, ge=0)        # por unidad; sin él, el costo real
    scryfall_id: Optional[str] = Field(None, max_length=40)


@router.post("/compras", status_code=201)
def registrar_compra(pedido: NuevaCompra, request: Request, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    pedido.persona = persona_de(usuario_de(request), pedido.persona) or pedido.persona   # `cuentas.md`
    if "cardkingdom" in pedido.tienda.lower():
        raise HTTPException(status_code=409, detail="Card Kingdom es la referencia de precio, no una compra (Reglas #7).")
    tasa = cache.tasa()
    if not tasa:
        raise HTTPException(status_code=409, detail="No hay tasa de cambio vigente (Reglas #3).")
    # Primero quién: el snapshot de una persona que no existe no debe quedar en el caché.
    with cache.sesiones() as sesion:
        if not db_personas.es_persona(sesion, pedido.persona):
            raise HTTPException(status_code=422, detail=f"No hay ninguna persona '{pedido.persona}'.")
    # Con la entrega y los rechazos de quien compra (2026-12-07).
    medida = medir_oferta(cache.snapshot(pedido.persona), pedido.carta, pedido.tienda, pedido.url, pedido.edicion,
                          pedido.idioma, pedido.estado, pedido.acabado, pedido.precio, tasa, pedido.canasta)
    if medida is None:
        raise HTTPException(status_code=409, detail="Esa oferta ya no está en los precios vigentes: recarga la carta.")
    pagado = pedido.pagado if pedido.pagado is not None else medida["costo_real"]
    copia = _copia(pedido, pagado) if pedido.scryfall_id else None
    datos = {
        "persona": pedido.persona, "carta_nombre": pedido.carta, "tienda": pedido.tienda, "pedido": medida["pedido"],
        "url_oferta": pedido.url, "edicion": pedido.edicion, "idioma": pedido.idioma, "acabado": pedido.acabado,
        "estado": pedido.estado, "cantidad": pedido.cantidad, "precio_publicado": medida["precio"],
        "costo_real": medida["costo_real"], "pagado": pagado, "precio_ck_clp": medida["precio_ck_clp"],
        "ck_usd": medida["ck_usd"], "tasa": tasa, "dolar_efectivo": dolar_efectivo_de(pagado, medida["ck_usd"]),
        "comparabilidad": medida["comparabilidad"], "canasta": pedido.canasta,
    }
    with cache.sesiones() as sesion:
        try:
            compra = db_compras.registrar_compra(sesion, datos, copia)
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))
        respuesta = _compra_json(compra)
    cache.invalidar()
    return respuesta


def _copia(pedido: NuevaCompra, pagado: float) -> dict:
    """La copia para la lista «Compras»: la impresión elegida (validada contra el catálogo y
    contra la carta), con el acabado, idioma y estado de la oferta."""
    sesion = db_catalogo.sesion_si_hay_catalogo()
    if sesion is None:
        raise HTTPException(status_code=409, detail="El catálogo de Scryfall no está cargado: "
                                                    "uv run scripts/actualizar_catalogo.py")
    try:
        impresion = db_catalogo.impresion_por_id(sesion, pedido.scryfall_id)
        carta = sesion.get(CartaOracle, impresion.oracle_id) if impresion is not None else None
        nombres = {pedido.carta, pedido.carta.split(" // ")[0]}
        if impresion is None or carta is None or (carta.nombre not in nombres and carta.nombre.split(" // ")[0] not in nombres):
            raise HTTPException(status_code=422, detail="Esa impresión no es de esta carta.")
        acabado = ACABADO_COPIA.get((pedido.acabado or "").lower(), "nonfoil")
        acabados = [a for a in impresion.acabados.split(",") if a]
        if acabados and acabado not in acabados:
            raise HTTPException(status_code=422, detail=(
                f"{impresion.set_code.upper()} #{impresion.numero} no existe en {acabado}: solo en {', '.join(acabados)}."))
        return {
            # Con el nombre de la oferta; `agregar_copia` lo pasa al guardado (`src/db/nombres.py`):
            # `quien_la_tiene` calza por nombre, y una doble se guarda por su cara de adelante.
            "scryfall_id": impresion.scryfall_id, "oracle_id": impresion.oracle_id, "carta_nombre": pedido.carta,
            "set_code": impresion.set_code, "set_nombre": impresion.set_nombre, "numero": impresion.numero,
            "acabado": acabado, "idioma": (pedido.idioma or "en").lower(), "estado": pedido.estado or "NM",
            "cantidad": pedido.cantidad, "proxy": False, "firmada": False, "alterada": False, "mal_impresa": False,
            "precio_compra": pagado, "moneda_compra": "CLP", "agregada_utc": datetime.now(timezone.utc),
        }
    finally:
        sesion.close()


def _iso_utc(valor: Optional[datetime]) -> Optional[str]:
    """SQLite devuelve las marcas sin zona aunque se guarden en UTC: viajan con la zona, y el front
    las pasa a hora local (Base de datos)."""
    if valor is None:
        return None
    return (valor.replace(tzinfo=timezone.utc) if valor.tzinfo is None else valor).isoformat()


def _compra_json(c: Compra) -> dict:
    return {
        "id": c.id, "comprada": _iso_utc(c.comprada_utc), "persona": c.persona, "carta": c.carta_nombre,
        "tienda": c.tienda.nombre if c.tienda is not None else None, "pedido": c.pedido, "url": c.url_oferta,
        "edicion": c.edicion, "idioma": c.idioma, "acabado": c.acabado, "estado": c.estado, "cantidad": c.cantidad,
        "precio_publicado": c.precio_publicado, "costo_real": c.costo_real, "pagado": c.pagado,
        "precio_ck_clp": c.precio_ck_clp, "ck_usd": c.ck_usd, "tasa": c.tasa, "dolar_efectivo": c.dolar_efectivo,
        "comparabilidad": c.comparabilidad, "destino": c.destino, "set_code": c.set_code, "numero": c.numero,
        "anulada": _iso_utc(c.anulada_utc),
    }


@router.post("/compras/{compra_id}/anular")
def anular_compra(compra_id: int, request: Request, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    with cache.sesiones() as sesion:
        propia = sesion.get(Compra, compra_id)
        if propia is not None:
            exigir_propia(usuario_de(request), propia.persona)
        try:
            compra = db_compras.anular_compra(sesion, compra_id)
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))
        respuesta = _compra_json(compra)
    cache.invalidar()
    return respuesta


@router.get("/compras")
def compras(request: Request, persona: Optional[str] = None, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """Las compras (también las anuladas, marcadas) y sus estadísticas, de todos o de una persona.
    Un amigo, solo las suyas (`cuentas.md`)."""
    persona = persona_de(usuario_de(request), persona)
    with cache.sesiones() as sesion:
        filas = [_compra_json(c) for c in db_compras.listar_compras(sesion, persona)]
    resumen = analitica_compras.resumen(filas)
    resumen["mejor_tienda"] = analitica_compras.mejor_tienda(resumen["por_tienda"])
    return {"compras": filas, **resumen}
