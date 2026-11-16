"""Las reglas de los Commander Brackets como **datos versionados**, no como código (F4 de
`.claude/rules/coleccion-mazos.md`).

Los brackets siguen en beta y cambian (la última actualización, 2026-02-09: Farewell y
Biorhythm pasan a Game Changers, Lutri queda fuera). Cuando cambien, se agrega una versión
acá y se sube `VIGENTE`; el estimado dice con qué versión se calculó. La lista de Game
Changers no vive acá: es el campo `game_changer` de Scryfall en el catálogo local, que
Scryfall mantiene al día.

Lo que una lista de cartas **no** dice: la intención. El 1 (*Exhibition*) y el 5 (*cEDH*)
se distinguen del 2 y del 4 por cómo se juega el mazo, así que el estimado propio va del 2
al 4 y lo dice.
"""
from dataclasses import dataclass
from typing import Dict, Optional


@dataclass(frozen=True)
class ReglasBracket:
    numero: int
    nombre: str
    max_game_changers: Optional[int]   # None: sin límite
    destruccion_masiva_de_tierras: bool
    turnos_extra: str                  # "ninguno" | "sin_encadenar" | "libre"
    combos_dos_cartas: str             # "ninguno" | "no_tempranos" | "libre"
    # Lo distingue la intención (Exhibition del Core, cEDH del Optimized), no la lista: el
    # estimado no lo elige, pero dice si la lista también lo cumple.
    por_intencion: bool = False


VERSIONES: Dict[str, Dict[int, ReglasBracket]] = {
    # Wizards, Commander Brackets beta (febrero de 2025, con las actualizaciones de abril y
    # octubre de 2025 y del 2026-02-09, que no cambiaron estos límites).
    "2026-02-09": {
        1: ReglasBracket(1, "Exhibition", 0, False, "ninguno", "ninguno", por_intencion=True),
        2: ReglasBracket(2, "Core", 0, False, "sin_encadenar", "ninguno"),
        3: ReglasBracket(3, "Upgraded", 3, False, "sin_encadenar", "no_tempranos"),
        4: ReglasBracket(4, "Optimized", None, True, "libre", "libre"),
        5: ReglasBracket(5, "cEDH", None, True, "libre", "libre", por_intencion=True),
    },
}
VIGENTE = "2026-02-09"

# Heurísticas propias, porque la regla habla de juego y no de cartas:
# * "Encadenar turnos extra" no se lee de la lista: desde tantas cartas de turno extra (o un
#   combo de turnos extra) se asume que el mazo los encadena.
TURNOS_EXTRA_ENCADENADOS = 3
# * Los combos de dos cartas son "tempranos" (la guía de Wizards del 2025-10-21: en el 3 se
#   espera jugar al menos seis turnos antes de ganar o perder) si el mazo **arma alguno y lo
#   puede lanzar al turno 6 en al menos esta fracción de las partidas** (simulación de
#   `consistencia.py`: tutores, ramp, comandante). Pedido del usuario: un combo barato que no
#   se puede buscar no es bracket 4; la redundancia sí. Calibración y versiones anteriores,
#   en `analisis-mazos.md`.
TURNO_TEMPRANO = 6
# El bracket 4 espera al menos cuatro turnos (misma guía): la cifra al 4 se muestra al lado.
TURNO_RAPIDO = 4
PROBABILIDAD_COMBO_TEMPRANO = 0.25
# * Un combo con una pieza sin catálogo no se puede simular: **se asume temprano** (lo
#   conservador: mejor un bracket de más que uno de menos) y la razón lo dice.
# * "De dos cartas" es lo que Commander Spellbook marca `definitelyTwoCard` **o**
#   `arguablyTwoCard` (uno de tres donde una pieza es el comandante, o con requisitos
#   fáciles): se cuentan los dos, y la razón nombra al comandante cuando está.
