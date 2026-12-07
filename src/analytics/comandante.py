"""¿Puede esta carta (o esta pareja) ser el comandante de este mazo? (2026-12-07)

Pedido del usuario al ver el mazo que Matías pegó sin la línea «Commander»: poder cambiar el
comandante de un mazo ya cargado (para arreglarlo o para probar otra carta) **con cuidado**: un
comandante ilegal se permite solo si el usuario lo acepta, y siempre se dice por qué.

Puro: recibe las cartas del catálogo (o None si no está) y devuelve avisos. Cada aviso es
`{"codigo", "gravedad", "mensaje", "cartas"}`; `gravedad` es "error" (el comandante no es
legal) o "aviso" (el mazo no calza con él: identidad, tamaño).
"""
import re
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

from src.db.catalogo import LAYOUTS_NO_CARTA
from src.db.modelos_catalogo import CartaOracle

TAMANO_MAZO = 100
MAXIMO_COMANDANTES = 2
# Cuántos nombres se listan en un aviso de identidad antes de resumir: el mensaje se lee en un celular.
MAXIMO_NOMBRES = 12


# Las habilidades de compañero, como las escribe el texto de la carta. **No sirven las palabras
# clave**: Scryfall guarda todas las variantes como "Partner" a secas («Partner—Survivors»,
# «Partner—Friends forever»...), y con eso Ellie (Survivors) pasaba con Thrasios (Partner) sin
# aviso (lo encontró `revisor-reglas`, 2026-12-07). Medido ese día en el catálogo: Partner 70,
# Partner with 54, Choose a Background 32, Doctor's companion 27, Partner—Friends forever 7,
# Partner—Character select 6, Partner—Survivors 4, Partner—Father & son 2.
_HABILIDAD = re.compile(r"^(Partner with [^(\n]+?|Partner(?:\s*[—-]\s*[^(\n]+?)?|Friends forever|Doctor's companion|"
                        r"Choose a Background)\s*(?:\(|$)", re.MULTILINE)


def habilidades_de_pareja(carta: CartaOracle) -> Set[str]:
    """"partner", "partner with:<nombre>", "partner—<variante>", "choose a background" o
    "doctor's companion". "Friends forever" de las primeras impresiones es la misma variante
    que «Partner—Friends forever»."""
    resultado: Set[str] = set()
    for m in _HABILIDAD.finditer(carta.texto or ""):
        texto = m.group(1).strip()
        if texto.startswith("Partner with "):
            resultado.add("partner with:" + texto[len("Partner with "):].strip().lower())
        elif texto == "Partner":
            resultado.add("partner")
        elif texto.startswith("Partner"):
            resultado.add("partner—" + re.sub(r"^Partner\s*[—-]\s*", "", texto).strip().lower())
        elif texto == "Friends forever":
            resultado.add("partner—friends forever")
        else:
            resultado.add(texto.lower())
    return resultado


def _frente(carta: CartaOracle) -> str:
    return (carta.tipo or "").split("//")[0]


def es_fondo(carta: CartaOracle) -> bool:
    """Un *Background*: va de comandante solo junto a uno que dice «Choose a Background»."""
    return "Background" in _frente(carta)


def puede_mandar(carta: CartaOracle) -> bool:
    """Comandante por sí misma, sin mirar la legalidad (eso es otro aviso): criatura legendaria (la
    cara de adelante) o el texto que lo permite (algunos planeswalkers, «can be your commander»).
    El mismo criterio que `db_catalogo.puede_ser_comandante`, que además pide que sea legal."""
    if carta.layout in LAYOUTS_NO_CARTA:
        return False
    frente = _frente(carta)
    return ("Legendary" in frente and "Creature" in frente) or "can be your commander" in (carta.texto or "")


def _primer_nombre(carta: CartaOracle) -> str:
    return carta.nombre.split(" // ")[0].lower()


