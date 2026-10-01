"""Tokens y emblemas: convención de nombres y filtro de coincidencia.

Un token no tiene un nombre único con el que todas las tiendas lo publiquen,
y por eso el filtro de igualdad exacta de las cartas no le sirve. Medido el
2026-09-15 sobre las tiendas del pipeline:

* Card Kingdom y Cat Lotus: ``Bird Token``, ``Eldrazi Scion Token``,
  ``Ral, Crackling Wit Emblem``; las de doble cara ``Copy Token // Otter Token``
  o ``Human Token - Wolf Token``; con variantes ``Zombie Token (03)``,
  ``Elemental Token (Red)``.
* Shopify: ``Bird Token (002) [Iconic Masters Tokens]``,
  ``Wolf // Bird Double-sided Token [Innistrad: Midnight Hunt Tokens]``,
  ``Emblem - Ral, Izzet Viceroy [Guilds of Ravnica Tokens]``.
* magic4ever y marketplace.scry.cl: pelado, ``Bird``, ``Angel // Bird``, sin
  ninguna palabra que diga que es un token.
* Scryfall los nombra pelados (``Bird``, ``Otter``) salvo los emblemas
  (``Ral, Crackling Wit Emblem``), y no modela como una sola carta los tokens
  de doble cara impresos, que las tiendas sí venden como un producto.

La wishlist los guarda **con la marca puesta**, como los nombra Card Kingdom:
``Bird Token``, ``Elephant Token // Zombie Token``, ``Ral, Crackling Wit
Emblem``. Esa marca es lo que le dice a los extractores que comparen con la
lógica de acá y no con la igualdad exacta, sin cambiarles la firma: viaja en
el mismo string que ya reciben. Es una convención segura porque **ninguna
carta termina en " Token"** (medido contra Scryfall) y la única que termina en
" Emblem" es ``Leering Emblem``, que este filtro igual resuelve bien.

La comparación sigue siendo por **igualdad exacta de cada cara**, jamás por
subcadena: ``Bird Token`` no calza con ``Bird Soldier Token`` ni con ``Bird
Maiden``. Lo que se relaja es solo lo que las tiendas decoran alrededor del
nombre: la palabra "token", el "Double-Sided", el número de coleccionista
entre paréntesis y el acabado.
"""

import re
from typing import Callable, List, Optional, Tuple

MARCA_TOKEN = "Token"
MARCA_EMBLEMA = "Emblem"

# Tipo de cara: "token", "emblem" o None cuando la tienda no lo declara.
Cara = Tuple[str, Optional[str]]
Normalizador = Callable[[str], str]

_SEPARADOR_CARAS = re.compile(r"\s*//\s*|\s+[-–—]\s+")
_PARENTESIS = re.compile(r"\s*\([^)]*\)")
_DOBLE_CARA = re.compile(r"\bdouble[\s-]*sided\b")
_PREFIJO_EMBLEMA = re.compile(r"^emblem\s*[-–—:]\s*")
_MARCA_FINAL = re.compile(r"\s+(token|emblem)$")
_MARCA_NOMBRE = re.compile(r"\s+(token|emblem)$", re.IGNORECASE)
_PALABRA_MARCA = re.compile(r"\b(token|emblem)\b", re.IGNORECASE)
# Acabados que algunas tiendas pegan al final de la cara ("Bird Token Foil").
_ADORNOS = re.compile(r"(?:\s*\b(?:non\s*-?\s*foil|foil|etched|promo)\b)+$")
_ESPACIOS = re.compile(r"\s+")


def _caras_declaradas(nombre: str) -> List[str]:
    """Las caras de un nombre de la wishlist, separadas por ` // `."""
    return [cara.strip() for cara in nombre.split("//") if cara.strip()]


def es_token(nombre: str) -> bool:
    """True si el nombre lleva la marca de token o emblema en alguna cara.

    Es la puerta de entrada al filtro de tokens en los extractores: un nombre
    sin marca se compara con la igualdad exacta de siempre.
    """
    return any(_MARCA_NOMBRE.search(cara) for cara in _caras_declaradas(nombre))


def menciona_token(texto: str) -> bool:
    """True si el texto de una tienda lleva la palabra "token" o "emblem" en
    cualquier posición.

    Es la puerta de entrada del lado de la **tienda** —qué impresiones de un
    catálogo entero conviene indexar como tokens— y es más laxa que
    `es_token`, que juzga nombres de la wishlist: Card Kingdom escribe
    ``Zombie Token (03)`` y ``Emblem - Soldier Token``, donde la marca no va
    al final.
    """
    return bool(_PALABRA_MARCA.search(texto))


def nombre_canonico_token(nombre: str) -> str:
    """Escribe un token como lo guarda la wishlist: cada cara con su marca.

    Deja escribir ``Bird`` o ``Elephant // Zombie`` en el alta y guarda
    ``Bird Token`` y ``Elephant Token // Zombie Token``; un emblema que ya
    viene como ``Ral, Crackling Wit Emblem`` queda igual. Tipear la marca a
    mano invitaba a que ``Bird`` y ``Bird Token`` convivieran como dos entradas.
    """
    caras = []
    for cara in _caras_declaradas(nombre):
        marca = _MARCA_NOMBRE.search(cara)
        if marca:
            # Marca ya puesta: se respeta su posición y se unifica la mayúscula.
            texto = cara[: marca.start()].strip()
            etiqueta = MARCA_EMBLEMA if marca.group(1).lower() == "emblem" else MARCA_TOKEN
            caras.append(f"{texto} {etiqueta}")
        else:
            caras.append(f"{cara} {MARCA_TOKEN}")
    return " // ".join(caras)


