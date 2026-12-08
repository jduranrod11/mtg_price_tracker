"""Pasa una carta de un nombre a otro en toda la base, juntando lo que estaba con los dos.

Para unificar las cartas dobles en su nombre oficial (`src/nombres.py`, 2026-12-08): 14 cartas
estaban a la vez como «Malakir Rebirth» y «Malakir Rebirth // Malakir Mire», con dos filas de
wishlist, dos historiales de precio y marcas de «la tengo» que no cubrían al otro nombre.

No toca `fact_carta_lista_venta` (lo que escribió el vendedor: se cruza por la primera cara en
`src/analytics/whatsapp.py`) ni los tokens. No hace commit: el script junta todas en una
transacción.
"""

import json
from typing import Dict, Iterable

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from src.db.models import Wishlist
from src.nombres import SEPARADOR, oficiales
from src.utils.logger import get_logger

logger = get_logger(__name__)

# Tablas que solo llevan el nombre, sin unicidad que lo incluya. `fact_compra` no: es historia y
# no se edita (`compras.md`); anular la encuentra por `guardado`.
_SOLO_NOMBRE = ("dim_mazo_entrada", "dim_copia", "fact_busqueda")
# Con una unicidad que incluye el nombre: si ya estaba con el nuevo, la fila vieja sobra.
_UNICAS = ("dim_coleccion", "dim_oferta_excluida", "dim_oferta_impresion")


def guardados(session: Session, nombres: Iterable[str]) -> Dict[str, str]:
    """El nombre con que se guarda cada carta: tal cual si la wishlist ya lo tiene así, y si no, el
    oficial. Así una carta que entró antes con su nombre completo (el catálogo no la conocía, o
    todavía no corre `unificar_nombres.py`) sigue calzando con su fila, y no se parte en dos."""
    nombres = [n for n in dict.fromkeys(nombres) if n]
    resultado = {n: n for n in nombres}
    dobles = [n for n in nombres if SEPARADOR in n]
    if dobles:
        ya = set(session.scalars(select(Wishlist.carta_nombre).where(Wishlist.carta_nombre.in_(dobles))))
        resultado.update(oficiales(n for n in dobles if n not in ya))
    return resultado


def guardado(session: Session, nombre: str) -> str:
    return guardados(session, [nombre])[nombre] if nombre else nombre


def _uno(session: Session, sql: str, **p) -> int:
    return session.execute(text(sql), p).rowcount or 0


