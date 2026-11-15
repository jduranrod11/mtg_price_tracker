"""Consultas sobre `dim_ejecucion` (el historial de corridas del pipeline).

`ejecucion_id` era una dimensión degenerada: un string dentro de `fact_precios`
sin ninguna tabla que lo describiera. Acá vive lo que solo tiene sentido a nivel
de corrida —con qué tasa se convirtió Card Kingdom y si la corrida llegó
entera— y las funciones para abrirla y cerrarla.
"""

import os
import re
import sys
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

# Hasta cuántas horas una corrida `en_curso` **sin PID registrado** se considera
# viva. Una corrida completa tarda ~32 minutos (medido sobre las ocho últimas del
# 2026-09-15: entre 30 y 35), así que dos horas es 4x de margen. Ya solo aplica a
# las corridas anteriores a `dim_ejecucion.pid`: las demás se juzgan por su
# proceso (ver `corrida_en_curso`).
HORAS_CORRIDA_VIVA = 2

# Cuánto después de abrirse la corrida puede figurar creado su proceso. El
# proceso nace antes de abrirla, así que esto es solo holgura de reloj; un
# proceso creado más tarde es otro que heredó el PID.
HOLGURA_CREACION = timedelta(minutes=1)

# GetExitCodeProcess devuelve esto mientras el proceso no termina.
_STILL_ACTIVE = 259
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_ERROR_ACCESS_DENIED = 5
_EPOCA_FILETIME = datetime(1601, 1, 1, tzinfo=timezone.utc)
_TH32CS_SNAPPROCESS = 0x2

# Lo que devuelve `creacion_proceso` de un proceso vivo cuya hora de creación no
# se puede leer (acceso denegado, o fuera de Windows).
CREACION_DESCONOCIDA = datetime.min.replace(tzinfo=timezone.utc)

