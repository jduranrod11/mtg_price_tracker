"""Constructor de Commander, primer modo: **mejorar un mazo** (F5 de
`.claude/rules/constructor.md`; diseño aprobado por el usuario el 2026-11-16 en `coleccion-mazos.md`).

Propone hasta N cambios (qué sale y qué entra) con su porqué y su costo:

* **Puntaje**: en los brackets 1 y 2, sin popularidad (ni EDHREC ni la inclusión de Commander
  Salt, por su ciclo de retroalimentación); en los 3 a 5 suma además la **señal de juego**
  (`senal_juego.py`: EDHREC de su bracket y EDHTop16 en el 5; decisión del usuario del
  2026-11-16, porque el texto no ve el poder de una carta). Sale de los **temas** del mazo,
  leídos del texto (los que nombra el comandante pesan más, y los que el mazo ya juega en
  densidad también), a la mitad; un punto por rol de la plantilla (hasta 2), un cuarto por
  rol informativo, eficiencia y Game Changer. Las pesos están abajo, con lo que se midió.
* **Roles**: dos holguras penalizadas por rol: bajo su piso (3 puntos por carta) y bajo el
  promedio de los mazos del mismo comandante y bracket (1), según Commander Salt si lo tiene
  o la plantilla.
* **Optimizador** (`scipy.optimize.milp`, HiGHS, como el del carrito): una variable 0/1 por
  carta del mazo (se queda o sale) y por candidata (entra), el mismo número de cartas, a lo
  más N salidas, el presupuesto en pesos para lo que no se tiene, el tope de Game Changers y
  lo que el bracket objetivo no admite (destrucción masiva de tierras, turnos extra).
  Comandante, tierras y piezas de combos quedan fijos. Determinista y auditable.
"""
import re
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Set, Tuple

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp

from src.analytics.senal_juego import de_carta
from src.analytics.analisis_mazo import (
    ETIQUETA_TIERRAS_MASIVAS,
    ETIQUETA_TURNO_EXTRA,
    PLANTILLA,
    ROLES_INFORMATIVOS,
    Ficha,
)

