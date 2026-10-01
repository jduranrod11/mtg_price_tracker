"""
Renueva el pase de Cloudflare de Card Kingdom (`ck_clearance.txt`).

    uv run scripts/renovar_pase.py

Es **semiasistido** a propósito: abre el Chrome de la máquina con ventana
visible, espera a que Cloudflare emita el `cf_clearance` —normalmente se
resuelve solo en segundos, y si aparece un desafío lo resuelve la persona—,
comprueba que el pase de verdad dé 200 y recién entonces cosecha la cookie y el
User-Agent que la minteó. No hay forma automática: está medido que todo cliente
sin huella de navegador real se come un Managed Challenge (Reglas de Negocio #1).

Requiere **Google Chrome instalado**: con el Chromium que descarga Playwright el
desafío de `api.cardkingdom.com` no pasa nunca. Las tres condiciones que lo hacen
funcionar (host `api`, cookie de `.cardkingdom.com`, Chrome real sin flags de
automatización) están explicadas en las Reglas de Negocio #1 y cada una se
descubrió haciendo fallar este script; no conviene "simplificar" ninguna.

**Esto no es el backend de extracción**, así que no lo alcanza la regla que
prohíbe Playwright: el pipeline sigue sin abrir navegadores, y este script se
corre a mano cuando el pase muere. Su única salida es escribir el archivo.

Se deja aparte del pipeline y no encadenado a él porque una corrida se dispara
también desde el dashboard: abrir una ventana de navegador en medio de una
actualización sería intrusivo y, si nadie está mirando, se colgaría esperando.
El dashboard sí tiene un botón que corre este script como subproceso
(`src/runner.py`, `obtener_ejecutor_pase`): un clic es la garantía de que hay
alguien mirando, que es justamente lo que falta cuando se encadena a la corrida.

Guarda además `emitido_en`, que es el dato que falta para saber cuánto dura el
pase de verdad: la primera medición (2026-08-29 22:46 → 403 el 2026-08-30
12:46) solo dice que no llega a las 14 h, sin distinguir un vencimiento de un
cambio de IP.
"""

import argparse
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.extractors.cardkingdom import ARCHIVO_CLEARANCE, leer_pase
from src.utils.logger import get_logger

logger = get_logger(__name__)

# El pase hay que mintearlo en el MISMO host que se va a consultar. La cookie
# dice `.cardkingdom.com`, lo que invita a pensar que cubre toda la zona, pero
# no: está medido que un pase minteado en `www.cardkingdom.com` recibe 403 en
# `api.cardkingdom.com` incluso desde el propio navegador que lo minteó. Se usa
# la raíz del host y no la URL del pricelist para no bajar 65 MB en la ventana.
URL_DESAFIO = "https://api.cardkingdom.com/"

# La visita deja dos cookies con el mismo nombre y hay que quedarse con esta.
DOMINIO_PASE = ".cardkingdom.com"

# Cuánto se espera a que aparezca la cookie. Generoso porque el tiempo lo pone
# la persona si Cloudflare muestra el desafío interactivo.
ESPERA_MAX_SEGUNDOS = 180
INTERVALO_SONDEO = 1.0


class RenovacionFallida(RuntimeError):
    """No se pudo cosechar el pase (sin navegador, sin cookie o cancelado)."""


def _cookie_clearance(contexto, dominio: str = DOMINIO_PASE) -> str:
    """El `cf_clearance` **del sitio**, o cadena vacía si todavía no está.

    Hay que filtrar por dominio: la visita deja DOS cookies con este nombre, una
    de `.cloudflare.com` (la plataforma del desafío) y otra de `.cardkingdom.com`,
    y en el orden en que las devuelve el navegador la de Cloudflare viene
    primero. Tomar la primera que apareciera daba un pase que Cloudflare
    rechazaba con un 403 idéntico al de una cookie vencida — medido, con un pase
    de 17 segundos de vida.
    """
    for cookie in contexto.cookies():
        if cookie.get("name") == "cf_clearance" and cookie.get("domain", "") == dominio:
            return cookie.get("value", "")
    return ""


def _esperar_pase(pagina, contexto, espera_max: float) -> str:
    """Sondea hasta que Cloudflare emita la cookie. Vacío si se agota el plazo."""
    inicio = time.monotonic()
    limite = inicio + espera_max
    aviso_dado = False

    while time.monotonic() < limite:
        if (valor := _cookie_clearance(contexto)):
            return valor

        if pagina.is_closed():
            raise RenovacionFallida(
                "Cerraste la ventana antes de que Cloudflare emitiera el pase."
            )

        if not aviso_dado and time.monotonic() - inicio > 8:
            # A los 8 s sin cookie casi seguro hay un desafío esperando un clic.
            logger.info(
                "Todavía no hay pase. Si ves un desafío de Cloudflare en la ventana, "
                "resuélvelo: el script sigue esperando."
            )
            aviso_dado = True

        time.sleep(INTERVALO_SONDEO)

    return ""


