"""El nombre oficial de una carta: el que se guarda en la base y se busca en las tiendas.

Por las reglas del juego, una carta doble (transform, modal), una aventura, una «prepare» o
una flip **se llama como su cara de adelante**: «Malakir Rebirth», no «Malakir Rebirth //
Malakir Mire». Una split (o una room) se llama con sus dos mitades: «Fire // Ice».

Scryfall y Moxfield nombran todas con « // », y hasta el 2026-12-08 la base guardaba lo que
trajera cada fuente: 14 cartas estaban con los dos nombres a la vez (dos filas de wishlist,
dos historiales de precio, «la tengo» que no cubría al otro nombre) y 171 solo con el
completo. El completo perdía tiendas: Shopify busca cada palabra en el título
(`_consulta_titulo`) y tiendalacomarca publica solo la cara de adelante; Card Kingdom
también las nombra así. Con la cara de adelante, el filtro estricto ya acepta el título
«A // B» de las tiendas que publican las dos caras (`_nombre_coincide`), y nunca la segunda
cara sola (que puede ser otra carta: «Emeritus of Woe // Demonic Tutor»).
"""

from typing import Any, Dict, Iterable, Optional

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from src.db import catalogo as db_catalogo
from src.db.modelos_catalogo import CartaOracle
from src.utils.logger import get_logger

logger = get_logger(__name__)

# Layouts de Scryfall cuyo nombre oficial es la cara de adelante.
NOMBRE_DE_FRENTE = frozenset({"transform", "modal_dfc", "adventure", "prepare", "flip"})
SEPARADOR = " // "


def nombre_oficial(nombre: str, layout: Optional[str]) -> str:
    """Con el layout a mano (una respuesta de Scryfall): pura."""
    if layout in NOMBRE_DE_FRENTE and SEPARADOR in nombre:
        return nombre.split(SEPARADOR)[0].strip()
    return nombre


def oficiales(nombres: Iterable[str]) -> Dict[str, str]:
    """Nombre tal como llegó -> nombre oficial, con el layout del catálogo local.

    Sin catálogo (o con un nombre que no conoce) el nombre queda como llegó: es lo que se hacía
    antes, y nunca se adivina por la forma del nombre (una split también lleva « // »)."""
    nombres = [n for n in dict.fromkeys(nombres) if n]
    resultado = {n: n for n in nombres}
    dobles = [n for n in nombres if SEPARADOR in n]
    if not dobles:
        return resultado
    try:
        sesion = db_catalogo.sesion_si_hay_catalogo()
        if sesion is None:
            return resultado
        try:
            filas = sesion.execute(
                select(CartaOracle.nombre, CartaOracle.layout).where(CartaOracle.nombre.in_(dobles))
            ).all()
        finally:
            sesion.close()
    except SQLAlchemyError as e:
        # Un catálogo a medio actualizar no puede impedir guardar: queda como llegó, igual que sin él.
        logger.warning(f"El catálogo no respondió al buscar el nombre oficial ({e}): queda como llegó.")
        return resultado
    layouts: Dict[str, set] = {}
    for nombre, layout in filas:
        if layout not in db_catalogo.LAYOUTS_NO_CARTA:  # láminas y fichas no deciden
            layouts.setdefault(nombre, set()).add(layout)
    for nombre, suyos in layouts.items():
        if suyos <= NOMBRE_DE_FRENTE:
            resultado[nombre] = nombre.split(SEPARADOR)[0].strip()
    return resultado


def oficial(nombre: str) -> str:
    return oficiales([nombre])[nombre] if nombre else nombre


def frente(nombre: str) -> str:
    return nombre.split(SEPARADOR)[0].strip()


def por_nombre(datos: Dict[str, Any], nombre: str) -> Any:
    """El dato de una carta en una fuente externa (EDHREC, listas de torneo), que puede nombrar una
    doble con sus dos caras o con la de adelante: se busca tal cual, por la primera cara y, al revés,
    una clave «A // B» cuya primera cara sea el nombre pedido."""
    dato = datos.get(nombre) or datos.get(frente(nombre))
    if dato or SEPARADOR in nombre:
        return dato
    return next((v for k, v in datos.items() if SEPARADOR in k and frente(k) == nombre), None)
