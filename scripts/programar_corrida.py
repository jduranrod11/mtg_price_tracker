"""
Programa la corrida diaria del tracker en el Programador de tareas de Windows.

    uv run scripts/programar_corrida.py                 # todos los días a las 08:00
    uv run scripts/programar_corrida.py --hora 22:30    # a otra hora
    uv run scripts/programar_corrida.py --estado        # ¿está programada? ¿cuándo corre?
    uv run scripts/programar_corrida.py --quitar        # la elimina

`--ejecutar` es lo que la tarea llama: corre `main.py` desde la raíz del
proyecto con la salida en `ultima_corrida_programada.log`, muestra en la ventana
el avance de cada tienda y devuelve su código de salida. Se salta sola si ya hubo
una corrida completa reciente, y da unos segundos para saltarla antes de empezar
(ver `src/consola_corrida.py`). No hace falta llamarlo a mano, salvo para probar
que la tarea va a funcionar:

    uv run scripts/programar_corrida.py --ejecutar --sin-pausa   # parte ya y cierra al terminar
    uv run scripts/programar_corrida.py --ejecutar --repetir     # aunque haya una corrida reciente

La lógica vive en `src/programacion.py`; este archivo es solo la consola.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.programacion import (  # noqa: E402
    HORA_DEFECTO,
    LOG_CORRIDA_PROGRAMADA,
    NOMBRE_TAREA,
    PlataformaNoSoportada,
    ejecutar_corrida_programada,
    estado_tarea,
    quitar,
    registrar,
    validar_hora,
)


def _mostrar_estado() -> None:
    estado = estado_tarea()
    if not estado.existe:
        print(f"La tarea '{NOMBRE_TAREA}' no está registrada. Créala con: uv run scripts/programar_corrida.py")
        return
    print(f"Tarea '{NOMBRE_TAREA}': {estado.estado}, todos los días a las {estado.hora}.")
    if estado.proxima:
        print(f"  Próxima corrida: {estado.proxima:%Y-%m-%d %H:%M}")
    if estado.ultima:
        resultado = "bien" if estado.ultimo_resultado == 0 else f"con código {estado.ultimo_resultado}"
        print(f"  Última corrida:  {estado.ultima:%Y-%m-%d %H:%M} (terminó {resultado})")
        print(f"  Su salida está en {LOG_CORRIDA_PROGRAMADA}")
    else:
        print("  Todavía no corrió ninguna vez.")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Corrida diaria del MTG Price Tracker.")
    grupo = parser.add_mutually_exclusive_group()
    grupo.add_argument("--estado", action="store_true", help="Muestra si la tarea existe y cuándo corre.")
    grupo.add_argument("--quitar", action="store_true", help="Elimina la tarea programada.")
    grupo.add_argument("--ejecutar", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--hora", default=HORA_DEFECTO, metavar="HH:MM",
                        help=f"Hora local de la corrida diaria (por defecto {HORA_DEFECTO}).")
    parser.add_argument("--sin-pausa", action="store_true",
                        help="Con --ejecutar: parte sin la espera inicial y cierra la ventana al terminar.")
    parser.add_argument("--repetir", action="store_true",
                        help="Con --ejecutar: corre aunque haya una corrida completa reciente.")
    args = parser.parse_args(argv)

    if args.ejecutar:
        return ejecutar_corrida_programada(
            saltar_si_reciente=not args.repetir,
            segundos_para_saltar=0 if args.sin_pausa else None,
            segundos_para_cerrar=0 if args.sin_pausa else None,
        )

    try:
        if args.estado:
            _mostrar_estado()
        elif args.quitar:
            quitar()
            print(f"Tarea '{NOMBRE_TAREA}' eliminada.")
        else:
            hora = validar_hora(args.hora)
            registrar(hora)
            print(f"Listo: '{NOMBRE_TAREA}' corre todos los días a las {hora}.")
            print("Si el equipo está apagado o dormido a esa hora, corre al encenderse.")
            print(f"La salida de cada corrida queda en {LOG_CORRIDA_PROGRAMADA}.")
            print("Recuerda que el pase de Card Kingdom se renueva aparte: uv run scripts/renovar_pase.py")
    except (PlataformaNoSoportada, ValueError, RuntimeError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
