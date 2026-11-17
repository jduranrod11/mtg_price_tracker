"""F5, segundo modo: **armar un mazo desde cero** para un comandante (`constructor.md`).

Las 99 (un solo comandante por ahora) salen de lo mismo que *mejorar un mazo* (`constructor.py`): el
mismo puntaje (temas, roles, eficiencia, Game Changer y, en los brackets 3 a 5, la **señal de
juego**: `senal_juego.py`), las mismas cuotas por rol con holgura, el tope de Game Changers y
los filtros del bracket objetivo, y el presupuesto en pesos para lo que no se tiene.

* **Plantilla por bracket** (`PLANTILLA_POR_BRACKET`, `TIERRAS_POR_BRACKET`, `TECHOS_POR_BRACKET`):
  medida el 2026-11-17 con 343 listas públicas enlazadas en videos (The Spike Feeders, Play to
  Win), contadas con las etiquetas del proyecto por el bracket que declara su dueño (la primera
  versión, del 2026-11-16, salía de medianas de EDHTuner y ScrollVault). Tierras 37/36/36/34 y
  27 en el 5; el 4 cuyo comandante se juega en cEDH usa el régimen "4cedh" (28 tierras, más
  tutores). Cada rol tiene piso, promedio y techos (P75 y P90 de las listas) y un tope al
  **promedio del valor de maná** de los hechizos (`VALOR_MANA_MAXIMO`).
* **Las no básicas, dentro del modelo** (antes iban aparte y solo las propias): compiten con las
  básicas por lo que valen **por sobre una básica** (`valor_de_tierra`): la señal de juego, sus
  roles y temas, los colores de más que da (solo con dos o más colores: en monocolor una tierra
  de cualquier color es una básica que duele; el mazo de Chandler llevaba siete) y, en los
  brackets 1-3, menos si entra girada. En los brackets 4 y 5 **ninguna entra girada** (Evolving
  Wilds, Terramorphic Expanse: la básica que traen entra girada). Con presupuesto, se compran.
  Las que no dan color tienen tope (`PARTE_INCOLORAS`). El resto, básicas repartidas por los
  símbolos de maná de los hechizos elegidos.
* **Los temas son los que nombra el comandante** (un mazo vacío no tiene densidad), y cada carta
  cuenta a lo más sus **2 temas de más peso** (`MAX_TEMAS`). Medido el 2026-11-16: con todos,
  Teysa Karlov con presupuesto se llenaba de cartas que nombran cuatro o cinco temas a la vez
  (The Measure of a Man, The City on the Edge of Forever); y una segunda pasada con la
  densidad de las elegidas se retroalimentaba ("robar cartas" salía de tema en todos los mazos).
* **Los roles valen hasta su promedio**: el modelo castiga quedar bajo el piso y bajo el promedio
  de cada rol (como en *mejorar*), y **no** suma además un punto por rol en cada carta. Con
  ese punto, Teysa salía con 53 cartas de robo y 47 de removal (cartas baratas con los dos
  roles), contra un promedio de 12: pasado el promedio, eligen los temas.
* **Curva con dos topes**: al menos un cuarto de los hechizos de valor de maná 2 o menos, y a lo
  más un octavo de 6 o más. Si la colección no da para eso, se arma sin la curva y se dice.
* **No guarda nada**: devuelve la lista (y el texto para importarla); guardarla como mazo es
  otro paso, del usuario.
"""
import math
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Set, Tuple, Union

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp

from src.analytics.brackets import PROBABILIDAD_COMBO_TEMPRANO, TURNO_TEMPRANO
from src.analytics.consistencia import probabilidades
from src.analytics.analisis_mazo import (
    COLORES,
    ETIQUETA_TIERRAS_MASIVAS,
    ETIQUETA_TURNO_EXTRA,
    OBJETIVO_TIERRAS,
    PLANTILLA,
    Combo,
    Ficha,
    _colores_que_busca,
    _simbolos,
    simbolos_de_color,
)
from src.analytics.constructor import cumple
from src.analytics.senal_juego import de_carta
from src.analytics.constructor import (
    PESO_BAJO_PROMEDIO,
    PESO_FALTA_ROL,
    PESO_ROL,
    PESO_ROL_INFORMATIVO,
    PESO_SINERGIA,
    PESO_SOBRE_TECHO,
    PESO_SOBRE_TECHO_DURO,
    ROLES_CON_TOPE,
    Candidata,
    Tasador,
    _nombre_tema,
    _temas_salida,
    motivo_de_juego,
    preseleccionar,
    puntaje,
    roles_de,
    temas_del_mazo,
)

