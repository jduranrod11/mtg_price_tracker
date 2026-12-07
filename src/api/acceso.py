"""Cuentas: quién usa la app y qué puede hacer (`cuentas.md`, 2026-12-06).

La app nació en `127.0.0.1` y sin usuarios. Para abrirla a los amigos del usuario (Tailscale
Funnel desde este PC, mientras se migra a Google Cloud) cada pedido a `/api` lleva una **sesión**:
una cookie firmada que se obtiene entrando con Google (Firebase Authentication, el mismo login que
usará la nube). Solo entran los correos registrados en `dim_persona.correo`, y quien está en
`administradores` de `auth.env` es el administrador.

**Sin `auth.env` todo sigue como antes**: la app local no pide login y quien la usa es el
administrador. Así las pruebas, la consola y el uso en este PC no cambian.

Qué puede hacer cada uno:

* **El administrador**, todo (corridas, pase de Card Kingdom, *Ajustes*, sondeos, WhatsApp).
* **Un amigo** ve solo lo suyo (decisión del usuario, 2026-12-06): su colección, sus mazos, sus
  compras y el carrito de las cartas de sus mazos. Los precios, la búsqueda de una carta (una a la
  vez) y las imágenes son comunes; la evolución y el historial de búsquedas son del administrador. `RUTAS_DE_ADMINISTRADOR` es la lista de lo que no puede
  tocar; lo que se acota a su persona lo hace cada ruta con `persona_de` / `exigir_propia`.
"""
import base64
import hashlib
import hmac
import json
import re
import time
from urllib.parse import quote, unquote
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response
from starlette.types import ASGIApp

from src.utils.logger import get_logger

logger = get_logger(__name__)

RAIZ = Path(__file__).resolve().parent.parent.parent
ARCHIVO_CONFIG = RAIZ / "auth.env"
COOKIE = "mtg_sesion"
# «Ver como» (2026-12-07, pedido del usuario): el administrador usa la app como la ve una persona, sin
# sus permisos, para probar lo que ven sus amigos (o él mismo sin ser administrador). Guarda solo el
# nombre y no va firmada: se respeta únicamente si la sesión de verdad es del administrador, que ya
# puede todo, así que falsificarla no le da nada a nadie.
COOKIE_VER_COMO = "mtg_ver_como"
DURACION_SESION = 30 * 24 * 3600   # un mes: son pocos amigos conocidos, no un sitio público

# Lo que un amigo no puede hacer: (método o "*", patrón de la ruta). El resto de la API lo usa,
# acotado a su persona donde corresponde.
RUTAS_DE_ADMINISTRADOR: List[Tuple[str, "re.Pattern[str]"]] = [
    ("*", re.compile(r"^/api/(corridas|pase|reporte|sondeos|whatsapp|salud|evolucion)(/|$)")),
    # El catálogo en CSV y la evolución muestran la wishlist de todos.
    ("*", re.compile(r"^/api/catalogo\.csv$")),
    # Ajustes es la configuración de todos; importar un mazo propio es la excepción (abajo).
    ("*", re.compile(r"^/api/ajustes(/|$)")),
    # Rechazar una oferta y dar un veredicto son de cada persona desde el 2026-12-07: ya no van aquí.
    # El historial y las comparaciones son de todos (y del bot); `fact_busqueda` no tiene persona.
    ("GET", re.compile(r"^/api/busquedas/(historial|[^/]+/comparar/[^/]+)$")),
    ("POST", re.compile(r"^/api/personas$")),
    # Quién entra a la app (2026-12-07): aprobar o rechazar a quien lo pidió.
    ("*", re.compile(r"^/api/solicitudes(/|$)")),
]
# Cargar y guardar un mazo pasa por Ajustes (`/api/ajustes/mazos`); un amigo lo hace a su nombre.
RUTAS_DE_AMIGO_EN_AJUSTES = [
    ("POST", re.compile(r"^/api/ajustes/mazos$")),
    ("POST", re.compile(r"^/api/ajustes/mazos/[^/]+/importar$")),
]
RUTAS_PUBLICAS = {"/api/auth/config", "/api/sesion"}
# Sin login, la app solo atiende a este PC. Tailscale Funnel le llega por localhost: si `auth.env`
# falta (borrado, o el servidor de un worktree), lo que llegue de internet trae otro `Host` o los
# encabezados del proxy, y se rechaza en vez de entrar como administrador (lo encontró `revisor-reglas`).
# "testserver" es el `Host` del `TestClient` de las pruebas. El guardia fuerte son los encabezados del
# proxy: el de Funnel (como todo proxy inverso de Go) agrega `X-Forwarded-For` aunque el `Host` mienta.
HOSTS_LOCALES = {"127.0.0.1", "localhost", "[::1]", "testserver"}
ENCABEZADOS_DE_PROXY = ("x-forwarded-for", "x-forwarded-host", "tailscale-funnel-request")


