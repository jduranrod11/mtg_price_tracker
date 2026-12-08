"""
Corrida programada: el pipeline como tarea diaria del Programador de tareas.

Sin esto el tracker solo corre cuando alguien lo dispara, y las alertas no
tienen de qué avisar. Se usa el Programador de tareas de Windows —lo que hay
en la máquina donde corre— a través de PowerShell, en vez de un servicio o un
proceso residente: no hay nada que mantener vivo, y el propio sistema se
encarga de la hora, de recuperar una corrida perdida y de no lanzar dos a la
vez.

La tarea no ejecuta `main.py` directo sino `scripts/programar_corrida.py
--ejecutar` (`ejecutar_corrida_programada`), que fija el directorio de trabajo,
manda la salida a su propio log y devuelve el código de salida del pipeline. Lo
que decide si una corrida vale sigue siendo el pipeline (Reglas #8); el
envoltorio decide solo si se lanza (no si ya hubo una reciente, no si el
usuario la salta) y qué se ve en la ventana mientras corre
(`src/consola_corrida.py`).

Lo que la tarea NO hace es renovar el pase de Cloudflare de Card Kingdom: eso
abre un navegador y es semiasistido (Reglas #1). Una corrida programada con
el pase vencido sigue con el pricelist en caché y lo anota como WARNING, y la
alerta de benchmark viejo es la que avisa que hay que renovarlo.
"""
import json
import logging
import os
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, List, Optional

from src.utils.logger import get_logger

logger = get_logger(__name__)

RAIZ_PROYECTO = Path(__file__).resolve().parent.parent

NOMBRE_TAREA = "MTG Price Tracker"
HORA_DEFECTO = "08:00"

# Salida de la última corrida programada. Se sobrescribe en cada ejecución: el
# histórico ya vive en `tracker.log`, esto es para ver qué pasó la última vez
# sin abrir el Programador de tareas.
LOG_CORRIDA_PROGRAMADA = RAIZ_PROYECTO / "ultima_corrida_programada.log"

# Tope de duración de la tarea. Una corrida tarda ~32 minutos (medido); si
# pasa de tres horas algo está colgado y el sistema la mata.
LIMITE_HORAS = 3

# `sys.executable` y no "uv run", igual que el runner del dashboard: la tarea
# corre sin el PATH de la consola y no puede depender de que `uv` esté ahí.
COMANDO_PIPELINE = [sys.executable, "main.py"]


class PlataformaNoSoportada(RuntimeError):
    """El Programador de tareas es de Windows; en otro sistema se sugiere cron."""


@dataclass(frozen=True)
class EstadoTarea:
    existe: bool
    estado: Optional[str] = None       # Ready | Running | Disabled ...
    hora: Optional[str] = None         # "08:00"
    proxima: Optional[datetime] = None
    ultima: Optional[datetime] = None
    ultimo_resultado: Optional[int] = None  # 0 = bien; 267011 = nunca corrió

    @property
    def ultima_fallo(self) -> bool:
        return self.ultima is not None and self.ultimo_resultado not in (None, 0, 267009, 267011)


def validar_hora(hora: str) -> str:
    """Normaliza `HH:MM` (acepta `8:00`) o levanta ValueError."""
    try:
        return datetime.strptime(hora.strip(), "%H:%M").strftime("%H:%M")
    except ValueError as e:
        raise ValueError(f"Hora inválida: {hora!r}. Se espera HH:MM, por ejemplo 08:00.") from e


def _es_windows() -> bool:
    return sys.platform.startswith("win")


def _powershell(script: str) -> str:
    """Corre un script de PowerShell y devuelve su salida estándar."""
    resultado = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if resultado.returncode != 0:
        raise RuntimeError(resultado.stderr.strip() or f"PowerShell terminó con código {resultado.returncode}.")
    return resultado.stdout


def _entre_comillas(valor: str) -> str:
    """Literal de PowerShell entre comillas simples."""
    return "'" + valor.replace("'", "''") + "'"


