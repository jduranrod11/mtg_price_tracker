"""Análisis de un mazo de Commander (F4 de `.claude/rules/coleccion-mazos.md`).

Funciones puras sobre las cartas del mazo ya cruzadas con el catálogo de Scryfall (ver
`src/db/catalogo.py`, `fichas_de`): roles contra una plantilla, curva de maná, fuentes de
color contra lo que piden los costes y el **bracket estimado con sus razones**, al lado
de lo que dicen Commander Spellbook y Moxfield (`src/spellbook.py`, `dim_mazo`). Mostrar
el desacuerdo entre fuentes es parte del valor: los brackets son una conversación.

Los roles salen de las etiquetas funcionales de Scryfall (`otag:`), que no dependen de qué
juega la gente (EDHREC queda fuera por decisión del usuario).
"""
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set

from src.analytics.brackets import (
    TURNOS_EXTRA_ENCADENADOS,
    VALOR_MANA_COMBO_TEMPRANO,
    VERSIONES,
    VIGENTE,
)

COLORES = "WUBRG"


@dataclass(frozen=True)
class Rol:
    clave: str
    nombre: str
    etiquetas: tuple          # slugs de `otag:`; cuentan también sus descendientes
    objetivo: int             # la plantilla
    margen: int = 2           # dentro de objetivo ± margen está bien


# Plantilla por defecto: la de The Command Zone (2023), la más citada para un mazo de 100.
# Es una referencia, no una regla: un mazo de combo o de tierras se sale a propósito.
PLANTILLA: List[Rol] = [
    Rol("ramp", "Ramp", ("ramp",), 10),
    Rol("robo", "Robo y ventaja de cartas", ("card-advantage", "draw"), 12),
    Rol("removal", "Removal puntual y counters", ("spot-removal", "counterspell"), 12),
    Rol("barridas", "Barridas", ("sweeper",), 6, margen=3),
]
OBJETIVO_TIERRAS = (36, 38)
# Roles que se muestran sin objetivo: dicen de qué está hecho el mazo.
ROLES_INFORMATIVOS: List[Rol] = [
    Rol("tutores", "Tutores", ("tutor",), 0),
    Rol("proteccion", "Protección", ("protection",), 0),
    Rol("recursion", "Recursión", ("recursion",), 0),
]
ETIQUETA_TIERRAS_MASIVAS = "mass-land-denial"
ETIQUETA_TURNO_EXTRA = "extra-turn"


@dataclass
class Ficha:
    """Una carta del mazo con lo que el análisis necesita del catálogo."""
    nombre: str
    cantidad: int
    seccion: str
    tipo: str
    valor_mana: float
    coste: str
    produce: str               # "W,U" como lo da Scryfall
    texto: str
    game_changer: bool
    etiquetas: Set[str] = field(default_factory=set)   # slugs, ya con sus ancestros

    @property
    def es_tierra(self) -> bool:
        # La cara de adelante manda: "Sorcery // Land" (Agadeem's Awakening) no es tierra en la cuenta.
        return "Land" in self.tipo.split("//")[0]


def _rango(rol: Rol) -> str:
    return f"{max(rol.objetivo - rol.margen, 0)}–{rol.objetivo + rol.margen}"


def roles(fichas: List[Ficha]) -> List[dict]:
    """Cuántas cartas cumplen cada rol (sin tierras ni comandante) y cuáles, contra la plantilla."""
    jugables = [f for f in fichas if not f.es_tierra and f.seccion != "comandante"]
    resultado = []
    for rol in [*PLANTILLA, *ROLES_INFORMATIVOS]:
        cartas = [f for f in jugables if f.etiquetas & set(rol.etiquetas)]
        cuenta = sum(f.cantidad for f in cartas)
        estado = None
        if rol.objetivo:
            estado = "bajo" if cuenta < rol.objetivo - rol.margen else "alto" if cuenta > rol.objetivo + rol.margen else "ok"
        resultado.append({"clave": rol.clave, "nombre": rol.nombre, "cuenta": cuenta,
                          "objetivo": rol.objetivo or None, "rango": _rango(rol) if rol.objetivo else None,
                          "estado": estado, "cartas": sorted(f.nombre for f in cartas)})
    return resultado


