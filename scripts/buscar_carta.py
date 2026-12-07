"""
Busca UNA carta en todas las tiendas, sin agregarla a la wishlist.

    uv run scripts/buscar_carta.py "Heliod, Sun-Crowned"        # cualquier impresión
    uv run scripts/buscar_carta.py "Dwight Schrute, Hay King"   # esa impresión (SLD #2165)
    uv run scripts/buscar_carta.py "Sol Ring" --tienda https://www.catlotus.cl
    uv run scripts/buscar_carta.py "Dwight Schrute, Hay King" --todas

El nombre se resuelve en Scryfall, así que acepta errores de tipeo y también el
nombre alternativo de una impresión (un `flavor_name`, como las Secret Lair de
The Office). Pedir el alternativo es pedir ESA impresión: las demás se muestran
aparte y no compiten por el mejor precio.

No escribe en la base: no abre corrida ni toca `fact_precios`. La lógica está en
`src/busqueda.py`.
"""
import argparse
import logging
import math
import sys
from pathlib import Path
from typing import List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd  # noqa: E402

from src.analytics.dolar_efectivo import (  # noqa: E402
    CANASTA_CARTAS,
    MOTIVO_IMPRESION,
    TOLERANCIA_PREFERENCIA,
)
from src.utils.parsers import marco_de  # noqa: E402
from src.busqueda import (  # noqa: E402
    MOTIVO_SIN_NUMERO,
    CartaNoEncontrada,
    ResultadoBusqueda,
    buscar_carta,
    resolver_carta,
)
from src.db import (  # noqa: E402
    SessionLocal,
    SinTiendasActivas,
    TasaCambioNoDisponible,
    engine,
    obtener_tasa_vigente,
    obtener_tiendas_activas,
    resolver_seleccion,
)


def _pesos(valor) -> str:
    if valor is None or (isinstance(valor, float) and math.isnan(valor)):
        return "—"
    return f"${valor:,.0f}".replace(",", ".")


def _numero(valor, decimales: int = 0) -> str:
    if valor is None or (isinstance(valor, float) and math.isnan(valor)):
        return "—"
    return f"{valor:,.{decimales}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _enlace(oferta: pd.Series) -> str:
    """La URL de la oferta; catlotus no publica enlace, así que cae al título."""
    url = oferta.get("URL_Oferta")
    return url if isinstance(url, str) and url else oferta["Titulo"]


def _tabla(filas: List[List[str]], cabecera: List[str]) -> str:
    anchos = [max(len(str(c)) for c in columna) for columna in zip(cabecera, *filas)]
    lineas = ["  ".join(str(c).ljust(a) for c, a in zip(cabecera, anchos))]
    lineas.append("  ".join("-" * a for a in anchos))
    lineas += ["  ".join(str(c).ljust(a) for c, a in zip(fila, anchos)) for fila in filas]
    return "\n".join(lineas)


def _filas_locales(df: pd.DataFrame, con_medida: bool) -> List[List[str]]:
    filas = []
    for _, o in df.iterrows():
        fila = [
            o["Tienda"], o["Edicion"] or "—", f"{o['Idioma']}/{o['Estado']}", o["Acabado"],
            _pesos(o["Precio_CLP"]),
        ]
        if con_medida:
            fila += [_pesos(o["Precio_Total_CLP"]), _numero(o["Dolar_Efectivo"]), o["Evaluación"] or "—"]
        stock = o.get("Stock")
        fila += ["—" if stock is None or pd.isna(stock) else int(stock), _enlace(o)]
        filas.append(fila)
    return filas


