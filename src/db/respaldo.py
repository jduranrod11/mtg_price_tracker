"""Respaldo automático de la base (`mtg_tracker.db`).

La base es un solo archivo con todo lo que no se puede volver a bajar: la
historia de precios (cada corrida es una foto del mercado de ese día), la
wishlist, las condiciones de las tiendas y los veredictos hechos a mano. Hasta
el 2026-11-08 no tenía respaldo: un disco que falla o una migración que sale
mal se llevaba todo.

Decisiones:
* **Se copia con la API de respaldo de SQLite** (`sqlite3.Connection.backup`),
  no copiando el archivo: con WAL activo parte de lo escrito vive en
  `mtg_tracker.db-wal`, y copiar solo el `.db` mientras la app lee puede dejar
  una copia a la que le faltan las últimas corridas o que no abre.
* **Se verifica antes de guardarla** (`PRAGMA quick_check`): un respaldo que no
  abre se descubre el día que se necesita, que es el peor día.
* **Va comprimido**: 147 MB → 28 MB (medido el 2026-11-08; 0,6 s la copia,
  0,2 s la verificación, 2 s el zip). Importa si la carpeta se sincroniza con
  la nube.
* **Se conservan los últimos `DIAS` días y las últimas `SEMANAS` semanas**, el
  más nuevo de cada uno. Varias corridas en un día dejan un solo respaldo de ese
  día. Solo se borran archivos con el nombre que deja este módulo: lo demás que
  haya en la carpeta no se toca.
* **La carpeta se elige en `respaldo.env`** (`CARPETA=...`, fuera de git como
  los otros `.env`). Sin ese archivo va a `respaldos/` en la raíz del proyecto:
  protege de una migración o un error, pero no de que falle el disco. Para eso
  conviene apuntarla a una carpeta sincronizada (OneDrive).
"""
import re
import sqlite3
import tempfile
import zipfile
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set

from sqlalchemy.engine import Engine

from src.utils.logger import get_logger

logger = get_logger(__name__)

RAIZ_PROYECTO = Path(__file__).resolve().parent.parent.parent
ARCHIVO_CONFIG = RAIZ_PROYECTO / "respaldo.env"
CARPETA_POR_DEFECTO = RAIZ_PROYECTO / "respaldos"

DIAS = 7
SEMANAS = 4

PREFIJO = "mtg_tracker_"
_NOMBRE = re.compile(rf"^{PREFIJO}(\d{{8}}_\d{{6}})\.zip$")
NOMBRE_DENTRO_DEL_ZIP = "mtg_tracker.db"


class RespaldoInvalido(RuntimeError):
    """La copia no pasó la verificación: no se guarda."""


@dataclass(frozen=True)
class Respaldo:
    ruta: Path
    fecha: datetime
    bytes: int


def carpeta_respaldos(archivo_config: Optional[Path] = None) -> Path:
    """La carpeta de `respaldo.env` (`CARPETA=...`), o `respaldos/` sin él."""
    archivo = archivo_config or ARCHIVO_CONFIG
    if archivo.exists():
        for linea in archivo.read_text(encoding="utf-8").splitlines():
            clave, _, valor = linea.partition("=")
            if clave.strip().upper() == "CARPETA" and valor.strip():
                return Path(valor.strip().strip('"')).expanduser()
    return CARPETA_POR_DEFECTO


def ruta_de_la_base(engine: Engine) -> Optional[Path]:
    """El archivo detrás del motor, o None si no es un SQLite en disco."""
    if engine.url.get_backend_name() != "sqlite":
        return None
    base = engine.url.database
    if not base or base == ":memory:":
        return None
    return Path(base).resolve()


def listar(carpeta: Path) -> List[Respaldo]:
    """Los respaldos de la carpeta, del más viejo al más nuevo."""
    if not carpeta.exists():
        return []
    respaldos = []
    for ruta in carpeta.iterdir():
        coincide = _NOMBRE.match(ruta.name)
        if coincide and ruta.is_file():
            fecha = datetime.strptime(coincide.group(1), "%Y%m%d_%H%M%S")
            respaldos.append(Respaldo(ruta, fecha, ruta.stat().st_size))
    return sorted(respaldos, key=lambda r: r.fecha)


