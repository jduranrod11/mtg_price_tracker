"""
Importa chats exportados de WhatsApp: sus listas en venta y las cartas de cada una.

    uv run scripts/importar_whatsapp.py                     # los .txt/.zip de chats_whatsapp/
    uv run scripts/importar_whatsapp.py "WhatsApp Chat with X.txt"
    uv run scripts/importar_whatsapp.py --sin-bajar         # solo lee el chat, no baja las listas
    uv run scripts/importar_whatsapp.py --estado            # cuándo se importó cada grupo

Lo normal es mandarle el archivo al bot de Telegram, que hace lo mismo. El
archivo sale de WhatsApp en el teléfono: el grupo → ⋮ → Más → Exportar chat →
Sin archivos. Ver `src/whatsapp.py` y `src/importar_whatsapp.py`.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.analytics.whatsapp import cargar_grupos, estado_exportaciones  # noqa: E402
from src.db import engine  # noqa: E402
from src.importar_whatsapp import CARPETA_CHATS, importar_chat  # noqa: E402
from src.whatsapp import ExportacionInvalida  # noqa: E402


def _clp(valor) -> str:
    return "—" if valor != valor or valor is None else f"${valor:,.0f}".replace(",", ".")


def _mostrar_estado() -> None:
    estados = estado_exportaciones(cargar_grupos(engine))
    if not estados:
        print("Todavía no se importó ningún grupo.")
        return
    for e in estados:
        marca = "⚠ exportar ya" if e["perdiendo"] else ("exportar pronto" if e["exportar"] else "al día")
        print(f"{e['grupo']}: importado hace {e['dias']:.1f} días — {marca}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Importa chats exportados de WhatsApp.")
    parser.add_argument("archivos", nargs="*", help=f"Chats exportados (por defecto, los de {CARPETA_CHATS.name}/).")
    parser.add_argument("--sin-bajar", action="store_true", help="No baja las listas de ManaBox/Moxfield.")
    parser.add_argument("--estado", action="store_true", help="Muestra cuándo se importó cada grupo y sale.")
    args = parser.parse_args(argv)

    if args.estado:
        _mostrar_estado()
        return 0

    archivos = [Path(a) for a in args.archivos] or sorted(
        p for p in CARPETA_CHATS.glob("*") if p.suffix.lower() in (".txt", ".zip")
    )
    if not archivos:
        print(f"No hay chats para importar en {CARPETA_CHATS}.")
        return 1

    codigo = 0
    for archivo in archivos:
        try:
            resumen = importar_chat(archivo.name, archivo.read_bytes(), bajar=not args.sin_bajar)
        except ExportacionInvalida as e:
            print(f"{archivo.name}: {e}")
            codigo = 1
            continue
        print(
            f"\n{resumen.grupo}: {resumen.mensajes} mensajes, {resumen.en_venta} lista(s) en venta "
            f"({resumen.mazos} mazo(s) completo(s), {resumen.nuevas} nueva(s)), {resumen.bajadas} bajada(s)."
        )
        for url, error in resumen.fallidas:
            print(f"  ✗ {url}: {error}")
        for _, c in resumen.cartas.iterrows():
            tienda = f"tienda {_clp(c['Precio_Tienda'])}" if c["Precio_Tienda"] == c["Precio_Tienda"] else "sin tienda"
            factor = f"CK{c['Factor_CK']:.0f}" if c["Factor_CK"] == c["Factor_CK"] else "sin precio"
            print(f"  {c['Carta']}: {_clp(c['Precio_CLP'])} ({factor}) · {tienda}")
    return codigo


if __name__ == "__main__":
    sys.exit(main())
