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
    PROBABILIDAD_COMBO_TEMPRANO,
    TURNO_RAPIDO,
    TURNO_TEMPRANO,
    TURNOS_EXTRA_ENCADENADOS,
    VERSIONES,
    VIGENTE,
    ReglasBracket,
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
    # Las hijas de `ramp` salvo `ritual` (maná de una vez) y `combat-ramp` (al atacar): la
    # etiqueta madre inflaba el ramp con Dark Ritual o Mana Drain (medido en los mazos reales).
    # `land-ramp` sigue trayendo Path to Exile (le da la tierra al rival): queda como deuda.
    Rol("ramp", "Ramp", ("mana-producer", "land-ramp", "extra-land", "mana-increaser", "repeatable-landers",
                         "ramp-with-set-s-mechanic"), 10),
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
    colores: str = ""          # los de la carta (no la identidad), para la curva por color

    @property
    def es_tierra(self) -> bool:
        # La cara de adelante manda: "Sorcery // Land" (Agadeem's Awakening) no es tierra en la cuenta.
        return "Land" in self.tipo.split("//")[0]

    @property
    def puede_ser_tierra(self) -> bool:
        # Pero sí es fuente de color: se puede jugar por su cara de tierra.
        return "Land" in self.tipo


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


_TIPOS_PRINCIPALES = ("Creature", "Planeswalker", "Battle", "Artifact", "Enchantment", "Instant", "Sorcery")
_PERMANENTES = {"Creature", "Planeswalker", "Battle", "Artifact", "Enchantment", "Land"}
_NOMBRE_TIPO = {"Creature": "Criatura", "Planeswalker": "Planeswalker", "Battle": "Batalla", "Artifact": "Artefacto",
                "Enchantment": "Encantamiento", "Instant": "Instantáneo", "Sorcery": "Conjuro", "Otro": "Otro"}


def _tipo_principal(tipo: str) -> str:
    """El tipo que manda en la curva: "Artifact Creature" es criatura (cara de adelante)."""
    tipos = set(tipo.split("//")[0].split("—")[0].split())
    return _NOMBRE_TIPO[next((t for t in _TIPOS_PRINCIPALES if t in tipos), "Otro")]


def simbolos_de_color(coste: str) -> int:
    """Cuántos símbolos de color pide un coste (la cara de adelante): {B}{B}{B} son 3, un
    híbrido ({W/U}) o uno phyrexiano ({B/P}) son 1, lo genérico y X no cuentan. Es el eje del
    plano de un mazo: lo barato que pide mucho color es difícil de lanzar temprano."""
    return sum(1 for s in _SIMBOLO.findall((coste or "").split(" // ")[0]) if any(c in COLORES for c in s.split("/")))


def cartas_de_la_curva(fichas: List[Ficha]) -> List[dict]:
    """Cada carta que no es tierra con lo que la curva puede separar: color, tipo, si es permanente
    y cuántos símbolos de color pide (el plano)."""
    return [{"nombre": f.nombre, "cantidad": f.cantidad, "valor": min(int(f.valor_mana), 7),
             "pips": simbolos_de_color(f.coste),
             "colores": "".join(c for c in COLORES if c in f.colores), "tipo": _tipo_principal(f.tipo),
             "permanente": bool(set(f.tipo.split("//")[0].split("—")[0].split()) & _PERMANENTES),
             "comandante": f.seccion == "comandante"}
            for f in fichas if not f.es_tierra]


def curva(fichas: List[Ficha]) -> dict:
    """Las cartas que no son tierra por valor de maná (7 o más juntas) y el promedio."""
    jugables = [f for f in fichas if not f.es_tierra]
    barras: Counter = Counter()
    for f in jugables:
        barras[min(int(f.valor_mana), 7)] += f.cantidad
    total = sum(f.cantidad for f in jugables)
    promedio = sum(f.valor_mana * f.cantidad for f in jugables) / total if total else 0.0
    return {"barras": [{"valor": v, "cartas": barras.get(v, 0)} for v in range(8)],
            "promedio": round(promedio, 2), "tierras": sum(f.cantidad for f in fichas if f.es_tierra),
            "cartas": cartas_de_la_curva(fichas)}


