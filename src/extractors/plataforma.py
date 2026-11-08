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
from typing import Dict, Optional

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

    # Si el bloqueo sigue cuando vence la pausa, la próxima dura el doble, hasta
    # `PAUSA_MAXIMA`. Apagado por defecto: Jumpseller levanta sus bloqueos solo
    # en ventanas de un minuto y su escalera de reintentos ya está medida. Lo
    # enciende Shopify, cuyo `Retry-After: 60` se queda corto (ver ahí).
    ESCALAR_PAUSA = False
    PAUSA_MAXIMA = 300.0

    # Pausas seguidas tras las cuales se abandonan TODAS las tiendas de la
    # plataforma en esta corrida. `None` = nunca (Jumpseller). Con la IP
    # castigada, seguir pidiendo no trae nada y alarga el castigo.
    PAUSAS_PARA_ABANDONAR: Optional[int] = None

    def __init__(self, *args, **kwargs) -> None:
        self._pausa_hasta = 0.0
        self._proximo_turno = 0.0
        # Por familia de petición (`_familia_peticion`), como el cortacircuitos:
        # la búsqueda de Shopify nunca se bloquea, y su 200 reiniciaba la cuenta
        # de las fichas, que seguían todas en 429.
        self._bloqueos_seguidos: Dict[str, int] = {}
        self._plataforma_caida = False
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

        Con `ESCALAR_PAUSA`, un bloqueo que llega con la pausa ya vencida es un
        bloqueo que siguió: la pausa se duplica. Los 429 de otras tiendas
        DURANTE la pausa no escalan, porque son el mismo bloqueo visto de nuevo.
        """
        familia = self._familia_peticion(url)
        async with self._cerrojo:
            ahora = time.monotonic()
            if ahora >= self._pausa_hasta:
                self._bloqueos_seguidos[familia] = self._bloqueos_seguidos.get(familia, 0) + 1
            seguidos = self._bloqueos_seguidos.get(familia, 0)
            if self.ESCALAR_PAUSA:
                espera = min(espera * 2 ** (seguidos - 1), max(espera, self.PAUSA_MAXIMA))
            self._pausa_hasta = max(self._pausa_hasta, ahora + espera)
            recien_caida = (
                self.PAUSAS_PARA_ABANDONAR is not None
                and seguidos >= self.PAUSAS_PARA_ABANDONAR
                and not self._plataforma_caida
            )
            if recien_caida:
                self._plataforma_caida = True
        if recien_caida:
            logger.error(
                f"La plataforma sigue bloqueada tras {seguidos} pausas seguidas: se abandonan "
                f"todas sus tiendas en esta corrida. Lo que alcanzaron a traer se carga igual."
            )
        elif self.ESCALAR_PAUSA and seguidos > 1:
            logger.warning(
                f"La plataforma sigue bloqueada ({seguidos} pausas seguidas): "
                f"todas sus tiendas esperan {espera:.0f}s."
            )

    async def _al_responder_bien(self, url: str) -> None:
        """Una respuesta buena termina la seguidilla de bloqueos de SU familia."""
        self._bloqueos_seguidos[self._familia_peticion(url)] = 0

    def _tienda_caida(self, tienda: str) -> bool:
        """Con la plataforma abandonada, todas sus tiendas lo están."""
        return self._plataforma_caida or super()._tienda_caida(tienda)

    def _motivo_caida(self, tienda: str) -> str:
        if self._plataforma_caida:
            return "porque su plataforma sigue bloqueada"
        return super()._motivo_caida(tienda)
