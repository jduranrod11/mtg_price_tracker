"""
Entrar y salir (`cuentas.md`). El navegador entra con Google (Firebase Authentication) y manda
el ID token; el servidor lo verifica con Google, busca la persona por su correo y deja una cookie
de sesión firmada. Sin `auth.env` no hay login: `/api/auth/config` lo dice y el front no lo pide.
"""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from src.api import acceso
from src.api.cache import CacheDatos
from src.api.dependencias import obtener_cache
from src.db.personas import persona_por_correo

router = APIRouter(prefix="/api", tags=["sesion"])


def _config(request: Request) -> Optional[acceso.ConfigAuth]:
    return getattr(request.app.state, "auth", None)


@router.get("/auth/config")
def config_publica(request: Request) -> dict:
    """Lo que el login del navegador necesita (todo público: la `apiKey` de Firebase identifica el
    proyecto, no da acceso). `activo` falso: la app no pide login."""
    config = _config(request)
    if config is None:
        return {"activo": False}
    return {"activo": True, "firebase": {"apiKey": config.api_key, "authDomain": config.dominio_auth,
                                         "projectId": config.proyecto}}


class Entrada(BaseModel):
    token: str = Field(min_length=20, max_length=5000)


def _usuario_json(usuario: acceso.Usuario) -> dict:
    return {"persona": usuario.persona, "correo": usuario.correo, "admin": usuario.admin}


@router.post("/sesion")
def entrar(pedido: Entrada, request: Request, respuesta: Response,
           cache: CacheDatos = Depends(obtener_cache)) -> dict:
    config = _config(request)
    if config is None:
        raise HTTPException(404, "Esta app no tiene login.")
    try:
        correo = acceso.verificar_token_google(pedido.token, config.proyecto)
    except ValueError as e:
        raise HTTPException(401, f"Google no validó la cuenta: {e}")
    except ConnectionError as e:
        raise HTTPException(503, str(e))
    with cache.sesiones() as sesion:
        persona = persona_por_correo(sesion, correo)
    if persona is None:
        raise HTTPException(403, f"{correo} no tiene acceso: pídeselo al administrador.")
    # Secure siempre, salvo en este PC por http (http://127.0.0.1): ahí el navegador no la mandaría.
    respuesta.set_cookie(acceso.COOKIE, acceso.firmar_sesion(correo, config.secreto),
                         max_age=acceso.DURACION_SESION, httponly=True, secure=not acceso.es_pedido_local(request),
                         samesite="lax")
    return _usuario_json(acceso.Usuario(correo=correo, persona=persona, admin=correo in config.administradores))


@router.get("/sesion")
def quien_soy(request: Request, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """Quién usa la app. Sin login configurado, el administrador local; con login, 401 sin sesión."""
    config = _config(request)
    if config is None:
        return _usuario_json(acceso.ADMIN_LOCAL)
    correo = acceso.leer_sesion(request.cookies.get(acceso.COOKIE), config.secreto)
    with cache.sesiones() as sesion:
        persona = persona_por_correo(sesion, correo)
    if correo is None or persona is None:
        raise HTTPException(401, "Entra con tu cuenta de Google.")
    return _usuario_json(acceso.Usuario(correo=correo, persona=persona, admin=correo in config.administradores))


@router.delete("/sesion")
def salir(respuesta: Response) -> dict:
    respuesta.delete_cookie(acceso.COOKIE)
    return {"ok": True}