# Temas que se leen del texto (en minúsculas) y del tipo. Una lista declarada, no un modelo:
# se puede auditar por qué una carta suma.
TEMAS: Dict[str, Tuple[str, str]] = {
    "contadores": ("contadores +1/+1", r"\+1/\+1 counter|proliferate|counter on (it|target|each)"),
    "fichas": ("fichas", r"create (a|an|one|two|three|x|that many) .*token|tokens? you control"),
    # Con las muertes: Teysa Karlov ("if a creature dying causes a triggered ability...") no tocaba
    # ningún tema. Aun así, armar para ella deja fuera parte de su paquete (Zulaport, Blood
    # Artist): el texto no las distingue de las genéricas (`constructor.md`).
    "sacrificio": ("sacrificio y muertes", r"sacrifice (a|an|another|two)|whenever [^.]*\bdies\b|"
                                           r"\bdying\b"),
    "cementerio": ("cementerio", r"from your graveyard|return target .* card from your graveyard|mill"),
    # El paquete de reanimación de k'rrik irl (Animate Dead, Necromancy) no tocaba ningún tema.
    "reanimar": ("reanimar", r"creature card (in|from) a graveyard|from a graveyard onto the battlefield|"
                             r"return target creature card from your graveyard to the battlefield"),
    "artefactos": ("artefactos", r"\bartifacts? you control\b|whenever an artifact|artifact spell"),
    "equipos": ("equipos", r"\bequip(ped|ment)?\b"),
    "encantamientos": ("encantamientos", r"\benchantments? you control\b|whenever an enchantment|\baura\b"),
    # Sin "lifelink": un comandante con vínculo vital (Atraxa) no hace de la vida un tema.
    "vida": ("ganar vida", r"gain(s)? (\w+ )?life|whenever you gain life"),
    "drenar": ("perder vida", r"(each opponent|target player|that player) loses? (\w+ )?life"),
    "hechizos": ("instantáneos y conjuros", r"instant (or|and) sorcery|whenever you cast an? (instant|sorcery|noncreature)"),
    "aterrizaje": ("tierras que entran", r"landfall|whenever a land (you control )?enters"),
    "robo": ("robar cartas", r"whenever (you|an opponent|a player) draws?|draws? (a|two|three|x) cards?"),
    "planeswalkers": ("planeswalkers", r"planeswalker|loyalty"),
    "parpadeo": ("parpadeo", r"exile .*then return .*to the battlefield|return (it|that card) to the battlefield"),
    "veneno": ("veneno", r"\bpoison\b|\binfect\b|\btoxic\b"),
    # Sin "double strike": ahora es de `golpe_primero`, y una criatura con doble daño contaba dos temas.
    "combate": ("combate", r"whenever .* attacks|attacking creatures|extra combat"),
    # Los que destapó Tsagan (2026-11-17): su lista de referencia vive de criaturas con dañar primero o
    # doble daño y de la velocidad (Raceways, Gas Guzzler), y el texto solo leía "combate".
    "golpe_primero": ("dañar primero y doble daño", r"\bfirst strike\b|\bdouble strike\b"),
    "velocidad": ("velocidad", r"start your engines|\byour speed\b|\bmax speed\b"),
    # Y Ekthi: los equipos que ya traen su germen (Batterskull, Flayer Husk, Bonehoard).
    "living_weapon": ("living weapon y gérmenes", r"\bliving weapon\b|\bgerm\b"),
}
_COLOR = {"W": "white", "U": "blue", "B": "black", "R": "red", "G": "green"}
_COLOR_ES = {"W": "blancos", "U": "azules", "B": "negros", "R": "rojos", "G": "verdes"}
PESO_COMANDANTE = 3.0      # el comandante lo nombra
PESO_DENSIDAD = 6.0        # × la fracción del mazo que ya lo juega (desde el 10%)
# Medido con atraxa irl y k'rrik irl (2026-11-16): con la sinergia a peso completo y los roles
# a 0,5, el modelo sacaba Sol Ring, Lotus Petal, Mox Amber y Karn por "no tocar temas". La
# sinergia por texto no ve la eficiencia: ahora desempata, y mandan los roles y su coste.
PESO_SINERGIA = 0.5        # × la suma de pesos de los temas que toca
PESO_ROL = 1.0             # cada rol de la plantilla (ramp, robo, removal, barridas), hasta 2
PESO_ROL_INFORMATIVO = 0.25  # tutores, protección, recursión: las modales traían 3-4 y se inflaban
ROLES_CON_TOPE = 2
PESO_EFICIENCIA = 0.5      # por cada punto de valor de maná bajo 3, si la carta tiene rol
PESO_FALTA_ROL = 3.0       # un rol bajo su piso, por carta que falte
PESO_BAJO_PROMEDIO = 1.0   # bajo el promedio de su comandante (pero sobre el piso), por carta
PESO_EN_MAZO = 3.0         # ya está en el mazo: el dueño la eligió, cambiarla tiene que valer la pena
PESO_GAME_CHANGER = 3.0    # cambia el juego por definición; el texto solo no lo ve
# Pasar un techo de rol (los mismos que al armar: `armar_mazo.TECHOS_POR_BRACKET`): el blando y,
# además, el duro. Son holguras, no prohibiciones.
PESO_SOBRE_TECHO = 2.0
PESO_SOBRE_TECHO_DURO = 10.0
CANDIDATAS_MAXIMO = 300    # se optimiza sobre las mejores, no sobre 25 mil


def roles_de(f: Ficha) -> Set[str]:
    """Los roles de la plantilla y los informativos que cumple una carta (por sus etiquetas)."""
    return {r.clave for r in [*PLANTILLA, *ROLES_INFORMATIVOS] if f.etiquetas & set(r.etiquetas)}


def _subtipos(tipo: str) -> List[str]:
    partes = tipo.split("//")[0].split("—")
    return partes[1].split() if len(partes) > 1 else []


