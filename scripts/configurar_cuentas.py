"""
Activa el login de la app y registra quién puede entrar (`cuentas.md`).

    uv run scripts/configurar_cuentas.py --proyecto mtg-tracker-123 --api-key AIza... --admin tu@gmail.com
    uv run scripts/configurar_cuentas.py --persona Mari=mari@gmail.com --persona Adriano=adri@gmail.com
    uv run scripts/configurar_cuentas.py --quitar Adriano        # ya no puede entrar (sus datos quedan)
    uv run scripts/configurar_cuentas.py --rotar-secreto         # cierra todas las sesiones abiertas
    uv run scripts/configurar_cuentas.py --estado

La primera forma escribe `auth.env` (fuera de git) con un secreto al azar para firmar las sesiones, y
le pone tu correo a la persona "Pepe" (`--admin-persona` para otra). La segunda le pone correo a cada
amigo: solo entran los correos registrados. Desde la app, el administrador hace lo mismo en el menú
de «quién soy» (nombre y correo). Sin `auth.env` la app no pide login.

Reiniciar el servidor después de cambiar `auth.env`: se lee al arrancar.
"""
import argparse
import secrets
import sys
from pathlib import Path
from typing import List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.api import acceso  # noqa: E402
from src.db import SessionLocal  # noqa: E402
from src.db.personas import crear_persona, listar_personas, quitar_correo  # noqa: E402


def escribir_config(proyecto: str, api_key: str, admin: str, forzar: bool) -> None:
    ruta = acceso.ARCHIVO_CONFIG
    if ruta.exists() and not forzar:
        sys.exit(f"{ruta} ya existe: usa --forzar para reemplazarlo (las sesiones abiertas se cierran).")
    ruta.write_text(
        "# Login de la app (`cuentas.md`). Fuera de git: el secreto firma las sesiones.\n"
        f"firebase_proyecto={proyecto}\nfirebase_api_key={api_key}\n"
        f"secreto_sesion={secrets.token_urlsafe(48)}\nadministradores={admin.strip().lower()}\n",
        encoding="utf-8",
    )
    print(f"Escrito {ruta}. Administrador: {admin}.")


def rotar_secreto() -> None:
    """Un secreto nuevo invalida todas las cookies: el que se haya quedado con una (un PC prestado,
    un navegador robado) tiene que volver a entrar con Google, y solo entra si su correo sigue."""
    ruta = acceso.ARCHIVO_CONFIG
    if not ruta.exists():
        sys.exit(f"No hay {ruta}: el login está apagado.")
    lineas = [f"secreto_sesion={secrets.token_urlsafe(48)}" if linea.startswith("secreto_sesion=") else linea
              for linea in ruta.read_text(encoding="utf-8").splitlines()]
    ruta.write_text("\n".join(lineas) + "\n", encoding="utf-8")
    print("Secreto nuevo: todas las sesiones se cierran al reiniciar el servidor.")


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Activa el login de la app y registra quién puede entrar.")
    parser.add_argument("--proyecto", help="El id del proyecto de Firebase")
    parser.add_argument("--api-key", help="La apiKey de la app web de Firebase (es pública)")
    parser.add_argument("--admin", help="Tu correo de Google: el administrador")
    parser.add_argument("--admin-persona", default="Pepe", help="Tu persona en la app (por defecto, Pepe)")
    parser.add_argument("--persona", action="append", default=[], metavar="NOMBRE=CORREO",
                        help="Le pone correo a una persona (la crea si no existe); se puede repetir")
    parser.add_argument("--quitar", action="append", default=[], metavar="NOMBRE",
                        help="Le quita el correo a una persona: ya no entra (se puede repetir)")
    parser.add_argument("--rotar-secreto", action="store_true", help="Cierra todas las sesiones abiertas")
    parser.add_argument("--forzar", action="store_true", help="Reemplaza un auth.env que ya existe")
    parser.add_argument("--estado", action="store_true", help="Muestra quién puede entrar y sale")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")

    personas = list(args.persona)
    if args.admin and not args.proyecto:
        sys.exit("--admin va con --proyecto y --api-key (activar el login). Para agregar a alguien: --persona.")
    if args.rotar_secreto:
        rotar_secreto()
    if args.proyecto or args.api_key:
        if not (args.proyecto and args.api_key and args.admin):
            sys.exit("Para activar el login hacen falta --proyecto, --api-key y --admin.")
        escribir_config(args.proyecto, args.api_key, args.admin, args.forzar)
        personas.insert(0, f"{args.admin_persona}={args.admin}")

    with SessionLocal() as sesion:
        for entrada in personas:
            if "=" not in entrada:
                sys.exit(f"'{entrada}': usa NOMBRE=CORREO.")
            nombre, correo = (x.strip() for x in entrada.split("=", 1))
            try:
                crear_persona(sesion, nombre, correo)
            except ValueError as e:
                sys.exit(str(e))
            print(f"{nombre}: {correo.lower()}")
        for nombre in args.quitar:
            print(f"{nombre}: {'ya no puede entrar' if quitar_correo(sesion, nombre) else 'no tenía correo'}")
        config = acceso.leer_config()
        print(f"\nLogin {'activo' if config else 'apagado (sin auth.env)'}.")
        for p in listar_personas(sesion):
            rol = "administrador" if config and p["correo"] in config.administradores else ("puede entrar" if p["correo"] else "sin correo: no entra")
            print(f"  {p['nombre']:<12} {p['correo'] or '—':<32} {rol}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
