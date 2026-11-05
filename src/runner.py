"""
Disparo del pipeline desde fuera de la consola (hoy, la app web: `src/api`).

El pipeline se lanza como **subproceso**, no como hilo dentro del servidor, y
la razón es que una corrida tarda minutos: sale a diez tiendas con pausas de
cortesía entre carta y carta, y `ejecutar_pipeline` abre su propio
`asyncio.run()`, que no se lleva bien con vivir dentro del servidor web. (En el
dashboard de Streamlit que había antes, un hilo además quedaba atado a los
reruns: cualquier clic lo interrumpía o lo duplicaba.)

Como subproceso queda aislado: el usuario puede navegar la app, recargar la
página o cerrarla, e incluso reiniciar el servidor, y la corrida sigue. La salida se redirige a un archivo
que la interfaz lee para mostrar el avance en vivo.

El mismo ejecutor lanza el **asistente del pase de Card Kingdom**
(`scripts/renovar_pase.py`), por razones parecidas y una propia: abre Chrome con
la API **síncrona** de Playwright y se queda esperando hasta tres minutos a que
Cloudflare emita la cookie. Dentro del servidor eso ocuparía un hilo de
pedidos mientras dura, y la API síncrona de Playwright ni siquiera
arranca en un hilo que tenga un bucle de asyncio andando. Como subproceso, el
tablero sigue dibujándose y puede mostrar el avance del asistente.
"""

import os
import re
import subprocess
import sys
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import List, Optional

from src.utils.logger import get_logger

logger = get_logger(__name__)

RAIZ_PROYECTO = Path(__file__).resolve().parent.parent

# Salida de la última corrida lanzada desde la interfaz. Se sobrescribe en cada
# ejecución: el histórico acumulado ya vive en `tracker.log`, esto es solo la
# ventana de avance en vivo.
LOG_ULTIMA_EJECUCION = RAIZ_PROYECTO / "ultima_ejecucion.log"

# Cuántos segundos se le dan al proceso para cerrar por las buenas antes de
# matarlo. Es tiempo de sobra para que suelte la conexión a SQLite.
ESPERA_CIERRE_LIMPIO = 10

# `sys.executable` en vez de "uv run": ya estamos dentro del entorno, y así no
# se depende de que `uv` esté en el PATH del proceso que sirve el dashboard.
COMANDO_PIPELINE = [sys.executable, "main.py"]

# Asistente semiasistido del pase de Cloudflare (CLAUDE.md, Reglas de Negocio #1).
# Se lanza a mano desde la interfaz y nunca encadenado a la corrida: abre una
# ventana de navegador, así que tiene que haber alguien mirando.
COMANDO_RENOVAR_PASE = [sys.executable, "scripts/renovar_pase.py"]

# Salida de la última renovación lanzada desde la interfaz. Aparte de la del
# pipeline: una renovación no es una corrida y pisarle el log dejaría al tablero
# de avance leyendo el texto del otro proceso.
LOG_ULTIMA_RENOVACION = RAIZ_PROYECTO / "ultima_renovacion.log"

# Sondeo de un set entero (`scripts/sondear_set.py`). Va con `-v` porque las líneas
# de avance de los extractores son lo que dibuja el tablero (`src/progreso.py`).
# No escribe en la base; su resultado queda en `reportes/`.
COMANDO_SONDEO = [sys.executable, "scripts/sondear_set.py", "-v"]
LOG_ULTIMO_SONDEO = RAIZ_PROYECTO / "ultimo_sondeo.log"

# Caché HITL de Card Kingdom (CLAUDE.md, Reglas de Negocio Críticas #1): lo
# descarga el usuario a mano. Pasadas estas horas el extractor intenta bajarlo
# solo, y esa descarga falla con 403 seguido.
CACHE_CARD_KINGDOM = RAIZ_PROYECTO / "ck_pricelist_cache.json"
HORAS_FRESCURA_CK = 12