def temas_del_mazo(comandantes: List[Ficha], mazo: List[Ficha]) -> Dict[str, float]:
    """`{tema: peso}`: lo que nombra el comandante y lo que el mazo juega en densidad."""
    texto_comandante = " ".join((c.texto or "").lower() for c in comandantes)
    jugables = [f for f in mazo if not f.es_tierra and f.seccion != "comandante"]
    pesos: Dict[str, float] = {}
    for clave, (_, patron) in TEMAS.items():
        peso = PESO_COMANDANTE if re.search(patron, texto_comandante) else 0.0
        if jugables:
            densidad = sum(1 for f in jugables if re.search(patron, (f.texto or "").lower())) / len(jugables)
            if densidad >= 0.1:
                peso += PESO_DENSIDAD * densidad
        if peso:
            pesos[clave] = round(peso, 2)
    # El color que pide el comandante ("whenever you cast a black spell": K'rrik).
    for letra, nombre in _COLOR.items():
        if re.search(rf"\b{nombre} spells?\b", texto_comandante):
            pesos[f"color:{letra}"] = PESO_COMANDANTE
    # Los tipos de criatura del comandante que su texto nombra ("Elves you control"). Solo de una
    # criatura: el subtipo de un planeswalker ("Teferi") no es una tribu, y los changelings la tocan.
    for c in comandantes:
        if "Creature" not in (c.tipo or "").split("//")[0]:
            continue
        for subtipo in _subtipos(c.tipo):
            if re.search(rf"\b{re.escape(subtipo.lower())}s?\b", texto_comandante):
                pesos[f"tipo:{subtipo}"] = PESO_COMANDANTE
    return pesos


def _nombre_tema(clave: str) -> str:
    if clave.startswith("color:"):
        return f"hechizos {_COLOR_ES[clave[6:]]}"
    if clave.startswith("tipo:"):
        return f"tipo {clave[5:]}"
    return TEMAS[clave][0]


# La ficha que se le da a otro jugador no es de la tribu del mazo: Beast Within, Stroke of Midnight,
# Pongify, Generous Gift (lo encontró `revisor-reglas` en el catálogo real, de 1 a 6 por tribu).
_FICHA_AJENA = re.compile(r"(its|that creature's|that permanent's) controller creates|"
                          r"(target|each|that) (opponent|player) creates|that player creates|an opponent creates")


# Una criatura con changeling es de todas las tribus. La palabra clave va al principio de una línea
# ("Changeling (This card is every creature type.)"); "creatures you control are every creature
# type" (Maskwood Nexus) no la hace changeling a ella.
_CHANGELING = re.compile(r"(^|\n)changeling\b", re.IGNORECASE)


def es_changeling(f: Ficha) -> bool:
    return "Creature" in (f.tipo or "").split("//")[0] and bool(_CHANGELING.search(f.texto or ""))


# Un remate: lo que cierra la partida sin un combo (un overrun, una victoria alternativa, el drenaje
# a todos). El catálogo no tiene una etiqueta de "condición de victoria" (2026-11-17): solo
# `overrun` (96 cartas) y `alternate-win-condition` (87); el resto, por el texto.
ETIQUETAS_REMATE = {"overrun", "alternate-win-condition"}
# Un drenaje fijo de 1 (Zulaport Cutthroat, Blood Artist) es un motor, no un remate: 2 o más, X o
# "esa cantidad".
_REMATE = re.compile(r"you win the game|each opponent loses ([2-9]|\d{2,}|x|that much|half)|"
                     r"deals? ([2-9]|\d{2,}|x) damage to each opponent|creatures you control get \+\d+/\+\d+ and gain trample",
                     re.IGNORECASE)


# Efectos de un solo resultado: tener uno ya lo da todo (sus topes, en `armar_mazo`).
EFECTOS: Dict[str, "re.Pattern[str]"] = {
    "sin_maximo_mano": re.compile(r"you have no maximum hand size", re.IGNORECASE),
    "prisa_global": re.compile(r"creatures you control have haste", re.IGNORECASE),
    "no_perder_por_vida": re.compile(r"you don.t lose the game for having 0 or less life", re.IGNORECASE),
    "no_perder_por_biblioteca": re.compile(r"draw a card while your library has no cards|"
                                           r"draw from an empty library", re.IGNORECASE),
}


