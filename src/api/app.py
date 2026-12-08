"""
La app web: API JSON sobre la analítica, más el front compilado (`web/dist`).

Reemplaza al dashboard de Streamlit. La diferencia de fondo no es estética:
Streamlit re-ejecutaba el script entero —las cinco pestañas— en cada clic, y
cacheaba con un TTL que obligaba a recargar el historial cada minuto. Acá cada
vista pide solo lo suyo, y el caché vive mientras la base no cambie
(`src/api/cache.py`).

En desarrollo el front corre aparte (`npm run dev` en `web/`, con proxy a esta
API). En uso normal se compila una vez y esta misma app lo sirve:

    uv run scripts/servidor.py
"""

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Callable, Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker

from src.api import acceso, vista_previa
from src.api.cache import CacheDatos
from src.api.rutas import (ajustes, busqueda, coleccion, compras, entregas, evolucion, imagenes, mazos, mercado,
                            operacion, sesion, sondeos, whatsapp)
from src.utils.logger import get_logger

logger = get_logger(__name__)

RAIZ = Path(__file__).resolve().parent.parent.parent
WEB_DIST = RAIZ / "web" / "dist"


def crear_app(
    engine: Optional[Engine] = None,
    sesiones: Optional[sessionmaker] = None,
    vigilar: bool = True,
    web_dist: Optional[Path] = WEB_DIST,
    auth: Optional[acceso.ConfigAuth] = None,
    avisar_solicitud: Optional[Callable[[str, Optional[str]], None]] = None,
) -> FastAPI:
    """Arma la app. Las pruebas pasan su motor temporal y apagan el hilo vigía.

    El login (`cuentas.md`) sale de `auth.env`; `auth` lo reemplaza en las pruebas. Sin ninguno
    de los dos, la app no pide login, como siempre."""
    if engine is None:
        from src.db import engine as engine_por_defecto
        from src.db import SessionLocal

        engine = engine_por_defecto
        sesiones = sesiones or SessionLocal
        # Solo la app de verdad avisa por Telegram: las pruebas pasan su motor y no mandan nada.
        avisar_solicitud = avisar_solicitud or avisar_solicitud_por_telegram
    cache = CacheDatos(engine, sesiones)

    @asynccontextmanager
    async def ciclo_de_vida(app: FastAPI):
        if vigilar:
            cache.vigilar()
        yield
        cache.cerrar()

    config_auth = auth if auth is not None else acceso.leer_config()
    # Con login, el mapa de la API (`/docs`, `/openapi.json`) no queda a la vista de internet.
    sin_docs = {"docs_url": None, "redoc_url": None, "openapi_url": None} if config_auth else {}
    app = FastAPI(title="MTG Price Tracker", version="2.0.0", lifespan=ciclo_de_vida, **sin_docs)
    app.state.cache = cache
    app.state.auth = config_auth
    app.state.avisar_solicitud = avisar_solicitud

    def buscar_persona(correo: str) -> Optional[str]:
        from src.db.personas import persona_por_correo

        with cache.sesiones() as s:
            return persona_por_correo(s, correo)

    def existe_persona(nombre: str) -> bool:
        from src.db.personas import es_persona

        with cache.sesiones() as s:
            return es_persona(s, nombre)

    app.add_middleware(acceso.MiddlewareSesion, config=app.state.auth, buscar_persona=buscar_persona,
                       existe_persona=existe_persona)
    app.include_router(sesion.router)
    app.include_router(sesion.router_firebase)   # antes del front, que atiende todo lo demás

    app.include_router(operacion.router)
    app.include_router(mercado.router)
    app.include_router(evolucion.router)
    app.include_router(busqueda.router)
    app.include_router(ajustes.router)
    app.include_router(imagenes.router)
    app.include_router(whatsapp.router)
    app.include_router(sondeos.router)
    app.include_router(coleccion.router)
    app.include_router(mazos.router)
    app.include_router(compras.router)
    app.include_router(entregas.router)

    if web_dist is not None and (web_dist / "index.html").exists():
        _servir_front(app, web_dist)
    return app


def _servir_front(app: FastAPI, web_dist: Path) -> None:
    """El build de Vite: los assets con nombre versionado y el resto al index.

    Es una SPA con rutas del lado del cliente (`/actualizar`, `/buscar`...):
    recargar en una de ellas tiene que devolver el index, no un 404.
    """
    assets = web_dist / "assets"
    if assets.exists():
        app.mount("/assets", StaticFiles(directory=assets), name="assets")
    index = web_dist / "index.html"

    @app.get("/{ruta:path}", include_in_schema=False)
    def front(ruta: str) -> Response:
        if ruta.startswith("api/"):
            raise HTTPException(404, "Ruta de API inexistente.")
        archivo = (web_dist / ruta).resolve()
        if ruta and archivo.is_file() and web_dist.resolve() in archivo.parents:
            return FileResponse(archivo)
        # El enlace de un mazo compartido, con su vista previa para WhatsApp y Telegram (que lo
        # piden sin sesión): solo el nombre y la imagen del comandante (`vista_previa.py`).
        mazo = vista_previa.RUTA_MAZO.match(ruta)
        if mazo:
            with app.state.cache.sesiones() as sesion:
                meta = vista_previa.meta_de_mazo(sesion, int(mazo.group(1)))
            if meta:
                return HTMLResponse(vista_previa.con_meta(index.read_text(encoding="utf-8"), meta),
                                    headers={"Cache-Control": "no-cache"})
        return FileResponse(index, headers={"Cache-Control": "no-cache"})


def avisar_solicitud_por_telegram(correo: str, nombre: Optional[str]) -> None:
    """Le avisa al administrador por el mismo chat de las alertas (`telegram.env`) que alguien pidió
    entrar. En un hilo: Telegram puede tardar y quien pidió acceso no tiene por qué esperarlo."""
    import html
    import threading

    from src.alertas import enviar_telegram, leer_config

    config = leer_config()
    if config is None:
        return
    quien = f"{html.escape(nombre)} ({html.escape(correo)})" if nombre else html.escape(correo)
    texto = (f"🔑 <b>Solicitud de acceso</b>\n{quien} quiere entrar a la app.\n"
             "Apruébala o recházala desde el menú de tu nombre, en la app.")

    def _enviar() -> None:
        try:
            enviar_telegram(config, texto)
        except Exception as e:
            logger.warning(f"No se pudo avisar por Telegram la solicitud de {correo}: {e}")

    threading.Thread(target=_enviar, daemon=True).start()
