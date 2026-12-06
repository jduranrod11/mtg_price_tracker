"""
La foto para el móvil: el carrito de la última corrida, publicado como sitio estático.

El teléfono no ve al PC (escucha solo en 127.0.0.1 y muchas veces está
suspendido), así que en vez de exponer la API se le manda una **foto**: al
cerrar cada corrida se calcula lo mismo que muestra *Comprar* y se publica como
sitio estático en un Worker de Cloudflare, detrás de Cloudflare Access. La app del teléfono es una PWA
de solo lectura que lee `datos.json`; funciona con el PC apagado y muestra
siempre de cuándo es lo que ve.

Decisiones que conviene no deshacer:

* **La foto se arma llamando a las mismas funciones de las rutas**
  (`carrito`, `optimizador`, `ofertas_de_carta`), no con una consulta propia: el
  JSON es exactamente el contrato que ya consume el front, y la lógica de
  negocio sigue en un solo lugar (Reglas #4).
* **Una vista por mazo, precalculada.** Filtrar la tabla en el teléfono sería
  gratis, pero los pedidos y el optimizador dependen de qué cartas entran
  (envío gratis por subtotal, MILP sobre el conjunto): recalcularlos allá sería
  duplicar la analítica. Por eso hay una vista por mazo, más "Todo" y "Tokens".
* **Supuestos por defecto** (canasta, tolerancia), igual que las alertas: es el
  ranking sin sliders movidos. Los ajustes del sistema (comisión, entrega,
  rechazos, mazos apagados) viajan dentro de la foto, con el retraso de una
  corrida.
* **Las ofertas de WhatsApp viajan sin datos de terceros** (`ofertas_whatsapp`
  con `privado=True`): ni quién publicó, ni su teléfono, ni el texto del
  mensaje. Desde el teléfono basta con saber que la carta está en venta y
  dónde está la lista; para escribirle al vendedor está la app del PC.
* **Las imágenes van resueltas** (URL del CDN de Scryfall), porque allá no está
  `/api/imagen`. Se resuelve solo la versión `normal`; la `small` es la misma
  ruta con otro segmento y la deriva el front.
* Sin `cloudflare.env` no se publica nada (INFO): correr sin Cloudflare es
  normal, como sin Telegram. Un fallo al publicar es ERROR y **no** marca la
  corrida como fallida.
* **Workers con assets estáticos, no Cloudflare Pages.** Pages pasó a ser parte
  de Workers (2026-10-19): `wrangler pages project create` ya no solo crea el
  proyecto, sino que genera un `wrangler.jsonc` y **publica** lo que encuentre
  sin preguntar. Se publica con `wrangler deploy` y una configuración generada
  en una carpeta temporal, nunca un `wrangler.jsonc` en el repo.
* **Protegida con contraseña en el propio Worker** (`web/movil/worker.js`, HTTP
  Basic Auth), no con Cloudflare Access: Access exige registrar una tarjeta
  aunque el plan sea gratis. La contraseña va en `cloudflare.env` (`clave=`) y
  se sube como secret en cada publicación; el Worker corre antes que los
  archivos (`run_worker_first`) y sin secret no sirve nada.
"""

import json
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

from sqlalchemy.engine import Engine

from src.analytics import CANASTA_CARTAS, TOLERANCIA_PREFERENCIA
from src.db import TIPO_TOKEN
from src.utils.logger import get_logger

logger = get_logger(__name__)

RAIZ_PROYECTO = Path(__file__).resolve().parent.parent
ARCHIVO_CONFIG = RAIZ_PROYECTO / "cloudflare.env"
# El front del móvil compilado (`npm run build:movil` en web/).
DIST_MOVIL = RAIZ_PROYECTO / "web" / "dist-movil"
# Lo que se sube: el front compilado más `datos.json`. Se rehace en cada publicación.
CARPETA_PUBLICACION = RAIZ_PROYECTO / "publicacion_movil"
# El script del Worker: pide la contraseña antes de servir los archivos.
SCRIPT_WORKER = RAIZ_PROYECTO / "web" / "movil" / "worker.js"
ARCHIVO_DATOS = "datos.json"

