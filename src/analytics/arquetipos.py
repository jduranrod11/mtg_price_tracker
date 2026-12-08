"""Arquetipos y tribus del comandante: la forma del mazo que saca su potencial (`constructor.md`).

Pedido del usuario (2026-11-17): "no se trata de armar un mazo generalmente bueno, sino maximizar
las capacidades y colores del comandante". Comparado con sus listas de Ekthi y Tsagan, el
constructor reservaba cuotas genéricas (10 de ramp, 12-15 de robo, 9 de removal) que sus mazos
no juegan (Ekthi: 4 de ramp y 12 de protección; Tsagan aggro: 0 de ramp y 34 criaturas).

* **El arquetipo** sale de EDHREC: con qué temas etiquetan los mazos de ese comandante (Ekthi:
  equipos 366, fichas 159, pirexianos 81, voltron 40...). Por defecto el de más mazos; el usuario
  puede elegir otro (decisión del 2026-11-17).
* **La plantilla** es el mazo promedio de ese comandante en ese arquetipo, contado con las
  etiquetas del proyecto (`plantilla`): roles (protección incluida), tipos de carta, tierras y
  densidad de la tribu. `cuotas` lo convierte en pisos, promedios y techos para el modelo. En los
  brackets 1-2 solo define las cuotas: el puntaje sigue sin popularidad (decisión del usuario).
* **Una tribu** es un arquetipo cuyo nombre en singular es el subtipo de al menos un cuarto de
  las criaturas del mazo promedio (`tribu_de`): "phyrexians" → Phyrexian. Se mide con los datos,
  no con una lista de tribus.
"""
from typing import Dict, List, Optional, Set, Tuple

from src.analytics.analisis_mazo import Ficha
from src.analytics.constructor import _subtipos, es_changeling, roles_de
from src.nombres import por_nombre

ROLES_DEL_ARQUETIPO = ("ramp", "robo", "removal", "barridas", "proteccion", "tutores")
# Los tipos que pueden definir la forma de un arquetipo ("tipo:Creature" en las cuotas del modelo).
TIPOS = ("Creature", "Artifact", "Enchantment", "Instant", "Sorcery", "Planeswalker")
MINIMO_TIPO = 8          # un tipo con menos cartas en el promedio no define el arquetipo
PARTE_TRIBU = 0.25       # de las criaturas del promedio, para que un arquetipo sea una tribu
HOLGURA_ROL = 0.3        # el piso de un rol queda a este tanto bajo su promedio (al menos 2 cartas)
HOLGURA_TIPO = (0.8, 1.2, 1.4)   # piso, techo blando y techo duro de un tipo, × su promedio
PARTE_PISO_TRIBU = 0.7           # el piso de la tribu, × las de la tribu del promedio
TIERRAS_ARQUETIPO = (27, 38)     # la cantidad de tierras del promedio, dentro de este rango


def tipos_de(f: Ficha) -> Set[str]:
    """Los tipos de la cara de adelante."""
    return {t for t in TIPOS if t in (f.tipo or "").split("//")[0].split("—")[0]}


def es_de_tribu(f: Ficha, tribu: str) -> bool:
    return tribu in _subtipos(f.tipo) or es_changeling(f)


def _formas(slug: str) -> Set[str]:
    s = slug.lower().replace("-", " ").strip()
    formas = {s}
    if s.endswith("ves"):
        formas.add(s[:-3] + "f")          # elves → elf, dwarves → dwarf
    if s.endswith("es"):
        formas.add(s[:-2])                # foxes → fox
    if s.endswith("s"):
        formas.add(s[:-1])                # phyrexians → phyrexian
    if s.endswith("ies"):
        formas.add(s[:-3] + "y")          # fairies → fairy
    return formas


def tribu_de(slug: Optional[str], fichas: List[Ficha]) -> Optional[str]:
    """El subtipo de criatura que nombra el arquetipo, si es una tribu del mazo promedio."""
    if not slug:
        return None
    criaturas = [f for f in fichas if "Creature" in tipos_de(f)]
    if not criaturas:
        return None
    formas = _formas(slug)
    cuentas: Dict[str, int] = {}
    for f in criaturas:
        for subtipo in _subtipos(f.tipo):
            if subtipo.lower() in formas:
                cuentas[subtipo] = cuentas.get(subtipo, 0) + f.cantidad
    if not cuentas:
        return None
    subtipo, n = max(cuentas.items(), key=lambda kv: kv[1])
    n += sum(f.cantidad for f in criaturas if es_changeling(f) and subtipo not in _subtipos(f.tipo))
    return subtipo if n / sum(f.cantidad for f in criaturas) >= PARTE_TRIBU else None


