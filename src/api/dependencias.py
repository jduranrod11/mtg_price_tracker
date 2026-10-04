"""Lo que las rutas sacan del estado de la app: el caché y las sesiones."""

from fastapi import Request
from sqlalchemy.orm import Session

from src.api.cache import CacheDatos


def obtener_cache(request: Request) -> CacheDatos:
    return request.app.state.cache


def abrir_sesion(request: Request) -> Session:
    """Una sesión por operación, como en el dashboard viejo (Reglas #6):
    abrirla, escribir y cerrarla, sin dejarla viva entre pedidos."""
    return request.app.state.cache.sesiones()
