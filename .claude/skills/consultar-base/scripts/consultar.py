"""Consultas de solo lectura a mtg_tracker.db.

Uso (desde la raíz del proyecto):
    uv run python .claude/skills/consultar-base/scripts/consultar.py esquema [tabla ...]
    uv run python .claude/skills/consultar-base/scripts/consultar.py sql "SELECT ..." [--limite N]
    uv run python .claude/skills/consultar-base/scripts/consultar.py corridas [N]
    uv run python .claude/skills/consultar-base/scripts/consultar.py tiendas
    uv run python .claude/skills/consultar-base/scripts/consultar.py cobertura TIENDA [N]
    uv run python .claude/skills/consultar-base/scripts/consultar.py ofertas TIENDA [EJECUCION_ID]
    uv run python .claude/skills/consultar-base/scripts/consultar.py carta NOMBRE
    uv run python .claude/skills/consultar-base/scripts/consultar.py wishlist

La base se abre con `mode=ro` y `PRAGMA query_only`: aunque la consulta intente
escribir, SQLite la rechaza. Las escrituras van siempre por los helpers de
`src/db/` (Reglas de Negocio #6), nunca por acá.

Solo biblioteca estándar, para que corra igual con o sin el entorno del proyecto.
"""
import argparse
import sqlite3
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[4]


def _raiz_produccion(raiz: Path) -> Path:
    """La carpeta principal del repositorio, aunque el script corra en un worktree.

    Es `raiz_produccion` de `src/db/session.py`, repetida a propósito: este
    script no importa el proyecto. En un worktree `.git` es un archivo
    (`gitdir: ...`) y la base de verdad está junto al `.git` común.
    """
    archivo_git = raiz / ".git"
    if not archivo_git.is_file():
        return raiz
    contenido = archivo_git.read_text(encoding="utf-8").strip()
    if not contenido.startswith("gitdir:"):
        return raiz
    gitdir = Path(contenido.split(":", 1)[1].strip())
    if not gitdir.is_absolute():
        gitdir = (raiz / gitdir).resolve()
    commondir = gitdir / "commondir"
    comun = (gitdir / commondir.read_text(encoding="utf-8").strip()).resolve() if commondir.is_file() else gitdir
    return comun.parent


BASE_POR_DEFECTO = _raiz_produccion(RAIZ) / "mtg_tracker.db"
ANCHO_CELDA = 70