def plantilla(fichas: List[Ficha], tribu: Optional[str] = None) -> dict:
    """Lo que lleva el mazo promedio, contado con las etiquetas del proyecto (sin comandante)."""
    jugables = [f for f in fichas if f.seccion != "comandante"]
    hechizos = [f for f in jugables if not f.es_tierra]
    tierras = [f for f in jugables if f.es_tierra]
    roles = {r: sum(f.cantidad for f in hechizos if r in roles_de(f)) for r in ROLES_DEL_ARQUETIPO}
    tipos = {t: sum(f.cantidad for f in jugables if t in tipos_de(f)) for t in TIPOS}
    total_hechizos = sum(f.cantidad for f in hechizos) or 1
    return {
        "roles": roles, "tipos": tipos,
        "tierras": sum(f.cantidad for f in tierras),
        "mv_medio": round(sum(f.valor_mana * f.cantidad for f in hechizos) / total_hechizos, 2),
        "tribu": tribu, "de_tribu": sum(f.cantidad for f in hechizos if tribu and es_de_tribu(f, tribu)),
    }


def cuotas(p: dict, techos_bracket: Dict[str, Tuple[float, float]]
           ) -> Tuple[Dict[str, float], Dict[str, float], Dict[str, Tuple[float, float]]]:
    """(pisos, promedios, techos) del arquetipo. Los roles: el promedio es lo del mazo promedio
    (sin pasar el techo blando del bracket), el piso queda un 30 % más abajo y los techos, a
    +3 / ×1,3 y +6 / ×1,6 (sin pasar los del bracket). Los tipos que
    definen la forma (8+ cartas): piso al 80 % y techos al 120 % y 140 %. La tribu: piso al 70 %."""
    pisos: Dict[str, float] = {}
    promedios: Dict[str, float] = {}
    techos: Dict[str, Tuple[float, float]] = {}
    for rol, n in p["roles"].items():
        blando_b, duro_b = techos_bracket.get(rol, (float("inf"), float("inf")))
        promedio = float(min(n, blando_b))
        promedios[rol] = promedio
        pisos[rol] = float(max(0, round(promedio - max(2, HOLGURA_ROL * promedio))))
        # Y un techo propio, sin pasar el del bracket: con solo el del bracket (20 de robo en el 3),
        # Tsagan aggro salía con 19 de robo cuando su mazo promedio lleva 7 (medido el 2026-11-17).
        techos[rol] = (float(min(blando_b, max(promedio + 3, round(1.3 * promedio)))),
                       float(min(duro_b, max(promedio + 6, round(1.6 * promedio)))))
    for tipo, n in p["tipos"].items():
        if n >= MINIMO_TIPO:
            clave = f"tipo:{tipo}"
            pisos[clave], promedios[clave] = float(round(HOLGURA_TIPO[0] * n)), float(n)
            techos[clave] = (float(round(HOLGURA_TIPO[1] * n) + 1), float(round(HOLGURA_TIPO[2] * n) + 2))
    if p.get("tribu") and p.get("de_tribu"):
        clave = f"tribu:{p['tribu']}"
        pisos[clave], promedios[clave] = float(round(PARTE_PISO_TRIBU * p["de_tribu"])), float(p["de_tribu"])
    return pisos, promedios, techos


def tierras_de(p: dict) -> int:
    return int(min(max(p["tierras"], TIERRAS_ARQUETIPO[0]), TIERRAS_ARQUETIPO[1]))


def mas_parecido(candidatos: List[str], mazo: Set[str], paginas: Dict[str, Optional[dict]]) -> Optional[str]:
    """Al mejorar, el arquetipo que más se parece al mazo: la suma de la inclusión de sus cartas en
    la página del comandante en cada arquetipo (EDHREC). Medido el 2026-11-17: con el de más mazos
    atraxa irl se mejoraba como "infect"; así sale "planeswalkers". Sin páginas, None."""
    def parecido(slug: str) -> float:
        cartas = (paginas.get(slug) or {}).get("cartas") or {}
        return sum((por_nombre(cartas, n) or {}).get("inclusion") or 0.0 for n in mazo)
    con_pagina = [s for s in candidatos if (paginas.get(s) or {}).get("cartas")]
    return max(con_pagina, key=lambda s: (parecido(s), -candidatos.index(s))) if con_pagina else None