BASICAS = {"W": "Plains", "U": "Island", "B": "Swamp", "R": "Mountain", "G": "Forest", "C": "Wastes"}
TAMANO = 100
# La parte de las tierras que pueden ser no básicas, según los colores de la identidad: con uno,
# las básicas hacen casi todo; con cuatro o cinco, las que dan varios colores son las que valen.
# La plantilla por bracket, medida el 2026-11-17 con 343 listas públicas enlazadas en videos de The
# Spike Feeders y Play to Win, contadas con las etiquetas del proyecto y agrupadas por el bracket
# que declara su dueño (`reports/Videos de tres canales Commander.md`). El bracket 4 son dos
# grupos distintos: los comandantes que se juegan en cEDH (EDHTop16) arman casi como cEDH (27
# tierras, 13 Game Changers, 9 tutores) y los demás como un 3 fuerte (34 tierras). Por eso hay un
# régimen "4cedh" (`REGIMEN_CEDH`), que elige `restricciones_del_bracket`.
Regimen = Union[int, str]   # el bracket (1-5) o REGIMEN_CEDH
REGIMEN_CEDH = "4cedh"
ENTRADAS_PARA_CEDH = 20   # entradas en EDHTop16 (último año) para tratar un 4 como casi cEDH
# {rol: (piso, promedio)} donde cambia la plantilla. En los brackets 1-3 el removal y las barridas
# bajan: la plantilla general (10/12 y 3/6) la cumplía solo el 33 % (removal) y el 43 %
# (barridas) de las listas del 2, y su promedio de barridas pasaba el P90 medido (4).
PLANTILLA_POR_BRACKET: Dict[Regimen, Dict[str, Tuple[int, int]]] = {
    1: {"removal": (6, 9), "barridas": (1, 2)},
    2: {"removal": (6, 9), "barridas": (1, 2)},
    3: {"removal": (6, 9), "barridas": (1, 3)},
    4: {"ramp": (11, 14), "barridas": (1, 3)},
    REGIMEN_CEDH: {"ramp": (12, 15), "barridas": (0, 1), "tutores": (5, 8)},
    # El 5 más liviano: las listas juegan 27 tierras y 15 de ramp (41 fuentes, 43 con rituales);
    # con 29 y 19 el constructor ponía 48, y la mitad de las listas quedaba bajo su piso de 15.
    5: {"ramp": (12, 15), "barridas": (0, 1), "tutores": (6, 9)},
}
# {rol: (techo blando, techo duro)}: el P75 y el P90 de las listas medidas de ese bracket. Pasar el
# blando cuesta PESO_SOBRE_TECHO por carta y el duro, además, PESO_SOBRE_TECHO_DURO: son holguras,
# no prohibiciones, para que lo pedido o la colección nunca dejen el modelo sin solución. Sin
# techo, Chandler en el 5 salía con 34 de robo y 47 de removal (quemas baratas: cada rol valía
# hasta su promedio y después seguía entrando por eficiencia). Medido el 2026-11-17: con 1 y 3 no
# cambiaba nada en Chandler (sus quemas traen señal de juego de Magda, hasta 8 puntos); el duro
# tiene que costar más que la mejor señal.
TECHOS_POR_BRACKET: Dict[Regimen, Dict[str, Tuple[int, int]]] = {
    1: {"robo": (19, 24), "removal": (11, 15), "ramp": (16, 20), "barridas": (3, 4)},
    2: {"robo": (19, 24), "removal": (11, 15), "ramp": (16, 20), "barridas": (3, 4)},
    3: {"robo": (20, 26), "removal": (11, 14), "ramp": (15, 19), "barridas": (4, 5)},
    4: {"robo": (20, 26), "removal": (14, 17), "ramp": (18, 22), "barridas": (4, 5)},
    REGIMEN_CEDH: {"robo": (16, 19), "removal": (17, 20), "ramp": (18, 20), "barridas": (1, 2), "tutores": (13, 15)},
    5: {"robo": (16, 18), "removal": (17, 20), "ramp": (18, 20), "barridas": (1, 2), "tutores": (12, 16)},
}
# Techo de no básicas {(régimen, colores hasta 3): (blando, duro)}: el P75 y el P90 de las listas
# medidas (2026-11-17), por bracket y colores. Con presupuesto, Teysa en el 2 compraba 36 no
# básicas (las listas de dos colores del 2 juegan 15, P75 18).
TECHO_NO_BASICAS: Dict[Tuple[str, int], Tuple[int, int]] = {
    ("casual", 1): (10, 14), ("casual", 2): (19, 23), ("casual", 3): (26, 29),
    ("cedh", 1): (20, 24), ("cedh", 2): (25, 27),
}
# Remates (`constructor.es_remate`) desde el 3: {régimen: (piso, promedio)}. Un combo completo vale
# por dos. En el 1 y el 2 no se pide: ganar por combate o por desgaste es el plan de esos mazos.
REMATES_POR_BRACKET: Dict[Regimen, Tuple[int, int]] = {3: (1, 2), 4: (2, 3), REGIMEN_CEDH: (1, 2), 5: (1, 2)}
# Combos de Commander Spellbook entre las candidatas: lo que suma completar uno que gana o es
# infinito ("relevant"), por bracket. En el 5 es casi obligatorio; en el 3 desempata.
PESO_COMBO: Dict[int, float] = {3: 1.0, 4: 3.0, 5: 8.0}   # el régimen 4cedh usa el del 5
# Efectos que no se acumulan (`constructor.EFECTOS`): cuántas copias valen. Una segunda Reliquary
# Tower no da nada; una tercera fuente de prisa para todo el equipo, poco (el informe de los tres
# canales: "efectos de un solo resultado con tope").
EFECTOS_QUE_NO_SE_ACUMULAN: Dict[str, int] = {"sin_maximo_mano": 1, "prisa_global": 2, "no_perder_por_vida": 1,
                                              "no_perder_por_biblioteca": 1}
MAX_COMBOS = 60                 # paquetes que entran al modelo
# Spellbook acepta hasta 600 cartas en el principal ("no more than 600 elements", medido el 2026-11-17):
# el grupo de K'rrik pasaba de eso y respondía 400. Van primero los hechizos (por puntaje) y las tierras al final.
MAX_CARTAS_SPELLBOOK = 600
TIERRAS_POR_BRACKET: Dict[Regimen, int] = {1: 37, 2: 36, 3: 35, 4: 34, REGIMEN_CEDH: 28, 5: 27}
# Un poco sobre la mediana medida (3,18 / 2,80 / 2,10; en las listas de videos, 2,19 el 4 cEDH y
# 2,01 el 5): es un tope, no un objetivo, y la mitad de los mazos está sobre su mediana.
VALOR_MANA_MAXIMO: Dict[Regimen, float] = {1: 3.4, 2: 3.4, 3: 3.3, 4: 2.9, REGIMEN_CEDH: 2.5, 5: 2.3}
PESO_COLOR_EXTRA = 2.5        # cada color de más que da una no básica (con dos o más colores)
# Lo que una no básica tiene que superar: la básica se busca con fetch y con el ramp de básicas, y
# no la castiga lo que castiga a las no básicas. Medido el 2026-11-16: sin esto, cualquier tierra
# que tocara un tema le ganaba a una básica (Magda con 29 no básicas; su lista cEDH lleva 12
# básicas de 27 en EDHREC); con 1, entraban las que juega el 16-19 % de sus mazos (Arena of
# Glory, Dwarven Mine). Con 2, la señal sola pide ~25 % en el bracket 5 y ~33 % en el 4; una dual
# sin girar en dos colores sigue valiendo (2,5 - 2). Una con rol de la plantilla paga menos: el
# rol lo cubre sin gastar un hechizo (Cabal Coffers), y queda si su rol hace falta.
PESO_NO_BASICA = 2.0
PESO_NO_BASICA_CON_ROL = 1.0
PARTE_TEMA_EN_TIERRA = 0.5    # los temas pesan la mitad en una tierra (y el del color, nada)
PESO_INCOLORA = 0.5           # no da ningún color de la identidad: cuesta consistencia
PESO_GIRADA = 1.0             # entra girada (brackets 1-3; en el 4 y el 5 no puede ir)
PESO_GIRADA_TRES_COLORES = 0.5  # una girada que da tres colores (triome): el color compensa más el turno
PARTE_INCOLORAS = 0.3         # tope de no básicas que no dan colores de la identidad
MAX_TIERRAS_CANDIDATAS = 80   # las no básicas que se tasan y entran al modelo
# Trae una básica que entra girada (Evolving Wilds, Terramorphic Expanse, Myriad Landscape): el
# usuario las descartó en todo bracket al armar (2026-11-17: "simplemente malas; solo en un precon
# de B2", y *armar* nunca arma un precon). Fabled Passage queda: se endereza con cuatro tierras.
# También las que piden una básica de un tipo (las Panoramas, los Landscapes de MH3: "a basic
# Forest, Island, or Mountain card"), que hacen lo mismo (lo encontró `revisor-reglas`).
_TRAE_BASICA_GIRADA = re.compile(r"search your library for (?:a|up to \w+) basic (?:land|\w+(?:, \w+)*,? or \w+) cards?"
                                 r"[^.]*onto the battlefield tapped", re.IGNORECASE)