def es_remate(f: Ficha) -> bool:
    return bool(f.etiquetas & ETIQUETAS_REMATE) or bool(_REMATE.search(f.texto or ""))


def cumple(rol: str, f: Ficha, roles: Set[str]) -> bool:
    """Si la carta cuenta para una cuota: un rol (sus etiquetas), un tipo ("tipo:Creature", de la
    cara de adelante) o una tribu ("tribu:Phyrexian": su subtipo o changeling). La usan los
    modelos de *mejorar* y *armar* para los pisos, promedios y techos (`arquetipos.py`)."""
    if rol.startswith("tipo:"):
        return rol[5:] in (f.tipo or "").split("//")[0].split("—")[0]
    if rol.startswith("tribu:"):
        return not f.es_tierra and (rol[6:] in _subtipos(f.tipo) or es_changeling(f))
    if rol == "remate":
        return not f.es_tierra and es_remate(f)
    if rol.startswith("efecto:"):
        patron = EFECTOS.get(rol[7:])
        return bool(patron and patron.search(f.texto or ""))
    return rol in roles


def _crea_fichas_de(subtipo: str, texto: str) -> bool:
    """Si el texto crea fichas de esa tribu para su controlador (no para un rival)."""
    for frase in texto.split("."):
        if re.search(rf"\b{re.escape(subtipo.lower())}\b[^.]*\btokens?\b", frase) and not _FICHA_AJENA.search(frase):
            return True
    return False


def temas_de(f: Ficha, pesos: Dict[str, float]) -> List[str]:
    """Los temas del mazo que toca una carta."""
    texto = (f.texto or "").lower()
    tocados = []
    for clave in pesos:
        if clave.startswith("color:"):
            if not f.es_tierra and clave[6:] in f.colores:
                tocados.append(clave)
        elif clave.startswith("tipo:"):
            # También la que crea fichas de esa tribu: los Splicers crean Golems pirexianos y el
            # living weapon, gérmenes pirexianos (Ekthi: "Other Phyrexians you control").
            subtipo = clave[5:]
            # Un changeling es de la tribu (medido el 2026-11-17: con Edgar Markov y The Ur-Dragon
            # no entraba ninguno, porque solo contaba para la cuota y no para el tema).
            if subtipo in _subtipos(f.tipo) or es_changeling(f) or _crea_fichas_de(subtipo, texto):
                tocados.append(clave)
        elif re.search(TEMAS[clave][1], texto):
            tocados.append(clave)
    return tocados


def puntaje(f: Ficha, pesos: Dict[str, float], max_temas: Optional[int] = None,
            juego: Optional[Dict[str, float]] = None) -> Tuple[float, List[str], Set[str]]:
    """(puntaje, temas que toca, roles). Texto, tipos, roles y Game Changer y, en los brackets 3
    a 5, la **señal de juego** (`juego`, de `senal_juego.py`: cuánto se juega con su comandante en
    ese bracket; decisión del usuario del 2026-11-16). Sin `juego`, como antes: solo el texto.

    `max_temas` cuenta solo los temas de más peso que toca (armar desde cero usa 2): sin tope,
    una carta que nombra cinco temas a la vez sumaba más que una buena para el comandante.
    """
    tocados = sorted(temas_de(f, pesos), key=lambda t: -pesos[t])[:max_temas] if max_temas else temas_de(f, pesos)
    roles = roles_de(f)
    extra = PESO_GAME_CHANGER if f.game_changer else 0.0
    eficiencia = PESO_EFICIENCIA * max(0.0, 3 - f.valor_mana) if roles else 0.0
    de_plantilla = len(roles & {rol.clave for rol in PLANTILLA})
    valor = (PESO_SINERGIA * sum(pesos[t] for t in tocados) + PESO_ROL * min(de_plantilla, ROLES_CON_TOPE)
             + PESO_ROL_INFORMATIVO * (len(roles) - de_plantilla) + eficiencia + extra
             + (de_carta(juego, f.nombre) if juego else 0.0))
    return round(valor, 2), tocados, roles


