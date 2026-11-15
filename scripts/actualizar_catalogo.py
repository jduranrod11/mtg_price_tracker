"""
Actualiza el catálogo local de Scryfall: cartas, impresiones y etiquetas funcionales.

    uv run scripts/actualizar_catalogo.py            # baja solo lo que cambió desde la última vez
    uv run scripts/actualizar_catalogo.py --forzar   # baja y carga todo de nuevo
    uv run scripts/actualizar_catalogo.py --estado   # de cuándo es lo cargado
    uv run scripts/actualizar_catalogo.py --solo oracle_cards --solo oracle_tags

Es la base de la colección, el análisis de mazos y el constructor
(`.claude/rules/coleccion-mazos.md`, F1). No corre en la corrida diaria: nada del
pipeline de precios lo lee. Scryfall regenera sus archivos una vez al día, así que
correrlo más seguido no trae nada nuevo. Los archivos bajados quedan en
`cache_scryfall/` (fuera de git).
"""
import argparse
import sys
import time
from pathlib import Path
from typing import List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.catalogo_scryfall import ARCHIVOS, actualizar_catalogo  # noqa: E402
from src.db import catalogo as db_catalogo  # noqa: E402


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Catálogo local de Scryfall.")
    parser.add_argument("--forzar", action="store_true", help="Baja y carga aunque no haya cambiado")
    parser.add_argument("--estado", action="store_true", help="Muestra de cuándo es lo cargado y sale")
    parser.add_argument("--solo", action="append", choices=ARCHIVOS, help="Solo este archivo (se puede repetir)")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")

    sesion = db_catalogo.SesionCatalogo()
    try:
        if args.estado:
            # Solo mira: con un esquema viejo avisa, no lo reconstruye (eso borra los datos).
            vigente = db_catalogo.esquema_vigente()
            if vigente is None:
                print("El catálogo está vacío: uv run scripts/actualizar_catalogo.py")
                return 0
            if not vigente:
                print("El catálogo tiene un esquema viejo: la próxima actualización lo recrea y lo carga entero.")
                return 0
            estado = db_catalogo.estado_catalogo(sesion)
            if not estado:
                print("El catálogo está vacío: uv run scripts/actualizar_catalogo.py")
            for archivo in ARCHIVOS:
                fila = estado.get(archivo)
                if fila:
                    print(f"  {archivo:<14} {fila.filas:>7} filas · Scryfall {fila.actualizado_scryfall[:16]} "
                          f"· cargado {fila.cargado_utc:%Y-%m-%d %H:%M} UTC")
                else:
                    print(f"  {archivo:<14} sin cargar")
            return 0

        inicio = time.monotonic()
        resultado = actualizar_catalogo(sesion, archivos=tuple(args.solo or ARCHIVOS), forzar=args.forzar)
        for archivo, resumen in resultado.items():
            print(f"  {archivo:<14} " + (", ".join(f"{k} {v}" for k, v in resumen.items()) or "sin cambios"))
        print(f"Listo en {time.monotonic() - inicio:.0f} s.")
        return 0
    finally:
        sesion.close()


if __name__ == "__main__":
    sys.exit(main())