_SIMBOLO = re.compile(r"\{([^}]+)\}")
# Lo que una carta busca en la biblioteca, hasta "card(s)": "a basic land card", "an Island or
# Swamp card", "a Plains, Island, Swamp, or Mountain card".
_BUSCA = re.compile(r"search your library for ([^.]*?)\bcards?\b", re.IGNORECASE)
_TIPO_A_COLOR = {"plains": "W", "island": "U", "swamp": "B", "mountain": "R", "forest": "G"}


def _colores_que_busca(texto: str, identidad: str) -> Set[str]:
    """Los colores que da una carta que busca una tierra (fetchland, Cultivate, Farseek).

    "Basic land" es cualquier color de la identidad; los tipos (Island, Swamp...) son los
    suyos. La primera versión calzaba "land" dentro de "Island" y una Polluted Delta daba
    los cuatro colores de un mazo WUBG (lo encontró `revisor-reglas`).
    """
    colores: Set[str] = set()
    for busqueda in _BUSCA.findall(texto or ""):
        busqueda = busqueda.lower()
        if "basic land" in busqueda:
            colores |= set(identidad)
        colores |= {c for tipo, c in _TIPO_A_COLOR.items() if re.search(rf"\b{tipo}\b", busqueda)}
    return colores & set(identidad)


def _simbolos(coste: str) -> Dict[str, float]:
    """Cuánto pide un coste de cada color. Un híbrido ({G/W}) pide medio de cada uno; de
    una carta de dos caras o con aventura, solo la cara de adelante (la que se suele lanzar)."""
    pide: Dict[str, float] = {}
    for simbolo in _SIMBOLO.findall((coste or "").split(" // ")[0]):
        partes = [p for p in simbolo.split("/") if p in COLORES]
        for p in partes:
            pide[p] = pide.get(p, 0.0) + 1.0 / len(partes)
    return pide


def colores(fichas: List[Ficha], identidad: str) -> List[dict]:
    """Por color de la identidad: cuánto lo piden los costes y cuántas fuentes lo dan.

    Una fuente es una tierra (también la cara de tierra de una carta de dos caras) o una
    carta de ramp que produce ese color, dentro de la identidad: Command Tower da solo los
    del comandante. Lo que busca una tierra (fetchlands, Evolving Wilds, Cultivate) da los
    colores de lo que busca: Scryfall no les da maná propio.
    """
    pide: Dict[str, float] = {c: 0.0 for c in identidad}
    fuentes: Dict[str, int] = {c: 0 for c in identidad}
    for f in fichas:
        for c, n in _simbolos(f.coste).items():
            if c in pide:
                pide[c] += n * f.cantidad
        if not (f.puede_ser_tierra or "ramp" in f.etiquetas):
            continue
        da = (set(f.produce.split(",")) & set(identidad)) or _colores_que_busca(f.texto, identidad)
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


_DESCRIPCION_TURNOS = {"ninguno": "ninguno", "sin_encadenar": "sin encadenar", "libre": "sin límite"}
_DESCRIPCION_COMBOS = {"ninguno": "ninguno", "no_tempranos": "solo si no son tempranos", "libre": "sin límite"}


def _cumple(regla: ReglasBracket, gcs: int, tierras_masivas: bool, turnos_extra: bool, encadena: bool,
            de_dos: bool, tempranos: bool) -> Dict[str, bool]:
    """Qué criterios de un bracket cumple la lista (`True` es que lo cumple)."""
    return {
        "game_changers": regla.max_game_changers is None or gcs <= regla.max_game_changers,
        "tierras_masivas": regla.destruccion_masiva_de_tierras or not tierras_masivas,
        "turnos_extra": (regla.turnos_extra == "libre" or (regla.turnos_extra == "sin_encadenar" and not encadena)
                         or not turnos_extra),
        "combos": (regla.combos_dos_cartas == "libre" or (regla.combos_dos_cartas == "no_tempranos" and not tempranos)
                   or not de_dos),
    }


