"""
Pasa las cartas dobles de la base a su nombre oficial, la cara de adelante (`src/nombres.py`).

    uv run scripts/unificar_nombres.py            # solo muestra qué cambiaría
    uv run scripts/unificar_nombres.py --aplicar  # respalda la base y lo hace, en una transacción

Desde el 2026-12-08 todo lo que entra ya llega con el nombre oficial; esto arregla lo que se
guardó antes. Es idempotente: una segunda vez no encuentra nada. Necesita el catálogo de
Scryfall (decide por el layout de cada carta) y no corre con una corrida viva (Reglas #8).
"""
import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import Engine, text  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from src.db import catalogo as db_catalogo  # noqa: E402
from src.db.ejecuciones import corrida_en_curso  # noqa: E402
from src.db.nombres import unificar_nombre  # noqa: E402
from src.nombres import SEPARADOR, oficiales  # noqa: E402

# Dónde puede haber un nombre de carta guardado (las listas de WhatsApp quedan como las escribió
# el vendedor, y `fact_compra` es historia que no se edita: `src/db/nombres.py`).
COLUMNAS = (("dim_wishlist", "carta_nombre"), ("dim_cartas", "nombre"), ("dim_mazo_carta", "carta_nombre"),
            ("dim_mazo_entrada", "carta_nombre"), ("dim_coleccion", "carta_nombre"), ("dim_copia", "carta_nombre"),
            ("dim_oferta_excluida", "carta_nombre"),
            ("dim_oferta_impresion", "carta_nombre"), ("fact_busqueda", "carta_nombre"),
            ("cache_consulta_tienda", "carta_nombre"))


def cambios_pendientes(session: Session) -> dict:
    """Nombre guardado -> nombre oficial, solo los que cambian."""
    nombres = set()
    for tabla, columna in COLUMNAS:
        nombres.update(n for (n,) in session.execute(text(
            f"SELECT DISTINCT {columna} FROM {tabla} WHERE {columna} LIKE :p"), {"p": f"%{SEPARADOR}%"}))
    for (elegidos,) in session.execute(text("SELECT comandantes_elegidos FROM dim_mazo WHERE comandantes_elegidos IS NOT NULL")):
        nombres.update(n for n in json.loads(elegidos) if SEPARADOR in n)
    return {n: o for n, o in oficiales(sorted(nombres)).items() if n != o}


def main(argv: Optional[List[str]] = None, engine: Optional[Engine] = None) -> int:
    parser = argparse.ArgumentParser(description="Unifica las cartas dobles en su nombre oficial.")
    parser.add_argument("--aplicar", action="store_true", help="Respalda la base y aplica los cambios")
    args = parser.parse_args(argv)
    if engine is None:
        from src.db import engine as engine_produccion
        engine = engine_produccion
    sesion_catalogo = db_catalogo.sesion_si_hay_catalogo()
    if sesion_catalogo is None:
        print("Falta el catálogo de Scryfall: uv run scripts/actualizar_catalogo.py")
        return 1
    sesion_catalogo.close()
    with Session(engine) as session:
        pendientes = cambios_pendientes(session)
        existentes = {n for (n,) in session.execute(text("SELECT carta_nombre FROM dim_wishlist"))}
        if not pendientes:
            print("Nada que unificar: todas las cartas están con su nombre oficial.")
            return 0
        juntar = sorted(v for v, n in pendientes.items() if n in existentes and v in existentes)
        print(f"{len(pendientes)} nombre(s) pasan a su cara de adelante; {len(juntar)} se juntan con la misma "
              f"carta ya guardada con el nombre corto:")
        for viejo in juntar:
            print(f"  {viejo}  ->  {pendientes[viejo]}")
        if not args.aplicar:
            print("\nNo se cambió nada. Para aplicarlo: --aplicar")
            return 0
        viva = corrida_en_curso(session)
        if viva is not None:
            print(f"Hay una corrida viva ({viva.ejecucion_id}): espera a que cierre.")
            return 1
    from src.db import respaldo
    copia = respaldo.respaldar_motor(engine)
    if copia is not None:
        print(f"Respaldo: {copia.ruta}")
    totales: dict = {}
    with Session(engine) as session, session.begin():
        # Otra vez dentro de la transacción que escribe: entre el chequeo y el respaldo pudo partir una.
        viva = corrida_en_curso(session)
        if viva is not None:
            print(f"Partió una corrida ({viva.ejecucion_id}) mientras se respaldaba: no se cambió nada.")
            return 1
        for viejo, nuevo in sorted(pendientes.items()):
            for tabla, n in unificar_nombre(session, viejo, nuevo).items():
                totales[tabla] = totales.get(tabla, 0) + n
    print("Listo. Filas por tabla:", ", ".join(f"{t} {n}" for t, n in sorted(totales.items())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
