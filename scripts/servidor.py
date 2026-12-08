"""
Levanta la app web del tracker: la API y el front compilado.

    uv run scripts/servidor.py                 # http://127.0.0.1:8000
    uv run scripts/servidor.py --puerto 8080
    uv run scripts/servidor.py --abrir         # y abre el navegador

    uv run scripts/servidor.py --instalar      # que arranque solo con el PC y vuelva si se cae
    uv run scripts/servidor.py --reiniciar     # después de integrar: toma el código y el front nuevos
    uv run scripts/servidor.py --estado        # ¿está corriendo?
    uv run scripts/servidor.py --quitar        # lo detiene y elimina su tarea

El front se compila una vez con `npm run build` en `web/` (o
`uv run scripts/servidor.py --compilar`). Escucha solo en 127.0.0.1 a
propósito: afuera se publica por Tailscale Funnel, con login (`cuentas.md`).
"""

import argparse
import os
import shutil
import socket
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path
from typing import Optional

RAIZ = Path(__file__).resolve().parent.parent
# Igual a `src.programacion.LOG_SERVIDOR`. Se arma acá porque la salida hay que redirigirla
# ANTES de importar `src`: el logger toma `sys.stdout` al crearse, y con `pythonw.exe` (la
# tarea, sin ventana) ese `sys.stdout` es None.
LOG_SERVIDOR = RAIZ / "servidor.log"
TOPE_LOG_BYTES = 5 * 1024 * 1024
PUERTO = 8000

if "--servicio" in sys.argv:
    if LOG_SERVIDOR.exists() and LOG_SERVIDOR.stat().st_size > TOPE_LOG_BYTES:
        LOG_SERVIDOR.unlink()
    _salida = open(LOG_SERVIDOR, "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr = _salida


def puerto_ocupado(puerto: int) -> bool:
    """Si ya hay algo escuchando: el servidor abierto a mano en una consola, por ejemplo."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", puerto)) == 0


def _corrida_viva() -> Optional[str]:
    from src.db import SessionLocal
    from src.db.ejecuciones import corrida_en_curso

    with SessionLocal() as sesion:
        viva = corrida_en_curso(sesion)
        return str(viva.ejecucion_id) if viva else None


def _administrar(args: argparse.Namespace) -> int:
    from src.programacion import (NOMBRE_TAREA_SERVIDOR, PlataformaNoSoportada, estado_tarea, quitar_servidor,
                                  registrar_servidor, reiniciar_servidor)

    try:
        if args.estado:
            estado = estado_tarea(NOMBRE_TAREA_SERVIDOR)
            if not estado.existe:
                print(f"La tarea '{NOMBRE_TAREA_SERVIDOR}' no está registrada. Créala con: "
                      "uv run scripts/servidor.py --instalar")
            else:
                print(f"Servidor: {'corriendo' if estado.estado == 'Running' else f'detenido ({estado.estado})'}.")
                if estado.ultima:
                    print(f"  Último arranque: {estado.ultima:%Y-%m-%d %H:%M}")
                print(f"  Su salida está en {LOG_SERVIDOR}")
            print(f"  Puerto {PUERTO}: {'responde' if puerto_ocupado(PUERTO) else 'nadie escucha'}.")
            return 0
        if args.quitar:
            quitar_servidor()
            print(f"Servidor detenido y tarea '{NOMBRE_TAREA_SERVIDOR}' eliminada.")
            return 0
        # Instalar y reiniciar detienen el servidor de la tarea, y con él lo que lanzó: no con
        # una corrida a medias (Reglas #8).
        viva = _corrida_viva()
        if viva:
            print(f"Hay una corrida en curso ({viva}): espera a que termine para no cortarla.", file=sys.stderr)
            return 1
        if args.instalar:
            registrar_servidor()
            print(f"Listo: '{NOMBRE_TAREA_SERVIDOR}' está corriendo y vuelve solo al iniciar sesión o si se cae.")
            if puerto_ocupado(PUERTO):
                print(f"Ojo: el puerto {PUERTO} ya responde. Si es un servidor abierto a mano en una consola, "
                      "ciérralo: la tarea lo toma en a lo más 5 minutos.")
            print(f"Su salida queda en {LOG_SERVIDOR}.")
            return 0
        reiniciar_servidor()
        print(f"Servidor reiniciado ('{NOMBRE_TAREA_SERVIDOR}').")
        return 0
    except (PlataformaNoSoportada, RuntimeError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1


def main() -> int:
    parser = argparse.ArgumentParser(description="App web del MTG Price Tracker.")
    parser.add_argument("--puerto", type=int, default=PUERTO)
    parser.add_argument("--abrir", action="store_true", help="Abre el navegador al arrancar.")
    parser.add_argument("--compilar", action="store_true", help="Compila el front antes de arrancar.")
    tarea = parser.add_mutually_exclusive_group()
    tarea.add_argument("--instalar", action="store_true",
                       help="Registra la tarea que lo mantiene corriendo (al iniciar sesión y si se cae) y lo lanza.")
    tarea.add_argument("--reiniciar", action="store_true", help="Reinicia el servidor de la tarea.")
    tarea.add_argument("--estado", action="store_true", help="Muestra si el servidor de la tarea está corriendo.")
    tarea.add_argument("--quitar", action="store_true", help="Detiene el servidor de la tarea y la elimina.")
    tarea.add_argument("--servicio", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()

    # La base es `sqlite:///mtg_tracker.db`, relativa al directorio de trabajo.
    os.chdir(RAIZ)
    sys.path.insert(0, str(RAIZ))

    if args.instalar or args.reiniciar or args.estado or args.quitar:
        return _administrar(args)

    if args.servicio and puerto_ocupado(args.puerto):
        # El guardián lo lanza cada 5 minutos: si el puerto ya está tomado (un servidor abierto
        # a mano), se retira en silencio y vuelve a intentar en el próximo disparo.
        return 0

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
    if args.abrir and not args.servicio:
        threading.Timer(1.5, webbrowser.open, args=(url,)).start()
    # Sin consola, los colores de uvicorn ensucian el log.
    uvicorn.run("src.api:crear_app", factory=True, host="127.0.0.1", port=args.puerto,
                use_colors=False if args.servicio else None)
    return 0


if __name__ == "__main__":
    sys.exit(main())