CONSULTAS = {
    "corridas": """
        SELECT ejecucion_id, estado, modo,
               tiendas_con_datos || '/' || tiendas_pedidas AS tiendas,
               filas_cargadas AS filas,
               ROUND((julianday(fin_utc) - julianday(inicio_utc)) * 1440, 1) AS minutos,
               pid, benchmark_fecha
        FROM dim_ejecucion ORDER BY ejecucion_id DESC LIMIT :n
    """,
    "tiendas": """
        SELECT t.id, t.nombre, t.url_base, t.activa, t.comision_pct, t.descuento_pct,
               (SELECT group_concat(e.modalidad || ' $' || CAST(e.costo AS INT)
                       || CASE WHEN e.preferida THEN ' (pref.)' ELSE '' END, ', ')
                FROM dim_tienda_entrega e WHERE e.tienda_id = t.id) AS entregas
        FROM dim_tiendas t ORDER BY t.activa DESC, t.nombre
    """,
    "cobertura": """
        SELECT ct.ejecucion_id, e.estado, e.modo, ct.cartas_con_oferta, ct.cartas_buscadas,
               ROUND(100.0 * ct.cartas_con_oferta / NULLIF(ct.cartas_buscadas, 0), 1) AS pct,
               ct.ofertas
        FROM fact_corrida_tienda ct
        JOIN dim_tiendas t ON t.id = ct.tienda_id
        JOIN dim_ejecucion e ON e.ejecucion_id = ct.ejecucion_id
        WHERE t.nombre LIKE :tienda
        ORDER BY ct.ejecucion_id DESC LIMIT :n
    """,
    "ofertas": """
        SELECT c.nombre AS carta, p.edicion, p.idioma, p.acabado, p.estado, p.variantes,
               CAST(p.precio_clp AS INT) AS precio_clp, p.stock, p.url_oferta
        FROM fact_precios p
        JOIN dim_cartas c ON c.id = p.carta_id
        JOIN dim_tiendas t ON t.id = p.tienda_id
        WHERE t.nombre LIKE :tienda
          AND p.ejecucion_id = COALESCE(:ejecucion, (
                SELECT MAX(p2.ejecucion_id) FROM fact_precios p2 WHERE p2.tienda_id = t.id))
        ORDER BY c.nombre, p.precio_clp
    """,
    # Las ofertas crudas de la última corrida de CADA tienda que trajo la carta.
    # No es el snapshot vigente (ese descarta corridas degradadas) ni el Dólar
    # Efectivo: esos viven en `src/analytics/dolar_efectivo.py` y no se recalculan.
    "carta": """
        WITH ultima AS (
            SELECT p.tienda_id, MAX(p.ejecucion_id) AS ejecucion_id
            FROM fact_precios p JOIN dim_cartas c ON c.id = p.carta_id
            WHERE c.nombre = :carta GROUP BY p.tienda_id
        )
        SELECT t.nombre AS tienda, p.ejecucion_id, p.edicion, p.idioma, p.acabado, p.estado,
               p.variantes, CAST(p.precio_clp AS INT) AS precio_clp, p.stock
        FROM fact_precios p
        JOIN ultima u ON u.tienda_id = p.tienda_id AND u.ejecucion_id = p.ejecucion_id
        JOIN dim_cartas c ON c.id = p.carta_id
        JOIN dim_tiendas t ON t.id = p.tienda_id
        WHERE c.nombre = :carta
        ORDER BY p.precio_clp
    """,
    "wishlist": """
        SELECT 'wishlist' AS que, tipo, activa, COUNT(*) AS n FROM dim_wishlist GROUP BY tipo, activa
        UNION ALL
        SELECT 'mazos', dueno, activo, COUNT(*) FROM dim_mazo GROUP BY dueno, activo
    """,
}


def conectar(ruta: Path) -> sqlite3.Connection:
    """Conexión de solo lectura. Con la base en WAL, ve lo confirmado por otros procesos."""
    if not ruta.exists():
        sys.exit(f"No existe la base: {ruta}")
    conexion = sqlite3.connect(f"file:{ruta.as_posix()}?mode=ro", uri=True, timeout=30)
    conexion.execute("PRAGMA query_only = ON")
    return conexion


def imprimir(cursor: sqlite3.Cursor, limite: int, completo: bool) -> None:
    columnas = [d[0] for d in cursor.description or []]
    if not columnas:
        print("(la consulta no devuelve filas)")
        return
    filas = cursor.fetchmany(limite + 1)
    cortadas = len(filas) > limite
    filas = filas[:limite]

    def celda(valor) -> str:
        texto = "NULL" if valor is None else str(valor)
        texto = texto.replace("\n", " ")
        return texto if completo or len(texto) <= ANCHO_CELDA else texto[: ANCHO_CELDA - 1] + "…"

    tabla = [[celda(v) for v in fila] for fila in filas]
    anchos = [max([len(c)] + [len(f[i]) for f in tabla]) for i, c in enumerate(columnas)]
    print(" | ".join(c.ljust(a) for c, a in zip(columnas, anchos)))
    print("-+-".join("-" * a for a in anchos))
    for fila in tabla:
        print(" | ".join(v.ljust(a) for v, a in zip(fila, anchos)))
    pie = f"{len(tabla)} fila(s)"
    if cortadas:
        pie += f", cortado en {limite} (usa --limite para ver más)"
    print(pie)