def consulta_token(nombre: str) -> str:
    """Con qué texto buscar el token en una tienda que lo publica pelado.

    Es la primera cara sin su marca: ``Bird Token`` -> ``Bird``,
    ``Ral, Crackling Wit Emblem`` -> ``Ral, Crackling Wit``. Existe porque el
    buscador del marketplace devuelve **cero filas** si la consulta lleva la
    palabra "Token", y porque en un buscador con OR entre palabras (Jumpseller)
    esa palabra solo agrega ruido.
    """
    caras = _caras_declaradas(nombre)
    if not caras:
        return nombre
    return _MARCA_NOMBRE.sub("", caras[0]).strip() or caras[0]


def caras_token(texto: str, normalizar: Normalizador) -> List[Cara]:
    """Descompone un nombre de token —de la wishlist o de la tienda— en caras.

    Cada cara es ``(nombre base, tipo)``, con el tipo en ``"token"``,
    ``"emblem"`` o ``None`` si el texto no lo declara. Del texto se sacan las
    decoraciones que las tiendas ponen alrededor del nombre y que no forman
    parte de él: paréntesis (número de coleccionista, color, ilustrador), el
    "Double-Sided" del producto y el acabado pegado al final.

    ``normalizar`` es el normalizador del extractor que llama, para que el
    marketplace —que convierte el apóstrofe en espacio— compare con la misma
    vara en ambos lados.

    Formas resueltas, todas reales:
      ``Copy Token // Otter Token``                   -> [(copy, token), (otter, token)]
      ``Human Token - Wolf Token``                    -> [(human, token), (wolf, token)]
      ``Wolf // Bird Double-sided Token``             -> [(wolf, token), (bird, token)]
      ``Zombie Token (03)``                           -> [(zombie, token)]
      ``Emblem - Ral, Izzet Viceroy``                 -> [(ral, izzet viceroy, emblem)]
      ``Emblem (Nixilis) - Zombie (Black) Token``     -> [(zombie, token)]
      ``Bird``                                        -> [(bird, None)]
    """
    texto = _PARENTESIS.sub(" ", normalizar(texto))
    texto = _ESPACIOS.sub(" ", texto).strip()

    # "Double-Sided Token" describe al producto entero: las dos caras son tokens
    # aunque la palabra vaya una sola vez, pegada a la última.
    producto_token = bool(_DOBLE_CARA.search(texto))
    texto = _ESPACIOS.sub(" ", _DOBLE_CARA.sub(" ", texto)).strip()

    # "Emblem - Ral, Izzet Viceroy": el prefijo califica a la cara que sigue.
    prefijo_emblema = False
    prefijo = _PREFIJO_EMBLEMA.match(texto)
    if prefijo:
        prefijo_emblema = True
        texto = texto[prefijo.end():]

    if re.search(r"\btoken\b", texto):
        producto_token = True

    caras: List[Cara] = []
    for posicion, bruto in enumerate(_SEPARADOR_CARAS.split(texto)):
        cara = _ADORNOS.sub("", bruto.strip()).strip()
        tipo: Optional[str] = None

        # Las marcas se apilan ("Serra the Benevolent Emblem Double-Sided
        # Token" queda como "... emblem token"): se sacan todas, y con que una
        # sea "emblem" la cara es un emblema, porque "token" ahí describe al
        # producto y no a la cara.
        while True:
            marca = _MARCA_FINAL.search(cara)
            if not marca:
                break
            tipo = "emblem" if (marca.group(1) == "emblem" or tipo == "emblem") else "token"
            cara = _ADORNOS.sub("", cara[: marca.start()].strip()).strip()

        if tipo is None and posicion == 0 and prefijo_emblema:
            tipo = "emblem"
        elif tipo is None and producto_token:
            tipo = "token"

        # Una cara vacía o que era solo la palabra "emblem" (el lado genérico
        # de un token de doble cara) no nombra nada.
        if cara and cara != "emblem":
            caras.append((cara, tipo))

    return caras


def _tipo_compatible(objetivo: Optional[str], tienda: Optional[str]) -> bool:
    """Si el tipo que declara la tienda sirve para el que pide la wishlist.

    Un emblema exige que la tienda lo llame emblema: si no, el objetivo ``Ral,
    Crackling Wit Emblem`` calzaría con el planeswalker ``Ral, Crackling Wit``,
    que vale diez veces más. Un token acepta además la publicación pelada
    (``Bird``), porque magic4ever y el marketplace no ponen la palabra nunca.
    """
    if objetivo == "emblem":
        return tienda == "emblem"
    return tienda in ("token", None)


def token_coincide(objetivo: str, nombre_tienda: str, normalizar: Normalizador) -> bool:
    """Filtro estricto local para tokens: cada cara pedida, exacta, en la tienda.

    Igualdad exacta cara por cara, sin importar el orden: ``Elephant Token //
    Zombie Token`` calza con ``Zombie // Elephant Double-Sided Token``, porque
    las tiendas no ordenan igual las caras de un mismo producto. Un objetivo de
    una sola cara calza con cualquier producto que la contenga, igual que una
    cara de una carta doble valida la carta (``BaseExtractor._nombre_coincide``).

    La tienda puede traer caras de más —el segmento de edición que Shopify
    cuelga tras " - " se lee como una cara espuria— y eso no molesta: lo que se
    exige es que **todas** las caras pedidas estén.
    """
    pedidas = caras_token(objetivo, normalizar)
    ofrecidas = caras_token(nombre_tienda, normalizar)
    if not pedidas or not ofrecidas:
        return False

    return all(
        any(base == base_tienda and _tipo_compatible(tipo, tipo_tienda)
            for base_tienda, tipo_tienda in ofrecidas)
        for base, tipo in pedidas
    )
