"""
Punto de entrada del tracker.

    uv run main.py                          # todas las tiendas activas
    uv run main.py --tienda https://x.cl    # solo esas (se puede repetir)
    uv run main.py --forzar                 # aunque haya una corrida `en_curso`

Ya no hay configuración acá. Las tiendas salen de `dim_tiendas` (las que tienen
`activa`), el catálogo de cartas de `dim_wishlist` y la tasa CLP/USD de
`dim_tasa_cambio`; el pipeline las lee al arrancar y aborta si falta alguna.

`--tienda` acota una corrida puntual sin tocar la configuración: sirve para
reintentar una sola tienda que falló, o para saltarse las que ya se
actualizaron hoy. Para dejar una fuera de forma permanente —una que bajó el
stock, por ejemplo— conviene desactivarla en el dashboard en vez de repetir
este flag en cada corrida.

El disparo es exclusivo entre procesos: si `dim_ejecucion` tiene una corrida
viva —del dashboard, de otra consola o del Programador de tareas— esta aborta
con código de salida distinto de cero. `--forzar` existe para cuando esa
corrida es el rastro de una que murió de un corte.

Para administrar el catálogo y las tiendas:
    uv run scripts/servidor.py --abrir   # app web, sección Ajustes
    uv run scripts/sembrar_catalogo.py   # siembra inicial (idempotente)
    uv run scripts/programar_corrida.py  # corrida diaria en el Programador de tareas

El "cómo" del proceso —motores de extracción, concurrencia, sincronización de
dimensiones y carga— vive en `src/pipeline.py`.
"""

import argparse
from typing import List, Optional

from src.pipeline import ejecutar_pipeline
from src.utils.energia import mantener_despierto


def parsear_argumentos(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Extrae y carga los precios del mercado secundario de MTG.",
    )
    parser.add_argument(
        "--tienda",
        action="append",
        dest="tiendas",
        metavar="URL",
        help=(
            "Limita la corrida a esta tienda. Se puede repetir. "
            "Si se omite, se recorren todas las activas de `dim_tiendas`."
        ),
    )
    parser.add_argument(
        "--forzar",
        action="store_true",
        help=(
            "Corre aunque `dim_ejecucion` tenga una corrida `en_curso` reciente. "
            "Solo si sabes que esa corrida murió: dos pipelines a la vez se pelean la base."
        ),
    )
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> None:
    args = parsear_argumentos(argv)
    # Una corrida congelada por una suspensión parece muerta a quien la mire por
    # el reloj, y se pierden horas (2026-11-07: 4 h 48 min). Ver `src/utils/energia.py`.
    with mantener_despierto("la corrida de precios"):
        ejecutar_pipeline(tiendas_target=args.tiendas, forzar=args.forzar)


if __name__ == "__main__":
    main()
