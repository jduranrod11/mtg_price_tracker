"""
Publica a mano la foto del carrito para el móvil (la corrida lo hace sola al cerrar).

    uv run scripts/publicar_movil.py              # arma la foto y la sube al Worker de Cloudflare
    uv run scripts/publicar_movil.py --compilar   # además compila antes el front del móvil
    uv run scripts/publicar_movil.py --local      # solo deja la carpeta lista, sin subir

Configuración: `cloudflare.env` en la raíz del proyecto (fuera de git), con
`worker=` (el nombre del Worker donde se publica) y `clave=` (la contraseña
que pide el sitio). Sin `api_token=` usa la sesión de
`npm --prefix web exec -- wrangler login`. Ver `src/movil.py`.
"""
import argparse
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.db import engine  # noqa: E402
from src.movil import (  # noqa: E402
    ARCHIVO_CONFIG,
    ARCHIVO_DATOS,
    RAIZ_PROYECTO,
    armar_foto,
    leer_config,
    preparar_carpeta,
    subir,
)


def _compilar() -> None:
    npm = shutil.which("npm")
    if npm is None:
        raise SystemExit("No se encontró `npm`: hace falta Node.js para compilar el front.")
    subprocess.run([npm, "run", "build:movil"], cwd=RAIZ_PROYECTO / "web", check=True)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Foto del carrito para el móvil (Cloudflare Workers).")
    parser.add_argument("--compilar", action="store_true", help="Compila antes el front del móvil.")
    parser.add_argument("--local", action="store_true", help="Prepara la carpeta sin subirla.")
    args = parser.parse_args(argv)

    config = leer_config()
    if config is None and not args.local:
        print(f"Falta `{ARCHIVO_CONFIG.name}` con `worker=<nombre del Worker>`.")
        return 1
    if args.compilar:
        _compilar()

    foto = armar_foto(engine)
    carpeta = preparar_carpeta(foto)
    tamano = (carpeta / ARCHIVO_DATOS).stat().st_size / 1024
    print(f"Foto armada: {len(foto['vistas'])} vistas, {len(foto['ofertas'])} cartas, {tamano:.0f} KB.")
    if args.local:
        print(f"Carpeta lista en {carpeta} (para verla: `uv run python -m http.server -d {carpeta.name}`).")
        return 0
    print(f"Publicada en {subir(carpeta, config) or f'el Worker {config.worker}'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
