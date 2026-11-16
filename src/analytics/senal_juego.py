"""La señal de juego del constructor: qué tanto se juega una carta con ese comandante en ese bracket.

**Decisión del usuario (2026-11-16)**, después de la investigación de `reports/` ("Construcción
de mazos Commander por bracket"): el texto de una carta no ve su poder (Karn, Oko, el maná
rápido), y para evaluar bien los brackets 4 y 5 ("y hasta quizás 3") hace falta una señal de
datos de juego, aunque sea popularidad. Para el bracket 5 la fuente es **EDHTop16** (resultados
de torneos); para el 3 y el 4, la página de su bracket en **EDHREC**. En los brackets 1 y 2 no
hay señal: ahí sigue mandando el texto, como antes.

* **Peso por bracket** (`PESO_JUEGO`): una carta que juega el 100 % de los mazos suma 8 en el
  bracket 5, 6 en el 4 y 3 en el 3. Para comparar: un Game Changer suma 3, cada tema del
  comandante 1,5 y cada rol 1. En el 5 la señal manda; en el 3 acompaña al texto.
* **Pocos datos valen menos** (`confianza`): la tasa se multiplica por n / (n + 10), con n los
  mazos o las entradas de la fuente. Chandler en el 4 tiene 8 mazos en EDHREC: su señal vale
  menos de la mitad que la de un comandante con cientos (el promedio bayesiano de 17lands).
* **Un comandante que no se juega en cEDH** (no está en EDHTop16) toma, en el bracket 5, lo que
  juegan los comandantes de cEDH de sus colores (hasta 3, ponderados por sus entradas), y se le
  avisa al usuario: el mazo sale al máximo, pero no se espera que compita en un torneo.
* EDHTop16 no lista tierras: las tierras del bracket 5 salen de EDHREC; para un comandante sin
  cEDH, de las páginas cEDH de EDHREC de esos mismos comandantes de referencia
  (`tierras_de_referencia`: Chandler perdía Urza's Saga con solo sus 8 mazos optimizados).
"""
from typing import Dict, List, Optional, Set

PESO_JUEGO = {3: 3.0, 4: 6.0, 5: 8.0}
CONFIANZA = 10          # mazos o entradas que hacen que la tasa valga la mitad
TASA_MINIMA = 0.05      # bajo esto no es señal: es ruido de unos pocos mazos
MAX_REFERENCIAS = 3     # comandantes de cEDH de sus colores que se promedian (cada uno, dos páginas)


def confianza(n: int) -> float:
    return n / (n + CONFIANZA) if n > 0 else 0.0


def de_carta(valores: Dict[str, float], nombre: str) -> float:
    """El valor de una carta, por su nombre o por su primera cara (las de dos caras)."""
    return valores.get(nombre) or valores.get(nombre.split(" // ")[0]) or 0.0


def referencias_de_colores(comandantes: List[tuple], identidad: str, propio: str) -> List[str]:
    """Los comandantes de cEDH (los más jugados primero) cuya identidad cabe en la del mazo."""
    return [nombre for nombre, colores in comandantes
            if nombre != propio and set(colores) <= set(identidad)][:MAX_REFERENCIAS]


def senal(bracket: int, comandante: str, edhrec: Optional[dict], staples: Optional[dict],
          referencias: Optional[List[dict]] = None, tierras_de_referencia: Optional[List[dict]] = None,
          tierras: Optional[Set[str]] = None) -> Optional[dict]:
    """{"valores": {carta: puntos}, "tasas": {carta: tasa ajustada}, "fuente", "aviso"} o None
    (brackets 1 y 2). `edhrec` es el resumen de su página (`src/edhrec.py`), `staples` lo de
    EDHTop16 para el comandante y `referencias` lo de los comandantes de cEDH de sus colores
    (solo se usan en el bracket 5 si el comandante no tiene staples propios)."""
    if bracket not in PESO_JUEGO:
        return None
    tasas: Dict[str, float] = {}
    fuentes: List[str] = []
    aviso = None

    def sumar(cartas: Dict[str, float], factor: float) -> None:
        for nombre, tasa in cartas.items():
            if tasa is not None:
                tasas[nombre] = max(tasas.get(nombre, 0.0), round(tasa * factor, 4))

    if edhrec and edhrec.get("cartas"):
        sumar({n: d.get("inclusion") for n, d in edhrec["cartas"].items()}, confianza(edhrec.get("mazos", 0)))
        pagina = {1: "exhibition", 2: "core", 3: "upgraded", 4: "optimized", 5: "cedh"}.get(edhrec.get("bracket") or 0, "general")
        fuentes.append(f"EDHREC: {edhrec.get('mazos', 0)} mazos de {comandante} ({pagina})")
    if bracket == 5:
        if staples and staples.get("cartas"):
            sumar(staples["cartas"], confianza(staples.get("entradas", 0)))
            fuentes.append(f"EDHTop16: {staples.get('entradas', 0)} entradas de torneo en el último año")
        elif staples is None or referencias is None:
            # Sin respuesta de EDHTop16 (o de su portada) no se sabe si se juega en cEDH: no se
            # dice que no (lo encontró `revisor-reglas`: Magda salía con ese aviso sin red).
            aviso = f"EDHTop16 no respondió: la señal del bracket 5 sale solo de EDHREC esta vez."
        else:
            validas = [r for r in (referencias or []) if r and r.get("cartas")]
            if validas:
                entradas = sum(r.get("entradas", 0) for r in validas) or len(validas)
                promedio: Dict[str, float] = {}
                for r in validas:
                    peso = (r.get("entradas", 0) or 1) / entradas
                    for nombre, tasa in r["cartas"].items():
                        promedio[nombre] = promedio.get(nombre, 0.0) + tasa * peso
                sumar(promedio, confianza(entradas))
                for pagina in tierras_de_referencia or []:
                    if pagina and pagina.get("cartas"):
                        sumar({n: d.get("inclusion") for n, d in pagina["cartas"].items() if n in (tierras or set())},
                              confianza(pagina.get("mazos", 0)))
                nombres = ", ".join(r["comandante"] for r in validas)
                fuentes.append(f"EDHTop16: lo que juegan {nombres} en cEDH")
                aviso = (f"{comandante} no se juega en torneos de cEDH (EDHTop16). El mazo se arma al máximo con lo "
                         f"que juegan los comandantes de cEDH de sus colores ({nombres}), pero no se espera que "
                         f"compita en un torneo.")
            else:
                aviso = f"{comandante} no se juega en torneos de cEDH y no hay datos de cEDH para sus colores."
    if not tasas:
        return {"valores": {}, "tasas": {}, "fuente": None, "aviso": aviso or f"Sin datos de juego para {comandante}."}
    tasas = {n: t for n, t in tasas.items() if t >= TASA_MINIMA}
    return {"valores": {n: round(PESO_JUEGO[bracket] * t, 3) for n, t in tasas.items()}, "tasas": tasas,
            "fuente": "; ".join(fuentes), "aviso": aviso}