def script_registrar(hora: str, python: Optional[str] = None, raiz: Optional[Path] = None) -> str:
    """El script de PowerShell que crea (o reemplaza) la tarea diaria.

    * `-StartWhenAvailable`: si el equipo estaba apagado o dormido a esa hora,
      la corrida se lanza al encenderse en vez de perderse hasta mañana.
    * `-WakeToRun`: despierta el equipo si está suspendido.
    * `-MultipleInstances IgnoreNew`: el sistema no lanza una segunda mientras
      la anterior sigue; el pipeline además tiene su propio cerrojo
      (`CorridaEnCurso`) contra las lanzadas desde el dashboard.
    * `-ExecutionTimeLimit`: mata una corrida colgada.
    """
    hora = validar_hora(hora)
    python = python or sys.executable
    raiz = raiz or RAIZ_PROYECTO
    script_corrida = raiz / "scripts" / "programar_corrida.py"
    argumento = f'"{script_corrida}" --ejecutar'
    return "\n".join([
        f"$accion = New-ScheduledTaskAction -Execute {_entre_comillas(python)} "
        f"-Argument {_entre_comillas(argumento)} "
        f"-WorkingDirectory {_entre_comillas(str(raiz))}",
        f"$disparo = New-ScheduledTaskTrigger -Daily -At {_entre_comillas(hora)}",
        "$ajustes = New-ScheduledTaskSettingsSet -StartWhenAvailable -WakeToRun "
        f"-MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours {LIMITE_HORAS})",
        f"Register-ScheduledTask -TaskName {_entre_comillas(NOMBRE_TAREA)} -Action $accion "
        "-Trigger $disparo -Settings $ajustes -Force "
        f"-Description {_entre_comillas('Extrae y carga los precios del MTG Price Tracker una vez al día.')} "
        "| Out-Null",
    ])


def script_quitar(nombre: str = NOMBRE_TAREA) -> str:
    # Stop antes de Unregister: quitar la tarea no mata el proceso que lanzó,
    # y el bot quedaría escuchando sin nada que lo administre.
    return "\n".join([
        f"Stop-ScheduledTask -TaskName {_entre_comillas(nombre)} -ErrorAction SilentlyContinue",
        f"Unregister-ScheduledTask -TaskName {_entre_comillas(nombre)} "
        "-Confirm:$false -ErrorAction SilentlyContinue",
    ])


def script_estado(nombre: str = NOMBRE_TAREA) -> str:
    """Devuelve un JSON con el estado de la tarea, o nada si no existe."""
    return "\n".join([
        f"$t = Get-ScheduledTask -TaskName {_entre_comillas(nombre)} -ErrorAction SilentlyContinue",
        "if ($t) {",
        "  $i = $t | Get-ScheduledTaskInfo",
        "  [pscustomobject]@{",
        "    estado = $t.State.ToString();",
        "    hora = $t.Triggers[0].StartBoundary;",
        "    proxima = $i.NextRunTime.ToString('s');",
        "    ultima = $i.LastRunTime.ToString('s');",
        "    resultado = $i.LastTaskResult",
        "  } | ConvertTo-Json -Compress",
        "}",
        # Si la tarea no existe, el último comando que corrió es el
        # `Get-ScheduledTask` fallido y PowerShell devolvería 1 aunque el
        # `-ErrorAction SilentlyContinue` se haya tragado el error. Para este
        # script "sin salida" ya significa "no existe".
        "exit 0",
    ])


def _fecha(texto: Optional[str]) -> Optional[datetime]:
    if not texto:
        return None
    try:
        fecha = datetime.fromisoformat(texto)
    except ValueError:
        return None
    # "Nunca" en el Programador de tareas es el 30-11-1999 (medido); otras
    # versiones usan 1899. Cualquier fecha anterior al 2001 es "nunca".
    return fecha if fecha.year > 2000 else None


def interpretar_estado(salida: str) -> EstadoTarea:
    """Traduce la salida JSON de `script_estado` a un `EstadoTarea`."""
    salida = salida.strip()
    if not salida:
        return EstadoTarea(existe=False)
    datos = json.loads(salida)
    hora = None
    limite = datos.get("hora") or ""
    if "T" in limite:
        hora = limite.split("T", 1)[1][:5]
    return EstadoTarea(
        existe=True,
        estado=datos.get("estado"),
        hora=hora,
        proxima=_fecha(datos.get("proxima")),
        ultima=_fecha(datos.get("ultima")),
        ultimo_resultado=datos.get("resultado"),
    )


def _exigir_windows() -> None:
    if not _es_windows():
        raise PlataformaNoSoportada(
            "La corrida programada usa el Programador de tareas de Windows. En este sistema "
            "usa cron, por ejemplo:\n"
            f"  0 8 * * *  cd {RAIZ_PROYECTO} && {sys.executable} scripts/programar_corrida.py --ejecutar"
        )


