"""Diagnóstico de las corridas del pipeline: qué pasó, dónde y desde cuándo.

Uso (desde la raíz del proyecto):
    uv run python .claude/skills/diagnosticar-corrida/scripts/diagnosticar.py
    uv run python .claude/skills/diagnosticar-corrida/scripts/diagnosticar.py --corrida 20261114_165413
    uv run python .claude/skills/diagnosticar-corrida/scripts/diagnosticar.py --tienda reino
    uv run python .claude/skills/diagnosticar-corrida/scripts/diagnosticar.py --sin-tarea   # sin PowerShell
    uv run python .claude/skills/diagnosticar-corrida/scripts/diagnosticar.py --precheck    # 0 solo si hay algo raro

`--precheck` es el filtro de la automatización de Orca que revisa la corrida diaria
(`.claude/automatizaciones/revisar-corrida.md`): Orca lanza al agente solo si sale con 0,
así que el código está invertido respecto de lo habitual. 0 = hay algo raro; 1 = sin
novedades o una corrida todavía en marcha.

Solo lee: la base en `mode=ro` y los logs. Reutiliza la lógica del proyecto en vez de
copiarla: la degradación sale de `src/analytics/salud.py` (Reglas #2) y la vida de un
proceso de `src/db/ejecuciones.py` (Reglas #8).
"""
import argparse
import re
import sqlite3
import sys
from collections import Counter, OrderedDict, defaultdict
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Callable, Optional

RAIZ = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(RAIZ))

from src.analytics.salud import cargar_cobertura, evaluar_salud  # noqa: E402
from src.db.ejecuciones import HORAS_CORRIDA_VIVA, _sigue_viva  # noqa: E402
from src.db.session import raiz_produccion  # noqa: E402

if TYPE_CHECKING:
    from src.programacion import EstadoTarea

# Desde un worktree se diagnostica la producción: la base y los logs de verdad
# viven en la carpeta principal del repositorio, no en el worktree.
PRODUCCION = raiz_produccion(RAIZ)
BASE = PRODUCCION / "mtg_tracker.db"
LOG = PRODUCCION / "tracker.log"
LOG_PROGRAMADA = PRODUCCION / "ultima_corrida_programada.log"
# La salida propia de cada proceso: la tarea programada y lo que lanza la app web.
# A diferencia de tracker.log, que comparten todos (pruebas incluidas), no se
# mezclan, pero se sobrescriben con la corrida siguiente.
LOGS_PROPIOS = [LOG_PROGRAMADA, PRODUCCION / "ultima_ejecucion.log"]
# Tras la última señal de vida de una corrida que no cerró, cuánto más se lee.
MARGEN_ULTIMA_SENAL = timedelta(minutes=2)

# Códigos de salida que deja el Programador de tareas (`LastTaskResult`).
CODIGOS_TAREA = {
    0: "terminó bien",
    1: "el pipeline abortó (falta un insumo, otra corrida viva...): ver su log",
    267009: "está corriendo ahora",
    267011: "nunca corrió",
    267014: "la detuvo el usuario o el Programador (0x41306)",
    3221225786: "se cerró su ventana o le llegó Ctrl+C (0xC000013A): casi siempre es el usuario cancelándola, "
                "no una falla. Desde el 2026-11-14 la cancelación queda anotada en el log y la corrida, fallida",
    3221225477: "el intérprete se cayó (0xC0000005, violación de acceso)",
    2147946720: "el Programador la rechazó: ya había una instancia corriendo (0x800710E0)",
}

_LINEA = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) \| (\w+)\s*\| ([\w.]+) \| (.*)$")
_TIENDA_TAG = re.compile(r"^\[([^\]]+)\]")
_URL = re.compile(r"https?://([^/\s'\",:]+?)\.?(?=[/\s'\",:]|$)[^\s'\"]*")
_PROGRESO = re.compile(r"^\[([^\]]+)\] Buscando \((\d+)/(\d+)\)")
_TERMINADA = re.compile(r"^\[([^\]]+)\] Tienda terminada: (\d+)/(\d+)")
# Lo que identifica a la misma falla aunque cambie la carta o el número.
# El código HTTP se conserva: un 429 (bloqueo por tasa), un 403 (huella) y un 301
# (la tienda se mudó) son fallas distintas con remedios distintos.
_VARIABLES = [
    (re.compile(r"'(\d{3}) [A-Za-z ]+'"), r"\1"),
    (re.compile(r"'[^']*'"), "'…'"),
    (re.compile(r"\d+(?:[.,]\d+)?s\b"), "Ns"),
    (re.compile(r"\(\d+/\d+\)"), "(i/N)"),
    (re.compile(r"(?<!HTTP )(?<!response )\b\d+\b"), "N"),
]
# Loggers que cuentan la historia de la corrida y del equipo, más allá de las tiendas.
_EVENTOS = ("src.runner", "src.cerrojo_sondeo", "src.utils.energia", "src.db.ejecuciones", "src.pipeline")
_RUIDO_PIPELINE = ("Preparando motor", "Determinando motor", "Sincronizando", "Dimensiones")