_GIRADA = re.compile(r"(?:enters(?: the battlefield)?|onto the battlefield) tapped(?![^.]*\bunless\b)", re.IGNORECASE)
CURVA_BAJA = (2, 0.25)   # al menos esta fracción con valor de maná ≤ 2
CURVA_ALTA = (6, 0.125)  # a lo más esta fracción con valor de maná ≥ 6
MAX_TEMAS = 2


@dataclass
class RestriccionesArmado:
    presupuesto_clp: Optional[float] = None
    tope_game_changers: Optional[int] = None
    admite_tierras_masivas: bool = True
    admite_turnos_extra: bool = True
    pisos: Dict[str, float] = field(default_factory=lambda: {r.clave: float(max(r.objetivo - r.margen, 0)) for r in PLANTILLA})
    promedios: Dict[str, float] = field(default_factory=lambda: {r.clave: float(r.objetivo) for r in PLANTILLA})
    tierras: int = OBJETIVO_TIERRAS[0]
    fijas: Set[str] = field(default_factory=set)   # las que pide el usuario: muy preferidas (las que no entran se dicen)
    bracket: int = 3
    juego: Dict[str, float] = field(default_factory=dict)   # la señal de juego (`senal_juego.py`); vacía en 1 y 2
    techos: Dict[str, Tuple[float, float]] = field(default_factory=dict)   # {rol: (blando, duro)}
    regimen: Optional[Regimen] = None   # la clave de la plantilla (1-5 o "4cedh"); None: la del bracket
    tope_valor_mana: Optional[float] = None   # None: el de `VALOR_MANA_MAXIMO` del bracket


def regimen_de(bracket: int, entradas_cedh: int = 0) -> Regimen:
    """La clave de la plantilla: el bracket, salvo un 4 cuyo comandante se juega en cEDH."""
    return REGIMEN_CEDH if bracket == 4 and entradas_cedh >= ENTRADAS_PARA_CEDH else bracket


def restricciones_del_bracket(bracket: int, entradas_cedh: int = 0, **otras: Any) -> RestriccionesArmado:
    """Tierras, cuotas y techos de rol y curva según el bracket (`PLANTILLA_POR_BRACKET`,
    `TECHOS_POR_BRACKET`); `entradas_cedh` (EDHTop16) decide el régimen de un 4."""
    regimen = regimen_de(bracket, entradas_cedh)
    pisos = {r.clave: float(max(r.objetivo - r.margen, 0)) for r in PLANTILLA}
    promedios = {r.clave: float(r.objetivo) for r in PLANTILLA}
    for rol, (piso, promedio) in PLANTILLA_POR_BRACKET.get(regimen, {}).items():
        pisos[rol], promedios[rol] = float(piso), float(promedio)
    techos = {rol: (float(b), float(d)) for rol, (b, d) in TECHOS_POR_BRACKET.get(regimen, {}).items()}
    for clave, tope in EFECTOS_QUE_NO_SE_ACUMULAN.items():
        techos[f"efecto:{clave}"] = (float(tope), float(tope))
    if regimen in REMATES_POR_BRACKET:
        pisos["remate"], promedios["remate"] = (float(x) for x in REMATES_POR_BRACKET[regimen])
    return RestriccionesArmado(pisos=pisos, promedios=promedios, tierras=TIERRAS_POR_BRACKET.get(regimen, OBJETIVO_TIERRAS[0]),
                               bracket=bracket, techos=techos, regimen=regimen,
                               tope_valor_mana=VALOR_MANA_MAXIMO.get(regimen), **otras)


def colores_que_da(tierra: Ficha, identidad: str) -> Set[str]:
    """Los colores de la identidad que da una tierra: los que produce y los que busca."""
    produce = {c for c in (tierra.produce or "").split(",") if c in COLORES}
    return (produce | _colores_que_busca(tierra.texto, identidad)) & set(identidad)


def entra_girada(tierra: Ficha) -> bool:
    """Si la tierra (o la que trae, como Evolving Wilds) entra girada siempre. Las que pueden
    entrar enderezadas no cuentan: las shock ("If you don't, it enters tapped"), las fast y las
    check ("enters tapped unless ...")."""
    for m in _GIRADA.finditer(tierra.texto or ""):
        if "if you don't" not in (tierra.texto or "")[max(0, m.start() - 30):m.start()].lower():
            return True
    return False


def trae_basica_girada(tierra: Ficha) -> bool:
    """Si la tierra se sacrifica para traer una básica que entra girada y no se endereza."""
    texto = tierra.texto or ""
    return bool(_TRAE_BASICA_GIRADA.search(texto)) and "untap that land" not in texto.lower()