def curva(fichas: List[Ficha]) -> dict:
    """Las cartas que no son tierra por valor de maná (7 o más juntas) y el promedio."""
    jugables = [f for f in fichas if not f.es_tierra]
    barras: Counter = Counter()
    for f in jugables:
        barras[min(int(f.valor_mana), 7)] += f.cantidad
    total = sum(f.cantidad for f in jugables)
    promedio = sum(f.valor_mana * f.cantidad for f in jugables) / total if total else 0.0
    return {"barras": [{"valor": v, "cartas": barras.get(v, 0)} for v in range(8)],
            "promedio": round(promedio, 2), "tierras": sum(f.cantidad for f in fichas if f.es_tierra)}


_SIMBOLO = re.compile(r"\{([^}]+)\}")
_BUSCA_TIERRA = re.compile(r"search your library for (?:a|an|up to \w+) .*?land", re.IGNORECASE)


def _simbolos(coste: str) -> Dict[str, float]:
    """Cuánto pide un coste de cada color. Un híbrido ({G/W}) pide medio de cada uno."""
    pide: Dict[str, float] = {}
    for simbolo in _SIMBOLO.findall(coste or ""):
        partes = [p for p in simbolo.split("/") if p in COLORES]
        for p in partes:
            pide[p] = pide.get(p, 0.0) + 1.0 / len(partes)
    return pide


def colores(fichas: List[Ficha], identidad: str) -> List[dict]:
    """Por color de la identidad: cuánto lo piden los costes y cuántas fuentes lo dan.

    Una fuente es una tierra o una carta de ramp que produce ese color (dentro de la
    identidad: Command Tower da solo los del comandante). Las tierras que buscan otra
    tierra (Evolving Wilds) cuentan para todos: Scryfall no les da maná propio.
    """
    pide: Dict[str, float] = {c: 0.0 for c in identidad}
    fuentes: Dict[str, int] = {c: 0 for c in identidad}
    for f in fichas:
        for c, n in _simbolos(f.coste).items():
            if c in pide:
                pide[c] += n * f.cantidad
        if not (f.es_tierra or "ramp" in f.etiquetas):
            continue
        da = set(f.produce.split(",")) & set(identidad)
        if not da and f.es_tierra and _BUSCA_TIERRA.search(f.texto or ""):
            da = set(identidad)
        for c in da:
            fuentes[c] += f.cantidad
    total_pide = sum(pide.values()) or 1.0
    return [{"color": c, "simbolos": round(pide[c], 1), "porcentaje": round(100 * pide[c] / total_pide),
             "fuentes": fuentes[c]} for c in COLORES if c in identidad]


@dataclass
class Combo:
    """Un combo según Commander Spellbook (`src/spellbook.py`)."""
    cartas: List[str]
    produce: List[str]
    dos_cartas: bool          # `definitelyTwoCard` o `arguablyTwoCard`
    relevante: bool
    turnos_extra: bool = False
    tierras_masivas: bool = False
    enlace: Optional[str] = None