def combos_de_dos(combos: Optional[List[Combo]], fichas: List[Ficha]) -> List[Combo]:
    """Los combos de dos cartas relevantes cuyas piezas están todas en el catálogo (los que se simulan)."""
    nombres = {f.nombre for f in fichas}
    return [c for c in (combos or []) if c.dos_cartas and c.relevante and all(n in nombres for n in c.cartas)]


def estimar_bracket(fichas: List[Ficha], combos: Optional[List[Combo]], version: str = VIGENTE,
                    consistencia: Optional[Dict[int, float]] = None) -> dict:
    """El bracket más bajo cuyas reglas (`VERSIONES[version]`) cumple la lista, con cada razón.

    Todo sale de los datos de la versión: una versión nueva con otros límites cambia el
    estimado sin tocar este código. Los brackets que distingue la intención (1 y 5) no se
    eligen; la nota dice si la lista también cumple el 1. Sin combos (Spellbook no
    respondió) el estimado lo dice: puede quedarse corto.

    `consistencia` (`{turno: probabilidad}` de tener un combo de dos cartas armado; ver
    `consistencia.py`) decide si los combos son tempranos; sin ella se calcula acá.
    """
    reglas = VERSIONES[version]
    valor_mana = {f.nombre: f.valor_mana for f in fichas}
    comandantes = {f.nombre for f in fichas if f.seccion == "comandante"}

    def piezas(c: Combo) -> str:
        texto = " + ".join(c.cartas)
        return f"{texto}, con el comandante" if len(c.cartas) > 2 and comandantes & set(c.cartas) else texto

    gcs = sorted({f.nombre for f in fichas if f.game_changer})
    tierras_masivas = sorted({f.nombre for f in fichas if ETIQUETA_TIERRAS_MASIVAS in f.etiquetas})
    turnos_extra = sorted({f.nombre for f in fichas if ETIQUETA_TURNO_EXTRA in f.etiquetas})
    revisados = combos is not None
    combos = combos or []
    de_dos = [c for c in combos if c.dos_cartas and c.relevante]
    sin_evaluar = [c for c in de_dos if any(n not in valor_mana for n in c.cartas)]
    if consistencia is None:
        # Import diferido: `consistencia` usa las fichas y combos de este módulo.
        from src.analytics.consistencia import probabilidades
        consistencia = probabilidades(fichas, combos_de_dos(combos, fichas))
    prob = consistencia.get(TURNO_TEMPRANO, 0.0)
    # Una pieza sin catálogo no se simula: se asume temprano (lo conservador, ver brackets.py).
    tempranos = list(de_dos) if de_dos and (prob >= PROBABILIDAD_COMBO_TEMPRANO or sin_evaluar) else []
    tierras_masivas += sorted({n for c in combos if c.tierras_masivas for n in c.cartas} - set(tierras_masivas))
    encadena = len(turnos_extra) >= TURNOS_EXTRA_ENCADENADOS or any(c.turnos_extra for c in combos)
    hechos = dict(gcs=len(gcs), tierras_masivas=bool(tierras_masivas), turnos_extra=bool(turnos_extra),
                  encadena=encadena, de_dos=bool(de_dos), tempranos=bool(tempranos))
    cumple = {n: _cumple(r, **hechos) for n, r in reglas.items()}
    candidatos = [n for n in sorted(reglas) if all(cumple[n].values()) and not reglas[n].por_intencion]
    minimo = candidatos[0] if candidatos else max(reglas)

    def desde(criterio: str) -> int:
        """El primer bracket que admite la lista en ese criterio."""
        return next(n for n in sorted(reglas) if cumple[n][criterio])

    razones: List[dict] = []
    if gcs:
        topes = ", ".join(f"{n}: {'sin límite' if r.max_game_changers is None else r.max_game_changers}"
                          for n, r in sorted(reglas.items()))
        razones.append({"bracket": desde("game_changers"), "motivo": f"{len(gcs)} Game Changer{'s' if len(gcs) > 1 else ''} "
                        f"({', '.join(gcs)}). Máximo por bracket: {topes}."})
    if tierras_masivas:
        razones.append({"bracket": desde("tierras_masivas"),
                        "motivo": f"Destrucción masiva de tierras ({', '.join(tierras_masivas)}): se admite desde el "
                                  f"{desde('tierras_masivas')}."})
    if turnos_extra or encadena:
        como = "que se pueden encadenar" if encadena else "sueltos"
        regla = reglas[desde("turnos_extra")]
        razones.append({"bracket": regla.numero,
                        "motivo": f"Turnos extra {como} ({', '.join(turnos_extra) or 'por un combo'}): el "
                                  f"{regla.numero} los admite ({_DESCRIPCION_TURNOS[regla.turnos_extra]})."})
    if de_dos:
        regla = reglas[desde("combos")]
        frecuencia = (f"en el {prob:.0%} de las partidas simuladas tiene uno armado y lanzable al turno "
                      f"{TURNO_TEMPRANO} ({consistencia.get(TURNO_RAPIDO, 0.0):.0%} al {TURNO_RAPIDO})")
        juicio = (f"{'es' if tempranos else 'no es'} consistente (umbral: {PROBABILIDAD_COMBO_TEMPRANO:.0%})")
        sin_cat = (f" Con una pieza sin catálogo no se pueden simular, y se asumen tempranos: "
                   f"{'; '.join(piezas(c) for c in sin_evaluar)}." if sin_evaluar else "")
        razones.append({"bracket": regla.numero,
                        "motivo": f"Combos de dos cartas ({'; '.join(piezas(c) for c in de_dos)}): {frecuencia}, "
                                  f"{juicio}. El {regla.numero} los admite "
                                  f"({_DESCRIPCION_COMBOS[regla.combos_dos_cartas]}).{sin_cat}"})
    if not revisados:
        razones.append({"bracket": minimo, "motivo": "Sin los combos de Commander Spellbook (no respondió): "
                                                    "un combo de dos cartas podría subirlo."})
    if not razones:
        razones.append({"bracket": minimo, "motivo": "Sin Game Changers, destrucción masiva de tierras, turnos extra "
                                                    "ni combos de dos cartas."})
    por_intencion = [n for n, r in sorted(reglas.items()) if r.por_intencion]
    nota = None
    if por_intencion:
        nombres = " y ".join(f"el {n} ({reglas[n].nombre})" for n in por_intencion)
        nota = f"{nombres[0].upper()}{nombres[1:]} dependen de la intención del mazo, que la lista no dice."
        if all(cumple[min(reglas)].values()) and minimo != min(reglas):
            nota += f" La lista también cumple las reglas del {min(reglas)}."
    return {
        "bracket": minimo,
        "nombre": reglas[minimo].nombre,
        "version": version,
        "combos_revisados": revisados,
        "razones": razones,
        "nota": nota,
        "game_changers": gcs,
        "consistencia": {str(t): round(p, 3) for t, p in consistencia.items()},
    }