def registrar(hora: str = HORA_DEFECTO) -> None:
    """Crea o reemplaza la tarea diaria a esa hora."""
    _exigir_windows()
    _powershell(script_registrar(hora))
    logger.info(f"Tarea '{NOMBRE_TAREA}' registrada: todos los días a las {validar_hora(hora)}.")


def quitar() -> None:
    _exigir_windows()
    _powershell(script_quitar())
    logger.info(f"Tarea '{NOMBRE_TAREA}' eliminada.")


def estado_tarea(nombre: str = NOMBRE_TAREA) -> EstadoTarea:
    """Estado de la tarea; `existe=False` si no está registrada o no es Windows."""
    if not _es_windows():
        return EstadoTarea(existe=False)
    try:
        return interpretar_estado(_powershell(script_estado(nombre)))
    except (RuntimeError, ValueError) as e:
        logger.warning(f"No se pudo consultar la tarea programada: {e}")
        return EstadoTarea(existe=False)


def ejecutar_corrida(
    comando: Optional[List[str]] = None,
    cwd: Optional[Path] = None,
    log_path: Optional[Path] = None,
) -> int:
    """Lanza el pipeline con la salida en su log y devuelve su código de salida.

    Es lo que corre la tarea. No decide nada: si el pipeline aborta (sin tasa,
    otra corrida viva, sin benchmark) el código distinto de cero llega al
    Programador de tareas y queda en `ultimo_resultado`.
    """
    comando = comando or COMANDO_PIPELINE
    cwd = cwd or RAIZ_PROYECTO
    log_path = log_path or LOG_CORRIDA_PROGRAMADA

    with open(log_path, "w", encoding="utf-8") as log:
        log.write(f"=== Corrida programada lanzada el {datetime.now():%Y-%m-%d %H:%M:%S} ===\n")
        log.flush()
        proceso = subprocess.run(comando, cwd=str(cwd), stdout=log, stderr=subprocess.STDOUT)
        log.write(f"=== Terminó con código {proceso.returncode} ===\n")
    return proceso.returncode


def _leer_log(log_path: Path) -> List[str]:
    """El log tal como va: el subproceso lo sigue escribiendo, la última línea puede estar cortada."""
    try:
        return log_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []


def _registro_sin_consola() -> logging.Logger:
    """El logger del módulo, pero solo hacia tracker.log.

    En la ventana de la corrida lo que se ve lo escribe `Pantalla`; si el aviso
    pasara también por la consola del logger saldría dos veces, una con el
    formato del log.
    """
    registro = logging.getLogger(f"{__name__}.ventana")
    if not registro.handlers:
        registro.propagate = False
        registro.setLevel(logging.INFO)
        for handler in logger.handlers:
            if isinstance(handler, logging.FileHandler):
                registro.addHandler(handler)
    return registro


def _anotar_en_log(log_path: Path, mensaje: str) -> None:
    """Deja en el log de la tarea qué pasó cuando no hubo corrida (saltada o reemplazada)."""
    with open(log_path, "w", encoding="utf-8") as log:
        log.write(f"=== Corrida programada del {datetime.now():%Y-%m-%d %H:%M:%S} ===\n{mensaje}\n")