def estimar_bracket(fichas: List[Ficha], combos: Optional[List[Combo]], version: str = VIGENTE) -> dict:
    """El bracket más bajo que la lista cumple, con cada razón (versión de las reglas incluida).

    Sin combos (Spellbook no respondió) el estimado lo dice: puede quedarse corto.
    """
    reglas = VERSIONES[version]
    valor_mana = {f.nombre: f.valor_mana for f in fichas}
    comandantes = {f.nombre for f in fichas if f.seccion == "comandante"}

    def piezas(c: Combo) -> str:
        # Spellbook cuenta como "de dos cartas" uno de tres si una es el comandante: siempre está.
        texto = " + ".join(c.cartas)
        return f"{texto}, con el comandante" if len(c.cartas) > 2 and comandantes & set(c.cartas) else texto

    gcs = sorted({f.nombre for f in fichas if f.game_changer})
    tierras_masivas = sorted({f.nombre for f in fichas if ETIQUETA_TIERRAS_MASIVAS in f.etiquetas})
    turnos_extra = sorted({f.nombre for f in fichas if ETIQUETA_TURNO_EXTRA in f.etiquetas})
    revisados = combos is not None
    combos = combos or []
    de_dos = [c for c in combos if c.dos_cartas and c.relevante]
    # El comandante también cuenta: está disponible desde el inicio, pero hay que lanzarlo.
    tempranos = [c for c in de_dos if sum(valor_mana.get(n, 99) for n in c.cartas) <= VALOR_MANA_COMBO_TEMPRANO]
    tierras_masivas += sorted({n for c in combos if c.tierras_masivas for n in c.cartas} - set(tierras_masivas))
    encadena = len(turnos_extra) >= TURNOS_EXTRA_ENCADENADOS or any(c.turnos_extra for c in combos)

    razones: List[dict] = []
    minimo = 2

    def sube(a: int, motivo: str) -> None:
        nonlocal minimo
        minimo = max(minimo, a)
        razones.append({"bracket": a, "motivo": motivo})

    tope_3 = reglas[3].max_game_changers or 0
    if gcs:
        sube(3 if len(gcs) <= tope_3 else 4,
             f"{len(gcs)} Game Changer{'s' if len(gcs) > 1 else ''} ({', '.join(gcs)}): el 3 admite hasta {tope_3}.")
    if tierras_masivas:
        sube(4, f"Destrucción masiva de tierras ({', '.join(tierras_masivas)}): solo desde el 4.")
    if encadena:
        sube(4, f"Turnos extra que se pueden encadenar ({', '.join(turnos_extra) or 'por un combo'}): solo desde el 4.")
    elif turnos_extra:
        razones.append({"bracket": 2, "motivo": f"Turnos extra sueltos ({', '.join(turnos_extra)}): el 2 y el 3 los "
                                                f"admiten si no se encadenan; el 1 no."})
    if tempranos:
        sube(4, "Combo de dos cartas temprano (" + "; ".join(piezas(c) for c in tempranos)
             + f"): las piezas suman {VALOR_MANA_COMBO_TEMPRANO} de maná o menos.")
    if len(de_dos) > len(tempranos):
        tardios = [c for c in de_dos if c not in tempranos]
        sube(3, "Combo de dos cartas (" + "; ".join(piezas(c) for c in tardios)
             + "): el 3 lo admite si no llega temprano.")
    if not revisados:
        razones.append({"bracket": minimo, "motivo": "Sin los combos de Commander Spellbook (no respondió): "
                                                    "un combo de dos cartas podría subirlo."})
    if not razones:
        razones.append({"bracket": 2, "motivo": "Sin Game Changers, destrucción masiva de tierras, turnos extra "
                                                "ni combos de dos cartas."})
    return {
        "bracket": minimo,
        "nombre": reglas[minimo].nombre,
        "version": version,
        "combos_revisados": revisados,
        "razones": razones,
        "nota": ("El 1 (Exhibition) y el 5 (cEDH) dependen de la intención del mazo, que la lista no dice."
                 if minimo in (2, 4) else None),
        "game_changers": gcs,
    }


def ficha(nombre: str, cantidad: int, seccion: str, carta: object, etiquetas: Set[str]) -> Ficha:
    """Una ficha desde una carta del catálogo (`CartaOracle` o algo con sus mismos campos)."""
    return Ficha(nombre=nombre, cantidad=cantidad, seccion=seccion, tipo=getattr(carta, "tipo", "") or "",
                 valor_mana=float(getattr(carta, "valor_mana", 0) or 0), coste=getattr(carta, "coste", "") or "",
                 produce=getattr(carta, "produce_mana", "") or "", texto=getattr(carta, "texto", "") or "",
                 game_changer=bool(getattr(carta, "game_changer", False)), etiquetas=set(etiquetas))


def analizar(fichas: List[Ficha], identidad: str, combos: Optional[List[Combo]]) -> dict:
    """Todo el análisis propio de un mazo: roles, curva, colores y bracket estimado."""
    return {
        "roles": roles(fichas),
        "tierras": {"cuenta": sum(f.cantidad for f in fichas if f.es_tierra),
                    "rango": f"{OBJETIVO_TIERRAS[0]}–{OBJETIVO_TIERRAS[1]}"},
        "curva": curva(fichas),
        "colores": colores(fichas, identidad),
        "bracket": estimar_bracket(fichas, combos),
    }
