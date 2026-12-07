"""Cómo recibe cada persona de cada tienda (2026-12-07).

Decisión del usuario con la app abierta a amigos: retiro o envío es de cada uno («yo no puedo
decidir si comprar en una tienda particular es más beneficioso para todos o solo para mí»).
Qué modalidades ofrece cada tienda y cuánto cuestan lo sigue configurando el administrador en
*Ajustes*; aquí cada persona elige entre ellas, y eso re-evalúa su carrito (Reglas #7: es
configuración). Escribe solo por `src.db.entregas` (Reglas #6).
"""

from typing import List

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from src.api.acceso import persona_configura, usuario_de
from src.api.cache import CacheDatos
from src.api.dependencias import obtener_cache
from src.db.entregas import (
    MODALIDADES, ModalidadDesconocida, elecciones_de, elegir_entrega, entregas_por_tienda, es_del_administrador,
    listar_entregas,
)
from src.db.tiendas import listar_tiendas
from src.db.wishlist import DUENO_POR_DEFECTO

router = APIRouter(prefix="/api", tags=["entregas"])


def _persona(request: Request) -> str:
    return persona_configura(usuario_de(request)) or DUENO_POR_DEFECTO


@router.get("/entregas")
def mis_entregas(request: Request, cache: CacheDatos = Depends(obtener_cache)) -> List[dict]:
    """Cada tienda activa que declara modalidades: sus opciones y con cuál se te compara."""
    persona = _persona(request)
    with cache.sesiones() as sesion:
        elegidas = entregas_por_tienda(sesion, persona)
        propias = {} if es_del_administrador(persona) else elecciones_de(sesion, persona)
        filas = []
        for tienda in listar_tiendas(sesion, solo_activas=True):
            opciones = listar_entregas(sesion, tienda.id)
            if not opciones:
                continue   # Card Kingdom (Reglas #7) y tiendas sin condiciones declaradas
            elegida = elegidas.get(tienda.id)
            filas.append({
                "tienda_id": tienda.id, "tienda": tienda.nombre, "url": tienda.url_base,
                "elegida": elegida.modalidad if elegida else None,
                # Si la eligió la persona o es la que se supone (envío a domicilio).
                "por_defecto": not es_del_administrador(persona) and tienda.id not in propias,
                "opciones": [{
                    "modalidad": e.modalidad, "etiqueta": MODALIDADES.get(e.modalidad, e.modalidad),
                    "costo": float(e.costo or 0), "gratis_desde": e.gratis_desde, "plazo_dias": e.plazo_dias,
                    "comuna": e.comuna or "",
                } for e in sorted(opciones, key=lambda e: (float(e.costo or 0), e.id))],
            })
    return filas


class Eleccion(BaseModel):
    modalidad: str


@router.put("/entregas/{tienda_id}")
def elegir(tienda_id: int, eleccion: Eleccion, request: Request, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """Cómo recibes de esta tienda. Re-evalúa tu carrito, también con las corridas ya cargadas."""
    with cache.sesiones() as sesion:
        try:
            elegir_entrega(sesion, _persona(request), tienda_id, eleccion.modalidad)
        except ModalidadDesconocida as e:
            raise HTTPException(422, str(e))
    cache.invalidar()
    return {"ok": True}