def ejecutar_corrida_programada(
    comando: Optional[List[str]] = None,
    cwd: Optional[Path] = None,
    log_path: Optional[Path] = None,
    pantalla=None,
    sesiones: Optional[Callable] = None,
    saltar_si_reciente: bool = True,
    segundos_para_saltar: Optional[int] = None,
    segundos_para_cerrar: Optional[int] = None,
    segundos_entre_cuadros: Optional[float] = None,
    dormir: Callable[[float], None] = time.sleep,
    tecla: Optional[Callable[[], bool]] = None,
) -> int:
    """Lo que corre la tarea: el pipeline con una ventana que muestra cómo va, y que se salta o se cancela limpio.

    Ver `src/consola_corrida.py` para el porqué de cada paso. Devuelve el código
    del pipeline, o 0 si la corrida se saltó (porque ya hubo una reciente o
    porque el usuario la saltó antes de empezar): saltarla es una decisión, no
    un fallo, y el Programador de tareas no debe mostrarla como tal. Una
    cancelación a mitad de camino sí devuelve el código del proceso cortado.
    """
    from src import consola_corrida as consola
    from src.db.ejecuciones import cerrar_corridas_cortadas, obtener_ejecucion
    from src.db.tiendas import listar_tiendas
    from src.progreso import analizar_log, marcar_pendientes

    comando = comando or COMANDO_PIPELINE
    cwd = cwd or RAIZ_PROYECTO
    log_path = log_path or LOG_CORRIDA_PROGRAMADA
    if sesiones is None:
        from src.db.session import SessionLocal as sesiones
    pantalla = pantalla or consola.Pantalla()
    registro = _registro_sin_consola()
    para_saltar = consola.SEGUNDOS_PARA_SALTAR if segundos_para_saltar is None else segundos_para_saltar
    para_cerrar = consola.SEGUNDOS_PARA_CERRAR if segundos_para_cerrar is None else segundos_para_cerrar
    entre_cuadros = consola.SEGUNDOS_ENTRE_CUADROS if segundos_entre_cuadros is None else segundos_entre_cuadros

    def cerrar_ventana() -> None:
        consola.cuenta_regresiva(
            pantalla, para_cerrar, lambda r: f"Esta ventana se cierra sola en {r} s (Enter: cerrarla ya).",
            dormir, tecla,
        )

    pantalla.escribir(f"MTG Price Tracker · corrida programada del {datetime.now():%d-%m-%Y %H:%M}")
    sesion = sesiones()
    try:
        reciente = consola.corrida_reciente(sesion) if saltar_si_reciente else None
        nombres = [t.nombre for t in listar_tiendas(sesion, solo_activas=True)]
    finally:
        sesion.close()

    if reciente is not None:
        mensaje = (
            f"Ya hubo una corrida completa a las {consola._hora_local(reciente.inicio_utc)} "
            f"({reciente.ejecucion_id}, {reciente.estado}), hace menos de "
            f"{consola.HORAS_CORRIDA_RECIENTE:g} h: esta se salta. Para correr igual: uv run main.py"
        )
        registro.info(f"Corrida programada saltada: {mensaje}")
        _anotar_en_log(log_path, mensaje)
        pantalla.escribir(mensaje)
        cerrar_ventana()
        return 0

    pantalla.escribir(
        "Extrae los precios de todas las tiendas activas y los carga (~30 min). "
        f"Si ya corriste una a mano o no la quieres ahora, sáltala en los próximos {para_saltar} s."
    )
    seguir = consola.cuenta_regresiva(
        pantalla, para_saltar,
        lambda r: f"Parte en {r} s · Enter: partir ya · Ctrl+C o cerrar la ventana: saltarla (no toca la base)",
        dormir, tecla,
    )
    if not seguir:
        mensaje = "Corrida programada saltada por el usuario antes de empezar: no se abrió ninguna corrida."
        registro.info(mensaje)
        _anotar_en_log(log_path, mensaje)
        pantalla.escribir(mensaje)
        return 0

    inicio = datetime.now(timezone.utc)
    canceladas: List[str] = []

    def cancelar(motivo: str) -> None:
        """Cierra como `fallida` lo que la corrida alcanzó a abrir (`cerrar_corridas_cortadas`)."""
        if canceladas:
            return
        canceladas.append(motivo)
        sesion_cancelar = sesiones()
        try:
            ids = cerrar_corridas_cortadas(sesion_cancelar, inicio)
        finally:
            sesion_cancelar.close()
        registro.warning(
            f"Corrida programada cancelada por el usuario ({motivo}): "
            + (f"{', '.join(ids)} cerrada como fallida" if ids else "no alcanzó a abrir su corrida")
            + "; lo que había traído no se carga."
        )

    with open(log_path, "w", encoding="utf-8") as log:
        log.write(f"=== Corrida programada lanzada el {datetime.now():%Y-%m-%d %H:%M:%S} ===\n")
        log.flush()
        # UTF-8 explícito: con la salida a un archivo, Python en Windows escribe en
        # cp1252 lo que no pase por el logger del proyecto (un traceback, un print)
        # y el log queda con dos codificaciones mezcladas.
        entorno = {**os.environ, "PYTHONIOENCODING": "utf-8"}
        proceso = subprocess.Popen(comando, cwd=str(cwd), stdout=log, stderr=subprocess.STDOUT, env=entorno)

        def al_cerrar() -> None:
            # Windows da ~5 s: el pipeline muere por su cuenta (comparte la ventana),
            # y acá solo hay que dejar la corrida cerrada en la base.
            try:
                proceso.kill()
            except OSError:
                pass
            cancelar("se cerró la ventana")
            log.write("=== Cancelada por el usuario: se cerró la ventana ===\n")
            log.flush()

        consola.al_cerrar_la_ventana(al_cerrar)
        try:
            while proceso.poll() is None:
                lineas = _leer_log(log_path)
                progreso = marcar_pendientes(analizar_log(lineas), nombres)
                pantalla.mostrar(consola.cuadro(
                    progreso, consola.ejecucion_del_log(lineas), datetime.now(timezone.utc) - inicio
                ))
                dormir(entre_cuadros)
            codigo = proceso.returncode
        except KeyboardInterrupt:
            # El Ctrl+C le llega también al pipeline (comparten la ventana): se
            # le da tiempo de morir solo y, si no, se lo mata.
            try:
                proceso.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proceso.kill()
                proceso.wait()
            cancelar("Ctrl+C")
            codigo = proceso.returncode if proceso.returncode is not None else 1
            log.write("=== Cancelada por el usuario: Ctrl+C ===\n")
        log.write(f"=== Terminó con código {codigo} ===\n")

    lineas = _leer_log(log_path)
    progreso = marcar_pendientes(analizar_log(lineas), nombres)
    ejecucion_id = consola.ejecucion_del_log(lineas)
    sesion = sesiones()
    try:
        ejecucion = obtener_ejecucion(sesion, ejecucion_id) if ejecucion_id else None
        pantalla.mostrar(consola.cuadro(progreso, ejecucion_id, datetime.now(timezone.utc) - inicio)[:-2])
        for linea in consola.resumen_final(ejecucion, progreso, codigo, lineas):
            pantalla.escribir(linea)
    finally:
        sesion.close()
    if canceladas:
        pantalla.escribir(f"Cancelada por el usuario ({canceladas[0]}): la corrida quedó cerrada como fallida.")
    cerrar_ventana()
    return codigo