# Versión del formato de `datos.json`: el front la compara y avisa si no la conoce.
VERSION_FOTO = 1

VISTA_TODO = "todo"
VISTA_TOKENS = "tokens"
PREFIJO_MAZO = "mazo:"

# Subir unos cientos de KB tarda segundos; el tope es para no colgar la corrida
# si wrangler se queda esperando algo (un login, una pregunta).
SEGUNDOS_PUBLICAR = 300

# Fija el comportamiento del runtime del Worker. Para servir archivos estáticos
# da igual cuál sea; se fija para que no cambie solo entre publicaciones.
FECHA_COMPATIBILIDAD = "2026-10-19"

# wrangler informa dónde quedó: `https://<worker>.<subdominio de la cuenta>.workers.dev`.
_URL_DESPLIEGUE = re.compile(r"https://[a-z0-9-]+\.[a-z0-9-]+\.workers\.dev")


@dataclass(frozen=True)
class ConfigCloudflare:
    worker: str
    # La contraseña del sitio. Sin ella no se toca el secret del Worker: sirve si
    # ya se cargó en el panel, y si no, el Worker no entrega nada.
    clave: Optional[str] = None
    # Opcionales: sin ellos wrangler usa la sesión de `wrangler login`.
    api_token: Optional[str] = None
    account_id: Optional[str] = None
    # Dónde queda publicada. Opcional: la corrida la saca de la salida de
    # wrangler; sirve para el botón del carrito cuando la alerta se manda a mano.
    url: Optional[str] = None


def leer_config(ruta: Path = ARCHIVO_CONFIG) -> Optional[ConfigCloudflare]:
    """Lee `cloudflare.env`. None si no está o no dice el Worker."""
    if not ruta.exists():
        return None
    datos: Dict[str, str] = {}
    try:
        contenido = ruta.read_text(encoding="utf-8")
    except OSError as e:
        logger.error(f"No se pudo leer la configuración de Cloudflare en '{ruta}': {e}")
        return None
    for linea in contenido.splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#") or "=" not in linea:
            continue
        clave, valor = linea.split("=", 1)
        datos[clave.strip()] = valor.strip().strip("'\"")

    worker = datos.get("worker", "")
    if not worker:
        logger.error(f"La configuración de Cloudflare en '{ruta}' no dice el 'worker' donde publicar.")
        return None
    return ConfigCloudflare(
        worker=worker,
        clave=datos.get("clave") or None,
        api_token=datos.get("api_token") or None,
        account_id=datos.get("account_id") or None,
        url=datos.get("url") or None,
    )


# --- Qué va en la foto -------------------------------------------------------

def _vistas(mazos: List[str], hay_tokens: bool) -> List[dict]:
    """Todo, cada mazo y los tokens (que no tienen mazo), con sus filtros."""
    vistas = [{"id": VISTA_TODO, "etiqueta": "Todo", "tipo": None, "mazos": []}]
    vistas += [{"id": f"{PREFIJO_MAZO}{m}", "etiqueta": m, "tipo": None, "mazos": [m]} for m in mazos]
    if hay_tokens:
        vistas.append({"id": VISTA_TOKENS, "etiqueta": "Tokens", "tipo": TIPO_TOKEN, "mazos": []})
    return vistas