# El proceso que registra una corrida es el intérprete (`sys.executable`).
_RE_INTERPRETE_PYTHON = re.compile(r"^python(w)?(\d+(\.\d+)?)?(\.exe)?$", re.IGNORECASE)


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
    pid: Optional[int] = None,
) -> Ejecucion:
    """Registra la corrida antes de salir a la red, en estado `en_curso`.

    Va primero porque `fact_precios.ejecucion_id` es clave foránea contra esta
    tabla: la fila tiene que existir —y estar comprometida— antes de la carga.
    Que quede en `en_curso` es a propósito: una corrida que muere de un corte de
    luz se queda con ese estado, que es exactamente lo que pasó.

    `pid` es el proceso que la corre (el pipeline pasa `os.getpid()`): con él,
    el cerrojo sabe si sigue viva. Sin él, la juzga por la edad.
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
    ejecucion.pid = pid

    session.commit()
    logger.info(
        f"Corrida {ejecucion_id} abierta: {tiendas_pedidas} tienda(s), "
        f"tasa {tasa_usd_clp}, modo {modo}."
    )
    return ejecucion


def creacion_proceso(pid: int) -> Optional[datetime]:
    """Cuándo se creó el proceso `pid`, si sigue vivo; None si no existe o terminó.

    En Windows va por la API del sistema (ctypes), sin dependencias: `os.kill(pid,
    0)` ahí no consulta, **mata** el proceso (es un `TerminateProcess`). Un
    proceso vivo que no deja leer su hora de creación devuelve
    `CREACION_DESCONOCIDA`: se sabe que está vivo, y `_sigue_viva` decide por el
    nombre del ejecutable si puede ser el de la corrida.
    Fuera de Windows no hay hora de creación y basta con que exista.
    """
    if sys.platform != "win32":
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return None
        except PermissionError:
            pass
        return CREACION_DESCONOCIDA

    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    manejador = kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not manejador:
        if ctypes.get_last_error() == _ERROR_ACCESS_DENIED:
            return CREACION_DESCONOCIDA
        return None
    try:
        codigo = wintypes.DWORD()
        if not kernel32.GetExitCodeProcess(manejador, ctypes.byref(codigo)) or codigo.value != _STILL_ACTIVE:
            return None
        creacion, salida, nucleo, usuario = (wintypes.FILETIME() for _ in range(4))
        if not kernel32.GetProcessTimes(
            manejador, ctypes.byref(creacion), ctypes.byref(salida), ctypes.byref(nucleo), ctypes.byref(usuario)
        ):
            return CREACION_DESCONOCIDA
        # FILETIME: intervalos de 100 ns desde 1601, en UTC.
        intervalos = (creacion.dwHighDateTime << 32) | creacion.dwLowDateTime
        return _EPOCA_FILETIME + timedelta(microseconds=intervalos // 10)
    finally:
        kernel32.CloseHandle(manejador)


def nombre_proceso(pid: int) -> Optional[str]:
    """El nombre del ejecutable del proceso `pid` (`python.exe`), o None si no se sabe.

    Va por una instantánea de procesos (`CreateToolhelp32Snapshot`), que no pide
    abrir el proceso: por eso responde también donde `OpenProcess` da acceso
    denegado, que es justo cuando `creacion_proceso` no puede leer la hora de
    creación. None fuera de Windows, si el proceso no aparece o si la API falla.
    """
    if sys.platform != "win32":
        return None

    import ctypes
    from ctypes import wintypes

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", wintypes.LONG),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", wintypes.WCHAR * 260),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel32.CreateToolhelp32Snapshot.argtypes = (wintypes.DWORD, wintypes.DWORD)
    kernel32.Process32FirstW.argtypes = (wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W))
    kernel32.Process32NextW.argtypes = (wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W))
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)

    instantanea = kernel32.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
    # INVALID_HANDLE_VALUE es -1 como puntero: con restype HANDLE llega como el máximo sin signo.
    if not instantanea or instantanea == ctypes.c_void_p(-1).value:
        return None
    try:
        entrada = PROCESSENTRY32W()
        entrada.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        hay = kernel32.Process32FirstW(instantanea, ctypes.byref(entrada))
        while hay:
            if entrada.th32ProcessID == pid:
                return entrada.szExeFile
            hay = kernel32.Process32NextW(instantanea, ctypes.byref(entrada))
        return None
    finally:
        kernel32.CloseHandle(instantanea)


def es_interprete_python(nombre: str) -> bool:
    """`python.exe`, `pythonw.exe`, `python3.13.exe`...: lo que registra una corrida."""
    return bool(_RE_INTERPRETE_PYTHON.match(nombre))


def _en_utc(marca: datetime) -> datetime:
    # SQLite devuelve la marca sin zona aunque se haya guardado en UTC.
    return marca.replace(tzinfo=timezone.utc) if marca.tzinfo is None else marca


def _sigue_viva(corrida: Ejecucion, limite_edad: datetime) -> bool:
    """Con PID, si su proceso sigue vivo; sin PID, si es más nueva que el límite."""
    if corrida.inicio_utc is None:
        return False
    inicio = _en_utc(corrida.inicio_utc)
    if corrida.pid is None:
        return inicio >= limite_edad
    creado = creacion_proceso(corrida.pid)
    if creado is None:
        return False
    if creado == CREACION_DESCONOCIDA:
        # Vivo, pero sin hora de creación: Windows la niega para los procesos del
        # sistema. El 2026-11-15 el PID de una corrida muerta lo heredó
        # `WmiPrvSE.exe` y la corrida pasó por viva (habría bloqueado la de las
        # 19:00). Si el ejecutable no es un intérprete de Python, no es la
        # corrida; si ni el nombre se puede leer, se la sigue dando por viva.
        nombre = nombre_proceso(corrida.pid)
        return nombre is None or es_interprete_python(nombre)
    # Creado después de abrir la corrida: es otro proceso que heredó el PID.
    return creado <= inicio + HOLGURA_CREACION


def corrida_en_curso(
    session: Session, max_horas: float = HORAS_CORRIDA_VIVA
) -> Optional[Ejecucion]:
    """La corrida `en_curso` más reciente que sigue viva, o None.

    Con PID registrado, viva es que su proceso exista, sin importar cuánto
    lleve. La edad sola se equivocó en las dos direcciones el 2026-11-07: a las
    11:17 bloqueó por una corrida detenida hacía minutos, y a las 19:00 dejó
    partir la programada con otra viva que llevaba más de 2 h porque el equipo
    durmió 4 h 48 min a mitad de camino. Las dos en paralelo duplicaron la carga
    sobre las tiendas (Reglas #8).

    Sin PID (corridas anteriores a la columna), sigue la regla de la edad: más
    vieja que `max_horas` es el rastro de una corrida que murió de un corte.

    Se revisan **todas** las `en_curso`, no solo la última: una muerta más nueva
    no puede tapar a una viva más vieja.
    """
    limite_edad = datetime.now(timezone.utc) - timedelta(hours=max_horas)
    abiertas = (
        session.query(Ejecucion)
        .filter(Ejecucion.estado == EN_CURSO)
        .order_by(Ejecucion.ejecucion_id.desc())
        .all()
    )
    return next((c for c in abiertas if _sigue_viva(c, limite_edad)), None)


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