def _verificar(pagina, intentos: int = 4) -> Optional[int]:
    """Recarga el host y devuelve el status. 200 significa desafío superado.

    Reintenta porque la cookie aparece un instante ANTES de que el desafío
    termine de navegar solo, y una recarga lanzada en ese hueco muere con
    `net::ERR_ABORTED` en vez de dar un status.
    """
    estado = None
    for intento in range(intentos):
        if pagina.is_closed():
            return estado
        try:
            respuesta = pagina.reload(wait_until="domcontentloaded")
            estado = respuesta.status if respuesta is not None else None
            if estado == 200:
                return estado
        except Exception as e:
            logger.debug(f"Recarga de verificación fallida ({intento + 1}/{intentos}): {e}")
        time.sleep(2.0)
    return estado


def _escribir_pase(ruta: Path, clearance: str, user_agent: str) -> None:
    """Deja el archivo en el formato que `leer_pase` espera.

    `emitido_en` es un campo extra: `leer_pase` ignora las claves que no
    conoce, así que anotarlo no rompe la lectura y sí permite medir la duración.
    """
    ahora = datetime.now(timezone.utc).isoformat(timespec="seconds")
    ruta.write_text(
        "# Generado por scripts/renovar_pase.py. Atado a esta IP y a este\n"
        "# User-Agent: si cambia cualquiera de los dos, hay que renovarlo.\n"
        f"cf_clearance={clearance}\n"
        f"user_agent={user_agent}\n"
        f"emitido_en={ahora}\n",
        encoding="utf-8",
    )


def renovar(ruta: Path = ARCHIVO_CLEARANCE, espera_max: float = ESPERA_MAX_SEGUNDOS) -> Path:
    """Abre el navegador, cosecha el pase y lo escribe. Devuelve la ruta escrita."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as e:  # pragma: no cover - depende del entorno
        raise RenovacionFallida(
            "Falta Playwright. Instálalo con 'uv sync' y baja el navegador con "
            "'uv run playwright install chromium'."
        ) from e

    with sync_playwright() as p:
        try:
            # Tres cosas, y las tres hicieron falta para que el desafío de
            # `api.cardkingdom.com` se resuelva (está medido, ver más abajo):
            #  * `channel="chrome"`: el Chrome instalado en la máquina, no el
            #    Chromium que trae Playwright. Con el Chromium propio el
            #    desafío NO pasa: queda en 403 por más que se espere.
            #  * ventana visible: headless es lo que Cloudflare detecta mejor,
            #    y además la persona tiene que poder resolver el desafío.
            #  * sin las flags de automatización: por defecto Playwright deja
            #    `navigator.webdriver = true` y el switch `enable-automation`,
            #    que es exactamente lo que delata al navegador.
            navegador = p.chromium.launch(
                channel="chrome",
                headless=False,
                args=["--disable-blink-features=AutomationControlled"],
                ignore_default_args=["--enable-automation"],
            )
        except Exception as e:  # pragma: no cover - depende del entorno
            raise RenovacionFallida(
                f"No se pudo abrir el Chrome de la máquina ({e}). Hace falta Google "
                "Chrome instalado: el Chromium de Playwright no pasa el desafío."
            ) from e

        contexto = navegador.new_context()
        pagina = contexto.new_page()

        logger.info(f"Abriendo {URL_DESAFIO} — deja la ventana abierta.")
        try:
            pagina.goto(URL_DESAFIO, wait_until="domcontentloaded")
            clearance = _esperar_pase(pagina, contexto, espera_max)
            # No alcanza con que la cookie exista: se comprueba contra el host
            # real antes de pisar el archivo. Un pase que no da 200 acá tampoco
            # va a servirle al pipeline, y escribirlo sería cambiar un pase
            # vencido por otro que nunca sirvió.
            estado = _verificar(pagina) if clearance else None
            # Se lee del navegador y no se inventa: Cloudflare ata el pase a la
            # terna IP + User-Agent + huella TLS.
            user_agent = pagina.evaluate("navigator.userAgent") if not pagina.is_closed() else ""
        finally:
            navegador.close()

    if clearance and estado != 200:
        raise RenovacionFallida(
            f"Cloudflare emitió la cookie pero {URL_DESAFIO} sigue respondiendo "
            f"{estado}: el desafío no quedó resuelto. El archivo anterior queda intacto."
        )

    if not clearance:
        raise RenovacionFallida(
            f"Cloudflare no emitió el pase en {espera_max:.0f}s. El archivo anterior "
            "queda intacto: el pipeline sigue con el caché viejo."
        )
    if not user_agent:
        raise RenovacionFallida(
            "Se obtuvo la cookie pero no el User-Agent, y sin él el pase no sirve."
        )

    _escribir_pase(ruta, clearance, user_agent)
    logger.info(f"Pase renovado en '{ruta}'.")
    return ruta


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--espera",
        type=float,
        default=ESPERA_MAX_SEGUNDOS,
        help=f"Segundos a esperar por la cookie (por defecto {ESPERA_MAX_SEGUNDOS:.0f}).",
    )
    args = parser.parse_args()

    try:
        renovar(espera_max=args.espera)
    except RenovacionFallida as e:
        logger.error(str(e))
        return 1

    # Releer con el mismo camino que usa el extractor: si algo quedó mal
    # escrito, mejor enterarse acá que en la próxima corrida.
    if leer_pase() is None:
        logger.error("El pase se escribió pero no se puede leer. Revisa el archivo.")
        return 1

    logger.info(
        "Listo. La próxima corrida bajará el pricelist fresco "
        "(el caché se refresca pasadas las 12 h)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