def ficha(nombre: str, cantidad: int, seccion: str, carta: object, etiquetas: Set[str]) -> Ficha:
    """Una ficha desde una carta del catálogo (`CartaOracle` o algo con sus mismos campos)."""
    return Ficha(nombre=nombre, cantidad=cantidad, seccion=seccion, tipo=getattr(carta, "tipo", "") or "",
                 valor_mana=float(getattr(carta, "valor_mana", 0) or 0), coste=getattr(carta, "coste", "") or "",
                 produce=getattr(carta, "produce_mana", "") or "", texto=getattr(carta, "texto", "") or "",
                 game_changer=bool(getattr(carta, "game_changer", False)), etiquetas=set(etiquetas),
                 colores=getattr(carta, "colores", "") or "")


def analizar(fichas: List[Ficha], identidad: str, combos: Optional[List[Combo]],
             consistencia: Optional[Dict[int, float]] = None) -> dict:
    """Todo el análisis propio de un mazo: roles, curva, colores y bracket estimado."""
    return {
        "roles": roles(fichas),
        "tierras": {"cuenta": sum(f.cantidad for f in fichas if f.es_tierra),
                    "rango": f"{OBJETIVO_TIERRAS[0]}–{OBJETIVO_TIERRAS[1]}"},
        "curva": curva(fichas),
        "colores": colores(fichas, identidad),
        "bracket": estimar_bracket(fichas, combos, consistencia=consistencia),
    }


