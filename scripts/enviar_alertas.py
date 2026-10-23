"""
Manda por Telegram las alertas de una corrida, o prueba la configuración.

    uv run scripts/enviar_alertas.py --prueba        # manda "hola" al chat configurado
    uv run scripts/enviar_alertas.py                 # alertas de la última corrida
    uv run scripts/enviar_alertas.py --ver           # solo imprime el mensaje de texto, no lo manda
    uv run scripts/enviar_alertas.py --imagen a.png  # guarda la imagen, la leyenda y los botones, no los manda
    uv run scripts/enviar_alertas.py 20260915_173717 # alertas de esa corrida

Configuración: `telegram.env` en la raíz del proyecto (fuera de git), con
`bot_token=` (lo da @BotFather) y `chat_id=` (escribile al bot y consulta
https://api.telegram.org/bot<token>/getUpdates para ver tu id).

La alerta va como imagen con leyenda y botones; el texto es el respaldo si la
imagen no sale. El pipeline manda estas alertas solo al cerrar cada corrida; este script sirve
para probar el bot y para repetir un envío a mano.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.alertas import (  # noqa: E402
    ARCHIVO_CONFIG,
    botones_corrida,
    construir_alertas,
    enviar_telegram,
    formatear_mensaje,
    leer_config,
    leyenda_corrida,
    mandar_alerta,
    url_app_movil,
)
from src.db import SessionLocal, engine, listar_ejecuciones  # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Alertas por Telegram del MTG Price Tracker.")
    parser.add_argument("ejecucion_id", nargs="?", help="Corrida a resumir (por defecto, la última).")
    parser.add_argument("--prueba", action="store_true", help="Manda un mensaje de prueba y termina.")
    parser.add_argument("--ver", action="store_true", help="Imprime el mensaje de texto sin mandarlo.")
    parser.add_argument("--imagen", type=Path, metavar="RUTA",
                        help="Guarda la imagen en RUTA e imprime leyenda y botones, sin mandar nada.")
    args = parser.parse_args(argv)

    config = leer_config()
    if config is None and not (args.ver or args.imagen):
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

    alertas = construir_alertas(engine, ejecucion_id)
    if args.ver:
        print(formatear_mensaje(alertas))
        return 0
    if args.imagen:
        from src.imagenes_telegram import dibujar_corrida, imagenes_de_cartas

        args.imagen.write_bytes(dibujar_corrida(alertas, imagenes_de_cartas(alertas.mercado.mejores)))
        print(f"Imagen guardada en {args.imagen}.\n\n{leyenda_corrida(alertas)}\n")
        for texto, url in botones_corrida(alertas, url_app_movil()):
            print(f"[{texto}] -> {url}")
        return 0
    como = mandar_alerta(config, alertas, url_app_movil())
    print(f"Alertas de la corrida {ejecucion_id} enviadas ({como}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
