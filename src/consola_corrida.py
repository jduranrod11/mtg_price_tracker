"""
La ventana de la corrida programada: qué muestra, y cómo se salta o se cancela.

La tarea diaria abre una consola. Hasta el 2026-11-14 quedaba **en blanco** (toda
la salida iba a `ultima_corrida_programada.log`), y la forma natural de decir "hoy
no, ya corrí una a mano" era cerrarla. Eso mataba el pipeline a mitad de camino:
la corrida quedaba `en_curso` para siempre, sin una línea que dijera por qué
(el 12-11 y dos veces el 14-11; el código de salida de la tarea, 0xC000013A, era
lo único que quedaba). Ahora la ventana:

* **se salta sola** si ya hubo una corrida completa reciente (`HORAS_CORRIDA_RECIENTE`);
* **espera `SEGUNDOS_PARA_SALTAR` antes de abrir nada**: cerrarla o Ctrl+C en ese
  lapso la salta sin dejar rastro en la base;
* **muestra el avance de cada tienda** mientras corre, leído del log con el mismo
  contrato que el tablero web (`src/progreso.py`);
* y si se la cancela a mitad de camino (Ctrl+C o cerrando la ventana), **cierra la
  corrida como `fallida`** y lo anota, en vez de dejarla huérfana.

Las funciones que deciden qué mostrar son puras y se prueban sin consola; lo que
toca Windows (modo VT, teclado, cierre de la ventana) está aislado al final.
"""
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from typing import Callable, List, Optional, TextIO

from sqlalchemy.orm import Session

from src.db.ejecuciones import COMPLETA, OK, PARCIAL
from src.db.models import Ejecucion
from src.progreso import BUSCANDO, TERMINADA, ProgresoCorrida, ProgresoTienda

# Si ya hubo una corrida completa que cerró (ok o parcial) en estas horas, la
# programada no se repite. Pensado para el caso del 2026-11-14: una corrida a
# mano a las 13:54 y la programada a las 19:00, 5 h después, que no aporta
# precios nuevos y le suma carga a las tiendas. Con la tarea a las 19:00, una
# corrida a mano desde las 11:00 la reemplaza; una de la mañana temprano, no. El
# costo de saltarla es a lo más un día con los precios de esa tarde, dentro de
# las 20 h con que la app considera viejos los datos (`HORAS_DATOS_VIEJOS`).
HORAS_CORRIDA_RECIENTE = 8.0

# Margen para saltar la corrida antes de que abra nada en la base.
SEGUNDOS_PARA_SALTAR = 30
# Cada cuánto se redibuja el avance.
SEGUNDOS_ENTRE_CUADROS = 5.0
# Cuánto queda abierta la ventana al terminar, para alcanzar a leer el resumen.
SEGUNDOS_PARA_CERRAR = 120

_RUN_ID = re.compile(r"RUN ID: (\d{8}_\d{6})")


# --- Decisiones ---------------------------------------------------------------

def corrida_reciente(
    session: Session, horas: float = HORAS_CORRIDA_RECIENTE, ahora: Optional[datetime] = None
) -> Optional[Ejecucion]:
    """La última corrida completa que cerró bien (ok o parcial) en las últimas `horas`, o None.

    Una `seleccion` (pocas tiendas) no cuenta: no reemplaza a la corrida diaria.
    Una `fallida` o `en_curso` tampoco: no dejaron precios que valgan.
    """
    ahora = ahora or datetime.now(timezone.utc)
    # SQLite guarda las marcas sin zona: se compara en UTC ingenuo.
    desde = (ahora - timedelta(hours=horas)).astimezone(timezone.utc).replace(tzinfo=None)
    return (
        session.query(Ejecucion)
        .filter(
            Ejecucion.modo == COMPLETA,
            Ejecucion.estado.in_([OK, PARCIAL]),
            Ejecucion.inicio_utc >= desde,
        )
        .order_by(Ejecucion.ejecucion_id.desc())
        .first()
    )


def ejecucion_del_log(lineas: List[str]) -> Optional[str]:
    """El `ejecucion_id` que anuncia el pipeline al empezar, si ya lo anunció."""
    for linea in lineas:
        if (m := _RUN_ID.search(linea)) is not None:
            return m.group(1)
    return None


# --- Lo que se muestra ----------------------------------------------------------

def _miles(n: int) -> str:
    return f"{n:,}".replace(",", ".")


def _hora_local(marca: Optional[datetime]) -> str:
    if marca is None:
        return "?"
    marca = marca.replace(tzinfo=timezone.utc) if marca.tzinfo is None else marca
    return marca.astimezone().strftime("%H:%M")