@dataclass
class Candidata:
    ficha: Ficha
    propia: bool                       # el dueño ya la tiene (en la colección o en otro mazo)
    precio_clp: Optional[float] = None
    origen_precio: str = "sin_precio"  # local | card_kingdom | sin_precio
    tienda: Optional[str] = None


@dataclass
class Restricciones:
    cambios: int = 10
    presupuesto_clp: Optional[float] = None     # None: solo cartas propias
    tope_game_changers: Optional[int] = None
    admite_tierras_masivas: bool = True
    admite_turnos_extra: bool = True
    pisos: Dict[str, float] = field(default_factory=dict)   # {rol: mínimo}
    promedios: Dict[str, float] = field(default_factory=dict)  # {rol: lo que lleva su comandante}
    protegidas: Set[str] = field(default_factory=set)       # piezas de combos, etc.
    techos: Dict[str, Tuple[float, float]] = field(default_factory=dict)   # {rol: (blando, duro)}, como al armar


def preseleccionar(candidatas: List[Candidata], pesos: Dict[str, float], deficit: Set[str],
                   maximo: int = CANDIDATAS_MAXIMO, aseguradas: Optional[Set[str]] = None,
                   max_temas: Optional[int] = None, juego: Optional[Dict[str, float]] = None) -> List[Candidata]:
    """Las mejores candidatas para optimizar: por puntaje y por los roles que faltan (el valor
    se calcula una vez: son ~25 mil cartas con ~20 expresiones cada una).

    `aseguradas` (las de mayor synergy en EDHREC) entran al grupo aunque su puntaje no alcance:
    amplían lo que el modelo mira, **no cambian cómo lo puntúa** (EDHREC no entra al puntaje).
    """
    valores = []
    for c in candidatas:
        p, _, roles = puntaje(c.ficha, pesos, max_temas, juego)
        valor = p + PESO_FALTA_ROL * len(roles & deficit) + (0.5 if c.propia else 0)
        if valor > 0:
            valores.append((-valor, c.ficha.nombre, c))
    elegidas = [c for _, _, c in sorted(valores, key=lambda v: (v[0], v[1]))[:maximo]]
    ya = {c.ficha.nombre for c in elegidas}
    # Por el nombre o por la primera cara: EDHREC puede nombrar así una carta de dos caras.
    aseguradas = aseguradas or set()
    extra = sorted((c for c in candidatas if c.ficha.nombre not in ya
                    and (c.ficha.nombre in aseguradas or c.ficha.nombre.split(" // ")[0] in aseguradas)),
                   key=lambda c: c.ficha.nombre)
    return elegidas + extra


Tasador = Callable[[List[str]], Dict[str, dict]]


