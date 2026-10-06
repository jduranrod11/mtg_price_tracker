"""Consultas sobre `dim_ejecucion` (el historial de corridas del pipeline).

`ejecucion_id` era una dimensión degenerada: un string dentro de `fact_precios`
sin ninguna tabla que lo describiera. Acá vive lo que solo tiene sentido a nivel
de corrida —con qué tasa se convirtió Card Kingdom y si la corrida llegó
entera— y las funciones para abrirla y cerrarla.
"""

from datetime import date, datetime, timedelta, timezone
from typing import List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.db.models import Ejecucion
from src.utils.logger import get_logger

logger = get_logger(__name__)

# Estados posibles de una corrida.
EN_CURSO = "en_curso"
OK = "ok"
PARCIAL = "parcial"      # Terminó, pero alguna tienda no devolvió una sola fila
FALLIDA = "fallida"      # Reventó a mitad de camino
HISTORICA = "historica"  # Corrida anterior a esta tabla: no sabemos cómo le fue

# Modos de corrida.
COMPLETA = "completa"
SELECCION = "seleccion"

# Hasta cuántas horas una corrida `en_curso` se considera viva. Una corrida
# completa tarda ~32 minutos (medido sobre las ocho últimas del 2026-09-15:
# entre 30 y 35), así que dos horas es 4x de margen. Pasado eso, una `en_curso`
# es una corrida que murió de un corte y no bloquea a la siguiente.
HORAS_CORRIDA_VIVA = 2


class CorridaEnCurso(RuntimeError):
    """Ya hay una corrida viva registrada en `dim_ejecucion`.

    Es el cerrojo **entre procesos**: el `PipelineEnCurso` del runner solo ve
    las corridas lanzadas desde ese mismo dashboard, y una corrida programada
    (Programador de tareas) o una segunda consola no lo conocen. Dos pipelines
    a la vez escribirían dos snapshots del mismo día y se pelearían el lock de
    escritura de SQLite.
    """


def abrir_ejecucion(
    session: Session,
    ejecucion_id: str,
    tasa_usd_clp: float,
    tiendas_pedidas: int,
    modo: str = COMPLETA,
) -> Ejecucion:
    """Registra la corrida antes de salir a la red, en estado `en_curso`.

    Va primero porque `fact_precios.ejecucion_id` es clave foránea contra esta
    tabla: la fila tiene que existir —y estar comprometida— antes de la carga.
    Que quede en `en_curso` es a propósito: una corrida que muere de un corte de
    luz se queda con ese estado, que es exactamente lo que pasó.
    """
    ejecucion = session.get(Ejecucion, ejecucion_id)
    if ejecucion is None:
        ejecucion = Ejecucion(ejecucion_id=ejecucion_id)
        session.add(ejecucion)

    ejecucion.inicio_utc = datetime.now(timezone.utc)
    ejecucion.fin_utc = None
    ejecucion.tasa_usd_clp = float(tasa_usd_clp)
    ejecucion.estado = EN_CURSO
    ejecucion.tiendas_pedidas = int(tiendas_pedidas)
    ejecucion.tiendas_con_datos = None
    ejecucion.filas_cargadas = None
    ejecucion.modo = modo

    session.commit()
    logger.info(
        f"Corrida {ejecucion_id} abierta: {tiendas_pedidas} tienda(s), "
        f"tasa {tasa_usd_clp}, modo {modo}."
    )
    return ejecucion


def corrida_en_curso(
    session: Session, max_horas: float = HORAS_CORRIDA_VIVA
) -> Optional[Ejecucion]:
    """La corrida `en_curso` más reciente si empezó hace menos de `max_horas`, o None.

    Una `en_curso` más vieja que eso no cuenta: es el rastro de una corrida
    que murió de un corte (Reglas #8), no una que esté corriendo.
    """
    limite = datetime.now(timezone.utc) - timedelta(hours=max_horas)
    abierta = (
        session.query(Ejecucion)
        .filter(Ejecucion.estado == EN_CURSO)
        .order_by(Ejecucion.ejecucion_id.desc())
        .first()
    )
    if abierta is None or abierta.inicio_utc is None:
        return None
    inicio = abierta.inicio_utc
    # SQLite devuelve la marca sin zona aunque se haya guardado en UTC.
    if inicio.tzinfo is None:
        inicio = inicio.replace(tzinfo=timezone.utc)
    return abierta if inicio >= limite else None


def evaluar_estado(tiendas_pedidas: Optional[int], tiendas_con_datos: Optional[int]) -> str:
    """`ok` si todas las tiendas pedidas trajeron datos, `parcial` si no.

    Es una señal gruesa a propósito: una tienda que legítimamente no tenía
    ninguna carta en stock (huntercardtcg responde 200 con lista vacía) cuenta
    como corrida parcial. Preferimos ese falso positivo a la alternativa, que es
    la de hoy: un run degradado avanza el snapshot vigente de la tienda y las
    cartas que faltaron desaparecen del dashboard sin dejar rastro.
    """
    if not tiendas_pedidas or tiendas_con_datos is None:
        return OK
    return OK if tiendas_con_datos >= tiendas_pedidas else PARCIAL