def valor_de_tierra(c: Candidata, identidad: str, pesos: Dict[str, float], r: RestriccionesArmado) -> Optional[float]:
    """Lo que vale una no básica **por sobre una básica** (que vale 0), o None si no puede ir:
    entra girada en los brackets 4 y 5, o no aporta nada que una básica no dé. Con un solo color,
    una tierra de cualquier color (City of Brass) es una básica que duele: vale lo que diga la
    señal de juego o su rol, no sus colores."""
    f = c.ficha
    girada = entra_girada(f)
    if (girada and r.bracket >= 4) or trae_basica_girada(f):
        return None
    # Sin el bono de eficiencia ni los puntos por rol: medido el 2026-11-16, con ellos toda tierra
    # con un rol (Barbarian Ring, Bucolic Ranch) valía 1,5 más que una básica y Magda quedaba con
    # 29 no básicas y ninguna básica. Los roles los cuentan las holguras, como en los hechizos.
    _, temas, roles = puntaje(f, pesos, MAX_TEMAS)
    da = colores_que_da(f, identidad)
    # El tema del color no cuenta: toda tierra de ese color dice "{B}" (K'rrik se llenaba de ellas).
    tema = PARTE_TEMA_EN_TIERRA * PESO_SINERGIA * sum(pesos[t] for t in temas if not t.startswith("color:"))
    # Ser Game Changer no la hace mejor que una básica (Glacial Chasm en Chandler): lo dice la señal.
    valor = (tema + de_carta(r.juego, f.nombre)
             + (PESO_COLOR_EXTRA * max(len(da) - 1, 0) if len(identidad) >= 2 else 0.0)
             - ((PESO_GIRADA_TRES_COLORES if len(da) >= 3 else PESO_GIRADA) if girada else 0.0)
             - (PESO_INCOLORA if identidad and not da else 0.0))
    if roles & {rol.clave for rol in PLANTILLA}:
        # Con rol puede quedar algo bajo una básica: la elige el modelo si su rol hace falta.
        return round(valor - PESO_NO_BASICA_CON_ROL, 3) if valor >= 0 else None
    valor -= PESO_NO_BASICA
    if valor <= 0:
        return None
    return round(valor, 3)


def _combos_del_grupo(grupo: List[Candidata], comandantes: List[Ficha], r: RestriccionesArmado,
                      buscar_combos: Optional[Callable[[List[str]], Optional[List[Combo]]]]
                      ) -> Tuple[List[Candidata], List[Tuple[List[int], float]], List[List[int]], List[Combo], Optional[bool]]:
    """(grupo, paquetes que suman, combos bloqueados, combos del grupo, ¿respondió Spellbook?).

    Commander Spellbook los busca en el grupo (hasta `MAX_CARTAS_SPELLBOOK`: si hay más, salen del
    grupo los hechizos de menor puntaje, para que no entre ninguno sin revisar; las tierras van
    primero, que también hay combos de tierras). Las piezas que son comandante ya están. En el 1 y el
    2 no se completa un combo de dos cartas; en el 3 se decide después, por consistencia
    (`_bloquear_tempranos`). Desde el 3 completar uno que gana o es infinito suma (`PESO_COMBO`)."""
    if buscar_combos is None:
        return grupo, [], [], [], None
    tierras_g = [c for c in grupo if c.ficha.es_tierra]
    hechizos_g = [c for c in grupo if not c.ficha.es_tierra]
    if len(grupo) > MAX_CARTAS_SPELLBOOK:
        # El orden del grupo de hechizos no es el del puntaje (se le suman extras): se ordena.
        pesos_ord = {c.ficha.nombre: i for i, c in enumerate(hechizos_g)}
        hechizos_g = hechizos_g[:MAX_CARTAS_SPELLBOOK - len(tierras_g)]
        if r.fijas:
            hechizos_g += [c for c in grupo if c.ficha.nombre in r.fijas and c not in hechizos_g and not c.ficha.es_tierra]
        hechizos_g.sort(key=lambda c: pesos_ord[c.ficha.nombre])
        grupo = hechizos_g + tierras_g
    encontrados = buscar_combos([c.ficha.nombre for c in tierras_g + hechizos_g][:MAX_CARTAS_SPELLBOOK])
    if encontrados is None:
        return grupo, [], [], [], False
    indice = {c.ficha.nombre: i for i, c in enumerate(grupo)}
    del_comandante = {f.nombre for f in comandantes}
    paquetes, bloqueados, todos = [], [], []
    vistos_piezas: Set[frozenset] = set()
    bono = PESO_COMBO.get(5 if r.regimen == REGIMEN_CEDH else r.bracket)
    for combo in encontrados:
        piezas = sorted({p for p in combo.cartas if p not in del_comandante})
        if not piezas or any(p not in indice for p in piezas) or frozenset(piezas) in vistos_piezas:
            continue
        vistos_piezas.add(frozenset(piezas))
        idx = [indice[p] for p in piezas]
        todos.append(combo)
        if combo.dos_cartas and r.bracket <= 2:
            bloqueados.append(idx)
        elif combo.relevante and bono and len(paquetes) < MAX_COMBOS:
            paquetes.append((idx, bono))
    return grupo, paquetes, bloqueados, todos, True


def _fichas_del_mazo(comandantes: List[Ficha], elegidas: List[Candidata], no_basicas: List[Candidata],
                     reparto: Dict[str, int]) -> List[Ficha]:
    """Las fichas del mazo armado, con sus básicas, para simular su consistencia (`consistencia.py`)."""
    basicas_f = [Ficha(nombre=n, cantidad=q, seccion="mainboard", tipo=f"Basic Land — {n}", valor_mana=0, coste="",
                       produce=next((c for c, b in BASICAS.items() if b == n), ""), texto="", game_changer=False)
                 for n, q in reparto.items()]
    return list(comandantes) + [c.ficha for c in elegidas] + [c.ficha for c in no_basicas] + basicas_f


