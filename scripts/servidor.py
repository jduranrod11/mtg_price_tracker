"""
Levanta la app web del tracker: la API y el front compilado.

    uv run scripts/servidor.py                 # http://127.0.0.1:8000
    uv run scripts/servidor.py --puerto 8080
    uv run scripts/servidor.py --abrir         # y abre el navegador

El front se compila una vez con `npm run build` en `web/` (o
`uv run scripts/servidor.py --compilar`). Escucha solo en 127.0.0.1 a
propósito: la app lanza corridas y abre Chrome en este equipo, y no tiene
usuarios ni contraseñas.
"""

import argparse
import os
import shutil
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


def main() -> None:
    parser = argparse.ArgumentParser(description="App web del MTG Price Tracker.")
    parser.add_argument("--puerto", type=int, default=8000)
    parser.add_argument("--abrir", action="store_true", help="Abre el navegador al arrancar.")
    parser.add_argument("--compilar", action="store_true", help="Compila el front antes de arrancar.")
    args = parser.parse_args()

    # La base es `sqlite:///mtg_tracker.db`, relativa al directorio de trabajo.
    os.chdir(RAIZ)
    sys.path.insert(0, str(RAIZ))

    if args.compilar:
        npm = shutil.which("npm")
        if npm is None:
            sys.exit("No se encontró npm: instala Node.js para compilar el front.")
        subprocess.run([npm, "ci"], cwd=RAIZ / "web", check=True)
        subprocess.run([npm, "run", "build"], cwd=RAIZ / "web", check=True)

    if not (RAIZ / "web" / "dist" / "index.html").exists():
        print("Aviso: el front no está compilado (web/dist). Solo responde la API; "
              "compílalo con --compilar o con `npm run build` en web/.")

    import uvicorn

    url = f"http://127.0.0.1:{args.puerto}"
    if args.abrir:
        threading.Timer(1.5, webbrowser.open, args=(url,)).start()
    uvicorn.run("src.api:crear_app", factory=True, host="127.0.0.1", port=args.puerto)


if __name__ == "__main__":
    main()