def armar_foto(engine: Engine, resolver_imagenes: bool = True) -> dict:
    """Todo lo que la app del móvil muestra, calculado ahora sobre la base.

    `resolver_imagenes=False` deja el mapa de imágenes vacío: para las pruebas,
    que no salen a Scryfall.
    """
    # Imports diferidos: las rutas arrastran FastAPI, y el pipeline importa
    # este módulo aunque no publique.
    from src.api.cache import CacheDatos
    from src.api.rutas.imagenes import url_imagen
    from src.api.rutas.mercado import carrito, ofertas_de_carta, optimizador
    from src.api.rutas.operacion import calcular_frescura, promociones_vigentes
    from src.api.rutas.whatsapp import ofertas_whatsapp

    cache = CacheDatos(engine)
    try:
        def _carrito(tipo: Optional[str], mazos: List[str]) -> dict:
            # Las rutas se llaman como funciones: hay que pasar todos los
            # parámetros, porque sus valores por defecto son objetos `Query`.
            # Sin pedido (`request=None`) actúa el administrador local: la foto es la de todos.
            return carrito(
                request=None, canasta=CANASTA_CARTAS, tolerancia=TOLERANCIA_PREFERENCIA, incluir_inactivas=False,
                tipo=tipo, mazo=mazos, tienda=[], cache=cache,
            )

        def _optimizador(tipo: Optional[str], mazos: List[str]) -> dict:
            return optimizador(
                request=None, canasta=CANASTA_CARTAS, tolerancia=TOLERANCIA_PREFERENCIA, max_pedidos=None,
                incluir_inactivas=False, tipo=tipo, mazo=mazos, tienda=[], cache=cache,
            )

        todo = _carrito(None, [])
        hay_tokens = any(c["tipo"] == TIPO_TOKEN for c in todo["cartas"])
        vistas = []
        for vista in _vistas(todo["opciones"]["mazos"], hay_tokens):
            datos = todo if vista["id"] == VISTA_TODO else _carrito(vista["tipo"], vista["mazos"])
            if not datos["cartas"]:
                continue
            vistas.append({
                "id": vista["id"],
                "etiqueta": vista["etiqueta"],
                "carrito": datos,
                "optimizador": _optimizador(vista["tipo"], vista["mazos"]),
            })

        ofertas = {c["carta"]: ofertas_de_carta(request=None, nombre=c["carta"], canasta=CANASTA_CARTAS, cache=cache) for c in todo["cartas"]}

        imagenes: Dict[str, str] = {}
        if resolver_imagenes:
            for c in todo["cartas"]:
                clave = f"{c['carta']}|{c['edicion'] or ''}"
                if clave not in imagenes:
                    imagenes[clave] = url_imagen(c["carta"], c["edicion"], "normal")

        try:
            whatsapp = ofertas_whatsapp(cache, privado=True)
        except Exception as e:  # noqa: BLE001 — sin WhatsApp la foto igual sirve
            logger.error(f"La foto va sin las ofertas de WhatsApp: {e}", exc_info=True)
            whatsapp = None

        if resolver_imagenes and whatsapp:
            # La impresión que se vende en el grupo, que no siempre es la del carrito.
            for c in whatsapp["cartas"]:
                clave = f"{c['carta']}|{c['mejor']['set_code'] or ''}"
                if clave not in imagenes:
                    imagenes[clave] = url_imagen(c["carta"], c["mejor"]["set_code"], "normal")

        snapshot = cache.snapshot()
        return {
            "version": VERSION_FOTO,
            "generada": datetime.now(timezone.utc).isoformat(),
            "tasa": todo["tasa"],
            "canasta": CANASTA_CARTAS,
            "tolerancia": TOLERANCIA_PREFERENCIA,
            "frescura": calcular_frescura(snapshot),
            "promociones": promociones_vigentes(snapshot),
            "vistas": vistas,
            "ofertas": ofertas,
            "imagenes": imagenes,
            "whatsapp": whatsapp,
        }
    finally:
        cache.cerrar()


# --- Publicarla --------------------------------------------------------------