def _resolver(elegibles: List[Candidata], pesos: Dict[str, float], r: RestriccionesArmado, n: int,
              cupo_gc: Optional[int], con_curva: bool, tierras: Optional[Dict[str, float]] = None,
              identidad: str = "", paquetes: Optional[List[Tuple[List[int], float]]] = None,
              bloqueados: Optional[List[List[int]]] = None) -> Optional[List[int]]:
    """El modelo: n hechizos de las elegibles y hasta `r.tierras` no básicas (las que están en
    `tierras`, con lo que valen por sobre una básica), con roles, presupuesto, Game Changers y, si
    se pide, la curva. Devuelve los índices elegidos o None si no hay solución."""
    tierras = tierras or {}
    roles = list(r.pisos)
    nc, nr = len(elegibles), len(roles)
    es_tierra = [c.ficha.nombre in tierras for c in elegibles]
    puntajes = [puntaje(c.ficha, pesos, MAX_TEMAS, r.juego) for c in elegibles]
    plantilla = {rol.clave for rol in PLANTILLA}

    def sin_roles(p: float, rs: Set[str]) -> float:
        # Lo que vale la carta además de sus roles: los roles los cuentan las holguras.
        de_plantilla = len(rs & plantilla)
        return p - PESO_ROL * min(de_plantilla, ROLES_CON_TOPE) - PESO_ROL_INFORMATIVO * (len(rs) - de_plantilla)

    def base(i: int) -> float:
        p, _, rs = puntajes[i]
        c = elegibles[i]
        # La tierra vale lo de `valor_de_tierra` (ya sin roles); el hechizo, su puntaje sin roles.
        return tierras[c.ficha.nombre] if es_tierra[i] else sin_roles(p, rs)

    def propia(i: int) -> float:
        # Tenerla desempata, pero una tierra propia que no vale más que una básica no le gana.
        return 0.25 if elegibles[i].propia and (not es_tierra[i] or base(i) > 0) else 0.0
    escala = max(r.presupuesto_clp or 0, 1.0)
    techos = list(r.techos.items())
    grupo_nb = "cedh" if r.regimen in (REGIMEN_CEDH, 5) or (r.regimen is None and r.bracket == 5) else "casual"
    techo_nb = TECHO_NO_BASICAS.get((grupo_nb, min(len(identidad), 3))) if identidad and any(es_tierra) else None
    if techo_nb is not None:
        techos.append(("no básicas", (float(techo_nb[0]), float(techo_nb[1]))))
    nt = len(techos)
    nh = 2 * nr + 2 * nt   # holguras: bajo el piso y el promedio de cada rol, sobre sus techos
    paquetes = paquetes or []
    ny = len(paquetes)   # un combo es un paquete: vale si entran todas sus piezas (y_p ≤ x_i)
    costo = np.zeros(nc + nh + ny)
    costo[:nc] = [-(base(i) + propia(i) - (0 if c.propia else 0.1 * (c.precio_clp or 0) / escala)
                    + (100.0 if c.ficha.nombre in r.fijas else 0.0))
                  for i, c in enumerate(elegibles)]
    costo[nc:nc + nr] = PESO_FALTA_ROL
    costo[nc + nr:nc + 2 * nr] = PESO_BAJO_PROMEDIO
    costo[nc + 2 * nr:nc + 2 * nr + nt] = PESO_SOBRE_TECHO
    costo[nc + 2 * nr + nt:nc + nh] = PESO_SOBRE_TECHO_DURO
    costo[nc + nh:] = [-bono for _, bono in paquetes]
    filas, bajo, alto = [], [], []

    def fila(coef: List[float], holgura: Optional[np.ndarray], lb: float, ub: float,
             ycoef: Optional[List[float]] = None) -> None:
        filas.append(np.concatenate([coef, holgura if holgura is not None else np.zeros(nh),
                                     ycoef if ycoef is not None else np.zeros(ny)]))
        bajo.append(lb)
        alto.append(ub)

    hechizo = [0.0 if t else 1.0 for t in es_tierra]
    fila(hechizo, None, n, n)
    if any(es_tierra):
        fila([1.0 if t else 0.0 for t in es_tierra], None, 0, r.tierras)
        # Las que no dan ningún color de la identidad (Ancient Tomb, Urza's Saga) tienen tope:
        # con muchas, los hechizos de color no se pueden lanzar.
        fila([1.0 if t and not colores_que_da(c.ficha, identidad) else 0.0 for t, c in zip(es_tierra, elegibles)],
             None, 0, math.floor(r.tierras * PARTE_INCOLORAS))
    for i, rol in enumerate(roles):
        coef = [1.0 if cumple(rol, c.ficha, rs) else 0.0 for c, (_, _, rs) in zip(elegibles, puntajes)]
        y_remate = [2.0] * ny if rol == "remate" else None   # un combo completo vale por dos remates
        h = np.zeros(nh)
        h[i] = 1
        fila(coef, h, r.pisos[rol], np.inf, y_remate)
        h = np.zeros(nh)
        h[nr + i] = 1
        fila(coef, h, r.promedios.get(rol, r.pisos[rol]), np.inf, y_remate)
    for k, (piezas, _) in enumerate(paquetes):
        for i in piezas:
            coef = [0.0] * nc
            coef[i] = -1.0
            y = [0.0] * ny
            y[k] = 1.0
            fila(coef, None, -np.inf, 0, y)
    # Un combo que el bracket no admite (de dos cartas en el 1-2; temprano en el 3) no se completa.
    for piezas in bloqueados or []:
        fila([1.0 if i in piezas else 0.0 for i in range(nc)], None, -np.inf, len(piezas) - 1)
    # Los techos: la cuenta del rol menos su holgura no pasa el techo (blando y duro).
    for j, (rol, (blando, duro)) in enumerate(techos):
        coef = [1.0 if t else 0.0 for t in es_tierra] if rol == "no básicas" else \
            [1.0 if cumple(rol, c.ficha, rs) else 0.0 for c, (_, _, rs) in zip(elegibles, puntajes)]
        h = np.zeros(nh)
        h[2 * nr + j] = -1
        fila(coef, h, -np.inf, blando)
        h = np.zeros(nh)
        h[2 * nr + nt + j] = -1
        fila(coef, h, -np.inf, duro)
    if r.presupuesto_clp is not None:
        fila([0.0 if c.propia else (c.precio_clp or 0.0) for c in elegibles], None, 0, r.presupuesto_clp)
    if cupo_gc is not None:
        fila([1.0 if c.ficha.game_changer else 0.0 for c in elegibles], None, 0, cupo_gc)
    if con_curva:
        fila([h_ if c.ficha.valor_mana <= CURVA_BAJA[0] else 0.0 for h_, c in zip(hechizo, elegibles)], None,
             math.ceil(n * CURVA_BAJA[1]), np.inf)
        fila([h_ if c.ficha.valor_mana >= CURVA_ALTA[0] else 0.0 for h_, c in zip(hechizo, elegibles)], None,
             0, math.floor(n * CURVA_ALTA[1]))
        # El promedio del valor de maná de los hechizos, bajo el tope del bracket.
        tope = r.tope_valor_mana if r.tope_valor_mana is not None else VALOR_MANA_MAXIMO.get(r.bracket)
        if tope is not None:
            fila([h_ * (c.ficha.valor_mana - tope) for h_, c in zip(hechizo, elegibles)], None, -np.inf, 0)
    resultado = milp(costo, integrality=np.concatenate([np.ones(nc), np.zeros(nh), np.ones(ny)]),
                     bounds=Bounds(np.zeros(nc + nh + ny), np.concatenate([np.ones(nc), np.full(nh, np.inf), np.ones(ny)])),
                     constraints=LinearConstraint(np.array(filas), np.array(bajo), np.array(alto)))
    if not resultado.success:
        return None
    x = np.round(resultado.x[:nc]).astype(int)
    return [i for i, v in enumerate(x) if v == 1]


