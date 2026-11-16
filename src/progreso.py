"""
Lectura del avance de una corrida a partir de su log.

El pipeline corre como subproceso (`src/runner.py`), así que el dashboard no
tiene acceso a su estado interno: lo único compartido es la salida de texto.
Este módulo la traduce a un estado por tienda —cuántas cartas van, cuántas
tienen stock, si quedó bloqueada— para que la vista solo dibuje.

Vive aparte de `src/runner.py` a propósito: es lógica pura, sin procesos ni
servidor web, y se puede probar con un log de mentira.
"""

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional

# Formato de las líneas que emite `BaseExtractor._procesar_tienda`. Es contrato
# entre el extractor y el tablero: si cambia allá, cambia acá y en las pruebas.
_BUSCANDO = re.compile(r"\[(?P<tienda>[^\]]+)\] Buscando \((?P<i>\d+)/(?P<total>\d+)\)")
_ENCONTRADAS = re.compile(r"\[(?P<tienda>[^\]]+)\] Encontradas (?P<n>\d+) ofertas")
_TERMINADA = re.compile(
    r"\[(?P<tienda>[^\]]+)\] Tienda terminada: (?P<con_stock>\d+)/(?P<total>\d+) cartas "
    r"con stock, (?P<ofertas>\d+) ofertas"
)
# "[reino-eldrazi.cl] Tienda abandonada tras 8 fallos definitivos seguidos: se saltan…"
# La tienda abandonada igual emite su línea de cierre, así que termina como
# `TERMINADA`; el motivo es lo que la distingue de una que terminó bien.
_ABANDONADA = re.compile(r"\[(?P<tienda>[^\]]+)\] Tienda abandonada (?P<motivo>.+?): se saltan")
# Los bloqueos no traen el nombre de la tienda, sino su URL.
_BLOQUEO = re.compile(r"Bloqueo HTTP (?P<codigo>\d+) en https?://(?:www\.)?(?P<dominio>[^/\s]+)")

# Estados posibles de una tienda dentro de una corrida.
EN_ESPERA = "en_espera"
BUSCANDO = "buscando"
TERMINADA = "terminada"


@dataclass
class ProgresoTienda:
    """Avance de una tienda dentro de la corrida."""

    nombre: str
    buscadas: int = 0
    total: int = 0
    cartas_con_stock: int = 0
    ofertas: int = 0
    bloqueos: int = 0
    estado: str = EN_ESPERA
    ultima_carta: Optional[str] = None
    # Por qué se la abandonó, si se la abandonó ("tras 8 fallos definitivos
    # seguidos", "por tiempo: 92 min…"). None si terminó entera.
    abandonada: Optional[str] = None

    @property
    def fraccion(self) -> float:
        """Avance entre 0 y 1, listo para una barra de progreso."""
        if self.estado == TERMINADA:
            return 1.0
        if not self.total:
            return 0.0
        # `buscadas` se emite ANTES de consultar la carta, así que i/total
        # adelantaría el avance en una posición: se cuenta lo ya resuelto.
        return max(0.0, min(1.0, (self.buscadas - 1) / self.total))


@dataclass
class ProgresoCorrida:
    """Estado de todas las tiendas de una corrida."""

    tiendas: Dict[str, ProgresoTienda] = field(default_factory=dict)

    def _para(self, nombre: str) -> ProgresoTienda:
        if nombre not in self.tiendas:
            self.tiendas[nombre] = ProgresoTienda(nombre=nombre)
        return self.tiendas[nombre]

    @property
    def ordenadas(self) -> List[ProgresoTienda]:
        """Las tiendas que más avanzaron primero, y las terminadas al final.

        Así lo que se está moviendo queda arriba, que es lo que el usuario mira.
        """
        return sorted(
            self.tiendas.values(),
            key=lambda t: (t.estado == TERMINADA, -t.fraccion, t.nombre),
        )

    @property
    def cartas_con_stock(self) -> int:
        return sum(t.cartas_con_stock for t in self.tiendas.values())

    @property
    def ofertas(self) -> int:
        return sum(t.ofertas for t in self.tiendas.values())

    @property
    def terminadas(self) -> int:
        return sum(1 for t in self.tiendas.values() if t.estado == TERMINADA)


def analizar_log(lineas: List[str]) -> ProgresoCorrida:
    """Reconstruye el avance por tienda a partir de la salida de la corrida.

    Tolera líneas desconocidas y logs a medio escribir: el archivo se lee
    mientras el subproceso sigue escribiéndolo, así que la última línea puede
    estar cortada.
    """
    corrida = ProgresoCorrida()

    for linea in lineas:
        if (m := _ABANDONADA.search(linea)) is not None:
            corrida._para(m.group("tienda")).abandonada = m.group("motivo")
            continue

        if (m := _TERMINADA.search(linea)) is not None:
            tienda = corrida._para(m.group("tienda"))
            tienda.cartas_con_stock = int(m.group("con_stock"))
            tienda.total = int(m.group("total"))
            tienda.ofertas = int(m.group("ofertas"))
            tienda.buscadas = tienda.total
            tienda.estado = TERMINADA
            continue

        if (m := _BUSCANDO.search(linea)) is not None:
            tienda = corrida._para(m.group("tienda"))
            if tienda.estado != TERMINADA:
                tienda.buscadas = int(m.group("i"))
                tienda.total = int(m.group("total"))
                tienda.estado = BUSCANDO
                # El nombre va entre comillas simples al final, y puede traer apóstrofos: se toma
                # todo desde "): '" hasta la última comilla. La primera versión se quedaba con lo
                # que seguía al último apóstrofo ("s Memorial" de "Akroma's Memorial"); no se veía
                # porque ninguna pantalla mostraba `ultima_carta` hasta el tablero del 2026-11-16.
                if (comillas := re.search(r"\):\s*'(.*)'\s*$", linea)) is not None:
                    tienda.ultima_carta = comillas.group(1)
            continue

        if (m := _ENCONTRADAS.search(linea)) is not None:
            tienda = corrida._para(m.group("tienda"))
            if tienda.estado != TERMINADA:
                tienda.cartas_con_stock += 1
                tienda.ofertas += int(m.group("n"))
            continue

        if (m := _BLOQUEO.search(linea)) is not None:
            # El bloqueo llega con la URL; se asocia por dominio a la tienda,
            # que es como la nombra el extractor.
            dominio = m.group("dominio")
            for tienda in corrida.tiendas.values():
                if tienda.nombre == dominio:
                    tienda.bloqueos += 1
                    break

    return corrida


def marcar_pendientes(corrida: ProgresoCorrida, nombres: List[str]) -> ProgresoCorrida:
    """Agrega, en espera, las tiendas que todavía no aparecieron en el log.

    Las tiendas arrancan en paralelo pero la primera línea de cada una tarda lo
    que tarde su primera petición: sin esto, el tablero las iría agregando de a
    una y saltaría en la pantalla.
    """
    for nombre in nombres:
        corrida._para(nombre)
    return corrida