def unificar_nombre(session: Session, viejo: str, nuevo: str) -> Dict[str, int]:
    """Deja todo lo de `viejo` con `nuevo`. Devuelve las filas tocadas por tabla."""
    if viejo == nuevo:
        return {}
    p = {"v": viejo, "n": nuevo}
    cambios: Dict[str, int] = {}
    fila = lambda sql: session.execute(text(sql), p).mappings().first()  # noqa: E731

    # 1. La wishlist primero: es la padre de mazo_carta y coleccion (FK por nombre).
    vieja, nueva = fila("SELECT * FROM dim_wishlist WHERE carta_nombre = :v"), fila(
        "SELECT * FROM dim_wishlist WHERE carta_nombre = :n")
    if vieja is not None:
        if nueva is None:
            cambios["dim_wishlist"] = _uno(session, """
                INSERT INTO dim_wishlist (carta_nombre, activa, tipo, generado_por, ficha, scryfall_oracle_id,
                                          token_homonimo, apagada_por_mazo)
                SELECT :n, activa, tipo, generado_por, ficha, scryfall_oracle_id, token_homonimo, apagada_por_mazo
                FROM dim_wishlist WHERE carta_nombre = :v""", **p)
        else:
            # Se busca si cualquiera de las dos se buscaba; apagada «por mazo» solo si las dos lo estaban.
            activa = bool(nueva["activa"] or vieja["activa"])
            cambios["dim_wishlist"] = _uno(session, """
                UPDATE dim_wishlist SET activa = :a,
                    apagada_por_mazo = :apag,
                    generado_por = COALESCE(generado_por, :gp), ficha = COALESCE(ficha, :fi),
                    scryfall_oracle_id = COALESCE(scryfall_oracle_id, :oi)
                WHERE carta_nombre = :n""", n=nuevo, a=activa,
                apag=(not activa) and bool(nueva["apagada_por_mazo"] and vieja["apagada_por_mazo"]),
                gp=vieja["generado_por"], fi=vieja["ficha"], oi=vieja["scryfall_oracle_id"])

    # 2. Las hijas de la wishlist y las demás.
    _uno(session, """UPDATE dim_mazo_carta SET en_mazo = 1 WHERE carta_nombre = :n AND mazo_id IN
                     (SELECT mazo_id FROM dim_mazo_carta WHERE carta_nombre = :v AND en_mazo = 1)""", **p)
    # Si en un mazo una de las dos era el comandante, sigue siéndolo.
    _uno(session, """UPDATE dim_mazo_carta SET seccion = 'comandante' WHERE carta_nombre = :n AND mazo_id IN
                     (SELECT mazo_id FROM dim_mazo_carta WHERE carta_nombre = :v AND seccion = 'comandante')""", **p)
    cambios["dim_mazo_carta"] = _uno(session, "UPDATE OR IGNORE dim_mazo_carta SET carta_nombre = :n WHERE carta_nombre = :v", **p)
    _uno(session, "DELETE FROM dim_mazo_carta WHERE carta_nombre = :v", **p)
    for tabla in _UNICAS:
        cambios[tabla] = _uno(session, f"UPDATE OR IGNORE {tabla} SET carta_nombre = :n WHERE carta_nombre = :v", **p)
        _uno(session, f"DELETE FROM {tabla} WHERE carta_nombre = :v", **p)
    for tabla in _SOLO_NOMBRE:
        cambios[tabla] = _uno(session, f"UPDATE {tabla} SET carta_nombre = :n WHERE carta_nombre = :v", **p)
    # La memoria de 6 h de las búsquedas se vuelve a llenar sola.
    cambios["cache_consulta_tienda"] = _uno(session, "DELETE FROM cache_consulta_tienda WHERE carta_nombre = :v", **p)
    for id_mazo, elegidos in session.execute(text(
            "SELECT id, comandantes_elegidos FROM dim_mazo WHERE comandantes_elegidos LIKE :patron"),
            {"patron": f"%{json.dumps(viejo, ensure_ascii=False)[1:-1]}%"}).all():
        lista = [nuevo if n == viejo else n for n in json.loads(elegidos)]
        session.execute(text("UPDATE dim_mazo SET comandantes_elegidos = :e WHERE id = :i"),
                        {"e": json.dumps(lista, ensure_ascii=False), "i": id_mazo})
        cambios["dim_mazo"] = cambios.get("dim_mazo", 0) + 1
    if vieja is not None:
        _uno(session, "DELETE FROM dim_wishlist WHERE carta_nombre = :v", **p)

    # 3. El historial de precios: va por id de `dim_cartas`, así que se junta moviendo los hechos.
    id_viejo = session.execute(text("SELECT id FROM dim_cartas WHERE nombre = :v"), p).scalar()
    id_nuevo = session.execute(text("SELECT id FROM dim_cartas WHERE nombre = :n"), p).scalar()
    if id_viejo is not None and id_nuevo is None:
        cambios["dim_cartas"] = _uno(session, "UPDATE dim_cartas SET nombre = :n WHERE id = :i", n=nuevo, i=id_viejo)
    elif id_viejo is not None:
        # En una misma corrida se buscaron los dos nombres y las tiendas devolvieron lo mismo: esas
        # filas repetidas chocan con `uq_fact_precios_grano` y se descartan.
        cambios["fact_precios"] = _uno(session, "UPDATE OR IGNORE fact_precios SET carta_id = :n WHERE carta_id = :v",
                                       n=id_nuevo, v=id_viejo)
        cambios["fact_precios_repetidas"] = _uno(session, "DELETE FROM fact_precios WHERE carta_id = :v", v=id_viejo)
        cambios["dim_cartas"] = _uno(session, "DELETE FROM dim_cartas WHERE id = :v", v=id_viejo)
    logger.info(f"'{viejo}' -> '{nuevo}': {({k: v for k, v in cambios.items() if v})}")
    return {k: v for k, v in cambios.items() if v}
