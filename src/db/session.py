"""Motor y sesiones de SQLAlchemy, con la configuración de SQLite que el
proyecto necesita para que dos procesos convivan sobre el mismo archivo.

El dashboard lee mientras el pipeline —que corre como subproceso
(`src/runner.py`)— escribe. Con la configuración por defecto de SQLite eso
termina en `database is locked`, así que acá se fija lo mínimo para sostenerlo.

También decide **qué base** se abre: la de producción vive solo en la carpeta
principal del repositorio, y un worktree no la abre por accidente (ver
`.claude/rules/agentes.md`).
"""

import os
from pathlib import Path
from typing import Mapping, Optional

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker

# La base de producción, relativa al directorio de trabajo (los scripts y la
# tarea diaria fijan la raíz del proyecto como cwd).
DB_URL = "sqlite:///mtg_tracker.db"

# Otra base para este proceso, por ejemplo una copia dentro de un worktree:
# `MTG_DB_URL=sqlite:///copia.db`. Es la única forma de usar una base en un worktree.
VARIABLE_URL = "MTG_DB_URL"

RAIZ_PROYECTO = Path(__file__).resolve().parent.parent.parent

# Cuánto espera una escritura a que la otra suelte el lock antes de rendirse.
# El pipeline hace un INSERT masivo de miles de filas al final de la corrida;
# el default de SQLite (5 s) es corto para eso si el dashboard está leyendo.
TIMEOUT_LOCK_SEGUNDOS = 30.0


class BaseFueraDeProduccion(RuntimeError):
    """Se pidió la base por defecto desde un worktree, donde no está la de verdad."""


def es_worktree(raiz: Path = RAIZ_PROYECTO) -> bool:
    """Si `raiz` es un worktree enlazado de git (los de Orca y los de Claude Code).

    En un worktree `.git` es un archivo con `gitdir: ...`; en la carpeta
    principal es la carpeta del repositorio.
    """
    return (raiz / ".git").is_file()


def raiz_produccion(raiz: Path = RAIZ_PROYECTO) -> Path:
    """La carpeta principal del repositorio, que es la de producción.

    Desde un worktree, sigue `gitdir` hasta el `.git` común (archivo
    `commondir`) y devuelve su carpeta padre. Fuera de un worktree es `raiz`.
    Lo usan las skills de solo lectura, que desde un worktree tienen que leer la
    base y los logs reales.
    """
    archivo_git = raiz / ".git"
    if not archivo_git.is_file():
        return raiz
    contenido = archivo_git.read_text(encoding="utf-8").strip()
    if not contenido.startswith("gitdir:"):
        return raiz
    gitdir = Path(contenido.split(":", 1)[1].strip())
    if not gitdir.is_absolute():
        gitdir = (raiz / gitdir).resolve()
    comun = gitdir
    commondir = gitdir / "commondir"
    if commondir.is_file():
        comun = (gitdir / commondir.read_text(encoding="utf-8").strip()).resolve()
    return comun.parent


def resolver_url(entorno: Optional[Mapping[str, str]] = None) -> str:
    """`MTG_DB_URL` si está definida; si no, la base de producción."""
    entorno = os.environ if entorno is None else entorno
    return entorno.get(VARIABLE_URL) or DB_URL


def verificar_checkout(
    url: str, raiz: Path = RAIZ_PROYECTO, entorno: Optional[Mapping[str, str]] = None
) -> None:
    """Aborta si un worktree está por abrir la base por defecto.

    Con la URL relativa, en un worktree SQLite **crearía una base vacía sin
    avisar**: el pipeline arrancaría sin wishlist ni tasa, o peor, con una copia
    que nadie sabe que existe. La producción vive en la carpeta principal
    (`master`) y los worktrees son para desarrollar, sin base salvo que se pida
    una explícitamente con `MTG_DB_URL`.
    """
    entorno = os.environ if entorno is None else entorno
    if url == DB_URL and not entorno.get(VARIABLE_URL) and es_worktree(raiz):
        raise BaseFueraDeProduccion(
            f"{raiz} es un worktree: la base de producción no está aquí y no se crea "
            f"una vacía. Para leerla, usa las skills consultar-base o diagnosticar-corrida "
            f"(van a {raiz_produccion(raiz)}). Para una copia propia, define "
            f"{VARIABLE_URL}=sqlite:///ruta/a/copia.db."
        )


# Creación del motor. `timeout` es del driver, no de SQLAlchemy: se traduce en
# el `busy_timeout` que aplica a cada conexión.
engine = create_engine(
    resolver_url(),
    echo=False,
    connect_args={"timeout": TIMEOUT_LOCK_SEGUNDOS},
)


@event.listens_for(engine, "do_connect")
def _vigilar_worktree(dialect, conn_rec, cargs, cparams) -> None:
    """Antes de que SQLite abra (o cree) el archivo, no al importar: las pruebas
    importan este módulo en cualquier checkout y usan sus propias bases."""
    verificar_checkout(str(engine.url))


@event.listens_for(Engine, "connect")
def _configurar_sqlite(dbapi_connection, connection_record) -> None:
    """Aplica los PRAGMA de SQLite a cada conexión nueva.

    Se engancha a `Engine` (no solo al motor de este módulo) para que las bases
    temporales de las pruebas y las de Alembic queden con el mismo
    comportamiento que producción: una prueba que pasa porque las claves
    foráneas no se aplican no prueba nada.

    * **`foreign_keys=ON`**: SQLite ignora las FK salvo que se pidan
      explícitamente, por conexión. Estaban declaradas en el DDL y no se
      aplicaban: borrar una tienda dejaba hechos huérfanos sin un solo error.
    * **`journal_mode=WAL`**: permite leer mientras se escribe, que es
      exactamente el patrón dashboard/pipeline. Con el modo `delete` por
      defecto, un lector bloquea al escritor y viceversa. Es una propiedad
      persistente del archivo: se fija una vez y queda, pero se reafirma en
      cada conexión porque cuesta nada y cubre las bases recién creadas.
    * **`synchronous=NORMAL`**: seguro bajo WAL y mucho más rápido para el
      INSERT masivo de la carga.

    Las bases en memoria (`sqlite://`) ignoran el WAL y siguen en `memory`:
    el PRAGMA no falla, simplemente no aplica.
    """
    if not _es_sqlite(dbapi_connection):
        return

    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute(f"PRAGMA busy_timeout={int(TIMEOUT_LOCK_SEGUNDOS * 1000)}")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
    finally:
        cursor.close()


def _es_sqlite(dbapi_connection) -> bool:
    """El listener es global a `Engine`, así que tiene que ignorar cualquier
    motor que no sea SQLite (el día que la URL apunte a SQL Server)."""
    return type(dbapi_connection).__module__.startswith("sqlite3")


# Fábrica de sesiones
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def get_session():
    """
    Generador que provee una sesión de base de datos.
    Asegura que la sesión se cierre (y se libere la conexión) al terminar.
    """
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
