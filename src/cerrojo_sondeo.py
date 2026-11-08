"""Que la corrida y el sondeo de un set no recorran las tiendas al mismo tiempo.

No se pisan datos (el sondeo no escribe en la base), pero recorren las mismas
tiendas y juntos son el doble de carga contra límites que son de la plataforma
(Arquitectura #5). La app web ya los hacía excluyentes, pero solo entre lo que
ella misma lanza: la corrida programada y la consola no sabían de un sondeo vivo.
El 2026-11-07 un sondeo lanzado desde la app (10:23 a 11:16) corrió en paralelo
con la corrida programada pendiente (10:27), y desde las 12:47 Shopify bloqueó la
IP el resto del día, con más de 2.600 respuestas 429.

El sondeo no escribe en la base por diseño, así que su cerrojo es un archivo con
su PID, juzgado por proceso vivo como el de las corridas (`creacion_proceso`): un
archivo que quedó de un sondeo muerto no bloquea nada.
"""
import json
import os
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterator, Optional

from src.db.ejecuciones import HOLGURA_CREACION, creacion_proceso
from src.utils.logger import get_logger

logger = get_logger(__name__)

ARCHIVO_SONDEO = Path(__file__).resolve().parent.parent / "sondeo_en_curso.json"

# Cuánto espera una corrida a que termine un sondeo antes de correr igual. Un
# sondeo de 80 cartas tarda ~20 min; 45 deja margen. Pasado eso corre: la
# corrida del día importa más que evitar la carga doble.
MINUTOS_ESPERA_SONDEO = 45
PAUSA_ESPERA = 30.0


@contextmanager
def sondeo_registrado(set_code: str) -> Iterator[None]:
    """Anuncia un sondeo vivo mientras dure el bloque."""
    datos = {"pid": os.getpid(), "set_code": set_code, "inicio_utc": datetime.now(timezone.utc).isoformat()}
    ARCHIVO_SONDEO.write_text(json.dumps(datos), encoding="utf-8")
    try:
        yield
    finally:
        # Solo se borra si sigue siendo el nuestro.
        try:
            if json.loads(ARCHIVO_SONDEO.read_text(encoding="utf-8")).get("pid") == os.getpid():
                ARCHIVO_SONDEO.unlink()
        except (OSError, ValueError):
            pass


def sondeo_vivo() -> Optional[dict]:
    """El sondeo en curso (`pid`, `set_code`, `inicio_utc`), o None.

    Un archivo que quedó de un sondeo muerto, o cuyo PID heredó otro proceso
    (creado después del sondeo), no cuenta.
    """
    try:
        datos = json.loads(ARCHIVO_SONDEO.read_text(encoding="utf-8"))
        pid = int(datos["pid"])
        inicio = datetime.fromisoformat(datos["inicio_utc"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    creado = creacion_proceso(pid)
    if creado is None or creado > inicio + HOLGURA_CREACION:
        return None
    return datos


def esperar_sondeo(
    max_minutos: float = MINUTOS_ESPERA_SONDEO,
    pausa: float = PAUSA_ESPERA,
    dormir: Callable[[float], None] = time.sleep,
) -> bool:
    """Espera a que termine un sondeo vivo. False si se agotó la espera."""
    vivo = sondeo_vivo()
    if vivo is None:
        return True
    logger.info(
        f"Hay un sondeo de '{vivo.get('set_code')}' en curso (proceso {vivo.get('pid')}): la corrida "
        f"espera a que termine, hasta {max_minutos:.0f} min, para no duplicar la carga sobre las tiendas."
    )
    esperado = 0.0
    while sondeo_vivo() is not None:
        if esperado >= max_minutos * 60:
            logger.warning(
                f"El sondeo sigue tras {max_minutos:.0f} min de espera: la corrida sigue igual, "
                "con el doble de carga sobre las tiendas mientras convivan."
            )
            return False
        dormir(pausa)
        esperado += pausa
    logger.info("El sondeo terminó: la corrida sigue.")
    return True