def mejorar(mazo: List[Ficha], candidatas: List[Candidata], r: Restricciones, tasar: Optional[Tasador] = None,
            excluidas: Optional[Set[str]] = None, extra_mazo: Optional[Dict[str, float]] = None,
            aseguradas: Optional[Set[str]] = None, juego: Optional[Dict[str, float]] = None) -> dict:
    """Los cambios que propone el modelo, con su porqué. `mazo` trae el comandante y las tierras.
    `juego`: la señal de juego del bracket objetivo (`senal_juego.py`), o None.

    `tasar(nombres)` da `{nombre: {precio_clp, origen_precio, tienda}}` y se llama solo con
    las candidatas preseleccionadas que no se tienen (tasar 25 mil no tiene sentido).
    `extra_mazo` suma valor a cartas del mazo por lo que las etiquetas no ven (las categorías
    de Commander Salt: maná rápido, stax...).
    """
    comandantes = [f for f in mazo if f.seccion == "comandante"]
    pesos = temas_del_mazo(comandantes, mazo)
    en_mazo = {f.nombre for f in mazo}
    # Lo que puede salir: lo que no es comandante, tierra ni pieza protegida.
    salibles = [f for f in mazo if f.seccion != "comandante" and not f.es_tierra and f.nombre not in r.protegidas]
    fijas = [f for f in mazo if f not in salibles]
    conteo_fijo = {rol: sum(f.cantidad for f in fijas if cumple(rol, f, roles_de(f)) and f.seccion != "comandante")
                   for rol in set(r.pisos) | set(r.techos)}
    # Game Changers: los fijos (comandante, tierras, combos, "Mantener") no pueden salir. Si ya
    # pasan el tope del bracket objetivo no hay propuesta posible, y se dice cuáles son.
    gc_fijos = [f.nombre for f in fijas if f.game_changer]
    if r.tope_game_changers is not None and len(gc_fijos) > r.tope_game_changers:
        return {"ok": False, "temas": _temas_salida(pesos),
                "motivo": f"El bracket objetivo admite {r.tope_game_changers} Game Changer(s), pero estas no pueden "
                          f"salir (comandante, tierras, piezas de combos o las que mantienes): {', '.join(sorted(gc_fijos))}."}
    hay_cupo_gc = r.tope_game_changers is None or len(gc_fijos) + sum(1 for f in salibles if f.game_changer) < r.tope_game_changers
    deficit = {rol for rol, piso in r.pisos.items()
               if conteo_fijo[rol] + sum(f.cantidad for f in salibles if cumple(rol, f, roles_de(f))) < piso}

    def admitida(c: Candidata) -> bool:
        f = c.ficha
        if f.nombre in en_mazo or f.nombre in (excluidas or set()):
            return False
        if not c.propia and r.presupuesto_clp is None:
            return False
        if not r.admite_tierras_masivas and ETIQUETA_TIERRAS_MASIVAS in f.etiquetas:
            return False
        if f.game_changer and not hay_cupo_gc:   # no gasta cupos de la preselección
            return False
        return r.admite_turnos_extra or ETIQUETA_TURNO_EXTRA not in f.etiquetas

    admitidas = [c for c in candidatas if admitida(c)]
    elegibles = preseleccionar(admitidas, pesos, deficit, aseguradas=aseguradas, juego=juego)
    # Las cuotas de tipo y tribu del arquetipo (la preselección no las ve): las mejores que las
    # cumplen entran al grupo, como al armar.
    for clave in [k for k in deficit if k.startswith(("tipo:", "tribu:"))]:
        ya = {c.ficha.nombre for c in elegibles}
        extra = sorted(((puntaje(c.ficha, pesos, juego=juego)[0], c.ficha.nombre, c) for c in admitidas
                        if c.ficha.nombre not in ya and cumple(clave, c.ficha, set())), key=lambda v: (-v[0], v[1]))
        elegibles = elegibles + [c for _, _, c in extra[:2 * r.cambios]]
    if tasar is not None:
        precios = tasar([c.ficha.nombre for c in elegibles if not c.propia])
        for c in elegibles:
            dato = precios.get(c.ficha.nombre) or {}
            if not c.propia and dato.get("precio_clp") is not None:
                c.precio_clp, c.origen_precio, c.tienda = dato["precio_clp"], dato.get("origen_precio", "local"), dato.get("tienda")
    # Sin precio no se puede comprar: queda fuera (lo propio no necesita precio).
    elegibles = [c for c in elegibles if c.propia or c.precio_clp is not None]
    nd, nc, roles = len(salibles), len(elegibles), list(r.pisos)
    nr = len(roles)
    techos = list(r.techos.items())
    nt = len(techos)
    nh = 2 * nr + 2 * nt     # holguras: bajo el piso y el promedio de cada rol, sobre sus techos
    if nd == 0 and nc == 0:
        return {"ok": True, "temas": _temas_salida(pesos), "salen": [], "entran": [], "costo_clp": 0, "roles": [],
                "candidatas": 0}
    n = nd + nc + nh
    puntajes_d = [puntaje(f, pesos, juego=juego) for f in salibles]
    puntajes_c = [puntaje(c.ficha, pesos, juego=juego) for c in elegibles]
    escala_precio = max(r.presupuesto_clp or 0, 1.0)
    costo = np.zeros(n)
    extra_mazo = extra_mazo or {}
    costo[:nd] = [-(p + PESO_EN_MAZO + extra_mazo.get(f.nombre, 0.0)) for f, (p, _, _) in zip(salibles, puntajes_d)]
    # Entre dos iguales, la propia y después la más barata (una fracción mínima del puntaje).
    costo[nd:nd + nc] = [-(p + (0.25 if c.propia else 0) - (0 if c.propia else 0.1 * (c.precio_clp or 0) / escala_precio))
                         for (p, _, _), c in zip(puntajes_c, elegibles)]
    costo[nd + nc:nd + nc + nr] = PESO_FALTA_ROL
    costo[nd + nc + nr:nd + nc + 2 * nr] = PESO_BAJO_PROMEDIO
    costo[nd + nc + 2 * nr:nd + nc + 2 * nr + nt] = PESO_SOBRE_TECHO
    costo[nd + nc + 2 * nr + nt:] = PESO_SOBRE_TECHO_DURO

    filas, bajo, alto = [], [], []

    def fila(coef_d: List[float], coef_c: List[float], coef_s: Optional[List[float]], lb: float, ub: float) -> None:
        filas.append(np.concatenate([coef_d, coef_c, coef_s if coef_s is not None else np.zeros(nh)]))
        bajo.append(lb)
        alto.append(ub)

    cant_d = [f.cantidad for f in salibles]
    cant_c = [c.ficha.cantidad for c in elegibles]
    total = sum(cant_d)
    fila(cant_d, cant_c, None, total, total)                       # el mismo número de cartas
    fila(cant_d, [0] * nc, None, total - r.cambios, np.inf)        # a lo más N salidas
    for i, rol in enumerate(roles):                                # pisos y promedios, con holgura
        coef_d = [q if cumple(rol, f, rs) else 0 for q, f, (_, _, rs) in zip(cant_d, salibles, puntajes_d)]
        coef_c = [q if cumple(rol, c.ficha, rs) else 0 for q, c, (_, _, rs) in zip(cant_c, elegibles, puntajes_c)]
        holgura = np.zeros(nh)
        holgura[i] = 1
        fila(coef_d, coef_c, holgura, r.pisos[rol] - conteo_fijo[rol], np.inf)
        holgura = np.zeros(nh)
        holgura[nr + i] = 1
        fila(coef_d, coef_c, holgura, r.promedios.get(rol, r.pisos[rol]) - conteo_fijo[rol], np.inf)
    for j, (rol, (blando, duro)) in enumerate(techos):              # techos, con holgura
        coef_d = [q if cumple(rol, f, rs) else 0 for q, f, (_, _, rs) in zip(cant_d, salibles, puntajes_d)]
        coef_c = [q if cumple(rol, c.ficha, rs) else 0 for q, c, (_, _, rs) in zip(cant_c, elegibles, puntajes_c)]
        for k, tope in ((2 * nr + j, blando), (2 * nr + nt + j, duro)):
            holgura = np.zeros(nh)
            holgura[k] = -1
            fila(coef_d, coef_c, holgura, -np.inf, tope - conteo_fijo.get(rol, 0))
    if r.presupuesto_clp is not None:
        fila([0] * nd, [0 if c.propia else (c.precio_clp or 0) for c in elegibles], None, 0, r.presupuesto_clp)
    if r.tope_game_changers is not None:
        # Los fijos no cuentan contra el cupo de los que pueden salir o entrar (nunca negativo);
        # si el mazo pasa el tope, salen los que alcancen con N cambios.
        en_salibles = sum(1 for f in salibles if f.game_changer)
        cupo = max(r.tope_game_changers - len(gc_fijos), en_salibles - r.cambios, 0)
        fila([1 if f.game_changer else 0 for f in salibles], [1 if c.ficha.game_changer else 0 for c in elegibles], None,
             0, cupo)

    integralidad = np.concatenate([np.ones(nd + nc), np.zeros(nh)])
    limites = Bounds(np.zeros(n), np.concatenate([np.ones(nd + nc), np.full(nh, np.inf)]))
    resultado = milp(costo, integrality=integralidad, bounds=limites,
                     constraints=LinearConstraint(np.array(filas), np.array(bajo), np.array(alto)))
    if not resultado.success:
        # Casi siempre: hay que sacar algo (un Game Changer para bajar de bracket) y no hay con qué
        # reemplazarlo dentro de la colección o del presupuesto.
        return {"ok": False, "temas": _temas_salida(pesos),
                "motivo": "No hay una propuesta que cumpla todo: faltan reemplazos para lo que tiene que salir. "
                          "Prueba con más cambios, con presupuesto o con otro bracket objetivo."}
    x = np.round(resultado.x).astype(int)
    salen = [_salida(f, p, juego) for f, p, v in zip(salibles, puntajes_d, x[:nd]) if v == 0]
    entran = [_entrada(c, p, deficit, juego) for c, p, v in zip(elegibles, puntajes_c, x[nd:nd + nc]) if v == 1]
    quedan = [f for f, v in zip(salibles, x[:nd]) if v == 1] + [c.ficha for c, v in zip(elegibles, x[nd:nd + nc]) if v == 1]
    roles_antes = {rol: conteo_fijo[rol] + sum(f.cantidad for f in salibles if cumple(rol, f, roles_de(f))) for rol in roles}
    roles_despues = {rol: conteo_fijo[rol] + sum(f.cantidad for f in quedan if cumple(rol, f, roles_de(f))) for rol in roles}
    return {
        "ok": True,
        "temas": _temas_salida(pesos),
        "salen": sorted(salen, key=lambda s: s["puntaje"]),
        "entran": sorted(entran, key=lambda e: -e["puntaje"]),
        # Suma de unitarios con la entrega prorrateada (lo que usa la restricción del presupuesto);
        # la ruta lo reemplaza por el costo de los pedidos reales (Reglas #7).
        "costo_clp": round(sum(e["precio_clp"] or 0 for e in entran if not e["propia"])),
        "roles": [{"rol": rol, "piso": round(r.pisos[rol], 1), "promedio": round(r.promedios.get(rol, r.pisos[rol]), 1),
                   "antes": roles_antes[rol], "despues": roles_despues[rol]} for rol in roles],
        "candidatas": nc,
    }