def cerrar_ejecucion(
    session: Session,
    ejecucion_id: str,
    estado: Optional[str] = None,
    tiendas_con_datos: Optional[int] = None,
    filas_cargadas: Optional[int] = None,
    benchmark_fecha: Optional[date] = None,
) -> Optional[Ejecucion]:
    """Marca el final de la corrida y su resultado.

    Sin `estado` explícito se deduce de la cobertura con `evaluar_estado`; el
    pipeline pasa `FALLIDA` cuando la corrida murió por una excepción.
    `benchmark_fecha` es de cuándo es el pricelist de Card Kingdom que se usó,
    y queda en NULL si Card Kingdom no participó de la corrida.
    """
    ejecucion = session.get(Ejecucion, ejecucion_id)
    if ejecucion is None:
        # No debería pasar: la abre el propio pipeline. Si pasa, es preferible
        # avisar y seguir a tumbar una corrida que ya cargó sus datos.
        logger.warning(f"No hay fila de corrida {ejecucion_id} para cerrar.")
        return None

    ejecucion.fin_utc = datetime.now(timezone.utc)
    ejecucion.tiendas_con_datos = tiendas_con_datos
    ejecucion.filas_cargadas = filas_cargadas
    ejecucion.benchmark_fecha = benchmark_fecha
    ejecucion.estado = estado or evaluar_estado(ejecucion.tiendas_pedidas, tiendas_con_datos)

    session.commit()
    logger.info(
        f"Corrida {ejecucion_id} cerrada como '{ejecucion.estado}': "
        f"{filas_cargadas} fila(s), {tiendas_con_datos}/{ejecucion.tiendas_pedidas} tienda(s) con datos."
    )
    return ejecucion


def cerrar_corridas_cortadas(session: Session, desde: datetime) -> List[str]:
    """Marca `fallida` las corridas `en_curso` que empezaron desde `desde`.

    Es para cuando el proceso se mató desde afuera: en Windows `terminate()` es
    un `TerminateProcess`, sin `finally` ni `atexit`, así que el pipeline nunca
    llega a cerrar su corrida. Quedaba `en_curso` y durante `HORAS_CORRIDA_VIVA`
    la API la tomaba por una corrida ajena viva, bloqueando la siguiente
    (2026-10-06: cancelada a los 2 s, la portada siguió "actualizando" con 0/11
    tiendas aun reiniciando el servidor). Devuelve los ids que cerró.
    """
    if desde.tzinfo is not None:
        # SQLite guarda la marca sin zona: se compara en UTC ingenuo.
        desde = desde.astimezone(timezone.utc).replace(tzinfo=None)
    cortadas = (
        session.query(Ejecucion)
        .filter(Ejecucion.estado == EN_CURSO, Ejecucion.inicio_utc >= desde)
        .all()
    )
    ids = [c.ejecucion_id for c in cortadas]
    for ejecucion_id in ids:
        cerrar_ejecucion(session, ejecucion_id, estado=FALLIDA)
    return ids


def obtener_ejecucion(session: Session, ejecucion_id: str) -> Optional[Ejecucion]:
    """La corrida pedida, o None si no está registrada."""
    return session.get(Ejecucion, ejecucion_id)


def ejecucion_anterior(session: Session, ejecucion_id: str) -> Optional[Ejecucion]:
    """La corrida inmediatamente anterior a esta, o None si es la primera.

    Sirve para situar una corrida en el día: las alertas comparan snapshots
    **diarios**, así que la segunda corrida de una misma jornada vuelve a medir
    contra ayer y repite lo que ya avisó la primera. Saber que hubo otra antes
    es lo que permite decirlo en el mensaje en vez de parecer un aviso nuevo.

    Ordena por `ejecucion_id`, que es `YYYYMMDD_HHMMSS` en UTC: su orden
    lexicográfico es el cronológico.
    """
    return session.execute(
        select(Ejecucion)
        .where(Ejecucion.ejecucion_id < ejecucion_id)
        .order_by(Ejecucion.ejecucion_id.desc())
        .limit(1)
    ).scalars().first()


def listar_ejecuciones(session: Session, limite: int = 20) -> List[Ejecucion]:
    """Las últimas corridas, de la más reciente a la más vieja.

    Ordena por `ejecucion_id` y no por `inicio_utc` porque el id es
    `YYYYMMDD_HHMMSS` en UTC: su orden lexicográfico es el cronológico y es el
    mismo criterio que usan las consultas analíticas.
    """
    return list(
        session.execute(
            select(Ejecucion).order_by(Ejecucion.ejecucion_id.desc()).limit(limite)
        ).scalars().all()
    )
