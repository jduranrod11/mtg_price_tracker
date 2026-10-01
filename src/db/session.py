"""Motor y sesiones de SQLAlchemy, con la configuración de SQLite que el
proyecto necesita para que dos procesos convivan sobre el mismo archivo.

El dashboard lee mientras el pipeline —que corre como subproceso
(`src/runner.py`)— escribe. Con la configuración por defecto de SQLite eso
termina en `database is locked`, así que acá se fija lo mínimo para sostenerlo.
"""

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker

# Configuración por defecto usando SQLite para pruebas iniciales.
# Cuando quieras apuntar a tu SQL Server local o productivo,
# simplemente cambia esta cadena por tu conexión mssql+pyodbc.
DB_URL = "sqlite:///mtg_tracker.db"

# Cuánto espera una escritura a que la otra suelte el lock antes de rendirse.
# El pipeline hace un INSERT masivo de miles de filas al final de la corrida;
# el default de SQLite (5 s) es corto para eso si el dashboard está leyendo.
TIMEOUT_LOCK_SEGUNDOS = 30.0

# Creación del motor. `timeout` es del driver, no de SQLAlchemy: se traduce en
# el `busy_timeout` que aplica a cada conexión.
engine = create_engine(
    DB_URL,
    echo=False,
    connect_args={"timeout": TIMEOUT_LOCK_SEGUNDOS},
)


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