def pareja_valida(a: CartaOracle, b: CartaOracle) -> bool:
    """Dos comandantes juntos: Partner con Partner (los dos a secas); «Partner with X» entre ellos;
    la misma variante «Partner—…» en los dos; «Choose a Background» con un Background; y
    «Doctor's companion» con un Time Lord Doctor."""
    ha, hb = habilidades_de_pareja(a), habilidades_de_pareja(b)
    if f"partner with:{_primer_nombre(b)}" in ha and f"partner with:{_primer_nombre(a)}" in hb:
        return True
    if {h for h in ha if h == "partner" or h.startswith("partner—")} & hb:
        return True
    for x, y, hx in ((a, b, ha), (b, a, hb)):
        if "choose a background" in hx and es_fondo(y):
            return True
        if "doctor's companion" in hx and "Time Lord Doctor" in _frente(y):
            return True
    return False


def _aviso(codigo: str, gravedad: str, mensaje: str, cartas: Sequence[str] = ()) -> Dict:
    return {"codigo": codigo, "gravedad": gravedad, "mensaje": mensaje, "cartas": list(cartas)}


def _lista(nombres: Sequence[str]) -> str:
    if len(nombres) <= MAXIMO_NOMBRES:
        return "; ".join(nombres)
    return f"{'; '.join(nombres[:MAXIMO_NOMBRES])} y {len(nombres) - MAXIMO_NOMBRES} más"


def validar(comandantes: Sequence[Tuple[str, Optional[CartaOracle]]],
            mazo: Iterable[Tuple[str, int, Optional[CartaOracle]]]) -> List[Dict]:
    """Los avisos de usar `comandantes` en un mazo con estas otras cartas (`(nombre, cantidad,
    carta)`, sin los comandantes). Sin avisos, el mazo es legal en lo que se puede revisar."""
    avisos: List[Dict] = []
    mazo = list(mazo)
    if not comandantes:
        return [_aviso("sin_comandante", "error", "El mazo no tiene comandante.")]
    if len(comandantes) > MAXIMO_COMANDANTES:
        avisos.append(_aviso("demasiados", "error", f"Un mazo lleva a lo más {MAXIMO_COMANDANTES} comandantes.",
                             [n for n, _ in comandantes]))
    conocidas = [c for _, c in comandantes if c is not None]
    for nombre, carta in comandantes:
        if carta is None:
            avisos.append(_aviso("desconocida", "error",
                                 f"«{nombre}» no está en el catálogo de Scryfall: revisa cómo está escrita.", [nombre]))
            continue
        if carta.legal_commander == "banned":
            avisos.append(_aviso("prohibida", "error", f"{carta.nombre} está prohibida en Commander.", [carta.nombre]))
        elif carta.legal_commander != "legal":
            avisos.append(_aviso("no_legal", "error", f"{carta.nombre} no es legal en Commander.", [carta.nombre]))
        otros = [c for c in conocidas if c is not carta]
        if es_fondo(carta) and any("choose a background" in habilidades_de_pareja(o) for o in otros):
            continue
        if not puede_mandar(carta):
            avisos.append(_aviso(
                "no_puede", "error",
                f"{carta.nombre} no puede ser comandante: es «{_frente(carta).strip()}», no una criatura "
                "legendaria, y su texto no dice que pueda serlo.", [carta.nombre]))
    if len(conocidas) == 2 and not pareja_valida(*conocidas):
        avisos.append(_aviso(
            "pareja", "error",
            f"{conocidas[0].nombre} y {conocidas[1].nombre} no pueden ir juntos: hace falta Partner en los "
            "dos (y la misma variante, como «Partner—Survivors»), «Partner with» del otro, «Choose a "
            "Background» con un Background o «Doctor's companion» con un Doctor.", [c.nombre for c in conocidas]))

    identidad = set().union(*(set(c.identidad_color or "") for c in conocidas)) if conocidas else set()
    if conocidas and len(conocidas) == len(comandantes):
        fuera = sorted({n for n, _, c in mazo if c is not None and not set(c.identidad_color or "") <= identidad})
        if fuera:
            colores = "".join(sorted(identidad)) or "incolora"
            avisos.append(_aviso(
                "identidad", "aviso",
                f"{len(fuera)} {'carta queda' if len(fuera) == 1 else 'cartas quedan'} fuera de la identidad "
                f"del comandante ({colores}): {_lista(fuera)}.", fuera))
    total = sum(q for _, q, _ in mazo) + len(comandantes)
    if total != TAMANO_MAZO:
        avisos.append(_aviso("tamano", "aviso",
                             f"El mazo queda con {total} cartas contando al comandante; un mazo de Commander lleva {TAMANO_MAZO}."))
    return avisos