def preparar_carpeta(foto: dict, destino: Path = CARPETA_PUBLICACION, dist: Path = DIST_MOVIL) -> Path:
    """Copia el front compilado a `destino` y le agrega `datos.json`."""
    if not (dist / "index.html").exists():
        raise FileNotFoundError(
            f"No está compilado el front del móvil ({dist}). Compílalo con `npm run build:movil` en web/."
        )
    if destino.exists():
        shutil.rmtree(destino)
    shutil.copytree(dist, destino)
    (destino / ARCHIVO_DATOS).write_text(
        json.dumps(foto, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
    )
    return destino


def _comando_wrangler() -> List[str]:
    """`npx wrangler`, con la copia de wrangler instalada en web/ (devDependency)."""
    npx = shutil.which("npx")
    if npx is None:
        raise FileNotFoundError("No se encontró `npx`: hace falta Node.js para publicar en Cloudflare.")
    # --no-install: nunca bajar un wrangler distinto al fijado en package-lock.
    return [npx, "--no-install", "wrangler"]


def configuracion_wrangler(carpeta: Path, config: ConfigCloudflare) -> dict:
    """La configuración del Worker: el script con la contraseña delante de los archivos."""
    return {
        "name": config.worker,
        "main": str(SCRIPT_WORKER),
        "compatibility_date": FECHA_COMPATIBILIDAD,
        "workers_dev": True,
        # Cada versión tendría además su propia URL de vista previa; no se usan.
        "preview_urls": False,
        "assets": {
            "directory": str(carpeta),
            "binding": "ASSETS",
            # Sin esto los archivos se sirven directo y el script no protege nada.
            "run_worker_first": True,
        },
    }


def subir(carpeta: Path, config: ConfigCloudflare) -> Optional[str]:
    """Despliega `carpeta` en el Worker, detrás de su contraseña. Devuelve su URL, si wrangler la informa."""
    entorno = dict(os.environ, WRANGLER_SEND_METRICS="false", CI="true")
    if config.api_token:
        entorno["CLOUDFLARE_API_TOKEN"] = config.api_token
    if config.account_id:
        entorno["CLOUDFLARE_ACCOUNT_ID"] = config.account_id

    # La configuración (y la contraseña, si va) se escriben en una carpeta
    # temporal que se borra al terminar: un `wrangler.jsonc` en el repo,
    # wrangler lo encontraría solo y lo usaría en cualquier otro comando.
    with tempfile.TemporaryDirectory(prefix="mtg-movil-", ignore_cleanup_errors=True) as temporal:
        ruta_config = Path(temporal) / "wrangler.json"
        ruta_config.write_text(json.dumps(configuracion_wrangler(carpeta, config)), encoding="utf-8")
        comando = _comando_wrangler() + ["deploy", "--config", str(ruta_config)]
        if config.clave:
            ruta_secretos = Path(temporal) / "secretos.json"
            ruta_secretos.write_text(json.dumps({"CLAVE": config.clave}), encoding="utf-8")
            comando += ["--secrets-file", str(ruta_secretos)]

        resultado = subprocess.run(
            comando, cwd=RAIZ_PROYECTO / "web", env=entorno, capture_output=True,
            text=True, encoding="utf-8", errors="replace", timeout=SEGUNDOS_PUBLICAR,
        )
    if resultado.returncode != 0:
        salida = (resultado.stderr or resultado.stdout).strip().splitlines()[-15:]
        raise RuntimeError("wrangler falló al publicar:\n" + "\n".join(salida))
    encontrada = _URL_DESPLIEGUE.search(resultado.stdout or "")
    return encontrada.group(0) if encontrada else None


def publicar_foto(engine: Engine) -> Optional[str]:
    """Arma la foto y la publica. Devuelve la URL; None si no hay `cloudflare.env` o no se informó."""
    config = leer_config()
    if config is None:
        logger.info(f"Sin `{ARCHIVO_CONFIG.name}`: la corrida no publica la foto para el móvil.")
        return None
    logger.info("Armando la foto para el móvil...")
    foto = armar_foto(engine)
    carpeta = preparar_carpeta(foto)
    url = subir(carpeta, config)
    logger.info(
        f"Foto para el móvil publicada en {url or f'el Worker {config.worker}'}: "
        f"{len(foto['vistas'])} vistas, {len(foto['ofertas'])} cartas."
    )
    return url
