"""Qué tan seguido un mazo arma sus combos temprano: la **redundancia** (F4 de
`.claude/rules/coleccion-mazos.md`).

Pedido del usuario (2026-11-15): que un mazo tenga un combo de dos cartas barato no lo hace
bracket 4 si no tiene cómo encontrarlo; uno con muchos tutores sí (atraxa irl frente a
k'rrik irl). Wizards lo dice por turnos: en el bracket 3 se espera jugar al menos seis turnos
antes de ganar o perder, en el 4 al menos cuatro (actualización del 2025-10-21).

Se simulan partidas (Monte Carlo con semilla fija: el mismo mazo da el mismo número) y se
mide en cuántas el mazo tiene **algún** combo armado y lanzable al turno 4 y al 6:

* Mano de 7, en primera posición (sin robar el turno 1) y sin mulligan.
* Una tierra por turno si hay; cada carta de ramp barata (valor de maná 2 o menos) vista un
  turno antes suma un maná.
* Una pieza está si se vio, si es el comandante (siempre disponible) o si un tutor visto la
  puede buscar (un tutor por pieza; qué busca cada uno, por sus etiquetas de Scryfall).
* El combo es lanzable si la pieza más cara cabe en el maná del turno. Los símbolos
  phyrexianos se pagan con vida, y un comandante que paga el negro con vida (K'rrik) baja
  también los {B}.

Es una aproximación declarada: no modela robo extra, el coste de los tutores ni la
interacción del rival. Sirve para comparar mazos y para la razón del bracket, no como verdad.
"""
import random
import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Set

from src.analytics.analisis_mazo import Combo, Ficha

PARTIDAS = 3000
SEMILLA = 20261115
TURNOS = (4, 6)
VALOR_MANA_RAMP_BARATO = 2

# Qué busca cada etiqueta de tutor (`otag:tutor-*`); las de tierras no cuentan para combos.
TUTOR_A_TIPOS: Dict[str, Optional[Set[str]]] = {
    "tutor-card": None,                    # cualquier carta (Demonic, Vampiric)
    "tutor-nonland": None,
    "tutor-permanent": {"Artifact", "Creature", "Enchantment", "Planeswalker", "Battle"},
    "tutor-creature": {"Creature"},
    "tutor-artifact": {"Artifact"},
    "tutor-enchantment": {"Enchantment"},
    "tutor-instant": {"Instant"},
    "tutor-sorcery": {"Sorcery"},
    "tutor-planeswalker": {"Planeswalker"},
}
_PAGA_NEGRO_CON_VIDA = re.compile(r"for each \{B\} in a cost, you may pay 2 life rather than pay that mana", re.I)


@dataclass
class _Carta:
    nombre: str
    tipos: Set[str]
    valor_mana: float
    tierra: bool
    ramp_barato: bool
    busca: Optional[List[Optional[Set[str]]]]   # None si no es tutor; [None] busca cualquiera


def _tipos(tipo: str) -> Set[str]:
    return set(tipo.split("//")[0].split("—")[0].split())


def _coste_efectivo(f: Ficha, paga_negro_con_vida: bool) -> float:
    """El maná que de verdad hay que pagar: un símbolo phyrexiano ({B/P}) siempre se puede
    pagar con vida, y con K'rrik también cada {B}."""
    coste = f.coste.split(" // ")[0]
    con_vida = len(re.findall(r"\{[WUBRG]/P\}", coste))
    if paga_negro_con_vida:
        con_vida += len(re.findall(r"\{B\}", coste))
    return max(f.valor_mana - con_vida, 0)


def _carta(f: Ficha, paga_negro_con_vida: bool) -> _Carta:
    busca = [TUTOR_A_TIPOS[e] for e in f.etiquetas if e in TUTOR_A_TIPOS] or None
    return _Carta(f.nombre, _tipos(f.tipo), _coste_efectivo(f, paga_negro_con_vida), f.es_tierra,
                  not f.es_tierra and "ramp" in f.etiquetas and f.valor_mana <= VALOR_MANA_RAMP_BARATO, busca)


def _puede_buscar(tutor: _Carta, pieza: _Carta) -> bool:
    return any(tipos is None or tipos & pieza.tipos for tipos in tutor.busca or [])


def probabilidades(fichas: List[Ficha], combos: Sequence[Combo], partidas: int = PARTIDAS,
                   semilla: int = SEMILLA) -> Dict[int, float]:
    """`{turno: probabilidad}` de tener algún combo armado y lanzable a ese turno."""
    comandantes = [f for f in fichas if f.seccion == "comandante"]
    paga_con_vida = any(_PAGA_NEGRO_CON_VIDA.search(f.texto or "") for f in comandantes)
    cartas = {f.nombre: _carta(f, paga_con_vida) for f in fichas}
    en_mando = {f.nombre for f in comandantes}
    utiles = [c for c in combos if all(n in cartas for n in c.cartas)]
    if not utiles:
        return {t: 0.0 for t in TURNOS}
    biblioteca = [f.nombre for f in fichas if f.seccion != "comandante" for _ in range(f.cantidad)]
    azar = random.Random(semilla)
    exitos = {t: 0 for t in TURNOS}
    for _ in range(partidas):
        azar.shuffle(biblioteca)
        for turno in TURNOS:
            vistas = biblioteca[:7 + turno - 1]
            tierras = sum(1 for n in vistas if cartas[n].tierra)
            ramp = sum(1 for n in biblioteca[:7 + turno - 2] if cartas[n].ramp_barato)
            mana = min(tierras, turno) + ramp
            vistas_set = set(vistas)
            tutores = [cartas[n] for n in vistas if cartas[n].busca and cartas[n].valor_mana <= mana]
            if any(_armado(c, vistas_set, en_mando, tutores, cartas, mana) for c in utiles):
                exitos[turno] += 1
    return {t: exitos[t] / partidas for t in TURNOS}


def _armado(combo: Combo, vistas: Set[str], en_mando: Set[str], tutores: List[_Carta],
            cartas: Dict[str, _Carta], mana: float) -> bool:
    if max(cartas[n].valor_mana for n in combo.cartas) > mana:
        return False
    libres = list(tutores)
    for nombre in combo.cartas:
        if nombre in vistas or nombre in en_mando:
            continue
        tutor = next((t for t in libres if _puede_buscar(t, cartas[nombre])), None)
        if tutor is None:
            return False
        libres.remove(tutor)
    return True