def _temas_salida(pesos: Dict[str, float]) -> List[dict]:
    return [{"clave": k, "nombre": _nombre_tema(k), "peso": v} for k, v in sorted(pesos.items(), key=lambda kv: -kv[1])]


def motivo_de_juego(juego: Optional[Dict[str, float]], nombre: str) -> Optional[str]:
    """El porqué de la señal de juego, para la vista."""
    valor = de_carta(juego or {}, nombre)
    if valor >= 4:
        return "se juega mucho con este comandante en el bracket"
    if valor >= 1:
        return "se juega con este comandante en el bracket"
    return None


def _salida(f: Ficha, p: Tuple[float, List[str], Set[str]], juego: Optional[Dict[str, float]] = None) -> dict:
    puntos, temas, roles = p
    partes = [f"toca poco del mazo ({', '.join(_nombre_tema(t) for t in temas)})" if temas
              else "no toca ningún tema del mazo"]
    if juego is not None and not de_carta(juego, f.nombre):
        partes.append("casi no se juega con este comandante en el bracket")
    if roles:
        partes.append(f"su rol ({', '.join(sorted(roles))}) sobra o lo cubren mejor las que entran")
    motivo = "; ".join(partes)
    return {"nombre": f.nombre, "puntaje": puntos, "roles": sorted(roles), "motivo": motivo}


def _entrada(c: Candidata, p: Tuple[float, List[str], Set[str]], deficit: Set[str],
             juego: Optional[Dict[str, float]] = None) -> dict:
    puntos, temas, roles = p
    motivos = [m for m in [motivo_de_juego(juego, c.ficha.nombre)] if m]
    if temas:
        motivos.append("sinergia: " + ", ".join(_nombre_tema(t) for t in temas))
    cubre = sorted(r for r in deficit if cumple(r, c.ficha, roles))
    if cubre:
        motivos.append("cubre lo que falta: " + ", ".join(r.split(":")[-1] for r in cubre))
    return {"nombre": c.ficha.nombre, "puntaje": puntos, "roles": sorted(roles), "motivo": "; ".join(motivos) or "rol",
            "propia": c.propia, "precio_clp": None if c.propia else c.precio_clp, "origen_precio": c.origen_precio,
            "tienda": c.tienda}