def es_pedido_local(request: Request) -> bool:
    host = (request.headers.get("host") or "").rsplit(":", 1)[0].lower()
    return host in HOSTS_LOCALES and not any(h in request.headers for h in ENCABEZADOS_DE_PROXY)


@dataclass(frozen=True)
class ConfigAuth:
    proyecto: str          # el id del proyecto de Firebase (la audiencia de los tokens)
    api_key: str           # pública: la usa el login del navegador
    dominio_auth: str      # <proyecto>.firebaseapp.com
    secreto: str           # firma las cookies de sesión
    administradores: Tuple[str, ...]


@dataclass(frozen=True)
class Usuario:
    correo: Optional[str]
    persona: Optional[str]   # None: el administrador local, sin login
    admin: bool
    # El administrador viendo la app como `persona`: actúa como ella (sin permisos de administrador),
    # pero puede volver.
    viendo_como: bool = False


ADMIN_LOCAL = Usuario(correo=None, persona=None, admin=True)


def leer_config(ruta: Optional[Path] = None) -> Optional[ConfigAuth]:
    """`auth.env` (fuera de git): `firebase_proyecto`, `firebase_api_key`, `secreto_sesion` y
    `administradores` (correos separados por coma). None si no está: la app no pide login."""
    ruta = ruta or ARCHIVO_CONFIG
    if not ruta.exists():
        return None
    datos: Dict[str, str] = {}
    for linea in ruta.read_text(encoding="utf-8").splitlines():
        linea = linea.strip()
        if linea and not linea.startswith("#") and "=" in linea:
            clave, valor = linea.split("=", 1)
            datos[clave.strip()] = valor.strip().strip("'\"")
    faltan = [c for c in ("firebase_proyecto", "firebase_api_key", "secreto_sesion", "administradores")
              if not datos.get(c)]
    if faltan:
        # Mejor no arrancar abierta que arrancar creyendo que hay login.
        raise RuntimeError(f"'{ruta}' existe pero le falta: {', '.join(faltan)}.")
    if len(datos["secreto_sesion"]) < 32:
        raise RuntimeError(f"'{ruta}': `secreto_sesion` necesita al menos 32 caracteres.")
    return ConfigAuth(
        proyecto=datos["firebase_proyecto"], api_key=datos["firebase_api_key"],
        dominio_auth=datos.get("firebase_dominio") or f"{datos['firebase_proyecto']}.firebaseapp.com",
        secreto=datos["secreto_sesion"],
        administradores=tuple(c.strip().lower() for c in datos["administradores"].split(",") if c.strip()),
    )


# --- La cookie de sesión: correo y vencimiento, firmados con HMAC (sin dependencias) -------------

def _b64(datos: bytes) -> str:
    return base64.urlsafe_b64encode(datos).decode().rstrip("=")


def _desb64(texto: str) -> bytes:
    return base64.urlsafe_b64decode(texto + "=" * (-len(texto) % 4))


def firmar_sesion(correo: str, secreto: str, ahora: Optional[float] = None) -> str:
    cuerpo = _b64(json.dumps({"c": correo, "v": int((ahora or time.time()) + DURACION_SESION)}).encode())
    firma = _b64(hmac.new(secreto.encode(), cuerpo.encode(), hashlib.sha256).digest())
    return f"{cuerpo}.{firma}"


def leer_sesion(valor: Optional[str], secreto: str, ahora: Optional[float] = None) -> Optional[str]:
    """El correo de una cookie válida y vigente, o None."""
    if not valor or "." not in valor:
        return None
    cuerpo, firma = valor.rsplit(".", 1)
    esperada = _b64(hmac.new(secreto.encode(), cuerpo.encode(), hashlib.sha256).digest())
    # En bytes: `compare_digest` con un `str` no ASCII levanta TypeError (un 500).
    if not hmac.compare_digest(firma.encode("utf-8", "replace"), esperada.encode()):
        return None
    try:
        datos = json.loads(_desb64(cuerpo))
    except (ValueError, json.JSONDecodeError):
        return None
    if int(datos.get("v", 0)) < (ahora or time.time()):
        return None
    return str(datos.get("c") or "") or None


