"""
Entrar y salir (`cuentas.md`). El navegador entra con Google (Firebase Authentication) y manda
el ID token; el servidor lo verifica con Google, busca la persona por su correo y deja una cookie
de sesión firmada. Sin `auth.env` no hay login: `/api/auth/config` lo dice y el front no lo pide.
"""
import re
from datetime import datetime, timezone
from typing import Optional

import httpx

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from src.api import acceso
from src.api.cache import CacheDatos
from src.api.dependencias import obtener_cache
from src.db import solicitudes as db_solicitudes
from src.db.models import SolicitudAcceso
from src.db.personas import es_persona, persona_por_correo
from src.utils.logger import get_logger

logger = get_logger(__name__)

router = APIRouter(prefix="/api", tags=["sesion"])
# Fuera de /api: el login de Firebase pide sus rutas en la raíz del dominio.
router_firebase = APIRouter(tags=["sesion"])


def _config(request: Request) -> Optional[acceso.ConfigAuth]:
    return getattr(request.app.state, "auth", None)


@router.get("/auth/config")
def config_publica(request: Request) -> dict:
    """Lo que el login del navegador necesita (todo público: la `apiKey` de Firebase identifica el
    proyecto, no da acceso). `activo` falso: la app no pide login."""
    config = _config(request)
    if config is None:
        return {"activo": False}
    # Desde fuera del PC, el login de Google corre en el dominio de la app (`/__/auth/`, que esta app
    # reenvía a Firebase): con `<proyecto>.firebaseapp.com`, Safari y los navegadores dentro de las
    # apps (Telegram, WhatsApp) aíslan su almacenamiento y el resultado nunca vuelve ("missing initial
    # state", el primer login de Mari en su iPhone, 2026-12-06).
    # Sin puerto y en minúsculas: Google compara la dirección de retorno letra por letra
    # (`redirect_uri_mismatch` desde el navegador de Telegram, 2026-12-06).
    host = (request.headers.get("host") or "").split(":")[0].strip().lower()
    dominio = config.dominio_auth if acceso.es_pedido_local(request) or not host else host
    return {"activo": True, "firebase": {"apiKey": config.api_key, "authDomain": dominio,
                                         "projectId": config.proyecto}}


# Lo que el login de Firebase pide en el dominio del `authDomain`: el manejador y su configuración.
_RUTAS_DE_FIREBASE = re.compile(r"^(auth/[A-Za-z0-9_./-]*|firebase/init\.json)$")


@router_firebase.get("/__/{ruta:path}", include_in_schema=False)
def proxy_firebase(ruta: str, request: Request) -> Response:
    """Reenvía `/__/auth/...` a `<proyecto>.firebaseapp.com` (la "opción 3" de Firebase para los
    navegadores que aíslan el almacenamiento). Solo esas rutas: no es un proxy abierto."""
    config = _config(request)
    if config is None or not _RUTAS_DE_FIREBASE.match(ruta) or ".." in ruta:
        raise HTTPException(404)
    destino = f"https://{config.proyecto}.firebaseapp.com/__/{ruta}"
    try:
        respuesta = httpx.get(destino, params=dict(request.query_params), timeout=15, follow_redirects=False)
    except httpx.HTTPError as e:
        raise HTTPException(502, f"Firebase no respondió: {e}")
    encabezados = {k: v for k, v in respuesta.headers.items()
                   if k.lower() in ("content-type", "cache-control", "location", "content-security-policy")}
    return Response(respuesta.content, status_code=respuesta.status_code, headers=encabezados)


class Entrada(BaseModel):
    token: str = Field(min_length=20, max_length=5000)


def _usuario_json(usuario: acceso.Usuario) -> dict:
    return {"persona": usuario.persona, "correo": usuario.correo, "admin": usuario.admin,
            "viendo_como": usuario.viendo_como}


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
            _pedir_acceso(request, sesion, correo, acceso.nombre_del_token(pedido.token))
    # Secure siempre, salvo en este PC por http (http://127.0.0.1): ahí el navegador no la mandaría.
    respuesta.set_cookie(acceso.COOKIE, acceso.firmar_sesion(correo, config.secreto),
                         max_age=acceso.DURACION_SESION, httponly=True, secure=not acceso.es_pedido_local(request),
                         samesite="lax")
    # Entrar es empezar de cero: una vista «ver como» que sobrevivió (el navegador restaura las cookies
    # de sesión) no se hereda (lo encontró `revisor-reglas`).
    respuesta.delete_cookie(acceso.COOKIE_VER_COMO)
    return _usuario_json(acceso.Usuario(correo=correo, persona=persona, admin=correo in config.administradores))


def _pedir_acceso(request: Request, sesion: Session, correo: str, nombre: Optional[str]) -> None:
    """Una cuenta de Google sin acceso queda como solicitud (2026-12-07): el administrador la aprueba
    o la rechaza desde su menú, y la primera vez le llega un aviso. Siempre termina en 403 (o 429)."""
    try:
        solicitud, nueva = db_solicitudes.registrar_solicitud(sesion, correo, nombre)
    except db_solicitudes.DemasiadasSolicitudes:
        raise HTTPException(429, "Hay demasiadas solicitudes esperando. Avísale al administrador.")
    if solicitud.estado == db_solicitudes.RECHAZADA:
        raise HTTPException(403, f"El administrador no le dio acceso a {correo}.")
    avisar = getattr(request.app.state, "avisar_solicitud", None)
    if nueva and avisar is not None:
        try:
            avisar(correo, solicitud.nombre_google)
        except Exception as e:   # el aviso es un extra: la solicitud ya quedó anotada
            logger.warning(f"No se pudo avisar la solicitud de {correo}: {e}")
    raise HTTPException(403, f"Listo, {correo} pidió acceso. Cuando el administrador lo apruebe, "
                             "vuelve a entrar con Google.")