def _duracion(delta: timedelta) -> str:
    minutos, segundos = divmod(int(delta.total_seconds()), 60)
    return f"{minutos} min {segundos:02d} s" if minutos else f"{segundos} s"


def _orden(t: ProgresoTienda) -> tuple:
    """Lo que pide atención arriba: abandonadas, después lo que avanza, al final lo terminado."""
    if t.abandonada:
        return (0, 0.0, t.nombre)
    if t.estado == BUSCANDO:
        return (1, -t.fraccion, t.nombre)
    if t.estado != TERMINADA:
        return (2, 0.0, t.nombre)
    return (3, 0.0, t.nombre)


def linea_tienda(t: ProgresoTienda, ancho_nombre: int) -> str:
    """Una fila del cuadro: avance, cartas con stock, ofertas y lo que haya que notar."""
    if t.abandonada:
        avance = "ABANDONADA"
    elif t.estado == TERMINADA:
        avance = "terminada"
    elif t.estado == BUSCANDO:
        avance = f"{max(t.buscadas - 1, 0)}/{t.total}"
    else:
        avance = "en espera"
    notas = []
    if t.abandonada:
        notas.append(t.abandonada)
    if t.bloqueos:
        notas.append(f"{t.bloqueos} bloqueo{'s' if t.bloqueos != 1 else ''}")
    stock = "" if t.estado not in (BUSCANDO, TERMINADA) else str(t.cartas_con_stock)
    ofertas = "" if t.estado not in (BUSCANDO, TERMINADA) else _miles(t.ofertas)
    return (
        f"  {t.nombre:<{ancho_nombre}}  {avance:<10}  {stock:>9}  {ofertas:>7}  {' · '.join(notas)}"
    ).rstrip()


def cuadro(progreso: ProgresoCorrida, ejecucion_id: Optional[str], transcurrido: timedelta) -> List[str]:
    """El estado de la corrida, tienda por tienda, para redibujar en la ventana."""
    tiendas = sorted(progreso.tiendas.values(), key=_orden)
    ancho = max([len("tienda")] + [len(t.nombre) for t in tiendas])
    abandonadas = sum(1 for t in tiendas if t.abandonada)
    lineas = [
        f"MTG Price Tracker · corrida programada {ejecucion_id or '(arrancando)'} · {_duracion(transcurrido)}",
        f"{progreso.terminadas}/{len(tiendas)} tiendas terminadas"
        + (f" ({abandonadas} abandonada{'s' if abandonadas != 1 else ''})" if abandonadas else "")
        + f" · {_miles(progreso.cartas_con_stock)} cartas con stock · {_miles(progreso.ofertas)} ofertas",
        "",
        f"  {'tienda':<{ancho}}  {'avance':<10}  {'con stock':>9}  {'ofertas':>7}  notas",
    ]
    lineas += [linea_tienda(t, ancho) for t in tiendas]
    lineas += [
        "",
        "Ctrl+C o cerrar la ventana cancela la corrida: queda cerrada como fallida y lo ya traído no se carga.",
    ]
    return lineas


def resumen_final(
    ejecucion: Optional[Ejecucion], progreso: ProgresoCorrida, codigo: int, cola_del_log: List[str]
) -> List[str]:
    """Qué quedó de la corrida: su estado en la base y lo que hay que mirar."""
    lineas = [""]
    if ejecucion is not None and ejecucion.fin_utc is not None:
        duracion = ejecucion.fin_utc - ejecucion.inicio_utc
        lineas.append(
            f"Corrida {ejecucion.ejecucion_id} cerrada como '{ejecucion.estado}' en {_duracion(duracion)}: "
            f"{_miles(ejecucion.filas_cargadas or 0)} filas, "
            f"{ejecucion.tiendas_con_datos}/{ejecucion.tiendas_pedidas} tiendas con datos."
        )
    elif ejecucion is not None:
        lineas.append(f"La corrida {ejecucion.ejecucion_id} no cerró (sigue '{ejecucion.estado}').")
    else:
        lineas.append("El pipeline terminó sin abrir una corrida.")

    atencion = [f"  {t.nombre}: abandonada {t.abandonada}" for t in progreso.tiendas.values() if t.abandonada]
    atencion += [
        f"  {t.nombre}: terminó sin una sola carta con stock"
        for t in progreso.tiendas.values()
        if t.estado == TERMINADA and not t.abandonada and t.total and t.cartas_con_stock == 0
    ]
    if atencion:
        lineas += ["Para revisar:"] + atencion
    if codigo != 0:
        lineas.append(f"El pipeline terminó con código {codigo}. Sus últimas líneas:")
        lineas += [f"  {l[:160]}" for l in cola_del_log[-6:]]
    lineas.append(
        "Detalle: ultima_corrida_programada.log · diagnóstico: "
        "uv run python .claude/skills/diagnosticar-corrida/scripts/diagnosticar.py"
    )
    return lineas