def verificar_token_google(token: str, proyecto: str) -> str:
    """El correo verificado de un ID token de Firebase, o `ValueError`. Lo firma Google: la firma,
    la audiencia (el proyecto) y el vencimiento los comprueba `google-auth`."""
    from google.auth import exceptions
    from google.oauth2 import id_token

    try:
        datos = id_token.verify_firebase_token(token, _transporte(), audience=proyecto,
                                               clock_skew_in_seconds=TOLERANCIA_RELOJ)
    except exceptions.TransportError as e:
        raise ConnectionError(f"No se pudo hablar con Google: {e}") from e
    if not datos or not datos.get("email") or not datos.get("email_verified"):
        raise ValueError("La cuenta de Google no tiene un correo verificado.")
    if (datos.get("firebase") or {}).get("sign_in_provider") != "google.com":
        raise ValueError("Solo se entra con una cuenta de Google.")
    return str(datos["email"]).lower()


def nombre_del_token(token: str) -> Optional[str]:
    """El nombre de la cuenta (`name`) de un ID token **que ya pasó `verificar_token_google`**: se
    lee sin volver a verificar la firma. Solo es una sugerencia para la solicitud de acceso (el
    nombre lo elige el administrador), así que un token raro da None, no un error."""
    import base64
    import json

    try:
        cuerpo = token.split(".")[1]
        datos = json.loads(base64.urlsafe_b64decode(cuerpo + "=" * (-len(cuerpo) % 4)))
        nombre = datos.get("name")
        return str(nombre) if nombre else None
    except Exception:
        return None


_TRANSPORTE = None
SEGUNDOS_CACHE_CERTIFICADOS = 3600   # Google los rota cada varias horas
# Diferencia admitida entre el reloj de Google y el de este PC. Sin ella, el primer login real (2026-12-06)
# falló con "Token used too early": el token venía firmado 1 s en el futuro del reloj del PC.
TOLERANCIA_RELOJ = 30


class TransporteConCache:
    """El transporte de `google-auth` con los GET guardados una hora: sin esto, cada intento de entrar
    vuelve a bajar los certificados de Google. Envuelve al transporte (que se llama con la URL) y no a
    la sesión de `requests`: sobrescribir `get` y `request` de la sesión se llamaban entre sí en
    bucle (RecursionError, el 500 del primer login real del 2026-12-06)."""

    def __init__(self, interno) -> None:
        self.interno = interno
        self._guardadas: Dict[str, Tuple[float, object]] = {}

    def __call__(self, url: str, method: str = "GET", **kwargs):
        if method.upper() != "GET":
            return self.interno(url, method=method, **kwargs)
        ahora = time.time()
        guardada = self._guardadas.get(url)
        if guardada and ahora - guardada[0] < SEGUNDOS_CACHE_CERTIFICADOS:
            return guardada[1]
        respuesta = self.interno(url, method=method, **kwargs)
        if getattr(respuesta, "status", None) == 200:
            self._guardadas[url] = (ahora, respuesta)
        return respuesta


def _transporte() -> TransporteConCache:
    global _TRANSPORTE
    if _TRANSPORTE is None:
        from google.auth.transport import requests as transporte

        _TRANSPORTE = TransporteConCache(transporte.Request())
    return _TRANSPORTE


# --- Quién es y qué puede ----------------------------------------------------------------------

def usuario_de(request: Optional[Request]) -> Usuario:
    """El usuario del pedido (lo deja el middleware); sin login configurado, o sin pedido (una ruta
    llamada como función, como hace la foto del móvil), el administrador local. Con login y sin
    usuario no se asume nada: 401 (falla cerrado)."""
    if request is None:
        return ADMIN_LOCAL
    usuario = getattr(request.state, "usuario", None)
    if usuario is not None:
        return usuario
    if getattr(request.app.state, "auth", None) is not None:
        raise HTTPException(401, "Entra con tu cuenta de Google.")
    return ADMIN_LOCAL


def valor_ver_como(nombre: str) -> str:
    """El nombre, apto para una cookie (con tildes o espacios: «Adrián», «Juan Pablo»)."""
    return quote(nombre, safe="")


def nombre_ver_como(request: Request) -> Optional[str]:
    valor = request.cookies.get(COOKIE_VER_COMO)
    return unquote(valor) if valor else None


def aplicar_ver_como(usuario: Usuario, nombre: Optional[str], existe: Callable[[str], bool]) -> Usuario:
    """El usuario con el que se atiende el pedido: si el administrador pidió ver la app como otra
    persona (y existe), esa persona sin permisos de administrador; si no, el mismo."""
    if not usuario.admin or not nombre or not existe(nombre):
        return usuario
    return Usuario(correo=usuario.correo, persona=nombre, admin=False, viendo_como=True)


