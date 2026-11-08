"""
Sondea un set entero en las tiendas chilenas, sin agregarlo a la wishlist.

    uv run scripts/sondear_set.py mbc                    # sistema + tiendas externas + WhatsApp
    uv run scripts/sondear_set.py mbc --solo-sistema     # solo las tiendas activas del sistema
    uv run scripts/sondear_set.py mbc --carta "Arzakon"  # acotado a esas cartas (se puede repetir)
    uv run scripts/sondear_set.py mbc --comparar         # solo compara los dos últimos sondeos

El código del set es el de Scryfall (scryfall.com/sets/<código>). No escribe en
la base: deja `referencia.csv` y `ofertas.csv` en `reportes/sondeo_<set>/<fecha>/`
y compara con el sondeo anterior. Tarda ~20 min con un set de 80 cartas, casi
todo en las tiendas del sistema. La lógica está en `src/sondeo_set.py`.
"""
import argparse
import logging
import math
import sys
from pathlib import Path
from typing import List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd  # noqa: E402
import requests  # noqa: E402

from src.cerrojo_sondeo import sondeo_registrado  # noqa: E402
from src.db import SessionLocal, corrida_en_curso, engine, obtener_tasa_vigente, obtener_tiendas_activas  # noqa: E402
from src.sondeo_set import (  # noqa: E402
    carpeta_sondeos,
    cargar_set,
    guardar,
    normalizar,
    resultados,
    sondear,
    sondeo_anterior,
    sondeos_completos,
)
from src.utils.energia import mantener_despierto  # noqa: E402

MAXIMO_FILAS = 15


def _pesos(valor) -> str:
    if valor is None or (isinstance(valor, float) and math.isnan(valor)):
        return "—"
    return f"${valor:,.0f}".replace(",", ".")


def _ofertas(df: pd.DataFrame) -> List[str]:
    return [f"  #{o['N']} {o['Carta']} — {o['Fuente']}: {_pesos(o['Precio_CLP'])} · {o['Titulo']}"
            + (f"\n      {o['URL']}" if isinstance(o["URL"], str) else "")
            for _, o in df.head(MAXIMO_FILAS).iterrows()]


def resumen(carpeta: Path, anterior: Optional[Path], avisos: List[str]) -> str:
    datos = resultados(carpeta, anterior)
    del_set, dudosas = datos["del_set"], datos["dudosas"]
    lineas = [f"Sondeo {carpeta.parent.name.removeprefix('sondeo_')} · {carpeta.name}",
              f"Cartas con oferta del set: {del_set['Carta'].nunique()} de {len(datos['referencia'])}"
              f" ({len(del_set)} ofertas)"]
    if len(del_set):
        lineas.append("Ofertas del set (más baratas primero):")
        lineas += _ofertas(del_set)
    if len(dudosas):
        lineas.append("Dudosas (declaran el set pero no el número; abrir el enlace):")
        lineas += _ofertas(dudosas)
    lineas.append(f"tcgmatch: {len(datos['con_publicaciones'])} fichas con publicaciones "
                  f"de {datos['fichas']} encontradas")

    cambios = datos["cambios"]
    if cambios is None:
        lineas.append("Sin sondeo anterior con que comparar.")
    else:
        lineas.append(f"Contra el sondeo {anterior.name}:")
        lineas.append(f"  Ofertas del set nuevas: {len(cambios['nuevas'])} · ya no están: {len(cambios['idas'])}")
        lineas += _ofertas(cambios["nuevas"])
        if cambios["mediana_cambio_pct"] is not None:
            lineas.append(f"  Referencia tcgmatch: mediana {cambios['mediana_cambio_pct']:+.1f}%. Lo que más se movió:")
            for _, r in cambios["referencias"].head(8).iterrows():
                lineas.append(f"    #{r['N']} {r['Carta']}: {_pesos(r['Antes'])} → "
                              f"{_pesos(r['tcgmatch_Ref_CLP'])} ({r['Cambio_Pct']:+.0f}%)")
    lineas += [f"Aviso: {a}" for a in avisos]
    lineas.append(f"Archivos: {carpeta}")
    return "\n".join(lineas)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Sondea un set entero en las tiendas, sin la wishlist.")
    parser.add_argument("set_code", help="Código del set en Scryfall, por ejemplo mbc")
    parser.add_argument("--solo-sistema", action="store_true", help="Sin tiendas externas ni WhatsApp")
    parser.add_argument("--carta", action="append", dest="cartas", metavar="NOMBRE",
                        help="Acota el sondeo a esa carta del set (se puede repetir)")
    parser.add_argument("--comparar", action="store_true", help="No sale a las tiendas: compara los dos últimos")
    parser.add_argument("-v", "--verbose", action="store_true", help="Muestra el avance por carta")
    args = parser.parse_args(argv)
    set_code = args.set_code.lower()
    sys.stdout.reconfigure(encoding="utf-8")

    if args.comparar:
        previas = sondeos_completos(set_code)
        if not previas:
            print(f"No hay sondeos de '{set_code}' en {carpeta_sondeos(set_code)}.")
            return 1
        print(resumen(previas[-1], sondeo_anterior(set_code, previas[-1].name), []))
        return 0

    if not args.verbose:
        # Cada módulo tiene su logger con nivel propio (`get_logger`), así que se
        # bajan uno por uno, como `silenciar_avance` del bot. Los WARNING siguen.
        for nombre in list(logging.root.manager.loggerDict):
            if nombre.startswith(("src.extractors", "src.pipeline", "src.db")):
                logging.getLogger(nombre).setLevel(logging.WARNING)

    try:
        set_nombre, cartas = cargar_set(set_code)
    except requests.HTTPError as e:
        if e.response is not None and e.response.status_code == 404:
            print(f"Scryfall no tiene un set con el código '{set_code}'.")
            return 1
        raise
    if args.cartas:
        pedidas = {normalizar(n) for n in args.cartas}
        cartas = [c for c in cartas if normalizar(c.nombre) in pedidas]
        if not cartas:
            print(f"Ninguna de esas cartas es de {set_nombre}.")
            return 1
    with SessionLocal() as session:
        tiendas = obtener_tiendas_activas(session)
        tasa = obtener_tasa_vigente(session)
        # Una corrida viva recorre las mismas tiendas (src/cerrojo_sondeo.py). La
        # app web ya lo revisa antes de lanzar; la consola no pasaba por ahí.
        viva = corrida_en_curso(session)
    if viva is not None:
        print(f"Hay una corrida en curso ({viva.ejecucion_id}): el sondeo recorre las mismas "
              "tiendas y juntos serían el doble de carga. Espera a que termine.")
        return 1

    print(f"Sondeando {set_nombre} ({len(cartas)} cartas, "
          f"{sum(c.reimpresion for c in cartas)} reimpresiones)...")
    # ~20 min contra las tiendas: que una suspensión no lo congele a medias, y
    # que una corrida que parta mientras tanto sepa que hay un sondeo vivo.
    with mantener_despierto(f"el sondeo de {set_nombre}"), sondeo_registrado(set_code):
        resultado = sondear(set_code, set_nombre, cartas, tiendas, tasa, engine, externas=not args.solo_sistema)
    carpeta = guardar(resultado, parcial=bool(args.cartas))
    texto = resumen(carpeta, sondeo_anterior(set_code, carpeta.name), resultado.avisos)
    (carpeta / "resumen.txt").write_text(texto, encoding="utf-8")
    print(texto)
    return 0


if __name__ == "__main__":
    sys.exit(main())
