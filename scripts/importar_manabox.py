"""
Importa a la colección de una persona un CSV exportado de ManaBox.

    uv run scripts/importar_manabox.py Todo.csv --dueno Pepe            # vista previa: no guarda
    uv run scripts/importar_manabox.py Todo.csv --dueno Pepe --guardar  # importa
    uv run scripts/importar_manabox.py Rojo.csv --dueno Mari --lista "Mazo rojo" --guardar
    uv run scripts/importar_manabox.py --resumen                        # qué hay en cada colección

En ManaBox: pestaña *Collection* (o una carpeta, para exportar solo esa) → menú de
arriba a la derecha → *Export* → CSV. La lista se llama como el archivo si no se dice
otra cosa; **volver a importar la misma lista la reemplaza** (lo que ya no está, se
va). Lo importado deja de buscarse en las tiendas para los mazos de esa persona.
Antes, el catálogo de Scryfall (`scripts/actualizar_catalogo.py`): con él, nombre y
set salen de Scryfall; sin él, quedan los del archivo.
"""
import argparse
import sys
from pathlib import Path
from typing import List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.coleccion import importar_manabox  # noqa: E402
from src.db import SessionLocal  # noqa: E402
from src.db import catalogo as db_catalogo  # noqa: E402
from src.db import coleccion as db_coleccion  # noqa: E402


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Importa un CSV de ManaBox a la colección.")
    parser.add_argument("archivo", nargs="?", type=Path, help="El CSV exportado de ManaBox")
    parser.add_argument("--dueno", help="De quién es la colección (Pepe, Mari...)")
    parser.add_argument("--lista", help="Nombre de la lista (por defecto, el del archivo)")
    parser.add_argument("--guardar", action="store_true", help="Importa de verdad (sin esto, solo vista previa)")
    parser.add_argument("--resumen", action="store_true", help="Muestra qué hay en cada colección y sale")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")

    sesion = SessionLocal()
    sesion_catalogo = db_catalogo.SesionCatalogo() if db_catalogo.esquema_vigente() else None
    try:
        if args.resumen:
            resumen = db_coleccion.resumen_por_dueno(sesion)
            if not resumen:
                print("Las colecciones están vacías.")
            for dueno, datos in resumen.items():
                print(f"  {dueno:<10} {datos['copias']:>5} copias · {datos['cartas']:>5} cartas · {datos['listas']} lista(s)")
            return 0
        if not args.archivo or not args.dueno:
            parser.error("hace falta el archivo y --dueno (o --resumen)")
        if sesion_catalogo is None:
            print("Aviso: sin catálogo de Scryfall; nombre y set quedan como vienen en el archivo.")

        resultado = importar_manabox(
            sesion, args.archivo.read_text(encoding="utf-8-sig"), args.dueno,
            args.lista or args.archivo.stem, sesion_catalogo, guardar=args.guardar,
        )
        c = resultado.cambios
        print(f"{'Importada' if args.guardar else 'Vista previa de'} la lista '{resultado.lista}' de {resultado.dueno}: "
              f"{c['copias']} copias en {c['filas']} filas ({c['nuevas']} nuevas, {c['quitadas']} quitadas).")
        if resultado.sin_catalogo:
            print(f"  {resultado.sin_catalogo} filas sin su impresión en el catálogo (quedan con los datos del archivo).")
        for linea, motivo in resultado.errores:
            print(f"  No se importó la línea {linea}: {motivo}")
        d = resultado.dueno
        for titulo, cartas in (
            (f"Ya no le faltan a {d}", resultado.ya_no_le_faltan),
            (f"Le vuelven a faltar a {d}", resultado.le_vuelven_a_faltar),
            ("Dejan de buscarse en las tiendas", resultado.dejan_de_buscarse),
            ("Vuelven a buscarse en las tiendas", resultado.vuelven_a_buscarse),
        ):
            if cartas:
                print(f"  {titulo} ({len(cartas)}): {', '.join(cartas)}")
        if resultado.siguen_buscandose:
            print(f"  Se siguen buscando porque otra persona las necesita ({len(resultado.siguen_buscandose)}): "
                  f"{', '.join(resultado.siguen_buscandose)}")
        apagadas = sorted(set(resultado.ya_no_le_faltan) - set(resultado.dejan_de_buscarse)
                          - set(resultado.siguen_buscandose))
        if apagadas:
            print(f"  Ya no se buscaban: estaban apagadas a mano en la wishlist ({len(apagadas)})")
        if not args.guardar:
            print("Nada se guardó. Para importar, repetir con --guardar.")
        return 0
    finally:
        sesion.close()
        if sesion_catalogo is not None:
            sesion_catalogo.close()


if __name__ == "__main__":
    sys.exit(main())