def conectar() -> sqlite3.Connection:
    conexion = sqlite3.connect(f"file:{BASE.as_posix()}?mode=ro", uri=True, timeout=30)
    conexion.execute("PRAGMA query_only = ON")
    return conexion


def local(marca) -> str:
    """Un instante UTC de la base, en hora local y corto."""
    if marca is None:
        return "-"
    dt = marca if isinstance(marca, datetime) else datetime.fromisoformat(str(marca))
    dt = dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt
    return dt.astimezone().strftime("%d-%m %H:%M")


def utc(marca) -> datetime:
    dt = datetime.fromisoformat(str(marca))
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


def tabla(filas, columnas) -> None:
    filas = [[("-" if v is None else str(v)) for v in f] for f in filas]
    anchos = [max([len(c)] + [len(f[i]) for f in filas]) for i, c in enumerate(columnas)]
    print("  " + "  ".join(c.ljust(a) for c, a in zip(columnas, anchos)))
    for f in filas:
        print("  " + "  ".join(v.ljust(a) for v, a in zip(f, anchos)))


# --- 1. Corridas --------------------------------------------------------------

def corridas(conexion: sqlite3.Connection, n: int) -> list:
    filas = conexion.execute(
        "SELECT ejecucion_id, inicio_utc, fin_utc, estado, modo, tiendas_pedidas, tiendas_con_datos, "
        "filas_cargadas, pid FROM dim_ejecucion ORDER BY ejecucion_id DESC LIMIT ?", (n,)
    ).fetchall()
    limite_edad = datetime.now(timezone.utc) - timedelta(hours=HORAS_CORRIDA_VIVA)
    salida = []
    for eid, ini, fin, estado, modo, pedidas, con_datos, filas_c, pid in filas:
        proceso = ""
        if estado == "en_curso":
            viva = _sigue_viva(SimpleNamespace(inicio_utc=utc(ini), pid=pid), limite_edad)
            proceso = f"VIVA (pid {pid})" if viva else f"MUERTA sin cerrar (pid {pid})"
        minutos = round((utc(fin) - utc(ini)).total_seconds() / 60) if fin else None
        salida.append(SimpleNamespace(
            id=eid, inicio=ini, fin=fin, estado=estado, modo=modo, pedidas=pedidas,
            con_datos=con_datos, filas=filas_c, pid=pid, proceso=proceso, minutos=minutos,
        ))
    return salida


def seccion_corridas(lista: list) -> list:
    print("== Corridas recientes (hora local) ==")
    tabla(
        [[c.id, local(c.inicio), c.minutos, c.estado, c.modo,
          f"{'-' if c.con_datos is None else c.con_datos}/{c.pedidas}" if c.pedidas else None,
          c.filas, c.proceso] for c in lista],
        ["ejecucion_id", "inicio", "min", "estado", "modo", "tiendas", "filas", "proceso"],
    )
    avisos = []
    vivas = [c for c in lista if c.proceso.startswith("VIVA")]
    muertas = [c for c in lista if c.proceso.startswith("MUERTA")]
    if vivas:
        avisos.append(f"Hay una corrida VIVA ({vivas[0].id}): no editar src/ ni escribir en la base hasta que cierre.")
    if muertas:
        avisos.append(
            f"{len(muertas)} corrida(s) murieron sin cerrar: {', '.join(c.id for c in muertas)}. "
            "No bloquean la próxima (el cerrojo mira el proceso), pero sus datos no cuentan."
        )
    completas = [c for c in lista if c.modo == "completa" and c.estado in ("ok", "parcial")]
    if completas:
        ultima = completas[0]
        horas = (datetime.now(timezone.utc) - utc(ultima.fin)).total_seconds() / 3600
        avisos.append(f"Última corrida completa cerrada: {ultima.id} ({local(ultima.inicio)}, {ultima.estado}), hace {horas:.1f} h.")
        hoy = datetime.now().astimezone().date()
        dias_con = {utc(c.inicio).astimezone().date() for c in completas}
        sin = [hoy - timedelta(days=d) for d in range(1, 7) if hoy - timedelta(days=d) not in dias_con]
        primera = min(utc(c.inicio).astimezone().date() for c in lista)
        sin = [d for d in sin if d >= primera]
        if sin:
            avisos.append("Días sin corrida completa cerrada: " + ", ".join(d.strftime("%d-%m") for d in sorted(sin)) + ".")
    for a in avisos:
        print(f"  ! {a}")
    return lista