# --- Bot de Telegram --------------------------------------------------------
#
# El bot (`src/bot_telegram.py`) sí es un proceso residente: tiene que estar
# escuchando para responder. Lo administra una segunda tarea, distinta de la
# corrida diaria, porque su ciclo de vida no se parece en nada.

NOMBRE_TAREA_BOT = "MTG Price Tracker - Bot"

# Cada cuánto el Programador de tareas intenta lanzarlo. Con
# `-MultipleInstances IgnoreNew` el disparo no hace nada si el bot ya corre, así
# que funciona como guardián: arranca solo al iniciar sesión y, si el proceso
# muere, vuelve en a lo sumo estos minutos. Un disparo `-AtLogOn` haría lo
# primero pero no lo segundo, y además exige permisos de administrador.
MINUTOS_GUARDIAN_BOT = 5

# Salida del bot: en el modo de la tarea no hay consola (`pythonw.exe`), así
# que stdout y stderr van acá. Se acumula entre reinicios para no perder la
# traza de una caída, con tope de tamaño (`scripts/bot_telegram.py`).
LOG_BOT = RAIZ_PROYECTO / "bot_telegram.log"


def _pythonw(python: Optional[str] = None) -> str:
    """El intérprete sin ventana junto al de la venv; si no está, el normal.

    Con `python.exe` la tarea abriría una consola que queda a la vista todo
    el día mientras el bot escucha.
    """
    ruta = Path(python or sys.executable)
    sin_ventana = ruta.with_name("pythonw.exe")
    return str(sin_ventana if sin_ventana.exists() else ruta)


def script_registrar_bot(python: Optional[str] = None, raiz: Optional[Path] = None) -> str:
    """El script de PowerShell que crea (o reemplaza) la tarea del bot y la lanza.

    * Disparo cada `MINUTOS_GUARDIAN_BOT` minutos con `-MultipleInstances
      IgnoreNew`: el guardián (ver arriba).
    * **Sin `-WakeToRun`**: despertar el equipo cada cinco minutos para
      escuchar sería tenerlo despierto siempre. Dormido, Telegram guarda los
      mensajes y el bot los responde al despertar.
    * `-ExecutionTimeLimit` en cero: sin tope. La corrida diaria tiene tres
      horas; el bot no termina nunca.
    * `-AllowStartIfOnBatteries -DontStopIfGoingOnBatteries`: por defecto el
      Programador no lanza tareas con batería y mata las que corren al
      desenchufar, y en un notebook eso apagaría el bot sin aviso.
    """
    return _script_guardian(NOMBRE_TAREA_BOT, "bot_telegram.py",
                            "Bot de Telegram del MTG Price Tracker: busca una carta cuando se la escriben.",
                            python, raiz)


