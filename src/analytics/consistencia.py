"""Qué tan seguido un mazo arma sus combos temprano: la **redundancia**
(`.claude/rules/analisis-mazos.md`).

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

from src.analytics.analisis_mazo import PLANTILLA, Combo, Ficha
from src.analytics.brackets import TURNO_RAPIDO, TURNO_TEMPRANO

PARTIDAS = 3000
SEMILLA = 20261115
# Los turnos que se miden salen de los datos de los brackets: si cambian, la simulación los sigue.
TURNOS = tuple(sorted({TURNO_RAPIDO, TURNO_TEMPRANO}))
VALOR_MANA_RAMP_BARATO = 2
# El ramp es el del rol de la plantilla (sin rituales ni combat-ramp): maná que se queda.
ETIQUETAS_RAMP = set(next(r.etiquetas for r in PLANTILLA if r.clave == "ramp"))

# Qué busca cada etiqueta de tutor (`otag:tutor-*`). Las etiquetas llegan con sus ancestros:
# un tutor de equipos (`tutor-artifact-equipment`) hereda `tutor-artifact`, y Stoneforge no
# busca cualquier artefacto. Por eso cuenta solo la etiqueta más específica: si la carta trae
# una hija (`tutor-artifact-*`), la madre no vale. Las de tierras no cuentan para combos.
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
# Un tutor que deja la carta en el cementerio o en el exilio (Entomb, Buried Alive) no la pone
# a mano para el combo: cuenta solo si va a la mano, arriba de la biblioteca o al campo.
DESTINOS_UTILES = {"tutor-to-hand", "tutor-to-top", "tutor-to-battlefield"}
_PAGA_NEGRO_CON_VIDA = re.compile(r"for each \{B\} in a cost, you may pay 2 life rather than pay that mana", re.I)


@dataclass
class _Carta:
    nombre: str
    tipos: Set[str]
    valor_mana: float          # lo que cuesta, con los phyrexianos pagados con vida
    valor_mana_krrik: float    # y con K'rrik en juego (cada {B} también con vida)
    tierra: bool
    ramp_barato: bool
    busca: Optional[List[Optional[Set[str]]]]   # None si no es tutor; [None] busca cualquiera


def _tipos(tipo: str) -> Set[str]:
    return set(tipo.split("//")[0].split("—")[0].split())


def _coste_efectivo(f: Ficha, paga_negro_con_vida: bool) -> float:
    """El maná que de verdad hay que pagar: un símbolo phyrexiano ({B/P}, también el híbrido
    {G/U/P}) siempre se puede pagar con vida, y con K'rrik en juego también cada {B}."""
    coste = f.coste.split(" // ")[0]
    con_vida = len(re.findall(r"\{[^}]*/P\}", coste))
    if paga_negro_con_vida:
        con_vida += len(re.findall(r"\{B\}", coste))
    return max(f.valor_mana - con_vida, 0)


def _busca(f: Ficha) -> Optional[List[Optional[Set[str]]]]:
    if not f.etiquetas & DESTINOS_UTILES:
        return None
    busca = [tipos for etiqueta, tipos in TUTOR_A_TIPOS.items()
             if etiqueta in f.etiquetas and not any(e.startswith(etiqueta + "-") for e in f.etiquetas)]
    return busca or None


def _carta(f: Ficha) -> _Carta:
    return _Carta(f.nombre, _tipos(f.tipo), _coste_efectivo(f, False), _coste_efectivo(f, True), f.es_tierra,
                  not f.es_tierra and bool(f.etiquetas & ETIQUETAS_RAMP) and f.valor_mana <= VALOR_MANA_RAMP_BARATO,
                  _busca(f))


def _puede_buscar(tutor: _Carta, pieza: _Carta) -> bool:
    return any(tipos is None or tipos & pieza.tipos for tipos in tutor.busca or [])


def _mana(biblioteca: List[str], cartas: Dict[str, _Carta], turno: int) -> int:
    vistas = biblioteca[:7 + turno - 1]
    tierras = sum(1 for n in vistas if cartas[n].tierra)
    ramp = sum(1 for n in biblioteca[:7 + turno - 2] if cartas[n].ramp_barato)
    return min(tierras, turno) + ramp


def probabilidades(fichas: List[Ficha], combos: Sequence[Combo], sin_ficha: int = 0, partidas: int = PARTIDAS,
                   semilla: int = SEMILLA) -> Dict[int, float]:
    """`{turno: probabilidad}` de tener algún combo armado y lanzable a ese turno.

    `sin_ficha`: cartas del mazo que no están en el catálogo; ocupan su lugar en la
    biblioteca como cartas en blanco (si no, la biblioteca se achicaba y la cifra subía).
    """
    comandantes = [f for f in fichas if f.seccion == "comandante"]
    krrik = next((f for f in comandantes if _PAGA_NEGRO_CON_VIDA.search(f.texto or "")), None)
    cartas = {f.nombre: _carta(f) for f in fichas}
    cartas[""] = _Carta("", set(), 0, 0, False, False, None)
    en_mando = {f.nombre for f in comandantes}
    utiles = [c for c in combos if all(n in cartas for n in c.cartas)]
    if not utiles:
        return {t: 0.0 for t in TURNOS}
    biblioteca = [f.nombre for f in fichas if f.seccion != "comandante" for _ in range(f.cantidad)] + [""] * sin_ficha
    azar = random.Random(semilla)
    exitos = {t: 0 for t in TURNOS}
    for _ in range(partidas):
        azar.shuffle(biblioteca)
        for turno in TURNOS:
            mana = _mana(biblioteca, cartas, turno)
            # K'rrik paga el negro con vida solo si ya está en juego: lanzado un turno antes.
            con_krrik = krrik is not None and cartas[krrik.nombre].valor_mana <= _mana(biblioteca, cartas, turno - 1)
            vistas = set(biblioteca[:7 + turno - 1])
            tutores = [cartas[n] for n in biblioteca[:7 + turno - 1] if cartas[n].busca and cartas[n].valor_mana <= mana]
            if any(_armado(c, vistas, en_mando, tutores, cartas, mana, con_krrik) for c in utiles):
                exitos[turno] += 1
    return {t: exitos[t] / partidas for t in TURNOS}


def _asignar(piezas: List[_Carta], tutores: List[_Carta]) -> bool:
    """¿Hay un tutor distinto para cada pieza? Emparejamiento exacto (son 2 o 3 piezas): el
    reparto codicioso daba falsos negativos según el orden en que salieron los tutores."""
    if not piezas:
        return True
    pieza, resto = piezas[0], piezas[1:]
    return any(_puede_buscar(t, pieza) and _asignar(resto, tutores[:i] + tutores[i + 1:]) for i, t in enumerate(tutores))


def _armado(combo: Combo, vistas: Set[str], en_mando: Set[str], tutores: List[_Carta],
            cartas: Dict[str, _Carta], mana: float, con_krrik: bool) -> bool:
    coste = (lambda c: c.valor_mana_krrik) if con_krrik else (lambda c: c.valor_mana)
    if max(coste(cartas[n]) for n in combo.cartas) > mana:
        return False
    faltan = [cartas[n] for n in combo.cartas if n not in vistas and n not in en_mando]
    return _asignar(faltan, tutores)