# --- 2. Tarea programada --------------------------------------------------------

def seccion_tarea() -> None:
    print("\n== Tarea programada ==")
    try:
        from src.programacion import estado_tarea
        estado = estado_tarea()
    except Exception as e:  # PowerShell ausente, sin Windows...
        print(f"  (no se pudo consultar: {e})")
        return
    if not estado.existe:
        print("  No está registrada (o no es Windows): `uv run scripts/programar_corrida.py`.")
        return
    codigo = estado.ultimo_resultado
    significado = CODIGOS_TAREA.get(codigo, "código desconocido: buscarlo como HRESULT/NTSTATUS")
    print(f"  {estado.estado}, todos los días a las {estado.hora}. Próxima: {estado.proxima:%d-%m %H:%M}" if estado.proxima
          else f"  {estado.estado}, a las {estado.hora}.")
    if estado.ultima:
        print(f"  Última: {estado.ultima:%d-%m %H:%M} -> código {codigo}: {significado}")
    if estado.ultima_fallo and LOG_PROGRAMADA.exists():
        lineas = LOG_PROGRAMADA.read_text(encoding="utf-8", errors="replace").splitlines()
        print(f"  Últimas líneas de {LOG_PROGRAMADA.name}:")
        for linea in lineas[-4:]:
            print(f"    {linea[:180]}")


# --- 3. Cobertura -------------------------------------------------------------

def seccion_cobertura(conexion: sqlite3.Connection, ejecucion: str, filtro: str) -> None:
    df = cargar_cobertura(conexion)
    corrida = df[df["Ejecucion"] == ejecucion]
    print(f"\n== Cobertura de la corrida {ejecucion} ==")
    if corrida.empty:
        print("  Sin filas en fact_corrida_tienda: la corrida no llegó a registrar cobertura (murió antes de cargar).")
        return
    if filtro:
        corrida = corrida[corrida["Tienda"].str.contains(filtro, case=False)]
    filas = []
    for _, r in corrida.sort_values("Cobertura").iterrows():
        margen = r["Cobertura"] / r["Referencia"] if r["Referencia"] and r["Referencia"] > 0 else None
        filas.append([
            r["Tienda"], f"{r['Cartas_Con_Oferta']}/{r['Cartas_Buscadas']}", f"{r['Cobertura']:.0%}",
            f"{r['Referencia']:.0%}" if r["Referencia"] == r["Referencia"] else "-",
            f"{margen:.2f}" if margen is not None else "-",
            "DEGRADADA: la app sigue con su corrida anterior" if r["Degradada"] else "",
        ])
    tabla(filas, ["tienda", "cartas", "cobertura", "referencia", "margen", ""])

    salud = evaluar_salud(cargar_cobertura(conexion, dias=30))
    alertas = salud[salud["Diagnostico"].isin(["caída", "en baja"])]
    if filtro:
        alertas = alertas[alertas["Tienda"].str.contains(filtro, case=False)]
    if not alertas.empty:
        print("  Salud a 30 días (src/analytics/salud.py):")
        for _, r in alertas.iterrows():
            tendencia = f", tendencia {r['Tendencia_Pct']:+.0%}" if r["Tendencia_Pct"] == r["Tendencia_Pct"] else ""
            print(f"    {r['Tienda']}: {r['Diagnostico']} ({r['Descartadas']} de {r['Corridas']} corridas descartadas{tendencia})")


# --- 4. Log -------------------------------------------------------------------

