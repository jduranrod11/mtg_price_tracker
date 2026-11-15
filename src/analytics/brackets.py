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


VERSIONES: Dict[str, Dict[int, ReglasBracket]] = {
    # Wizards, Commander Brackets beta (febrero de 2025, con las actualizaciones de abril y
    # octubre de 2025 y del 2026-02-09, que no cambiaron estos límites).
    "2026-02-09": {
        1: ReglasBracket(1, "Exhibition", 0, False, "ninguno", "ninguno"),
        2: ReglasBracket(2, "Core", 0, False, "sin_encadenar", "ninguno"),
        3: ReglasBracket(3, "Upgraded", 3, False, "sin_encadenar", "no_tempranos"),
        4: ReglasBracket(4, "Optimized", None, True, "libre", "libre"),
        5: ReglasBracket(5, "cEDH", None, True, "libre", "libre"),
    },
}
VIGENTE = "2026-02-09"

# Heurísticas propias, porque la regla habla de juego y no de cartas:
# * "Encadenar turnos extra" no se lee de la lista: desde tantas cartas de turno extra (o un
#   combo de turnos extra) se asume que el mazo los encadena.
TURNOS_EXTRA_ENCADENADOS = 3
# * Un combo de dos cartas es "temprano" (antes del turno 6, dice la regla) si sus piezas
#   suman a lo más este valor de maná: se pueden bajar las dos antes de ese turno.
VALOR_MANA_COMBO_TEMPRANO = 5