def imprimir(resultado: ResultadoBusqueda, todas: bool) -> None:
    carta = resultado.carta
    print()
    if carta.impresion:
        i = carta.impresion
        print(f"Carta: {carta.nombre} — impresión {i.set_code.upper()} #{i.numero} \"{i.nombre_alterno}\"")
    else:
        print(f"Carta: {carta.nombre} (cualquier impresión)")
    print(f"Consultas: {', '.join(carta.consultas)}")
    fecha = resultado.benchmark_fecha.isoformat() if resultado.benchmark_fecha else "sin Card Kingdom"
    print(f"Tasa CLP/USD: {_numero(resultado.tasa_usd_clp, 2)} · pricelist de Card Kingdom: {fecha}")
    for error in resultado.errores:
        print(f"  ! {error}")

    df = resultado.ofertas
    if df.empty:
        print("\nNinguna tienda tiene la carta en stock (EN/ES, NM/LP).")
        return

    es_ck = df["Tienda"].str.contains("cardkingdom", case=False)
    elegible = df["Elegible"].astype(bool)

    # La más barata por acabado, estado y marco: es contra la que mide el benchmark
    # (`_emparejar_benchmark`, una Showcase contra la Showcase), y listar las 30 impresiones de CK es ruido.
    ck = (
        df[es_ck & elegible].assign(Marco=lambda d: d["Variantes"].map(marco_de) if "Variantes" in d else "")
        .sort_values("Precio_CLP")
        .drop_duplicates(["Acabado", "Estado", "Marco"]).sort_values(["Marco", "Acabado", "Estado"])
    )
    print("\nReferencia Card Kingdom (benchmark, la más barata por acabado, estado y marco):")
    if ck.empty:
        print("  sin precio para esta impresión.")
    else:
        print(_tabla(
            [[o["Marco"] or "—", o["Acabado"], o["Estado"], f"US${o['Precio_CLP'] / resultado.tasa_usd_clp:,.2f}",
              _pesos(o["Precio_CLP"]), "—" if pd.isna(o["Stock"]) else int(o["Stock"])]
             for _, o in ck.iterrows()],
            ["Marco", "Acabado", "Estado", "USD", "CLP", "Stock"],
        ))

    locales = df[~es_ck]
    candidatas = locales[elegible[~es_ck]].sort_values("Precio_Total_CLP")
    titulo = "Ofertas de esta impresión" if carta.impresion else "Ofertas"
    print(f"\n{titulo} (total = precio + comisión + entrega prorrateada):")
    if candidatas.empty:
        print("  ninguna.")
    else:
        print(_tabla(
            _filas_locales(candidatas, con_medida=True),
            ["Tienda", "Edición", "Id/Est", "Acabado", "Precio", "Total", "DE", "Evaluación", "Stock", "Enlace"],
        ))

    dudosas = locales[locales["Motivo_Descarte"] == MOTIVO_SIN_NUMERO].sort_values("Precio_CLP")
    if not dudosas.empty:
        print(f"\nPuede ser esta impresión — la tienda no publica el número (abre el enlace):")
        print(_tabla(
            _filas_locales(dudosas, con_medida=False),
            ["Tienda", "Edición", "Id/Est", "Acabado", "Precio", "Stock", "Enlace"],
        ))

    otras = locales[~elegible[~es_ck] & (locales["Motivo_Descarte"] != MOTIVO_SIN_NUMERO)]
    if not otras.empty:
        if todas:
            print("\nOtras impresiones o descartadas (no compiten):")
            filas = _filas_locales(otras.sort_values("Precio_CLP"), con_medida=False)
            for fila, motivo in zip(filas, otras.sort_values("Precio_CLP")["Motivo_Descarte"]):
                fila.insert(5, motivo)
            print(_tabla(filas, ["Tienda", "Edición", "Id/Est", "Acabado", "Precio", "Motivo", "Stock", "Enlace"]))
        else:
            de_otra = int((otras["Motivo_Descarte"] == MOTIVO_IMPRESION).sum())
            print(f"\n{len(otras)} oferta(s) más no compiten ({de_otra} de otra impresión). Usa --todas para verlas.")

    if resultado.descartadas_idioma_estado:
        print(f"{resultado.descartadas_idioma_estado} oferta(s) descartadas por idioma o estado (solo EN/ES, NM/LP).")

    mejor = resultado.mejor
    if mejor is not None:
        print(
            f"\nMejor compra: {mejor['Tienda']} · {mejor['Idioma']}/{mejor['Estado']} {mejor['Acabado']} · "
            f"{_pesos(mejor['Precio_CLP'])} (total {_pesos(mejor['Precio_Total_CLP'])}) · "
            f"DE {_numero(mejor['Dolar_Efectivo'])} {mejor['Evaluación']} · "
            f"{mejor['Preferencia']}, comparación {mejor['Comparabilidad']}"
        )
        print(f"  {_enlace(mejor)}")


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Busca una carta en todas las tiendas, sin la wishlist.")
    parser.add_argument("nombre", nargs="+", help="Nombre de la carta, o el alternativo de una impresión.")
    parser.add_argument("--tienda", action="append", dest="tiendas", metavar="URL",
                        help="Solo esta tienda (se puede repetir). Por defecto, todas las activas.")
    parser.add_argument("--canasta", type=int, default=CANASTA_CARTAS,
                        help=f"Cartas entre las que se reparte la entrega (por defecto {CANASTA_CARTAS}).")
    parser.add_argument("--tolerancia", type=float, default=TOLERANCIA_PREFERENCIA,
                        help="Tolerancia de la preferencia de compra, como fracción (por defecto "
                             f"{TOLERANCIA_PREFERENCIA}).")
    parser.add_argument("--todas", action="store_true", help="Muestra también las otras impresiones.")
    parser.add_argument("--detalle", action="store_true", help="Muestra el avance de cada tienda.")
    args = parser.parse_args(argv)

    if not args.detalle:
        # El avance por carta es para el tablero de una corrida; acá es ruido.
        # Los WARNING (pase vencido, bloqueos) sí se ven.
        for nombre in list(logging.root.manager.loggerDict):
            if nombre.startswith(("src.extractors", "src.pipeline", "src.db")):
                logging.getLogger(nombre).setLevel(logging.WARNING)

    nombre = " ".join(args.nombre)
    try:
        carta = resolver_carta(nombre)
    except CartaNoEncontrada as e:
        print(e, file=sys.stderr)
        return 1

    try:
        with SessionLocal() as session:
            tiendas = (
                resolver_seleccion(session, args.tiendas) if args.tiendas
                else obtener_tiendas_activas(session)
            )
            tasa = obtener_tasa_vigente(session)
    except (SinTiendasActivas, TasaCambioNoDisponible) as e:
        print(e, file=sys.stderr)
        return 1

    print(f"Buscando '{carta.nombre}' en {len(tiendas)} tienda(s)...")
    resultado = buscar_carta(carta, tiendas, tasa, engine, canasta=args.canasta, tolerancia=args.tolerancia)
    imprimir(resultado, args.todas)
    return 0


if __name__ == "__main__":
    sys.exit(main())