def ventana_del_log(lineas: list, ejecucion: str, corridas_reales: set):
    """Las líneas de la corrida: de su `RUN ID` a su cierre (o al RUN ID de la siguiente corrida real)."""
    inicio = next((i for i, l in enumerate(lineas) if f"RUN ID: {ejecucion} " in l), None)
    if inicio is None:
        return None, None, None
    cierre = next((i for i in range(inicio, len(lineas)) if f"Corrida {ejecucion} cerrada" in lineas[i]), None)
    if cierre is not None:
        return inicio, cierre, lineas[cierre]
    for i in range(inicio + 1, len(lineas)):
        m = re.search(r"RUN ID: (\d{8}_\d{6})", lineas[i])
        if m and m.group(1) != ejecucion and m.group(1) in corridas_reales:
            return inicio, i - 1, None
    return inicio, len(lineas) - 1, None


def firma(mensaje: str) -> str:
    mensaje = _URL.sub(lambda m: f"<{m.group(1).replace('www.', '')}>", mensaje)
    for patron, reemplazo in _VARIABLES:
        mensaje = patron.sub(reemplazo, mensaje)
    return mensaje[:150]


def tienda_de(mensaje: str) -> str:
    tag = _TIENDA_TAG.match(mensaje)
    if tag:
        return tag.group(1)
    url = _URL.search(mensaje)
    return url.group(1).replace("www.", "") if url else "(general)"


@lru_cache(maxsize=None)
def _leer(ruta: Path) -> tuple:
    """Las líneas de un log, una sola vez por proceso: tracker.log pasa del medio millón."""
    return tuple(ruta.read_text(encoding="utf-8", errors="replace").splitlines())


def fuente_del_log(ejecucion: str):
    """El log de la corrida: el propio de su proceso si lo tiene, si no tracker.log."""
    for ruta in LOGS_PROPIOS:
        if ruta.exists():
            lineas = list(_leer(ruta))
            if any(f"RUN ID: {ejecucion} " in l for l in lineas):
                return ruta, lineas, True
    if LOG.exists():
        return LOG, list(_leer(LOG)), False
    return None, [], False


_WISHLIST = re.compile(r"Wishlist cargada desde la BD: (\d+) cartas")


def cartas_de_la_corrida(lineas: list, inicio: int) -> str:
    """Cuántas cartas buscó la corrida, según su propia línea `Wishlist cargada` (o '')."""
    for i in range(max(0, inicio - 5), min(len(lineas), inicio + 12)):
        m = _WISHLIST.search(lineas[i])
        if m:
            return m.group(1)
    return ""


def ultima_senal_de_vida(lineas: list, inicio: int, fin: int, total: str) -> int:
    """En tracker.log, la última línea de avance de ESTA corrida (mismo total de cartas).

    Una corrida que murió sin cerrar no marca su fin, y lo que sigue en el log
    compartido es de otros procesos. Su total de cartas (`Buscando (i/N)`) la
    distingue de un sondeo, pero no de otra extracción de la misma wishlist.
    Sin ningún avance propio, la señal es su `RUN ID`.
    """
    ultima = inicio
    for i in range(inicio, fin + 1):
        p = _PROGRESO.search(lineas[i])
        if p and p.group(3) == total:
            ultima = i
    return ultima