def elegir_conservados(fechas: Iterable[datetime], dias: int = DIAS, semanas: int = SEMANAS) -> Set[datetime]:
    """Qué respaldos sobreviven a la rotación.

    El más nuevo de cada uno de los últimos `dias` días que tienen respaldo, y
    el más nuevo de cada una de las últimas `semanas` semanas (ISO). Se cuentan
    días y semanas **con** respaldo, no del calendario: si el equipo estuvo una
    semana apagado, no se borra todo lo anterior por viejo.
    """
    por_dia: Dict[date, datetime] = {}
    por_semana: Dict[tuple, datetime] = {}
    for fecha in fechas:
        dia = fecha.date()
        semana = tuple(fecha.isocalendar()[:2])
        por_dia[dia] = max(por_dia.get(dia, fecha), fecha)
        por_semana[semana] = max(por_semana.get(semana, fecha), fecha)
    conservados = {por_dia[d] for d in sorted(por_dia)[-dias:]} if dias > 0 else set()
    if semanas > 0:
        conservados |= {por_semana[s] for s in sorted(por_semana)[-semanas:]}
    return conservados


def rotar(carpeta: Path, dias: int = DIAS, semanas: int = SEMANAS) -> List[Path]:
    """Borra los respaldos que la rotación no conserva. Devuelve los borrados."""
    respaldos = listar(carpeta)
    conservados = elegir_conservados((r.fecha for r in respaldos), dias, semanas)
    borrados = []
    for r in respaldos:
        if r.fecha not in conservados:
            r.ruta.unlink()
            borrados.append(r.ruta)
    return borrados


def verificar(copia: Path) -> str:
    """`PRAGMA quick_check` de la copia: "ok" o la primera falla que encuentra."""
    conexion = sqlite3.connect(copia)
    try:
        return conexion.execute("PRAGMA quick_check").fetchone()[0]
    finally:
        conexion.close()


def respaldar(
    base: Path,
    carpeta: Path,
    ahora: Optional[datetime] = None,
    dias: int = DIAS,
    semanas: int = SEMANAS,
) -> Respaldo:
    """Copia la base, la verifica, la comprime en `carpeta` y rota.

    La copia sale de una conexión de solo lectura: el respaldo no puede tomar el
    cerrojo de escritura que necesita la app o una corrida.
    """
    ahora = ahora or datetime.now()
    carpeta.mkdir(parents=True, exist_ok=True)
    destino = carpeta / f"{PREFIJO}{ahora:%Y%m%d_%H%M%S}.zip"

    with tempfile.TemporaryDirectory(prefix="respaldo_mtg_") as temporal:
        copia = Path(temporal) / NOMBRE_DENTRO_DEL_ZIP
        origen = sqlite3.connect(f"file:{base.as_posix()}?mode=ro", uri=True)
        try:
            destino_sqlite = sqlite3.connect(copia)
            try:
                origen.backup(destino_sqlite)
            finally:
                destino_sqlite.close()
        finally:
            origen.close()
        resultado = verificar(copia)
        if resultado != "ok":
            raise RespaldoInvalido(f"La copia de {base.name} no pasó quick_check: {resultado}")

        # Se escribe con otro nombre y se renombra al final: un zip a medias
        # (sin espacio, corte de luz) no queda con nombre de respaldo válido.
        parcial = destino.with_suffix(".zip.parcial")
        with zipfile.ZipFile(parcial, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zip_:
            zip_.write(copia, NOMBRE_DENTRO_DEL_ZIP)
        parcial.replace(destino)

    borrados = rotar(carpeta, dias, semanas)
    respaldo = Respaldo(destino, ahora.replace(microsecond=0), destino.stat().st_size)
    logger.info(
        f"Base respaldada en {destino} ({respaldo.bytes / 1e6:.0f} MB)"
        + (f"; rotación: {len(borrados)} respaldo(s) viejo(s) borrado(s)." if borrados else ".")
    )
    return respaldo


def respaldar_motor(engine: Engine, carpeta: Optional[Path] = None) -> Optional[Respaldo]:
    """Respalda la base detrás de `engine` en la carpeta configurada.

    Una base en memoria (las pruebas) no se respalda.
    """
    base = ruta_de_la_base(engine)
    if base is None or not base.exists():
        return None
    return respaldar(base, carpeta or carpeta_respaldos())