_CREATED_AT = re.compile(r'"created_at":\s*"([^"]+)"')


def fecha_pricelist_cache(cache_path: Path = CACHE_CARD_KINGDOM) -> Optional[date]:
    """El día en que Card Kingdom generó el pricelist que está en caché.

    Lee solo la cabecera del archivo: son ~70 MB y `meta` va al principio
    (`{"meta": {"created_at": "2026-08-30 12:08:06", ...}, "data": [...]}`),
    así que cargar el JSON entero para una fecha sería un despropósito en cada
    rerun del dashboard. None si el archivo no está o la marca no aparece.
    """
    if not cache_path.exists():
        return None
    try:
        with open(cache_path, "r", encoding="utf-8") as f:
            cabecera = f.read(4096)
    except OSError:
        return None
    marca = _CREATED_AT.search(cabecera)
    if not marca:
        return None
    try:
        return datetime.fromisoformat(marca.group(1)).date()
    except ValueError:
        return None


def antiguedad_cache_ck(cache_path: Path = CACHE_CARD_KINGDOM) -> Optional[float]:
    """Horas desde la última actualización del pricelist de CK.

    Devuelve None si el archivo no está: sin él, Card Kingdom no aporta
    benchmark y todas las cartas quedan en "⚪ Sin Ref.".
    """
    if not cache_path.exists():
        return None
    edad = datetime.now(timezone.utc).timestamp() - cache_path.stat().st_mtime
    return edad / 3600


@dataclass(frozen=True)
class EstadoEjecucion:
    """Foto del estado de la corrida, para que la vista no toque el proceso."""

    corriendo: bool
    codigo_salida: Optional[int]
    inicio: Optional[datetime]
    fin: Optional[datetime]
    cancelada: bool = False

    @property
    def hubo_corrida(self) -> bool:
        return self.inicio is not None

    @property
    def exitosa(self) -> bool:
        return not self.corriendo and self.codigo_salida == 0

    @property
    def fallida(self) -> bool:
        return not self.corriendo and self.codigo_salida not in (None, 0)

    @property
    def duracion_segundos(self) -> float:
        if self.inicio is None:
            return 0.0
        final = self.fin or datetime.now(timezone.utc)
        return (final - self.inicio).total_seconds()


class PipelineEnCurso(RuntimeError):
    """Ya hay un subproceso de esta clase en marcha.

    Dos pipelines simultáneos escribirían dos snapshots del mismo día y se
    pelearían el lock de escritura de SQLite, así que el disparo es exclusivo.
    Vale también para el asistente del pase, que si no escribiría
    `ck_clearance.txt` desde dos ventanas de Chrome a la vez.
    """