def margen(referencia: float, clave: str = "") -> float:
    """Dentro de referencia ± esto está bien: un cuarto, y nunca menos de 2 cartas. Las tierras,
    ± 3: un cuarto de 35 (± 9) casi nunca salía de "ok"."""
    return 3.0 if clave == "tierras" else max(2.0, referencia * 0.25)


def contra_su_comandante(categorias: Dict[str, List[str]], promedios: Dict[str, float], tierras: int,
                         tierras_promedio: Optional[float], nombres: Dict[str, tuple]) -> List[dict]:
    """Las categorías del mazo (las de Commander Salt) contra el promedio de los mazos del mismo
    comandante en su bracket. `nombres`: `{clave: (categoría de la carta, nombre)}`."""
    filas = []
    referencias = [(clave, categoria, nombre, promedios.get(clave)) for clave, (categoria, nombre) in nombres.items()]
    if tierras_promedio is not None:
        referencias.append(("tierras", None, "Tierras", tierras_promedio))
    for clave, categoria, nombre, referencia in referencias:
        if referencia is None:
            continue
        cartas = categorias.get(categoria, []) if categoria else []
        cuenta = tierras if clave == "tierras" else len(cartas)
        holgura = margen(referencia, clave)
        estado = "bajo" if cuenta < referencia - holgura else "alto" if cuenta > referencia + holgura else "ok"
        filas.append({"clave": clave, "nombre": nombre, "cuenta": cuenta, "objetivo": round(referencia, 1),
                      "rango": f"{max(round(referencia - holgura), 0)}–{round(referencia + holgura)}", "estado": estado,
                      "cartas": sorted(set(cartas))})
    return filas


def plantilla(propio: dict, salt: Optional[dict], estadisticas: Optional[dict], comandante: Optional[str],
              categorias_salt: Dict[str, tuple]) -> dict:
    """Contra qué se comparan los roles, y por qué (idea del usuario: los mazos del mismo
    comandante en el bracket estimado). `estadisticas` es lo de Commander Salt: `None` si no
    respondió, `elegible` falso si tiene pocos mazos de ese comandante en ese bracket."""
    quien = comandante or "este comandante"
    if salt and estadisticas and estadisticas.get("elegible"):
        detalle = (f"{estadisticas['mazos']:,}".replace(",", ".")   # el nombre lleva coma: el separador va aparte
                   + f" mazos de {quien} en bracket {estadisticas['bracket']}")
        filas = contra_su_comandante(salt["categorias"], estadisticas["promedios"], propio["tierras"]["cuenta"],
                                     estadisticas.get("tierras"), categorias_salt)
        return {"fuente": "commander_salt", "detalle": detalle, "filas": filas}
    if salt is None:
        motivo = ""
    elif estadisticas is None:
        motivo = ": Commander Salt no respondió con los mazos del comandante"
    else:
        motivo = f": Commander Salt tiene pocos mazos de {quien} en bracket {estadisticas.get('bracket')}"
    tierras = propio["tierras"]["cuenta"]
    fila_tierras = {"clave": "tierras", "nombre": "Tierras", "cuenta": tierras, "objetivo": None,
                    "rango": propio["tierras"]["rango"],
                    "estado": "bajo" if tierras < OBJETIVO_TIERRAS[0] else "alto" if tierras > OBJETIVO_TIERRAS[1] else "ok",
                    "cartas": []}
    return {"fuente": "command_zone", "detalle": f"plantilla de The Command Zone (2023){motivo}",
            "filas": [*propio["roles"], fila_tierras]}

