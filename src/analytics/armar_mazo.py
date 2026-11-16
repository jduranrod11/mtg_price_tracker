"""F5, segundo modo: **armar un mazo desde cero** para un comandante (`constructor.md`).

Las 99 (un solo comandante por ahora) salen de lo mismo que *mejorar un mazo* (`constructor.py`): el
mismo puntaje sin popularidad (temas, roles, eficiencia, Game Changer), las mismas cuotas por
rol con holgura, el tope de Game Changers y los filtros del bracket objetivo, y el presupuesto
en pesos para lo que no se tiene. EDHREC, como en *mejorar*, solo **asegura candidatas** (las
de mayor synergy entran al grupo) y nunca entra al puntaje. Decisiones de esta primera versión:

* **Tierras primero, fuera del modelo.** Cuántas: el objetivo de la plantilla (36). Las no
  básicas, **solo las que el dueño ya tiene** (comprar tierras queda para después), por cuántos
  colores de la identidad dan (también las que los buscan, como las fetch); hasta una parte del
  total que crece con los colores. El resto, básicas repartidas por los símbolos de maná de los
  hechizos elegidos.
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
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp

from src.analytics.analisis_mazo import (
    COLORES,
    ETIQUETA_TIERRAS_MASIVAS,
    ETIQUETA_TURNO_EXTRA,
    OBJETIVO_TIERRAS,
    PLANTILLA,
    Ficha,
    _colores_que_busca,
    _simbolos,
    simbolos_de_color,
)
from src.analytics.constructor import (
    PESO_BAJO_PROMEDIO,
    PESO_FALTA_ROL,
    PESO_ROL,
    PESO_ROL_INFORMATIVO,
    ROLES_CON_TOPE,
    Candidata,
    Tasador,
    _nombre_tema,
    _temas_salida,
    preseleccionar,
    puntaje,
    roles_de,
    temas_del_mazo,
)

BASICAS = {"W": "Plains", "U": "Island", "B": "Swamp", "R": "Mountain", "G": "Forest", "C": "Wastes"}
TAMANO = 100
# La parte de las tierras que pueden ser no básicas, según los colores de la identidad: con uno,
# las básicas hacen casi todo; con cuatro o cinco, las que dan varios colores son las que valen.
PARTE_NO_BASICAS = {0: 0.5, 1: 0.4, 2: 0.6, 3: 0.75, 4: 0.8, 5: 0.85}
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


def colores_que_da(tierra: Ficha, identidad: str) -> Set[str]:
    """Los colores de la identidad que da una tierra: los que produce y los que busca."""
    produce = {c for c in (tierra.produce or "").split(",") if c in COLORES}
    return (produce | _colores_que_busca(tierra.texto, identidad)) & set(identidad)


def elegir_tierras(tierras: List[Candidata], identidad: str, total: int,
                   tope_gc: Optional[int]) -> Tuple[List[Ficha], List[str]]:
    """Las no básicas que el dueño tiene, las que más colores dan primero y, a igual color, las
    que además tienen un rol (Cabal Coffers, Bojuka Bog), hasta la parte que admiten los
    colores. Devuelve también los Game Changers que dejó fuera por el tope.

    EDHREC no entra acá: las tierras no pasan por el puntaje, así que la popularidad elegiría
    sola (lo encontró `revisor-reglas`; decisión del usuario en `coleccion-mazos.md`)."""
    utiles = []
    for c in tierras:
        if not c.propia:
            continue
        da = colores_que_da(c.ficha, identidad)
        if da or roles_de(c.ficha):
            utiles.append((-len(da), not roles_de(c.ficha), c.ficha.nombre, c.ficha))
    cupo = math.floor(total * PARTE_NO_BASICAS[min(len(identidad), 5)])
    elegidas, fuera = [], []
    gc = 0
    for _, _, nombre, f in sorted(utiles):
        if len(elegidas) >= cupo:
            break
        if f.game_changer:
            if tope_gc is not None and gc >= tope_gc:
                fuera.append(nombre)
                continue
            gc += 1
        elegidas.append(f)
    return elegidas, fuera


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


def _resolver(elegibles: List[Candidata], pesos: Dict[str, float], r: RestriccionesArmado, n: int,
              cupo_gc: Optional[int], con_curva: bool, ya: Optional[Dict[str, int]] = None) -> Optional[List[int]]:
    """El modelo de los hechizos: n de las elegibles, con roles, presupuesto, Game Changers y,
    si se pide, la curva. Devuelve los índices elegidos o None si no hay solución."""
    roles = list(r.pisos)
    nc, nr = len(elegibles), len(roles)
    puntajes = [puntaje(c.ficha, pesos, MAX_TEMAS) for c in elegibles]
    plantilla = {rol.clave for rol in PLANTILLA}

    def sin_roles(p: float, rs: Set[str]) -> float:
        # Lo que vale la carta además de sus roles: los roles los cuentan las holguras.
        de_plantilla = len(rs & plantilla)
        return p - PESO_ROL * min(de_plantilla, ROLES_CON_TOPE) - PESO_ROL_INFORMATIVO * (len(rs) - de_plantilla)
    escala = max(r.presupuesto_clp or 0, 1.0)
    costo = np.zeros(nc + 2 * nr)
    costo[:nc] = [-(sin_roles(p, rs) + (0.25 if c.propia else 0) - (0 if c.propia else 0.1 * (c.precio_clp or 0) / escala)
                    + (100.0 if c.ficha.nombre in r.fijas else 0.0))
                  for (p, _, rs), c in zip(puntajes, elegibles)]
    costo[nc:nc + nr] = PESO_FALTA_ROL
    costo[nc + nr:] = PESO_BAJO_PROMEDIO
    filas, bajo, alto = [], [], []

    def fila(coef: List[float], holgura: Optional[np.ndarray], lb: float, ub: float) -> None:
        filas.append(np.concatenate([coef, holgura if holgura is not None else np.zeros(2 * nr)]))
        bajo.append(lb)
        alto.append(ub)

    fila([1.0] * nc, None, n, n)
    for i, rol in enumerate(roles):
        coef = [1.0 if rol in rs else 0.0 for (_, _, rs) in puntajes]
        h = np.zeros(2 * nr)
        h[i] = 1
        fila(coef, h, r.pisos[rol] - (ya or {}).get(rol, 0), np.inf)
        h = np.zeros(2 * nr)
        h[nr + i] = 1
        fila(coef, h, r.promedios.get(rol, r.pisos[rol]) - (ya or {}).get(rol, 0), np.inf)
    if r.presupuesto_clp is not None:
        fila([0.0 if c.propia else (c.precio_clp or 0.0) for c in elegibles], None, 0, r.presupuesto_clp)
    if cupo_gc is not None:
        fila([1.0 if c.ficha.game_changer else 0.0 for c in elegibles], None, 0, cupo_gc)
    if con_curva:
        fila([1.0 if c.ficha.valor_mana <= CURVA_BAJA[0] else 0.0 for c in elegibles], None,
             math.ceil(n * CURVA_BAJA[1]), np.inf)
        fila([1.0 if c.ficha.valor_mana >= CURVA_ALTA[0] else 0.0 for c in elegibles], None,
             0, math.floor(n * CURVA_ALTA[1]))
    resultado = milp(costo, integrality=np.concatenate([np.ones(nc), np.zeros(2 * nr)]),
                     bounds=Bounds(np.zeros(nc + 2 * nr), np.concatenate([np.ones(nc), np.full(2 * nr, np.inf)])),
                     constraints=LinearConstraint(np.array(filas), np.array(bajo), np.array(alto)))
    if not resultado.success:
        return None
    x = np.round(resultado.x[:nc]).astype(int)
    return [i for i, v in enumerate(x) if v == 1]


def armar(comandantes: List[Ficha], identidad: str, candidatas: List[Candidata], tierras: List[Candidata],
          r: RestriccionesArmado, tasar: Optional[Tasador] = None, excluidas: Optional[Set[str]] = None,
          aseguradas: Optional[Set[str]] = None) -> dict:
    """Un mazo de 100 para estos comandantes. `candidatas` son los hechizos legales en la
    identidad y `tierras` las tierras; `tasar` como en `mejorar`."""
    excluidas = excluidas or set()
    no_basicas, gc_fuera = elegir_tierras([t for t in tierras if t.ficha.nombre not in excluidas], identidad, r.tierras,
                                          r.tope_game_changers)
    gc_tierras = sum(1 for f in no_basicas if f.game_changer)
    cupo_gc = None if r.tope_game_changers is None else max(r.tope_game_changers - gc_tierras, 0)
    n = TAMANO - len(comandantes) - r.tierras
    nombres_comandantes = {c.nombre for c in comandantes}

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
    fijas, fijas_fuera = set(), []
    for pedida in sorted(r.fijas):
        c = por_nombre.get(pedida.strip().lower())
        if c is None:
            fijas_fuera.append({"nombre": pedida, "motivo": "no es un hechizo legal en estos colores (las tierras se eligen aparte)"})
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
    precios: Dict[str, dict] = {}
    pesos = temas_del_mazo(comandantes, comandantes)
    elegidas: List[Candidata] = []
    sin_curva = False
    deficit = set(r.pisos)  # un mazo vacío no tiene nada: todos los roles faltan
    grupo = preseleccionar(admitidas, pesos, deficit, maximo=max(300, 3 * n),
                           aseguradas=(aseguradas or set()) | r.fijas, max_temas=MAX_TEMAS)
    if tasar is not None:
        faltan = [c.ficha.nombre for c in grupo if not c.propia and c.ficha.nombre not in precios]
        if faltan:
            precios.update(tasar(faltan))
        for c in grupo:
            dato = precios.get(c.ficha.nombre) or {}
            if not c.propia and dato.get("precio_clp") is not None:
                c.precio_clp, c.origen_precio, c.tienda = dato["precio_clp"], dato.get("origen_precio", "local"), dato.get("tienda")
    grupo = [c for c in grupo if c.propia or c.precio_clp is not None]
    # Lo que ya aportan las tierras elegidas a cada rol (Cabal Coffers es ramp): no se pide de nuevo.
    ya = {rol: sum(1 for f in no_basicas if rol in roles_de(f)) for rol in r.pisos}
    indices = _resolver(grupo, pesos, r, n, cupo_gc, con_curva=True, ya=ya)
    if indices is None:
        indices = _resolver(grupo, pesos, r, n, cupo_gc, con_curva=False, ya=ya)
        sin_curva = indices is not None
    if indices is None:
        return {"ok": False, "temas": _temas_salida(pesos),
                "motivo": "No hay un mazo que cumpla todo con estas cartas: falta presupuesto o cartas en la colección "
                          "para llegar a 100 con los topes del bracket."}
    elegidas = [grupo[i] for i in indices]
    # Una pedida admitida que igual no entró (el +100 es preferencia, no obligación): se dice.
    elegidas_nombres = {c.ficha.nombre for c in elegidas}
    fijas_fuera += [{"nombre": n_, "motivo": "no cupo con los topes del bracket o el presupuesto"}
                    for n_ in sorted(r.fijas - elegidas_nombres)]

    hechizos = [c.ficha for c in elegidas]
    reparto = basicas(hechizos, identidad, r.tierras - len(no_basicas))
    roles = {rol: sum(1 for f in hechizos + no_basicas if rol in roles_de(f)) for rol in r.pisos}
    curva = [0] * 8
    for f in hechizos:
        curva[min(int(f.valor_mana), 7)] += 1
    lista_hechizos = []
    for c in sorted(elegidas, key=lambda c: (c.ficha.valor_mana, c.ficha.nombre)):
        p, temas, rs = puntaje(c.ficha, pesos, MAX_TEMAS)
        motivos = []
        if temas:
            motivos.append("sinergia: " + ", ".join(_nombre_tema(t) for t in temas))
        if rs:
            motivos.append("rol: " + ", ".join(sorted(rs)))
        if c.ficha.nombre in r.fijas:
            motivos.append("la pediste")
        lista_hechizos.append({
            "nombre": c.ficha.nombre, "valor_mana": c.ficha.valor_mana, "tipo": c.ficha.tipo.split("—")[0].strip(),
            "pips": simbolos_de_color(c.ficha.coste), "colores": "".join(x for x in COLORES if x in c.ficha.colores),
            "puntaje": p, "roles": sorted(rs), "motivo": "; ".join(motivos) or "eficiencia",
            "propia": c.propia, "precio_clp": None if c.propia else c.precio_clp, "origen_precio": c.origen_precio,
            "tienda": c.tienda, "game_changer": c.ficha.game_changer,
        })
    def da(f: Ficha) -> str:
        return "".join(c for c in COLORES if c in colores_que_da(f, identidad))

    # `da`: los colores que da cada tierra (las básicas, el suyo; Wastes, ninguno): la vista las
    # agrupa por eso.
    lista_tierras = ([{"nombre": f.nombre, "cantidad": 1, "propia": True, "basica": False, "da": da(f),
                       "motivo": f"da {da(f)}" if da(f) else "utilidad"} for f in no_basicas]
                     + [{"nombre": nombre, "cantidad": q, "propia": True, "basica": True,
                         "da": next((c for c, b in BASICAS.items() if b == nombre and c != "C"), ""), "motivo": "básica"}
                        for nombre, q in reparto.items()])
    texto = "\n".join(["Commander"] + [f"1 {c.nombre}" for c in comandantes] + ["", "Deck"]
                      + [f"1 {h['nombre']}" for h in lista_hechizos]
                      + [f"{t['cantidad']} {t['nombre']}" for t in lista_tierras])
    return {
        "ok": True,
        "temas": _temas_salida(pesos),
        "comandantes": [c.nombre for c in comandantes],
        "hechizos": lista_hechizos,
        "tierras": lista_tierras,
        "cartas": len(comandantes) + len(lista_hechizos) + sum(t["cantidad"] for t in lista_tierras),
        # Suma de unitarios; la ruta lo reemplaza por el costo de los pedidos reales (Reglas #7).
        "costo_clp": round(sum(h["precio_clp"] or 0 for h in lista_hechizos if not h["propia"])),
        "roles": [{"rol": rol, "piso": round(r.pisos[rol], 1), "promedio": round(r.promedios.get(rol, r.pisos[rol]), 1),
                   "cuenta": roles[rol]} for rol in r.pisos],
        "curva": curva,
        # Con el valor de maná real (no el casillero: lo de 7+ no es 7), como `analisis_mazo.curva`.
        "curva_promedio": round(sum(f.valor_mana for f in hechizos) / len(hechizos), 2) if hechizos else 0.0,
        "sin_curva": sin_curva,
        "game_changers_fuera": gc_fuera,
        "fijas_fuera": fijas_fuera,
        "candidatas": len(admitidas),
        "texto": texto,
    }