def esquema(conexion: sqlite3.Connection, tablas: list) -> None:
    """El esquema vivo: columnas, claves y filas de cada tabla. Es la fuente de verdad."""
    todas = [r[0] for r in conexion.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
    )]
    pedidas = [t for t in todas if not tablas or t in tablas]
    if tablas and not pedidas:
        sys.exit(f"No hay tablas con esos nombres. Existen: {', '.join(todas)}")
    for tabla in pedidas:
        filas = conexion.execute(f'SELECT COUNT(*) FROM "{tabla}"').fetchone()[0]
        foraneas = {r[3]: f"{r[2]}.{r[4]}" for r in conexion.execute(f'PRAGMA foreign_key_list("{tabla}")')}
        columnas = []
        for _, nombre, tipo, no_nulo, _, pk in conexion.execute(f'PRAGMA table_info("{tabla}")'):
            marcas = (" PK" if pk else "") + (" NOT NULL" if no_nulo and not pk else "")
            if nombre in foraneas:
                marcas += f" -> {foraneas[nombre]}"
            columnas.append(f"{nombre} {tipo or '?'}{marcas}")
        print(f"{tabla} ({filas} filas)")
        for c in columnas:
            print(f"    {c}")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")  # la consola de Windows es cp1252
    # Las opciones comunes van en cada subcomando, para poder escribirlas al final
    # (`carta "Sol Ring" --limite 5`), que es como salen naturalmente.
    comunes = argparse.ArgumentParser(add_help=False)
    comunes.add_argument("--base", type=Path, default=BASE_POR_DEFECTO, help="Ruta de la base (por defecto, la del proyecto)")
    comunes.add_argument("--limite", type=int, default=50, help="Máximo de filas a mostrar (por defecto 50)")
    comunes.add_argument("--completo", action="store_true", help="No recortar celdas largas")

    parser = argparse.ArgumentParser(description="Consultas de solo lectura a mtg_tracker.db")
    sub = parser.add_subparsers(dest="accion", required=True)

    def subcomando(nombre: str, ayuda: str) -> argparse.ArgumentParser:
        return sub.add_parser(nombre, help=ayuda, parents=[comunes])

    p = subcomando("esquema", "Columnas, claves y filas de las tablas (todas o las nombradas)")
    p.add_argument("tablas", nargs="*")
    p = subcomando("sql", "Una consulta libre (SELECT/WITH/PRAGMA)")
    p.add_argument("consulta")
    p = subcomando("corridas", "Últimas corridas de dim_ejecucion")
    p.add_argument("n", nargs="?", type=int, default=15)
    subcomando("tiendas", "Tiendas con su URL, estado, comisión y entregas")
    p = subcomando("cobertura", "Cobertura de una tienda corrida a corrida")
    p.add_argument("tienda", help="Nombre o parte del nombre (reino, paytowin.cl...)")
    p.add_argument("n", nargs="?", type=int, default=15)
    p = subcomando("ofertas", "Ofertas de una tienda en una corrida (por defecto, su última)")
    p.add_argument("tienda")
    p.add_argument("ejecucion", nargs="?")
    p = subcomando("carta", "Ofertas crudas de una carta en la última corrida de cada tienda")
    p.add_argument("carta", help="Nombre exacto, como en dim_cartas")
    subcomando("wishlist", "Conteos de la wishlist y de los mazos")
    args = parser.parse_args()

    conexion = conectar(args.base)
    try:
        if args.accion == "esquema":
            esquema(conexion, args.tablas)
            return
        if args.accion == "sql":
            cursor = conexion.execute(args.consulta)
        else:
            parametros = {
                "n": getattr(args, "n", None),
                "tienda": f"%{args.tienda}%" if hasattr(args, "tienda") else None,
                "ejecucion": getattr(args, "ejecucion", None),
                "carta": getattr(args, "carta", None),
            }
            cursor = conexion.execute(CONSULTAS[args.accion], parametros)
        imprimir(cursor, args.limite, args.completo)
    except sqlite3.Error as e:
        sys.exit(f"Error de SQLite: {e}")
    finally:
        conexion.close()


if __name__ == "__main__":
    main()