class EjecutorPipeline:
    """Lanza y vigila un subproceso del proyecto: la corrida o el pase de CK.

    Una sola instancia por proceso del servidor y por comando (ver
    `obtener_ejecutor` y `obtener_ejecutor_pase`), para que todas las pestañas
    del navegador vean el mismo subproceso.

    `etiqueta` es cómo se lo nombra en el log: el ejecutor es genérico, pero un
    "falló con código 1" que no dice qué falló no sirve de nada ahora que la
    interfaz puede lanzar dos cosas distintas.
    """

    def __init__(
        self,
        log_path: Optional[Path] = None,
        comando: Optional[List[str]] = None,
        cwd: Optional[Path] = None,
        etiqueta: str = "actualización de precios",
    ) -> None:
        # Los valores por defecto se resuelven acá y no en la firma para que
        # sustituir las constantes del módulo (en las pruebas) alcance: con un
        # default en la firma, el valor queda congelado al importar.
        self.comando = comando or COMANDO_PIPELINE
        self.cwd = cwd or RAIZ_PROYECTO
        self.log_path = log_path or LOG_ULTIMA_EJECUCION
        self.etiqueta = etiqueta
        self._proceso: Optional[subprocess.Popen] = None
        self._inicio: Optional[datetime] = None
        self._fin: Optional[datetime] = None
        self._codigo_salida: Optional[int] = None
        self._cancelada = False
        # Comando exacto de la última corrida, con la selección de tiendas ya
        # traducida a `--tienda`. Sirve para auditar qué se lanzó realmente.
        self.ultimo_comando: List[str] = []

    # -- Vigilancia ------------------------------------------------------
    def _refrescar(self) -> None:
        """Cosecha el proceso si ya terminó. Idempotente."""
        if self._proceso is None or self._codigo_salida is not None:
            return

        codigo = self._proceso.poll()
        if codigo is None:
            return

        self._codigo_salida = codigo
        self._fin = datetime.now(timezone.utc)
        if codigo == 0:
            logger.info(f"La {self.etiqueta} lanzada desde la interfaz terminó bien.")
        elif self._cancelada:
            logger.warning(
                f"La {self.etiqueta} lanzada desde la interfaz fue cancelada por el usuario."
            )
        else:
            logger.error(
                f"La {self.etiqueta} lanzada desde la interfaz falló con código {codigo}."
            )

    def esta_corriendo(self) -> bool:
        self._refrescar()
        return self._proceso is not None and self._codigo_salida is None

    def estado(self) -> EstadoEjecucion:
        corriendo = self.esta_corriendo()
        return EstadoEjecucion(
            corriendo=corriendo,
            codigo_salida=self._codigo_salida,
            inicio=self._inicio,
            fin=self._fin,
            cancelada=self._cancelada,
        )

    # -- Control ---------------------------------------------------------
    def iniciar(
        self, tiendas: Optional[List[str]] = None, argumentos: Optional[List[str]] = None
    ) -> EstadoEjecucion:
        """Lanza el comando en un proceso aparte. Levanta `PipelineEnCurso` si ya hay uno.

        `tiendas` acota la corrida a esas URLs (se traducen a `--tienda`), sin
        tocar el flag `activa` de `dim_tiendas`. Con None se recorren todas las
        activas, que es lo que hace `uv run main.py` a secas. `argumentos` se
        agregan tal cual al comando: el sondeo recibe ahí el código del set.
        """
        if self.esta_corriendo():
            raise PipelineEnCurso(f"Ya hay una {self.etiqueta} en marcha.")

        self._inicio = datetime.now(timezone.utc)
        self._fin = None
        self._codigo_salida = None
        self._cancelada = False

        # El log se abre en modo texto y sin buffer de línea del lado del hijo
        # (PYTHONUNBUFFERED) para que el avance se vea mientras corre y no
        # aparezca todo junto al final.
        entorno = {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"}

        comando = list(self.comando) + list(argumentos or [])
        for url in tiendas or []:
            comando += ["--tienda", url]
        self.ultimo_comando = comando

        salida = open(self.log_path, "w", encoding="utf-8")
        try:
            self._proceso = subprocess.Popen(
                comando,
                cwd=str(self.cwd),
                stdout=salida,
                stderr=subprocess.STDOUT,
                env=entorno,
                # Grupo propio para poder cancelar el árbol completo sin
                # llevarse por delante al proceso del servidor.
                creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
            )
        finally:
            # El hijo hereda el descriptor; el padre no lo necesita abierto.
            salida.close()

        detalle = f", {len(tiendas)} tienda(s) seleccionada(s)" if tiendas else ""
        logger.info(
            f"{self.etiqueta.capitalize()} lanzada desde la interfaz "
            f"(PID {self._proceso.pid}{detalle})."
        )
        return self.estado()

    def cancelar(self) -> bool:
        """Corta la corrida en curso. Devuelve False si no había ninguna.

        Lo que ya se haya escrito en `fact_precios` queda: la carga ocurre al
        final, así que cancelar antes de eso simplemente descarta la corrida.
        """
        if not self.esta_corriendo() or self._proceso is None:
            return False

        self._cancelada = True
        logger.warning(f"Cancelando la {self.etiqueta} (PID {self._proceso.pid})...")

        self._proceso.terminate()
        try:
            self._proceso.wait(timeout=ESPERA_CIERRE_LIMPIO)
        except subprocess.TimeoutExpired:
            logger.warning("El proceso no cerró por las buenas; se fuerza el cierre.")
            self._proceso.kill()
            self._proceso.wait(timeout=ESPERA_CIERRE_LIMPIO)

        self._refrescar()
        return True

    # -- Salida ----------------------------------------------------------
    def leer_log(self, ultimas_lineas: Optional[int] = None) -> List[str]:
        """Líneas de la salida de la última corrida, sin reventar si no existe."""
        if not self.log_path.exists():
            return []

        try:
            contenido = self.log_path.read_text(encoding="utf-8", errors="replace")
        except OSError as e:
            logger.warning(f"No se pudo leer {self.log_path}: {e}")
            return []

        lineas = [linea for linea in contenido.splitlines() if linea.strip()]
        if ultimas_lineas is not None:
            return lineas[-ultimas_lineas:]
        return lineas


def resumir_avance(lineas: List[str]) -> Optional[str]:
    """Última línea de progreso de tienda, para no hacer leer el log entero.

    El pipeline emite `[tienda] Buscando (3/119): 'Sol Ring'` por cada carta;
    devolver la última da una noción de avance sin mostrar 1.000 líneas.
    """
    for linea in reversed(lineas):
        if "Buscando (" in linea:
            return linea.split("|")[-1].strip()
    return None


# --- Ejecutor compartido ---------------------------------------------------
# Uno por proceso de Python: la corrida es del servidor, no de la pestaña del
# navegador. Si el usuario recarga la página tiene que seguir viendo la misma
# corrida y no poder lanzar una segunda en paralelo.
_ejecutor: Optional[EjecutorPipeline] = None
_ejecutor_pase: Optional[EjecutorPipeline] = None
_ejecutor_sondeo: Optional[EjecutorPipeline] = None


def obtener_ejecutor() -> EjecutorPipeline:
    """Devuelve el ejecutor compartido de la corrida, creándolo la primera vez."""
    global _ejecutor
    if _ejecutor is None:
        _ejecutor = EjecutorPipeline()
    return _ejecutor


def obtener_ejecutor_pase() -> EjecutorPipeline:
    """Ejecutor compartido del asistente del pase de Card Kingdom.

    Va aparte del de la corrida —y no es el mismo con otro comando— porque son
    dos procesos que pueden convivir: renovar el pase mientras una corrida anda
    no sirve de nada (el extractor ya lo leyó), pero tampoco es un error, y con
    un ejecutor compartido lanzar uno cancelaría el seguimiento del otro.
    """
    global _ejecutor_pase
    if _ejecutor_pase is None:
        _ejecutor_pase = EjecutorPipeline(
            log_path=LOG_ULTIMA_RENOVACION,
            comando=COMANDO_RENOVAR_PASE,
            etiqueta="renovación del pase",
        )
    return _ejecutor_pase


def obtener_ejecutor_sondeo() -> EjecutorPipeline:
    """Ejecutor compartido del sondeo de un set: tarda ~20 min y abre su propio
    `asyncio.run()`, igual que la corrida, y no puede pisarle el log."""
    global _ejecutor_sondeo
    if _ejecutor_sondeo is None:
        _ejecutor_sondeo = EjecutorPipeline(
            log_path=LOG_ULTIMO_SONDEO,
            comando=COMANDO_SONDEO,
            etiqueta="sondeo del set",
        )
    return _ejecutor_sondeo


def reiniciar_ejecutor() -> None:
    """Olvida los ejecutores compartidos. Solo para pruebas."""
    global _ejecutor, _ejecutor_pase, _ejecutor_sondeo
    _ejecutor = None
    _ejecutor_pase = None
    _ejecutor_sondeo = None