def seccion_log(ejecucion: str, corridas_reales: set, filtro: str) -> None:
    ruta, lineas, propio = fuente_del_log(ejecucion)
    print(f"\n== Log de la corrida {ejecucion} ({ruta.name if ruta else 'sin log'}) ==")
    if not lineas:
        print("  No hay log.")
        return
    inicio, fin, cierre = ventana_del_log(lineas, ejecucion, corridas_reales)
    if inicio is None:
        print(f"  No está su `RUN ID` en {ruta.name} (corrida vieja o log rotado).")
        return
    total = cartas_de_la_corrida(lineas, inicio)
    mezclado = not propio and cierre is None
    if mezclado:
        senal = ultima_senal_de_vida(lineas, inicio, fin, total)
        hora_senal = datetime.strptime(lineas[senal][:19], "%Y-%m-%d %H:%M:%S")
        corte = next(
            (i for i in range(senal, fin + 1)
             if _LINEA.match(lineas[i])
             and datetime.strptime(lineas[i][:19], "%Y-%m-%d %H:%M:%S") > hora_senal + MARGEN_ULTIMA_SENAL),
            fin + 1,
        )
        fin = corte - 1
        print(f"  ! No cerró y su log está en tracker.log, mezclado con otros procesos: se lee hasta su "
              f"última señal de vida ({lineas[senal][11:19]}) más {MARGEN_ULTIMA_SENAL.seconds // 60} min. "
              "Lo que siga puede ser de otro proceso.")
    primera, ultima = lineas[inicio][:19], lineas[fin][:19]
    print(f"  Líneas {inicio + 1}-{fin + 1} ({primera} -> {ultima}). "
          + (f"Cierre: {cierre.split('| ', 3)[-1][:140]}" if cierre else "NO CERRÓ."))
    if propio and cierre is None:
        print(f"  Es la salida propia del proceso: su última línea ({ultima[11:]}) es lo último que hizo antes de morir.")

    grupos: "OrderedDict[tuple, list]" = OrderedDict()
    abandonos, eventos, ajenos = [], [], Counter()
    progreso, terminadas = {}, {}
    for linea in lineas[inicio: fin + 1]:
        m = _LINEA.match(linea)
        if not m:
            continue  # tracebacks y líneas partidas
        hora, nivel, origen, mensaje = m.groups()
        otra = re.search(r"(?:RUN ID: |Corrida )(\d{8}_\d{6})", mensaje)
        if otra and otra.group(1) != ejecucion:
            ajenos[otra.group(1)] += 1
            continue
        p = _PROGRESO.match(mensaje)
        if mezclado and p and total and p.group(3) != total:
            continue  # avance de otro proceso (un sondeo busca otra cantidad de cartas)
        if p:
            progreso[p.group(1)] = (hora, int(p.group(2)), int(p.group(3)))
        if (t := _TERMINADA.match(mensaje)):
            terminadas[t.group(1)] = (hora, mensaje.split("Tienda terminada: ", 1)[1])
        if "Tienda abandonada" in mensaje and (not filtro or filtro.lower() in mensaje.lower()):
            abandonos.append(f"{hora[11:]} {mensaje[:200]}")
        if origen.startswith(_EVENTOS) and nivel in ("INFO", "WARNING", "ERROR") and not mensaje.startswith(_RUIDO_PIPELINE):
            eventos.append(f"{hora[11:]} {nivel[0]} {origen.split('.')[-1]}: {mensaje[:150]}")
        if nivel in ("WARNING", "ERROR", "CRITICAL"):
            clave = (tienda_de(mensaje), nivel, firma(mensaje))
            grupos.setdefault(clave, []).append(hora)

    if ajenos:
        print("  ! En esta ventana escribieron otros procesos (el log es compartido; sus líneas se excluyeron): "
              + ", ".join(f"{k} ×{v}" for k, v in ajenos.most_common(5)))
    if mezclado and not progreso:
        print(f"  ! La corrida no registró ni un avance de tienda ({total or '?'} cartas): murió o se colgó apenas "
              "lanzó los extractores. Los avisos de esta ventana no se le atribuyen: son de otros procesos.")
        grupos.clear()
        abandonos.clear()
    if eventos:
        print("  Eventos de la corrida y del equipo:")
        for e in eventos[:14]:
            print(f"    {e}")
        if len(eventos) > 14:
            print(f"    … y {len(eventos) - 14} más")
    if abandonos:
        print("  Tiendas abandonadas:")
        for a in abandonos:
            print(f"    {a}")

    sin_terminar = {t: p for t, p in progreso.items() if t not in terminadas}
    if sin_terminar:
        print("  Tiendas que no llegaron a terminar (último avance):")
        for t, (hora, i, n) in sorted(sin_terminar.items()):
            if not filtro or filtro.lower() in t.lower():
                print(f"    {t}: {i}/{n} a las {hora[11:]}")

    filas = []
    for (tienda, nivel, texto), horas in grupos.items():
        if filtro and filtro.lower() not in tienda.lower():
            continue
        filas.append((len(horas), tienda, nivel, horas[0][11:], horas[-1][11:], texto))
    if filas:
        print("  Avisos y errores agrupados (veces, tienda, nivel, primera-última, firma):")
        for veces, tienda, nivel, desde, hasta, texto in sorted(filas, key=lambda f: (-f[0], f[1]))[:20]:
            print(f"    ×{veces:<4} {tienda:<22} {nivel:<7} {desde}-{hasta}  {texto}")
        if len(filas) > 20:
            print(f"    … y {len(filas) - 20} grupos más")
    else:
        print("  Sin avisos ni errores" + (f" para '{filtro}'." if filtro else "."))


# --- 5. Precheck de la automatización de Orca ------------------------------------