# --- La consola ---------------------------------------------------------------

class Pantalla:
    """Escribe en la ventana. Con una consola real, redibuja el cuadro en el lugar.

    Sin consola (redirigida a un archivo, o en las pruebas) agrega cada cuadro
    al final, separado, para que la salida siga siendo legible.
    """

    def __init__(self, salida: Optional[TextIO] = None, redibujar: Optional[bool] = None):
        self.salida = salida or sys.stdout
        if redibujar is None:
            redibujar = bool(getattr(self.salida, "isatty", lambda: False)()) and _activar_vt()
        self.redibujar = redibujar

    def escribir(self, texto: str = "") -> None:
        self.salida.write(texto + "\n")
        self.salida.flush()

    def mostrar(self, lineas: List[str]) -> None:
        if self.redibujar:
            # Cursor arriba a la izquierda y borrar hasta el final: sin parpadeo de `cls`.
            self.salida.write("\x1b[H\x1b[J" + "\n".join(lineas) + "\n")
            self.salida.flush()
        else:
            self.escribir("\n".join(lineas))
            self.escribir("-" * 40)

    def en_linea(self, texto: str) -> None:
        """Reescribe la línea actual (la cuenta regresiva)."""
        self.salida.write("\r" + texto.ljust(100))
        self.salida.flush()


def cuenta_regresiva(
    pantalla: Pantalla,
    segundos: int,
    texto: Callable[[int], str],
    dormir: Callable[[float], None] = time.sleep,
    tecla: Optional[Callable[[], bool]] = None,
) -> bool:
    """Cuenta `segundos` hacia atrás. True si se completó o se pulsó Enter; False con Ctrl+C."""
    tecla = tecla or _enter_pulsado
    try:
        for restante in range(segundos, 0, -1):
            pantalla.en_linea(texto(restante))
            for _ in range(10):
                if tecla():
                    pantalla.escribir()
                    return True
                dormir(0.1)
        pantalla.escribir()
        return True
    except KeyboardInterrupt:
        pantalla.escribir()
        return False


# --- Lo que toca Windows ----------------------------------------------------------

def _activar_vt() -> bool:
    """Habilita las secuencias ANSI en la consola de Windows (para redibujar en el lugar)."""
    if sys.platform != "win32":
        return True
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
        modo = ctypes.c_uint32()
        if not kernel32.GetConsoleMode(handle, ctypes.byref(modo)):
            return False
        return bool(kernel32.SetConsoleMode(handle, modo.value | 0x0004))  # ENABLE_VIRTUAL_TERMINAL_PROCESSING
    except (AttributeError, OSError):
        return False


def _enter_pulsado() -> bool:
    """True si se pulsó Enter en la consola (sin bloquear). Fuera de Windows, nunca."""
    if sys.platform != "win32":
        return False
    try:
        import msvcrt
    except ImportError:
        return False
    pulsado = False
    while msvcrt.kbhit():
        pulsado = msvcrt.getwch() in ("\r", "\n") or pulsado
    return pulsado


# Referencia viva al manejador: si el recolector de basura se lo lleva, Windows
# llama a memoria liberada al cerrar la ventana.
_manejador_cierre = None

# Eventos de consola que avisan que el proceso va a morir: cerrar la ventana,
# cerrar la sesión y apagar el equipo. Ctrl+C (0) se atiende como KeyboardInterrupt.
_EVENTOS_CIERRE = {2, 5, 6}


def al_cerrar_la_ventana(accion: Callable[[], None]) -> bool:
    """Corre `accion` si se cierra la ventana (o se cierra sesión o se apaga el equipo).

    Windows le da al proceso ~5 s antes de matarlo: alcanza para cerrar la
    corrida en la base. Devuelve False si no se pudo instalar (no es Windows).
    """
    global _manejador_cierre
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes

    tipo = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.DWORD)

    def manejador(evento: int) -> bool:
        if evento in _EVENTOS_CIERRE:
            try:
                accion()
            except Exception:  # noqa: BLE001 — el proceso muere igual; no hay a quién avisar
                pass
            return True
        return False  # Ctrl+C y Ctrl+Break siguen su camino normal (KeyboardInterrupt)

    _manejador_cierre = tipo(manejador)
    return bool(ctypes.windll.kernel32.SetConsoleCtrlHandler(_manejador_cierre, True))
