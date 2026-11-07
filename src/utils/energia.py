"""Que Windows no suspenda el equipo por inactividad mientras dura un trabajo largo.

El 2026-11-07 una corrida lanzada desde la app web quedó congelada de 14:11 a
18:59: Windows suspendió el equipo por inactividad (evento Kernel-Power 42,
"Sleep Reason: System Idle"). La corrida llevaba entonces más de 2 h según el
reloj, y al despertar la programada de las 19:00 la dio por muerta y corrió en
paralelo, duplicando la carga sobre las tiendas. La tarea programada tiene
`-WakeToRun`, pero eso solo despierta el equipo para EMPEZAR.

`SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)` es la API
documentada para esto: impide la suspensión por inactividad mientras el hilo
que la pidió siga vivo, sin encender la pantalla y sin impedir que el usuario
suspenda a mano o cierre la tapa. Se libera sola si el proceso muere.
"""
import sys
from contextlib import contextmanager
from typing import Iterator

from src.utils.logger import get_logger

logger = get_logger(__name__)

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001


def _fijar_estado(banderas: int) -> bool:
    """Llama a la API; devuelve False si no se pudo (otro sistema, o falló)."""
    if sys.platform != "win32":
        return False
    import ctypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.SetThreadExecutionState.restype = ctypes.c_uint32
    kernel32.SetThreadExecutionState.argtypes = (ctypes.c_uint32,)
    return kernel32.SetThreadExecutionState(banderas) != 0


@contextmanager
def mantener_despierto(motivo: str) -> Iterator[None]:
    """Mientras dure el bloque, el equipo no se suspende por inactividad.

    Debe envolver el trabajo en el MISMO hilo: el estado es por hilo. Si la API
    no está disponible el bloque corre igual; quedarse despierto es una ayuda,
    no una condición para trabajar.
    """
    activo = _fijar_estado(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
    if activo:
        logger.info(f"El equipo no se suspenderá por inactividad mientras dure: {motivo}.")
    try:
        yield
    finally:
        if activo:
            _fijar_estado(ES_CONTINUOUS)
