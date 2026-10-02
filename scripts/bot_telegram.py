"""
Bot de Telegram: escríbele el nombre de una carta y la busca en todas las tiendas.

    uv run scripts/bot_telegram.py --instalar   # lo deja corriendo siempre (Programador de tareas)
    uv run scripts/bot_telegram.py --estado     # ¿está corriendo?
    uv run scripts/bot_telegram.py --quitar     # lo detiene y elimina la tarea
    uv run scripts/bot_telegram.py              # escucha en esta consola (Ctrl+C para salir)

Usa el mismo `telegram.env` que las alertas y solo responde a ese `chat_id`.
Responde mientras el equipo está despierto: lo que se le escriba con el equipo
suspendido lo responde al despertar (Telegram lo guarda hasta 24 h).

Después de cambiar el código hay que volver a correr `--instalar`, que detiene
la instancia vieja y lanza la nueva.

`--servicio` es lo que llama la tarea: lo mismo que sin argumentos, pero con la
salida en `bot_telegram.log` porque corre sin consola. La lógica está en
`src/bot_telegram.py` y la tarea en `src/programacion.py`.
"""
import argparse
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
# Igual a `src.programacion.LOG_BOT`. Se arma acá porque la salida hay que
# redirigirla ANTES de importar `src`: el logger toma `sys.stdout` al crearse,
# y con `pythonw.exe` ese `sys.stdout` es None.
LOG_BOT = RAIZ / "bot_telegram.log"
# Tope del log del servicio: se acumula entre reinicios para conservar la traza
# de una caída, y se vacía al arrancar si pasa de esto.
TOPE_LOG_BYTES = 5 * 1024 * 1024

if "--servicio" in sys.argv:
    if LOG_BOT.exists() and LOG_BOT.stat().st_size > TOPE_LOG_BYTES:
        LOG_BOT.unlink()
    _salida = open(LOG_BOT, "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr = _salida

sys.path.insert(0, str(RAIZ))

from src.bot_telegram import TokenInvalido, escuchar  # noqa: E402
from src.programacion import (  # noqa: E402
    NOMBRE_TAREA_BOT,
    PlataformaNoSoportada,
    estado_tarea,
    quitar_bot,
    registrar_bot,
)


def _mostrar_estado() -> None:
    estado = estado_tarea(NOMBRE_TAREA_BOT)
    if not estado.existe:
        print(f"La tarea '{NOMBRE_TAREA_BOT}' no está registrada. Créala con: "
              "uv run scripts/bot_telegram.py --instalar")
        return
    corriendo = "escuchando" if estado.estado == "Running" else f"detenido ({estado.estado})"
    print(f"Bot de Telegram: {corriendo}.")
    if estado.ultima:
        print(f"  Último arranque: {estado.ultima:%Y-%m-%d %H:%M}")
    print(f"  Su salida está en {LOG_BOT}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Bot de Telegram del MTG Price Tracker.")
    grupo = parser.add_mutually_exclusive_group()
    grupo.add_argument("--instalar", action="store_true",
                       help="Registra la tarea que lo mantiene corriendo y lo lanza.")
    grupo.add_argument("--estado", action="store_true", help="Muestra si el bot está corriendo.")
    grupo.add_argument("--quitar", action="store_true", help="Detiene el bot y elimina su tarea.")
    grupo.add_argument("--servicio", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    try:
        if args.instalar:
            registrar_bot()
            print(f"Listo: '{NOMBRE_TAREA_BOT}' está corriendo y vuelve solo si se cae o al iniciar sesión.")
            print("Escríbele el nombre de una carta al bot para probarlo.")
            print(f"Su salida queda en {LOG_BOT}.")
            return 0
        if args.estado:
            _mostrar_estado()
            return 0
        if args.quitar:
            quitar_bot()
            print(f"Bot detenido y tarea '{NOMBRE_TAREA_BOT}' eliminada.")
            return 0
    except (PlataformaNoSoportada, RuntimeError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1

    try:
        escuchar()
    except KeyboardInterrupt:
        return 0
    except (TokenInvalido, RuntimeError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