# Cuánto mirar hacia atrás, desde las 22:30 de la automatización: alcanza la corrida
# de las 19:00 del mismo día con margen, y deja fuera la del día anterior (26,5 h
# antes), que ya se juzgó ayer. A las 22:30 la de las 19:00 ya terminó siempre: la
# tarea la mata a las 3 h (`LIMITE_HORAS` de `src/programacion.py`, Reglas #9).
HORAS_PRECHECK = 26
# Una corrida normal dura menos de una hora (la más larga que cerró bien, 67 min, el
# 2026-11-07). Viva por más que esto, ya es rara; antes, todavía no se juzga.
HORAS_CORRIDA_LARGA = 3
CANCELACION = "cancelada por el usuario"
CODIGO_CANCELADA = 3221225786  # 0xC000013A: se cerró la ventana o llegó Ctrl+C
# Tras la línea de cierre, cuánto más se busca el aviso de una cancelación: quien
# cancela cierra la corrida primero y lo anota después (`src/programacion.py`,
# `src/runner.py`), en el log compartido.
MARGEN_CANCELACION = timedelta(minutes=2)
# Los pasos que corren después de cerrar la corrida (reporte, foto del móvil, alertas,
# mantención de la base): un fallo ahí no la marca fallida (Reglas #10), así que la
# base no lo muestra y solo queda en el log.
_ERROR_CIERRE = re.compile(r"\| ERROR\s*\| src\.(pipeline|alertas|movil|db)")
_FIN_PIPELINE = "PIPELINE FINALIZADO"
_CANCELACION_WEB = "actualización de precios lanzada desde la interfaz"