def _script_guardian(nombre: str, script: str, descripcion: str, python: Optional[str] = None,
                     raiz: Optional[Path] = None) -> str:
    """Una tarea residente con guardián (la del bot y la del servidor): ver `script_registrar_bot`."""
    python = _pythonw(python)
    raiz = raiz or RAIZ_PROYECTO
    argumento = f'"{raiz / "scripts" / script}" --servicio'
    return "\n".join([
        f"$accion = New-ScheduledTaskAction -Execute {_entre_comillas(python)} "
        f"-Argument {_entre_comillas(argumento)} "
        f"-WorkingDirectory {_entre_comillas(str(raiz))}",
        "$disparo = New-ScheduledTaskTrigger -Once -At (Get-Date) "
        f"-RepetitionInterval (New-TimeSpan -Minutes {MINUTOS_GUARDIAN_BOT})",
        "$ajustes = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew "
        "-ExecutionTimeLimit ([TimeSpan]::Zero) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries",
        f"Register-ScheduledTask -TaskName {_entre_comillas(nombre)} -Action $accion "
        "-Trigger $disparo -Settings $ajustes -Force "
        f"-Description {_entre_comillas(descripcion)} "
        "| Out-Null",
        # Reemplazar la tarea no mata la instancia anterior, que seguiría con el
        # código viejo: se la detiene y se lanza la nueva de inmediato.
        script_reiniciar(nombre),
    ])


def script_reiniciar(nombre: str) -> str:
    return "\n".join([
        f"Stop-ScheduledTask -TaskName {_entre_comillas(nombre)} -ErrorAction SilentlyContinue",
        f"Start-ScheduledTask -TaskName {_entre_comillas(nombre)}",
    ])


def registrar_bot() -> None:
    """Crea o reemplaza la tarea del bot y lo deja corriendo."""
    _exigir_windows()
    _powershell(script_registrar_bot())
    logger.info(f"Tarea '{NOMBRE_TAREA_BOT}' registrada y lanzada.")


def quitar_bot() -> None:
    """Detiene el bot y elimina su tarea."""
    _exigir_windows()
    _powershell(script_quitar(NOMBRE_TAREA_BOT))
    logger.info(f"Tarea '{NOMBRE_TAREA_BOT}' eliminada.")


# --- Servidor de la app web (2026-12-08) -------------------------------------
#
# Con los amigos entrando por Funnel, el servidor tiene que estar arriba aunque nadie lo
# levante a mano: si el PC se reiniciaba, quedaban afuera hasta que el usuario abría una
# consola. Es el mismo guardián que el bot (cada 5 minutos, `IgnoreNew`, sin despertar el
# equipo). Funnel no necesita tarea: `tailscale funnel --bg` queda guardado en Tailscale y
# vuelve solo al reiniciar.

NOMBRE_TAREA_SERVIDOR = "MTG Price Tracker - Servidor"
LOG_SERVIDOR = RAIZ_PROYECTO / "servidor.log"


def script_registrar_servidor(python: Optional[str] = None, raiz: Optional[Path] = None) -> str:
    return _script_guardian(NOMBRE_TAREA_SERVIDOR, "servidor.py",
                            "App web del MTG Price Tracker: la que abren los amigos por Tailscale Funnel.",
                            python, raiz)


def registrar_servidor() -> None:
    """Crea o reemplaza la tarea del servidor y lo deja corriendo."""
    _exigir_windows()
    _powershell(script_registrar_servidor())
    logger.info(f"Tarea '{NOMBRE_TAREA_SERVIDOR}' registrada y lanzada.")


def reiniciar_servidor() -> None:
    """Detiene el servidor de la tarea y lo vuelve a lanzar: toma el código y el front nuevos."""
    _exigir_windows()
    _powershell(script_reiniciar(NOMBRE_TAREA_SERVIDOR))
    logger.info(f"Tarea '{NOMBRE_TAREA_SERVIDOR}' reiniciada.")


def quitar_servidor() -> None:
    """Detiene el servidor de la tarea y elimina la tarea."""
    _exigir_windows()
    _powershell(script_quitar(NOMBRE_TAREA_SERVIDOR))
    logger.info(f"Tarea '{NOMBRE_TAREA_SERVIDOR}' eliminada.")