def es_de_administrador(metodo: str, ruta: str) -> bool:
    if any((m == "*" or m == metodo) and p.match(ruta) for m, p in RUTAS_DE_AMIGO_EN_AJUSTES):
        return False
    return any((m == "*" or m == metodo) and p.match(ruta) for m, p in RUTAS_DE_ADMINISTRADOR)


def recortar_importacion(usuario: Usuario, datos: dict) -> dict:
    """El resultado de importar un mazo tal como lo ve un amigo: solo su mazo.

    La wishlist es común: qué cartas ya estaban en ella o quién más las pide no le sirve a un
    amigo y deja entrever los mazos de los demás
    (`cuentas.md`). Para él, "agregadas" son las cartas nuevas en su mazo.
    """
    if usuario.admin:
        return datos
    datos = dict(datos)
    datos["agregadas"] = sorted(datos.get("nuevas_en_mazo", []))
    datos["ya_estaban"], datos["compartidas"] = [], []
    datos["reactivadas"] = []
    return datos


def persona_de(usuario: Usuario, pedida: Optional[str]) -> Optional[str]:
    """La persona sobre la que actúa el pedido: el administrador elige (o None, "todas"); un amigo,
    siempre la suya, pida lo que pida."""
    return pedida if usuario.admin else usuario.persona


def persona_configura(usuario: Usuario) -> Optional[str]:
    """Con la configuración de quién se mide y a nombre de quién se guarda lo que es de cada uno
    (entrega, rechazos, veredictos; 2026-12-07): un amigo (o «ver como»), la suya; cualquier
    administrador, None, que es la del administrador (`DUENO_POR_DEFECTO`). Un solo lugar para
    leer y escribir: si no, un segundo administrador guardaría a su nombre y mediría con el de Pepe
    (lo encontró `revisor-reglas`)."""
    return None if usuario.admin else usuario.persona


def exigir_propia(usuario: Usuario, dueno: Optional[str]) -> None:
    """403 si un amigo toca algo que no es suyo (un mazo, una compra, una copia)."""
    if not usuario.admin and dueno != usuario.persona:
        raise HTTPException(403, "Eso es de otra persona.")


class MiddlewareSesion(BaseHTTPMiddleware):
    """Con login configurado: toda `/api` (salvo la del login) pide una sesión de una persona
    registrada, y lo de administrador lo rechaza a los demás. Sin login solo atiende pedidos locales
    y aplica «ver como» (el administrador local viendo la app como otra persona)."""

    def __init__(self, app: ASGIApp, config: Optional[ConfigAuth],
                 buscar_persona: Callable[[str], Optional[str]],
                 existe_persona: Callable[[str], bool] = lambda _nombre: False) -> None:
        super().__init__(app)
        self.config = config
        self.buscar_persona = buscar_persona   # correo -> nombre de persona, o None
        self.existe_persona = existe_persona   # para «ver como»

    async def _ver_como(self, request: Request, usuario: Usuario) -> Usuario:
        nombre = nombre_ver_como(request)
        if not nombre or not usuario.admin:
            return usuario
        return await run_in_threadpool(aplicar_ver_como, usuario, nombre, self.existe_persona)

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        ruta = request.url.path
        if self.config is None:
            if not es_pedido_local(request):
                return JSONResponse({"detail": "Esta app no tiene login: solo se abre desde su PC."}, status_code=403)
            if ruta.startswith("/api/"):
                usuario = await self._ver_como(request, ADMIN_LOCAL)
                if usuario.viendo_como:
                    if es_de_administrador(request.method, ruta):
                        return JSONResponse({"detail": "Eso lo hace solo el administrador."}, status_code=403)
                    request.state.usuario = usuario
            return await call_next(request)
        if not ruta.startswith("/api/") or ruta in RUTAS_PUBLICAS:
            return await call_next(request)
        correo = leer_sesion(request.cookies.get(COOKIE), self.config.secreto)
        # La consulta a SQLite es síncrona: fuera del bucle de eventos.
        persona = await run_in_threadpool(self.buscar_persona, correo) if correo else None
        if correo is None or persona is None:
            return JSONResponse({"detail": "Entra con tu cuenta de Google."}, status_code=401)
        usuario = await self._ver_como(
            request, Usuario(correo=correo, persona=persona, admin=correo in self.config.administradores))
        if not usuario.admin and es_de_administrador(request.method, ruta):
            return JSONResponse({"detail": "Eso lo hace solo el administrador."}, status_code=403)
        request.state.usuario = usuario
        return await call_next(request)