def _hora_de(linea: str) -> Optional[datetime]:
    try:
        return datetime.strptime(linea[:19], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def pasos_de_cierre(ejecucion: str, reales: set) -> Optional[list]:
    """Del cierre de la corrida a su `PIPELINE FINALIZADO`, o `None` si su cierre no está en el log.

    Si el final no aparece, la lista termina sin esa línea: el proceso murió en medio del
    reporte, la foto o las alertas, y la base la sigue mostrando `ok`.
    """
    _, lineas, _ = fuente_del_log(ejecucion)
    inicio, fin, cierre = ventana_del_log(lineas, ejecucion, reales)
    if inicio is None or cierre is None:
        return None
    final = next((i for i in range(fin, min(len(lineas), fin + 5000)) if _FIN_PIPELINE in lineas[i]), None)
    return lineas[fin: final + 1] if final is not None else lineas[fin: fin + 1]


def es_cancelacion(lineas: list, ejecucion: str) -> bool:
    """Si en estas líneas alguien anotó que canceló la corrida.

    Hay tres avisos, medidos en los logs reales: el de la tarea en `tracker.log`
    ("Corrida programada cancelada por el usuario (Ctrl+C): <id> cerrada como fallida"),
    el de la salida propia de la tarea ("=== Cancelada por el usuario: Ctrl+C ===", con
    mayúscula) y el de la app web ("La actualización de precios lanzada desde la interfaz
    fue cancelada por el usuario.", sin el id).
    """
    for linea in lineas:
        texto = linea.casefold()
        if CANCELACION in texto and (ejecucion in linea or linea.startswith("===") or _CANCELACION_WEB in texto):
            return True
    return False


def fue_cancelada(ejecucion: str, reales: set) -> bool:
    """Busca el aviso de cancelación en el log propio y en `tracker.log`, hasta poco después del cierre."""
    fuentes = [r for r in LOGS_PROPIOS if r.exists()] + ([LOG] if LOG.exists() else [])
    for ruta in fuentes:
        lineas = _leer(ruta)
        inicio, fin, _ = ventana_del_log(list(lineas), ejecucion, reales)
        if inicio is None:
            continue
        tramo = list(lineas[inicio: fin + 1])
        hora_fin = next((h for h in map(_hora_de, reversed(tramo)) if h), None)
        for linea in lineas[fin + 1: fin + 5000]:
            hora = _hora_de(linea)
            if hora_fin is not None and hora is not None and hora > hora_fin + MARGEN_CANCELACION:
                break
            tramo.append(linea)
        if es_cancelacion(tramo, ejecucion):
            return True
    return False


def _es_de_la_tarea(corrida: SimpleNamespace, estado: Optional["EstadoTarea"]) -> bool:
    """Si la corrida es la que lanzó la última ejecución de la tarea programada (±5 min)."""
    if estado is None or estado.ultima is None:
        return False
    # El Programador da la hora local sin zona; `astimezone()` la toma como local.
    return abs(utc(corrida.inicio) - estado.ultima.astimezone()) <= timedelta(minutes=5)


def anomalias(
    lista: list,
    estado: Optional["EstadoTarea"],
    degradadas: list,
    leer_cierre: Callable[[str], Optional[list]],
    cancelada: Callable[[str], bool],
    ahora: datetime,
) -> tuple:
    """Lo raro de las últimas `HORAS_PRECHECK` horas, para decidir si se despierta a un agente.

    Devuelve `(raras, en_marcha)`: lo raro, y las corridas vivas desde hace poco, que no se
    juzgan todavía (tampoco "ninguna completa cerró", que puede ser ella). `estado` es el de
    la tarea programada (`None` si no se consultó); `degradadas`, `(tienda, ejecucion_id)`
    de la última corrida de cada tienda en la ventana que salió degradada; `leer_cierre` es
    `pasos_de_cierre` y `cancelada` es `fue_cancelada`, con las corridas reales ya fijadas.
    """
    desde = ahora - timedelta(hours=HORAS_PRECHECK)
    raras, en_marcha = [], []

    for c in lista:
        if not c.proceso.startswith("VIVA"):
            continue
        horas = (ahora - utc(c.inicio)).total_seconds() / 3600
        if horas < HORAS_CORRIDA_LARGA:
            en_marcha.append(f"{c.id} (hace {horas:.1f} h)")
        else:
            raras.append(f"La corrida {c.id} lleva {horas:.1f} h viva (pid {c.pid}); una normal dura menos de una hora.")

    canceladas = set()
    for c in lista:
        if utc(c.inicio) < desde:
            continue
        if c.proceso.startswith("MUERTA"):
            raras.append(f"La corrida {c.id} murió sin cerrar (pid {c.pid}).")
        elif c.estado == "fallida":
            # Antes del 2026-11-14 una cancelación de la tarea no se anotaba en el log, y una
            # corrida cerrada a mano después tampoco: ahí solo queda el código de la tarea.
            de_la_tarea_cancelada = _es_de_la_tarea(c, estado) and estado.ultimo_resultado == CODIGO_CANCELADA
            if cancelada(c.id) or de_la_tarea_cancelada:
                canceladas.add(c.id)
            else:
                raras.append(f"La corrida {c.id} ({c.modo}) cerró como fallida, y su log no dice que se cancelara.")

    cerradas = [c for c in lista if c.modo == "completa" and c.estado in ("ok", "parcial")]
    frescas = [c for c in cerradas if c.fin and utc(c.fin) >= desde]
    if not frescas and not en_marcha:
        previa = f" La última es {cerradas[0].id} ({local(cerradas[0].inicio)})." if cerradas else ""
        raras.append(f"Ninguna corrida completa cerró en las últimas {HORAS_PRECHECK} h.{previa}")
    elif frescas:
        pasos = leer_cierre(frescas[0].id)
        errores = [linea.split("| ", 3)[-1][:140] for linea in pasos or [] if _ERROR_CIERRE.search(linea)]
        if errores:
            raras.append(f"La corrida {frescas[0].id} cerró, pero falló algo del cierre (reporte, foto, alertas o "
                         f"respaldo): {'; '.join(errores[:3])}")
        elif pasos is not None and not any(_FIN_PIPELINE in linea for linea in pasos):
            raras.append(f"La corrida {frescas[0].id} cerró, pero el proceso no llegó a `PIPELINE FINALIZADO`: "
                         "se cortó en el reporte, la foto o las alertas.")

    if estado is not None:
        if not estado.existe:
            raras.append("La tarea diaria no está registrada en el Programador de tareas.")
        elif estado.estado == "Disabled":
            raras.append("La tarea diaria está deshabilitada en el Programador de tareas.")
        elif estado.ultima is None:
            raras.append("La tarea diaria nunca corrió.")
        elif estado.ultima.astimezone() < desde:
            raras.append(f"La tarea diaria no corre desde hace más de {HORAS_PRECHECK} h "
                         f"(última: {estado.ultima:%d-%m %H:%M}).")
        elif estado.ultima_fallo and estado.ultimo_resultado != CODIGO_CANCELADA:
            # Si se canceló pero el pipeline no murió en 15 s, se lo mata y la tarea queda
            # con otro código: la cancelación anotada en el log manda.
            if not any(_es_de_la_tarea(c, estado) for c in lista if c.id in canceladas):
                significado = CODIGOS_TAREA.get(estado.ultimo_resultado, "código desconocido")
                raras.append(f"La tarea diaria terminó con código {estado.ultimo_resultado}: {significado}.")

    if degradadas:
        raras.append("Tiendas degradadas en su última corrida (la app sigue con la anterior): "
                     + ", ".join(f"{tienda} ({ejecucion})" for tienda, ejecucion in degradadas) + ".")
    return raras, en_marcha


def degradadas_recientes(conexion: sqlite3.Connection, desde: datetime) -> list:
    """`(tienda, ejecucion_id)` de las tiendas cuya última corrida en la ventana salió degradada.

    La última **de cada tienda**, no la última global (Reglas #2): una corrida acotada a
    una tienda después de la diaria no tiene filas de las demás, y las callaría.
    """
    df = cargar_cobertura(conexion)
    if df.empty:
        return []
    df = df[df["Ejecucion"] >= desde.strftime("%Y%m%d_%H%M%S")]
    ultimas = df.sort_values("Ejecucion").groupby("Tienda").tail(1)
    ultimas = ultimas[ultimas["Degradada"]].sort_values("Tienda")
    return list(zip(ultimas["Tienda"], ultimas["Ejecucion"]))


def precheck(conexion: sqlite3.Connection, consultar_tarea: bool) -> int:
    """El código de salida para `--precheck` de Orca: 0 si hay algo raro, 1 si no."""
    ahora = datetime.now(timezone.utc)
    lista = corridas(conexion, 20)
    reales = {r[0] for r in conexion.execute("SELECT ejecucion_id FROM dim_ejecucion")}
    estado = None
    if consultar_tarea:
        from src.programacion import estado_tarea
        estado = estado_tarea()
    degradadas = degradadas_recientes(conexion, ahora - timedelta(hours=HORAS_PRECHECK))
    raras, en_marcha = anomalias(
        lista, estado, degradadas,
        lambda e: pasos_de_cierre(e, reales), lambda e: fue_cancelada(e, reales), ahora,
    )
    if en_marcha:
        print(f"En marcha, sin juzgar todavía: {', '.join(en_marcha)}.")
    if not raras:
        print(f"Sin novedades en las últimas {HORAS_PRECHECK} h.")
        return 1
    print(f"Hay {len(raras)} cosa(s) rara(s) en las últimas {HORAS_PRECHECK} h:")
    for r in raras:
        print(f"- {r}")
    return 0


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Diagnóstico de las corridas del pipeline (solo lectura)")
    parser.add_argument("--corrida", help="ejecucion_id a diagnosticar (por defecto, la última que registró cobertura)")
    parser.add_argument("--tienda", default="", help="Acota cobertura y log a una tienda (parte del nombre)")
    parser.add_argument("--n", type=int, default=10, help="Cuántas corridas recientes listar")
    parser.add_argument("--sin-tarea", action="store_true", help="No consultar el Programador de tareas (PowerShell)")
    parser.add_argument("--sin-log", action="store_true", help="No leer tracker.log")
    parser.add_argument("--precheck", action="store_true",
                        help="Para Orca: una línea por cosa rara de las últimas 26 h; sale con 0 solo si hay alguna")
    args = parser.parse_args()

    if args.precheck:
        try:
            conexion = conectar()
            try:
                codigo = precheck(conexion, consultar_tarea=not args.sin_tarea)
            finally:
                conexion.close()
        except Exception as e:  # noqa: BLE001
            # Un diagnóstico que no puede correr (base bloqueada, esquema nuevo...) es en
            # sí algo raro: mejor despertar al agente que callarlo.
            print(f"El diagnóstico no pudo correr: {type(e).__name__}: {e}")
            codigo = 0
        sys.exit(codigo)

    conexion = conectar()
    try:
        lista = seccion_corridas(corridas(conexion, args.n))
        if not args.sin_tarea:
            seccion_tarea()
        objetivo = args.corrida or conexion.execute(
            "SELECT MAX(ejecucion_id) FROM fact_corrida_tienda"
        ).fetchone()[0]
        if objetivo:
            seccion_cobertura(conexion, objetivo, args.tienda)
            if not args.sin_log:
                reales = {r[0] for r in conexion.execute("SELECT ejecucion_id FROM dim_ejecucion")}
                seccion_log(objetivo, reales, args.tienda)
        # Una corrida que murió sin cerrar no tiene cobertura: su log es lo único que la explica.
        muertas = [c.id for c in lista if c.proceso.startswith("MUERTA") and c.id != objetivo]
        if muertas and not args.sin_log and not args.corrida:
            print(f"\n(Para ver dónde murió: --corrida {muertas[0]})")
    finally:
        conexion.close()


if __name__ == "__main__":
    main()