@router.get("/sesion")
def quien_soy(request: Request, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """Quién usa la app. Sin login configurado, el administrador local; con login, 401 sin sesión."""
    config = _config(request)
    if config is None:
        # Sin login, el middleware ya resolvió «ver como» (si lo hay).
        return _usuario_json(acceso.usuario_de(request))
    correo = acceso.leer_sesion(request.cookies.get(acceso.COOKIE), config.secreto)
    with cache.sesiones() as sesion:
        persona = persona_por_correo(sesion, correo)
        if correo is None or persona is None:
            raise HTTPException(401, "Entra con tu cuenta de Google.")
        usuario = acceso.aplicar_ver_como(
            acceso.Usuario(correo=correo, persona=persona, admin=correo in config.administradores),
            acceso.nombre_ver_como(request), lambda nombre: es_persona(sesion, nombre))
    return _usuario_json(usuario)


@router.delete("/sesion")
def salir(respuesta: Response) -> dict:
    respuesta.delete_cookie(acceso.COOKIE)
    respuesta.delete_cookie(acceso.COOKIE_VER_COMO)
    return {"ok": True}


class VerComo(BaseModel):
    persona: str = Field(min_length=1, max_length=100)   # como un dueño de mazo


@router.post("/sesion/ver-como")
def ver_como(pedido: VerComo, request: Request, respuesta: Response,
             cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """El administrador pasa a usar la app como la ve `persona` (sus datos, sin permisos de
    administrador) hasta que vuelva. También sirve para cambiar de persona mientras ya ve como otra."""
    usuario = acceso.usuario_de(request)
    if not (usuario.admin or usuario.viendo_como):
        raise HTTPException(403, "Eso lo hace solo el administrador.")
    with cache.sesiones() as sesion:
        if not es_persona(sesion, pedido.persona):
            raise HTTPException(404, f"No hay nadie llamado '{pedido.persona}'.")
    # Sin `max_age`: dura lo que el navegador abierto, como precaución para no quedarse sin querer.
    respuesta.set_cookie(acceso.COOKIE_VER_COMO, acceso.valor_ver_como(pedido.persona), httponly=True,
                         secure=not acceso.es_pedido_local(request), samesite="lax")
    return _usuario_json(acceso.Usuario(correo=usuario.correo, persona=pedido.persona, admin=False,
                                        viendo_como=True))


@router.delete("/sesion/ver-como")
def dejar_de_ver_como(respuesta: Response) -> dict:
    """Vuelve a la vista propia (de administrador). Pide sesión, como todo `/api`, pero no permisos:
    solo borra una cookie."""
    respuesta.delete_cookie(acceso.COOKIE_VER_COMO)
    return {"ok": True}


# --- Solicitudes de acceso (2026-12-07): solo el administrador (`RUTAS_DE_ADMINISTRADOR`) --------

def _utc(valor: Optional[datetime]) -> Optional[str]:
    """SQLite devuelve las fechas sin zona: son UTC (`base-de-datos.md`), y así lo dice el JSON."""
    if valor is None:
        return None
    return (valor.replace(tzinfo=timezone.utc) if valor.tzinfo is None else valor).isoformat()


def _solicitud_json(s: SolicitudAcceso) -> dict:
    return {"id": s.id, "correo": s.correo, "nombre_google": s.nombre_google, "estado": s.estado,
            "creada": _utc(s.creada_utc), "ultimo_intento": _utc(s.ultimo_intento_utc)}


@router.get("/solicitudes")
def solicitudes(cache: CacheDatos = Depends(obtener_cache)) -> dict:
    with cache.sesiones() as sesion:
        return {"solicitudes": [_solicitud_json(s) for s in db_solicitudes.listar_solicitudes(sesion)]}


class Aprobacion(BaseModel):
    nombre: str = Field(min_length=1, max_length=40)


@router.post("/solicitudes/{id_solicitud}/aprobar")
def aprobar(id_solicitud: int, pedido: Aprobacion, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """Le da acceso con este nombre: desde su próximo «Entrar con Google» ve lo suyo."""
    with cache.sesiones() as sesion:
        try:
            persona = db_solicitudes.aprobar_solicitud(sesion, id_solicitud, pedido.nombre)
        except LookupError as e:
            raise HTTPException(404, str(e))
        except ValueError as e:
            raise HTTPException(422, str(e))
        nombre = persona.nombre
    cache.invalidar()
    return {"ok": True, "persona": nombre}


@router.post("/solicitudes/{id_solicitud}/rechazar")
def rechazar(id_solicitud: int, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    with cache.sesiones() as sesion:
        if not db_solicitudes.rechazar_solicitud(sesion, id_solicitud):
            raise HTTPException(404, "Esa solicitud ya no está pendiente.")
    return {"ok": True}
