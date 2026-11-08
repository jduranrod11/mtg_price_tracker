"""Mantenimiento de los índices: estadísticas al día y una revisión periódica.

Dos cosas distintas, con frecuencias distintas:

* **`actualizar_estadisticas`, al cerrar cada corrida.** `PRAGMA optimize`
  (con `0x10002`: revisar todas las tablas y correr ANALYZE donde haga falta) le
  da al planificador de SQLite el tamaño real de cada índice. La base nunca lo
  había corrido: medido el 2026-11-08 sobre una copia, la consulta del snapshot
  vigente bajó de 0,52 s a 0,18 s y la del historial de 30 días no cambió
  (~3 s). Cuesta ~0,2 s, porque desde SQLite 3.46 `optimize` acota cuántas filas
  muestrea.
* **`revisar`, una vez al mes** (`DIAS_ENTRE_REVISIONES`). Mide las consultas
  que de verdad usan la app, el reporte y las alertas, guarda el plan de cada
  una y lo compara con la revisión anterior. Avisa si una pasa su tope de
  tiempo, si tardó más del doble que la vez pasada o si su plan empezó a leer
  `fact_precios` entera. No crea índices: un índice nuevo es una migración de
  Alembic (base-de-datos.md), y se decide midiendo antes y después.
"""
import json
import re
import time
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Dict, List, Optional

from sqlalchemy import text
from sqlalchemy.engine import Engine

from src.utils.logger import get_logger

logger = get_logger(__name__)

RAIZ_PROYECTO = Path(__file__).resolve().parent.parent.parent
CARPETA_REVISIONES = RAIZ_PROYECTO / "reportes" / "indices"
DIAS_ENTRE_REVISIONES = 30

# Topes por consulta, en segundos. Medido el 2026-11-08 (448.386 filas en
# fact_precios, 82 días de corridas): vigentes 0,18 s con estadísticas, historial
# de 30 días ~3 s, cobertura < 0,01 s. Cada tope deja ~3x de margen sobre lo
# medido: lo que avisa es un cambio de régimen, no el crecimiento normal.
TOPES_SEGUNDOS = {
    "precios_vigentes": 2.0,
    "historial_30_dias": 10.0,
    "cobertura": 1.0,
}
# Cuánto puede crecer el tiempo de una consulta entre dos revisiones sin avisar.
FACTOR_DE_ALERTA = 2.0

# Una lectura completa de la tabla de hechos en el plan. Las de los CTE (alias
# como `p` en `Cobertura p`) no se pueden indexar y no cuentan.
_LECTURA_COMPLETA = re.compile(r"^SCAN (fact_precios)\b(?!.*INDEX)")


@dataclass
class MedicionConsulta:
    nombre: str
    segundos: float
    filas: int
    plan: List[str]
    lecturas_completas: List[str] = field(default_factory=list)


@dataclass
class Revision:
    fecha: str
    bytes_base: Optional[int]
    filas_por_tabla: Dict[str, int]
    consultas: List[MedicionConsulta]
    avisos: List[str] = field(default_factory=list)


def actualizar_estadisticas(engine: Engine) -> None:
    """ANALYZE donde haga falta (`PRAGMA optimize=0x10002`). Solo SQLite."""
    if engine.url.get_backend_name() != "sqlite":
        return
    with engine.connect() as conexion:
        conexion.exec_driver_sql("PRAGMA optimize=0x10002")
        conexion.commit()


def consultas_criticas(hoy: Optional[date] = None) -> Dict[str, str]:
    """Las consultas que pagan la app web, el reporte y las alertas, tal como las arman.

    Se importan de la analítica y no se copian: una copia dejaría de medir la
    consulta real el primer día que esta cambie.
    """
    from src.analytics.dolar_efectivo import (
        construir_query_precios_historicos,
        construir_query_precios_vigentes,
    )
    from src.analytics.salud import QUERY_COBERTURA

    hoy = hoy or date.today()
    desde = (hoy - timedelta(days=30)).strftime("%Y%m%d")
    return {
        "precios_vigentes": construir_query_precios_vigentes(),
        "historial_30_dias": construir_query_precios_historicos(desde_ejecucion=desde),
        "cobertura": QUERY_COBERTURA,
    }


