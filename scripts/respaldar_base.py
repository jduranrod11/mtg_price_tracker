"""
Respalda la base a mano, lista los respaldos o revisa los índices ahora.

    uv run scripts/respaldar_base.py                   # respaldo ahora (además del de cada corrida)
    uv run scripts/respaldar_base.py --listar          # qué respaldos hay y dónde
    uv run scripts/respaldar_base.py --revisar-indices # mide las consultas críticas sin esperar el mes

Cada corrida que termina bien ya respalda sola (`src/db/respaldo.py`). La carpeta
se fija en `respaldo.env` con una línea `CARPETA=C:\\ruta`; sin ese archivo va a
`respaldos/` en la raíz del proyecto.

Para restaurar: cerrar la app web y el bot, renombrar `mtg_tracker.db` (y sus
`-wal` y `-shm`, si existen) a un lado, descomprimir el respaldo elegido en la
raíz del proyecto y correr `uv run alembic upgrade head`, por si el respaldo es
de antes de una migración.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.db import engine  # noqa: E402
from src.db import indices, respaldo  # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Respaldo de la base y revisión de índices.")
    grupo = parser.add_mutually_exclusive_group()
    grupo.add_argument("--listar", action="store_true", help="Lista los respaldos guardados")
    grupo.add_argument("--revisar-indices", action="store_true", help="Revisa los índices ahora")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    carpeta = respaldo.carpeta_respaldos()

    if args.listar:
        respaldos = respaldo.listar(carpeta)
        print(f"Carpeta: {carpeta}")
        if not respaldos:
            print("Sin respaldos todavía.")
        for r in respaldos:
            print(f"  {r.fecha:%Y-%m-%d %H:%M}  {r.bytes / 1e6:5.0f} MB  {r.ruta.name}")
        return 0

    if args.revisar_indices:
        revision = indices.revisar(engine, anterior=indices.ultima_revision())
        ruta = indices.guardar(revision)
        for c in revision.consultas:
            print(f"{c.nombre}: {c.segundos:.2f} s, {c.filas} filas")
        print("\n".join(f"Aviso: {a}" for a in revision.avisos) or "Sin avisos.")
        print(f"Guardada en {ruta}")
        return 0

    hecho = respaldo.respaldar_motor(engine, carpeta)
    if hecho is None:
        print("La base no es un archivo SQLite: no hay qué respaldar.")
        return 1
    print(f"Respaldo: {hecho.ruta} ({hecho.bytes / 1e6:.0f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
