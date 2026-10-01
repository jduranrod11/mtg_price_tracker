"""
Manda por Telegram las alertas de una corrida, o prueba la configuración.

    uv run scripts/enviar_alertas.py --prueba        # manda "hola" al chat configurado
    uv run scripts/enviar_alertas.py                 # alertas de la última corrida
    uv run scripts/enviar_alertas.py --ver           # solo imprime el mensaje, no lo manda
    uv run scripts/enviar_alertas.py 20260915_173717 # alertas de esa corrida

Configuración: `telegram.env` en la raíz del proyecto (fuera de git), con
`bot_token=` (lo da @BotFather) y `chat_id=` (escribile al bot y consulta
https://api.telegram.org/bot<token>/getUpdates para ver tu id).

El pipeline manda estas alertas solo al cerrar cada corrida; este script sirve
para probar el bot y para repetir un envío a mano.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.alertas import (  # noqa: E402
    ARCHIVO_CONFIG,
    construir_alertas,
    enviar_telegram,
    formatear_mensaje,
    leer_config,
)
from src.db import SessionLocal, engine, listar_ejecuciones  # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Alertas por Telegram del MTG Price Tracker.")
    parser.add_argument("ejecucion_id", nargs="?", help="Corrida a resumir (por defecto, la última).")
    parser.add_argument("--prueba", action="store_true", help="Manda un mensaje de prueba y termina.")
    parser.add_argument("--ver", action="store_true", help="Imprime el mensaje sin mandarlo.")
    args = parser.parse_args(argv)

    config = leer_config()
    if config is None and not args.ver:
        print(f"Falta `{ARCHIVO_CONFIG.name}` con `bot_token=` y `chat_id=`.", file=sys.stderr)
        return 1

    if args.prueba:
        enviar_telegram(config, "🃏 <b>MTG Price Tracker</b>: el bot está configurado.")
        print("Mensaje de prueba enviado.")
        return 0

    ejecucion_id = args.ejecucion_id
    if ejecucion_id is None:
        with SessionLocal() as session:
            corridas = listar_ejecuciones(session, limite=1)
        if not corridas:
            print("No hay corridas en dim_ejecucion.", file=sys.stderr)
            return 1
        ejecucion_id = corridas[0].ejecucion_id

    mensaje = formatear_mensaje(construir_alertas(engine, ejecucion_id))
    if args.ver:
        print(mensaje)
        return 0
    enviar_telegram(config, mensaje)
    print(f"Alertas de la corrida {ejecucion_id} enviadas.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