def _medir(conexion, nombre: str, sql: str) -> MedicionConsulta:
    plan = [fila[3] for fila in conexion.exec_driver_sql("EXPLAIN QUERY PLAN " + sql).fetchall()]
    inicio = time.perf_counter()
    filas = len(conexion.execute(text(sql)).fetchall())
    segundos = time.perf_counter() - inicio
    return MedicionConsulta(
        nombre=nombre,
        segundos=round(segundos, 3),
        filas=filas,
        plan=plan,
        lecturas_completas=[p for p in plan if _LECTURA_COMPLETA.match(p)],
    )


def comparar(actual: Revision, anterior: Optional[Revision]) -> List[str]:
    """Los avisos de una revisión: topes, crecimiento contra la anterior y lecturas completas."""
    avisos = []
    previas = {c.nombre: c for c in anterior.consultas} if anterior else {}
    for consulta in actual.consultas:
        tope = TOPES_SEGUNDOS.get(consulta.nombre)
        if tope is not None and consulta.segundos > tope:
            avisos.append(f"{consulta.nombre} tardó {consulta.segundos:.2f} s, sobre su tope de {tope:.0f} s.")
        previa = previas.get(consulta.nombre)
        if previa and previa.segundos > 0.05 and consulta.segundos > FACTOR_DE_ALERTA * previa.segundos:
            avisos.append(
                f"{consulta.nombre} pasó de {previa.segundos:.2f} s a {consulta.segundos:.2f} s "
                f"desde la revisión del {anterior.fecha}."
            )
        if consulta.lecturas_completas:
            avisos.append(f"{consulta.nombre} lee fact_precios entera: {'; '.join(consulta.lecturas_completas)}.")
    return avisos


def revisar(engine: Engine, hoy: Optional[date] = None, anterior: Optional[Revision] = None) -> Revision:
    """Mide las consultas críticas y arma la revisión con sus avisos."""
    from src.db.respaldo import ruta_de_la_base

    with engine.connect() as conexion:
        tablas = [fila[0] for fila in conexion.exec_driver_sql(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )]
        filas = {t: conexion.exec_driver_sql(f'SELECT COUNT(*) FROM "{t}"').scalar() for t in tablas}
        consultas = [_medir(conexion, nombre, sql) for nombre, sql in consultas_criticas(hoy).items()]

    base = ruta_de_la_base(engine)
    revision = Revision(
        fecha=(hoy or date.today()).isoformat(),
        bytes_base=base.stat().st_size if base and base.exists() else None,
        filas_por_tabla=filas,
        consultas=consultas,
    )
    revision.avisos = comparar(revision, anterior)
    return revision


def guardar(revision: Revision, carpeta: Optional[Path] = None) -> Path:
    carpeta = carpeta or CARPETA_REVISIONES
    carpeta.mkdir(parents=True, exist_ok=True)
    ruta = carpeta / f"{revision.fecha}.json"
    ruta.write_text(json.dumps(asdict(revision), ensure_ascii=False, indent=2), encoding="utf-8")
    return ruta


def ultima_revision(carpeta: Optional[Path] = None) -> Optional[Revision]:
    carpeta = carpeta or CARPETA_REVISIONES
    archivos = sorted(carpeta.glob("????-??-??.json")) if carpeta.exists() else []
    if not archivos:
        return None
    datos = json.loads(archivos[-1].read_text(encoding="utf-8"))
    datos["consultas"] = [MedicionConsulta(**c) for c in datos["consultas"]]
    return Revision(**datos)


def toca_revisar(hoy: Optional[date] = None, carpeta: Optional[Path] = None) -> bool:
    anterior = ultima_revision(carpeta)
    if anterior is None:
        return True
    hoy = hoy or date.today()
    return (hoy - date.fromisoformat(anterior.fecha)).days >= DIAS_ENTRE_REVISIONES


def revisar_si_toca(engine: Engine, hoy: Optional[date] = None, carpeta: Optional[Path] = None) -> Optional[Revision]:
    """La revisión mensual: si pasaron `DIAS_ENTRE_REVISIONES` desde la última.

    Los avisos van al log como WARNING; la revisión completa queda en
    `reportes/indices/<fecha>.json` para comparar con la siguiente.
    """
    if not toca_revisar(hoy, carpeta):
        return None
    revision = revisar(engine, hoy, ultima_revision(carpeta))
    ruta = guardar(revision, carpeta)
    tiempos = ", ".join(f"{c.nombre} {c.segundos:.2f} s" for c in revision.consultas)
    logger.info(f"Revisión mensual de índices guardada en {ruta}: {tiempos}.")
    for aviso in revision.avisos:
        logger.warning(f"Revisión de índices: {aviso} Ver .claude/rules/base-de-datos.md.")
    return revision
