"""
Mide si cada tienda responde desde esta red: la fase 0 de la migración a Google Cloud.

    uv run scripts/medir_red.py                      # las tiendas del sistema, tres cartas
    uv run scripts/medir_red.py --carta "Sol Ring"   # otra carta (se puede repetir)
    uv run scripts/medir_red.py --tienda https://cardnexus.cl

Corre los extractores reales (`src.busqueda.extraer`), una tienda a la vez y con pausa entre
tiendas, y no necesita la base: así se puede correr igual en este PC (la línea base) y en
Google Cloud Shell (las IPs de Google), y comparar. Card Kingdom no se mide: su pase está atado
a la IP de este PC y se queda acá (Reglas #1).

Guarda `medicion_red_<ip>_<fecha>.json` con lo medido por tienda y carta: ofertas, errores
y segundos. No escribe en la base ni en ningún otro archivo del proyecto.
"""
import argparse
import json
import logging
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.busqueda import CartaResuelta, extraer  # noqa: E402

# Las tiendas activas del sistema el 2026-11-21, sin Card Kingdom. Fijas a propósito: en Cloud
# Shell no hay base de la que leerlas.
TIENDAS = [
    "https://cardnexus.cl", "https://www.cartaslafortaleza.cl", "https://www.cartasmagicsur.cl",
    "https://www.catlotus.cl", "https://gameofmagicsingles.cl", "https://gamequest.cl",
    "https://www.magic4ever.cl", "https://marketplace.scry.cl", "https://www.oasisgames.cl",
    "https://www.paytowin.cl", "https://www.reino-eldrazi.cl", "https://rhysticbazaar.cl",
    "https://www.tiendalacomarca.cl",
]
# Cartas con pocas impresiones: pocas páginas por tienda (cortesía) y suelen estar en todas.
CARTAS = ["Thran Power Suit", "Mana Tithe", "Arcane Signet"]
PAUSA_ENTRE_TIENDAS = 3.0
TASA_REFERENCIA = 1000.0   # solo para convertir lo que llegue en USD; no se mide precio


def ip_publica() -> str:
    """La IP con que salen los pedidos: dice si se midió desde Google o desde casa."""
    try:
        with urllib.request.urlopen("https://api.ipify.org", timeout=10) as respuesta:
            return respuesta.read().decode().strip()
    except OSError:
        return "desconocida"


def medir(tiendas: List[str], cartas: List[str]) -> List[Dict]:
    filas = []
    for n, tienda in enumerate(tiendas):
        if n:
            time.sleep(PAUSA_ENTRE_TIENDAS)
        for carta in cartas:
            inicio = time.monotonic()
            try:
                extraccion = extraer(CartaResuelta(nombre=carta), [tienda], TASA_REFERENCIA)
                ofertas, errores = len(extraccion.registros), list(extraccion.errores)
            except Exception as e:  # una tienda que revienta no corta la medición de las demás
                ofertas, errores = 0, [f"{type(e).__name__}: {e}"]
            filas.append({"tienda": tienda, "carta": carta, "ofertas": ofertas, "errores": errores,
                          "segundos": round(time.monotonic() - inicio, 1)})
            estado = "ERROR" if errores else ("ok" if ofertas else "sin ofertas")
            print(f"  {tienda:<36} {carta:<18} {ofertas:>4} ofertas  {filas[-1]['segundos']:>6.1f} s  {estado}",
                  flush=True)
    return filas


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--tienda", action="append", help="Medir solo esta tienda (se puede repetir)")
    parser.add_argument("--carta", action="append", help="Medir con esta carta (se puede repetir)")
    args = parser.parse_args()
    logging.getLogger().setLevel(logging.WARNING)

    ip = ip_publica()
    print(f"Midiendo desde {ip}: {len(args.tienda or TIENDAS)} tiendas × {len(args.carta or CARTAS)} cartas.")
    filas = medir(args.tienda or TIENDAS, args.carta or CARTAS)

    print("\nResumen por tienda:")
    for tienda in dict.fromkeys(f["tienda"] for f in filas):
        suyas = [f for f in filas if f["tienda"] == tienda]
        errores = sorted({e for f in suyas for e in f["errores"]})
        # Un bloqueo no siempre llega como error: el extractor puede registrarlo como aviso y devolver
        # nada. Cero ofertas en todas las cartas es sospechoso (desde el PC, todas trajeron algo).
        if all(f["errores"] and not f["ofertas"] for f in suyas):
            veredicto = "BLOQUEADA o caída"
        elif not any(f["ofertas"] for f in suyas):
            veredicto = "SIN OFERTAS en ninguna carta: ¿bloqueada?"
        else:
            veredicto = "con errores" if errores else "responde"
        print(f"  {tienda:<36} {sum(f['ofertas'] for f in suyas):>4} ofertas  {veredicto}")
        for e in errores[:3]:
            print(f"      {e[:160]}")

    salida = Path(f"medicion_red_{ip.replace(':', '-')}_{datetime.now(timezone.utc):%Y%m%d_%H%M%S}.json")
    salida.write_text(json.dumps({"ip": ip, "medido_utc": datetime.now(timezone.utc).isoformat(), "filas": filas},
                                 ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\nGuardado en {salida}")


if __name__ == "__main__":
    main()
