"""Ritmo y pausa compartidos por todas las tiendas de una misma plataforma.

Jumpseller y Shopify limitan la tasa por IP en toda la plataforma, no por sitio:
dos tiendas distintas se bloquean juntas (Jumpseller medido el 2026-10-06,
Shopify el 2026-11-07, con las cinco Shopify bloqueadas con 8 s de diferencia).
Contra un límite así el `delay` de cada tienda no alcanza, porque cada tienda
nueva suma su ritmo al total, y un bloqueo en una tienda tiene que frenar a las
demás. El pipeline crea UNA instancia por motor y le pasa todas sus URLs, así
que el estado de esta clase se comparte solo.
"""
import asyncio
import time

from src.utils.logger import get_logger

logger = get_logger(__name__)


class RitmoDePlataforma:
    """Mixin para un extractor cuyas tiendas comparten un límite de plataforma.

    Va antes de `BaseExtractor` en la herencia, para que sus ganchos
    (`_antes_de_pedir`, `_al_bloquearse`) reemplacen a los vacíos de la base.
    """

    # Separación mínima entre dos peticiones cualesquiera a la plataforma, sea
    # de la tienda que sea. Cada extractor fija el suyo, medido.
    INTERVALO_PLATAFORMA = 0.0

    def __init__(self, *args, **kwargs) -> None:
        self._pausa_hasta = 0.0
        self._proximo_turno = 0.0
        self._cerrojo = asyncio.Lock()
        super().__init__(*args, **kwargs)

    async def _antes_de_pedir(self, url: str) -> None:
        """Respeta la pausa que haya dejado un bloqueo y el ritmo de la plataforma.

        Cada petición reserva el siguiente hueco libre, separado del anterior por
        `INTERVALO_PLATAFORMA` y nunca antes de que venza la pausa de un bloqueo
        (un 429 de cualquier tienda frena a todas). Reservar en vez de esperar y
        volver a mirar hace que el orden sea el de llegada y que dos tiendas no
        tomen el mismo hueco. Y al vencer una pausa las tiendas no salen todas a
        la vez: salen de a una, separadas por el intervalo. Sin eso, el
        2026-11-07 la ráfaga de las cinco Shopify al vencer cada pausa provocaba
        el 429 siguiente, y la plataforma avanzaba de a una carta por minuto.
        """
        async with self._cerrojo:
            ahora = time.monotonic()
            turno = max(ahora, self._proximo_turno, self._pausa_hasta)
            self._proximo_turno = turno + self.INTERVALO_PLATAFORMA

        espera = turno - ahora
        if espera > 0:
            logger.debug(f"Turno de la plataforma: {espera:.1f}s antes de pedir {url}")
            await asyncio.sleep(espera)

    async def _al_bloquearse(self, url: str, espera: float) -> None:
        """Un 429 en una tienda frena a todas las de la plataforma.

        Mientras una tienda espera, las otras seguían pidiendo y sostenían el
        bloqueo de todas. No es un cerrojo permanente: fuera de un bloqueo
        siguen en paralelo, al ritmo de `INTERVALO_PLATAFORMA`.
        """
        async with self._cerrojo:
            self._pausa_hasta = max(self._pausa_hasta, time.monotonic() + espera)