def armar(comandantes: List[Ficha], identidad: str, candidatas: List[Candidata], tierras: List[Candidata],
          r: RestriccionesArmado, tasar: Optional[Tasador] = None, excluidas: Optional[Set[str]] = None,
          aseguradas: Optional[Set[str]] = None,
          buscar_combos: Optional[Callable[[List[str]], Optional[List[Combo]]]] = None) -> dict:
    """Un mazo de 100 para estos comandantes. `candidatas` son los hechizos legales en la
    identidad y `tierras` las no básicas; `tasar` como en `mejorar`."""
    excluidas = excluidas or set()
    n = TAMANO - len(comandantes) - r.tierras
    nombres_comandantes = {c.nombre for c in comandantes}
    cupo_gc = r.tope_game_changers

    def admitida(c: Candidata) -> bool:
        f = c.ficha
        if f.nombre in excluidas or f.nombre in nombres_comandantes:
            return False
        if not c.propia and r.presupuesto_clp is None:
            return False
        if not r.admite_tierras_masivas and ETIQUETA_TIERRAS_MASIVAS in f.etiquetas:
            return False
        if f.game_changer and cupo_gc == 0:
            return False
        return r.admite_turnos_extra or ETIQUETA_TURNO_EXTRA not in f.etiquetas

    # Las pedidas, con el nombre del catálogo (sin importar mayúsculas), y por qué no entra la que
    # no puede: antes se descartaba sin aviso y la interfaz igual la mostraba como pedida.
    por_nombre = {c.ficha.nombre.lower(): c for c in candidatas}
    tierra_por_nombre = {c.ficha.nombre.lower(): c for c in tierras}
    fijas, fijas_fuera = set(), []
    pesos_comandante = temas_del_mazo(comandantes, comandantes)
    for pedida in sorted(r.fijas):
        c = por_nombre.get(pedida.strip().lower())
        tierra = tierra_por_nombre.get(pedida.strip().lower())
        if c is None and tierra is not None:
            # Una tierra pedida entra al modelo con el mismo +100 que un hechizo, si puede ir.
            if not admitida(tierra):
                fijas_fuera.append({"nombre": tierra.ficha.nombre, "motivo": "no la tienes y no hay presupuesto"
                                    if not tierra.propia and r.presupuesto_clp is None else "el bracket no la admite"})
            elif valor_de_tierra(tierra, identidad, pesos_comandante, r) is None and entra_girada(tierra.ficha) and r.bracket >= 4:
                fijas_fuera.append({"nombre": tierra.ficha.nombre, "motivo": "entra girada, y en este bracket no va ninguna"})
            else:
                fijas.add(tierra.ficha.nombre)
            continue
        if c is None:
            fijas_fuera.append({"nombre": pedida, "motivo": "no es una carta legal en estos colores"})
        elif not admitida(c):
            motivo = ("es comandante de otro mazo" if c.ficha.nombre in excluidas
                      else "no la tienes y no hay presupuesto" if not c.propia and r.presupuesto_clp is None
                      else "es Game Changer y el bracket no admite más" if c.ficha.game_changer
                      else "el bracket no la admite")
            fijas_fuera.append({"nombre": c.ficha.nombre, "motivo": motivo})
        else:
            fijas.add(c.ficha.nombre)
    r = RestriccionesArmado(**{**r.__dict__, "fijas": fijas})
    admitidas = [c for c in candidatas if admitida(c)]
    if r.presupuesto_clp is None and len(admitidas) < n:
        return {"ok": False, "temas": _temas_salida(temas_del_mazo(comandantes, comandantes)),
                "motivo": f"Tu colección tiene {len(admitidas)} cartas jugables con este comandante y hacen falta {n}: "
                          f"prueba con presupuesto."}
    pesos = temas_del_mazo(comandantes, comandantes)
    # Las tierras que valen más que una básica, las mejores primero (las propias desempatan).
    valores_tierra: Dict[str, float] = {}
    gc_fuera: List[str] = []
    utiles = []
    for c in tierras:
        if c.ficha.game_changer and cupo_gc == 0:
            if c.propia and valor_de_tierra(c, identidad, pesos, r) is not None:
                gc_fuera.append(c.ficha.nombre)
            continue
        if not admitida(c):   # ajena, sin presupuesto, o lo que el bracket no admite
            continue
        valor = valor_de_tierra(c, identidad, pesos, r)
        if c.ficha.nombre in r.fijas:   # pedida: entra aunque no le gane a una básica
            valor = max(valor or 0.0, 0.0)
        if valor is None:
            continue
        utiles.append((-(valor + (0.25 if c.propia else 0)), c.ficha.nombre, c, valor))
    ordenadas = sorted(utiles, key=lambda u: (u[0], u[1]))
    grupo_tierras = [c for _, _, c, _ in ordenadas[:MAX_TIERRAS_CANDIDATAS]] + \
        [c for _, _, c, _ in ordenadas[MAX_TIERRAS_CANDIDATAS:] if c.ficha.nombre in r.fijas]
    valores_tierra = {nombre: valor for _, nombre, _, valor in utiles}

    deficit = set(r.pisos)  # un mazo vacío no tiene nada: todos los roles faltan
    grupo = preseleccionar(admitidas, pesos, deficit, maximo=max(300, 3 * n),
                           aseguradas=(aseguradas or set()) | r.fijas, max_temas=MAX_TEMAS, juego=r.juego)
    # Con techos, el grupo necesita también cartas sin esos roles: en un mazo vacío todos los roles
    # faltan, así que la preselección premia a las que tienen rol y el grupo salía casi solo de
    # ellas. Medido el 2026-11-17: Chandler en el 5 (72 hechizos, techos que suman ~60) seguía con
    # 38 de robo y 44 de removal aunque pasar el techo duro costara 12 por carta: no había con qué
    # reemplazarlas.
    if r.techos:
        ya = {c.ficha.nombre for c in grupo}
        sin_techo = sorted(((puntaje(c.ficha, pesos, MAX_TEMAS, r.juego)[0] + (0.5 if c.propia else 0.0), c.ficha.nombre, c)
                            for c in admitidas
                            if c.ficha.nombre not in ya and not (roles_de(c.ficha) & set(r.techos))),
                           key=lambda v: (-v[0], v[1]))
        grupo = grupo + [c for p, _, c in sin_techo[:2 * n] if p > 0]
    # Las cuotas del arquetipo (tipos y tribu: `arquetipos.py`) necesitan con qué cumplirse: las
    # mejores que las cumplen entran al grupo, como las sin techo (la preselección no las ve).
    for clave in [k for k, piso in r.pisos.items() if k.startswith(("tipo:", "tribu:")) and piso > 0]:
        ya = {c.ficha.nombre for c in grupo}
        extra = sorted(((puntaje(c.ficha, pesos, MAX_TEMAS, r.juego)[0] + (0.5 if c.propia else 0.0), c.ficha.nombre, c)
                        for c in admitidas if c.ficha.nombre not in ya and cumple(clave, c.ficha, set())),
                       key=lambda v: (-v[0], v[1]))
        grupo = grupo + [c for _, _, c in extra[:int(2 * r.promedios.get(clave, r.pisos[clave]))]]
    grupo = grupo + grupo_tierras
    if tasar is not None:
        faltan = [c.ficha.nombre for c in grupo if not c.propia]
        precios = tasar(faltan) if faltan else {}
        for c in grupo:
            dato = precios.get(c.ficha.nombre) or {}
            if not c.propia and dato.get("precio_clp") is not None:
                c.precio_clp, c.origen_precio, c.tienda = dato["precio_clp"], dato.get("origen_precio", "local"), dato.get("tienda")
    grupo = [c for c in grupo if c.propia or c.precio_clp is not None]
    en_grupo = {c.ficha.nombre for c in grupo}
    valores_tierra = {k: v for k, v in valores_tierra.items() if k in en_grupo and k in {t.ficha.nombre for t in grupo_tierras}}
    grupo, paquetes, bloqueados, combos_grupo, respondio = _combos_del_grupo(grupo, comandantes, r, buscar_combos)
    valores_tierra = {k: v for k, v in valores_tierra.items() if k in {c.ficha.nombre for c in grupo}}
    indice_grupo = {c.ficha.nombre: i for i, c in enumerate(grupo)}

    def resolver() -> Tuple[Optional[List[int]], bool]:
        res = _resolver(grupo, pesos, r, n, cupo_gc, con_curva=True, tierras=valores_tierra, identidad=identidad,
                        paquetes=paquetes, bloqueados=bloqueados)
        if res is not None:
            return res, False
        res = _resolver(grupo, pesos, r, n, cupo_gc, con_curva=False, tierras=valores_tierra, identidad=identidad,
                        paquetes=paquetes, bloqueados=bloqueados)
        return res, res is not None
    indices, sin_curva = resolver()
    # En el 3, los combos de dos cartas "no tempranos" se deciden como el bracket estimado de la F4:
    # por consistencia, no por costo (decisión del usuario del 2026-11-15, `analisis-mazos.md`). Si el
    # mazo armado tiene uno armado al turno 6 en el 25 % o más de las partidas, esos combos se
    # bloquean y se resuelve de nuevo (hasta dos veces).
    for _ in range(2):
        if indices is None or r.bracket != 3:
            break
        nombres_sol = {grupo[i].ficha.nombre for i in indices}
        dos = [c for c in combos_grupo if c.dos_cartas
               and all(p in nombres_sol or p in {f.nombre for f in comandantes} for p in c.cartas)]
        if not dos:
            break
        sol_hechizos = [grupo[i] for i in indices if grupo[i].ficha.nombre not in valores_tierra]
        sol_tierras = [grupo[i] for i in indices if grupo[i].ficha.nombre in valores_tierra]
        reparto_sol = basicas([c.ficha for c in sol_hechizos], identidad, r.tierras - len(sol_tierras))
        prob = probabilidades(_fichas_del_mazo(comandantes, sol_hechizos, sol_tierras, reparto_sol), dos)
        if prob.get(TURNO_TEMPRANO, 0.0) < PROBABILIDAD_COMBO_TEMPRANO:
            break
        for c in dos:
            bloqueados.append([indice_grupo[p] for p in sorted({p for p in c.cartas if p in indice_grupo})])
        paquetes = [(idx, b) for idx, b in paquetes
                    if not any(set(idx) == set(bl) for bl in bloqueados)]
        indices, sin_curva = resolver()
    if indices is None:
        return {"ok": False, "temas": _temas_salida(pesos),
                "motivo": "No hay un mazo que cumpla todo con estas cartas: falta presupuesto o cartas en la colección "
                          "para llegar a 100 con los topes del bracket."}
    elegidas = [grupo[i] for i in indices if grupo[i].ficha.nombre not in valores_tierra]
    no_basicas = [grupo[i] for i in indices if grupo[i].ficha.nombre in valores_tierra]
    # Una pedida admitida que igual no entró (el +100 es preferencia, no obligación): se dice.
    elegidas_nombres = {c.ficha.nombre for c in elegidas}
    fijas_fuera += [{"nombre": n_, "motivo": "no cupo con los topes del bracket o el presupuesto"}
                    for n_ in sorted(r.fijas - elegidas_nombres - {c.ficha.nombre for c in no_basicas})]

    hechizos = [c.ficha for c in elegidas]
    elegidas_o_tierras = {c.ficha.nombre for c in elegidas} | {c.ficha.nombre for c in no_basicas}
    reparto = basicas(hechizos, identidad, r.tierras - len(no_basicas))
    # Los techos de efecto (sin máximo de mano...) no se muestran como roles.
    mostrados = list(r.pisos) + [rol for rol in r.techos if rol not in r.pisos and not rol.startswith("efecto:")]
    roles = {rol: sum(1 for f in hechizos + [t.ficha for t in no_basicas] if cumple(rol, f, roles_de(f))) for rol in mostrados}
    curva = [0] * 8
    for f in hechizos:
        curva[min(int(f.valor_mana), 7)] += 1

    def comprada(c: Candidata) -> dict:
        return {"propia": c.propia, "precio_clp": None if c.propia else c.precio_clp, "origen_precio": c.origen_precio,
                "tienda": c.tienda, "game_changer": c.ficha.game_changer}
    lista_hechizos = []
    for c in sorted(elegidas, key=lambda c: (c.ficha.valor_mana, c.ficha.nombre)):
        p, temas, rs = puntaje(c.ficha, pesos, MAX_TEMAS, r.juego)
        motivos = [m for m in [motivo_de_juego(r.juego, c.ficha.nombre)] if m]
        if temas:
            motivos.append("sinergia: " + ", ".join(_nombre_tema(t) for t in temas))
        if rs:
            motivos.append("rol: " + ", ".join(sorted(rs)))
        if c.ficha.nombre in r.fijas:
            motivos.append("la pediste")
        lista_hechizos.append({
            "nombre": c.ficha.nombre, "valor_mana": c.ficha.valor_mana, "tipo": c.ficha.tipo.split("—")[0].strip(),
            "valor": min(int(c.ficha.valor_mana), 7), "pips": simbolos_de_color(c.ficha.coste),
            "puntaje": p, "roles": sorted(rs), "motivo": "; ".join(motivos) or "eficiencia", **comprada(c),
        })

    def da(f: Ficha) -> str:
        return "".join(c for c in COLORES if c in colores_que_da(f, identidad))

    def motivo_tierra(c: Candidata) -> str:
        partes = [m for m in [motivo_de_juego(r.juego, c.ficha.nombre)] if m]
        if len(identidad) >= 2 and len(da(c.ficha)) >= 2:
            partes.append(f"da {da(c.ficha)}")
        rs = roles_de(c.ficha)
        if rs:
            partes.append("rol: " + ", ".join(sorted(rs)))
        if entra_girada(c.ficha):
            partes.append("entra girada")
        return "; ".join(partes) or (f"da {da(c.ficha)}" if da(c.ficha) else "utilidad")

    # `da`: los colores que da cada tierra (las básicas, el suyo; Wastes, ninguno): la vista las
    # agrupa por eso.
    lista_tierras = ([{"nombre": c.ficha.nombre, "cantidad": 1, "basica": False, "da": da(c.ficha),
                       "motivo": motivo_tierra(c), **comprada(c)}
                      for c in sorted(no_basicas, key=lambda c: c.ficha.nombre)]
                     + [{"nombre": nombre, "cantidad": q, "propia": True, "basica": True,
                         "da": next((c for c, b in BASICAS.items() if b == nombre and c != "C"), ""), "motivo": "básica"}
                        for nombre, q in reparto.items()])
    texto = "\n".join(["Commander"] + [f"1 {c.nombre}" for c in comandantes] + ["", "Deck"]
                      + [f"1 {h['nombre']}" for h in lista_hechizos]
                      + [f"{t['cantidad']} {t['nombre']}" for t in lista_tierras])
    compras = [x for x in lista_hechizos + lista_tierras if not x["propia"]]
    en_mazo = [c for c in combos_grupo
               if all(x in elegidas_o_tierras or x in {f.nombre for f in comandantes} for x in c.cartas)]
    completos = [c for c in en_mazo if c.relevante]
    if "remate" in roles and completos:
        # Tener combo vale por dos remates; las variantes de un mismo combo (Chainer + Gray Merchant con
        # cada tercera pieza: 24 en K'rrik) no suman más (mostraba 52 remates).
        roles["remate"] += 2
    return {
        "ok": True,
        "temas": _temas_salida(pesos),
        "comandantes": [c.nombre for c in comandantes],
        "hechizos": lista_hechizos,
        "tierras": lista_tierras,
        "cartas": len(comandantes) + len(lista_hechizos) + sum(t["cantidad"] for t in lista_tierras),
        # Suma de unitarios; la ruta lo reemplaza por el costo de los pedidos reales (Reglas #7).
        "costo_clp": round(sum(x["precio_clp"] or 0 for x in compras)),
        "roles": [{"rol": rol, "piso": round(r.pisos.get(rol, 0.0), 1),
                   "promedio": round(r.promedios.get(rol, r.pisos.get(rol, 0.0)), 1),
                   "techo": r.techos[rol][0] if rol in r.techos else None,
                   "techo_duro": r.techos[rol][1] if rol in r.techos else None, "cuenta": roles[rol]} for rol in mostrados],
        "regimen": "cedh" if r.regimen == REGIMEN_CEDH else None,
        "curva": curva,
        # Con el valor de maná real (no el casillero: lo de 7+ no es 7), como `analisis_mazo.curva`.
        "curva_promedio": round(sum(f.valor_mana for f in hechizos) / len(hechizos), 2) if hechizos else 0.0,
        "sin_curva": sin_curva,
        "game_changers_fuera": gc_fuera,
        "fijas_fuera": fijas_fuera,
        "candidatas": len(admitidas),
        "texto": texto,
        # Los combos que quedaron completos (Commander Spellbook) y cuántos se evitaron por el bracket.
        "combos": [{"cartas": c.cartas, "produce": c.produce[:3], "enlace": c.enlace} for c in completos],
        "combos_evitados": len(bloqueados),
        "aviso_combos": ("Commander Spellbook no respondió: no se revisaron los combos del mazo (el bracket podría "
                         "no cumplirse)." if respondio is False else None),
        # Para el bracket estimado de la ruta (todos los combos del mazo, no solo los que ganan); no va al JSON.
        "_combos": en_mazo,
    }


def basicas(hechizos: List[Ficha], identidad: str, cuantas: int) -> Dict[str, int]:
    """Las básicas repartidas por los símbolos de maná de los hechizos (resto mayor), al menos
    una por color de la identidad si alcanza. Incolora: Wastes."""
    if cuantas <= 0:
        return {}
    if not identidad:
        return {BASICAS["C"]: cuantas}
    pide = {c: 0.0 for c in identidad}
    for f in hechizos:
        for c, n in _simbolos(f.coste).items():
            if c in pide:
                pide[c] += n
    total = sum(pide.values()) or float(len(pide))
    cuotas = {c: (pide[c] or total / len(pide)) / total * cuantas for c in pide}
    reparto = {c: max(int(math.floor(q)), 1 if cuantas >= len(pide) else 0) for c, q in cuotas.items()}
    while sum(reparto.values()) > cuantas:
        mayor = max(reparto, key=lambda c: (reparto[c] - cuotas[c], reparto[c]))
        reparto[mayor] -= 1
    for c in sorted(cuotas, key=lambda c: -(cuotas[c] - reparto[c])):
        if sum(reparto.values()) >= cuantas:
            break
        reparto[c] += 1
    return {BASICAS[c]: n for c, n in reparto.items() if n}
