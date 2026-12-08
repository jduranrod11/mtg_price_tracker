"""Pruebas de la corrida programada (`src.programacion`).

No se toca el Programador de tareas real: se fija el script de PowerShell que
se le manda, cómo se interpreta lo que devuelve, y que `--ejecutar` lance el
comando desde la raíz con la salida en su log y devuelva el código de salida.
"""

import sys
from datetime import datetime
from pathlib import Path

import pytest

from src import programacion
from src.programacion import (
    LIMITE_HORAS,
    NOMBRE_TAREA,
    ejecutar_corrida,
    interpretar_estado,
    script_registrar,
    validar_hora,
)


def test_validar_hora_normaliza_y_rechaza():
    assert validar_hora("8:00") == "08:00"
    assert validar_hora(" 22:30 ") == "22:30"
    with pytest.raises(ValueError):
        validar_hora("25:00")
    with pytest.raises(ValueError):
        validar_hora("ocho")


def test_el_script_registra_una_tarea_diaria_desde_la_raiz(tmp_path):
    """Lo que no puede faltar: el Python del entorno, el script con `--ejecutar`,
    el directorio de trabajo en la raíz (main.py y la base son relativos a
    ella) y los ajustes que recuperan una corrida perdida y evitan dos a la vez."""
    script = script_registrar("8:00", python=r"C:\venv\python.exe", raiz=tmp_path)

    assert r"-Execute 'C:\venv\python.exe'" in script
    assert f"-Argument '\"{tmp_path / 'scripts' / 'programar_corrida.py'}\" --ejecutar'" in script
    assert f"-WorkingDirectory '{tmp_path}'" in script
    assert "-Daily -At '08:00'" in script
    assert "-StartWhenAvailable" in script
    assert "-MultipleInstances IgnoreNew" in script
    assert f"New-TimeSpan -Hours {LIMITE_HORAS}" in script
    assert f"-TaskName '{NOMBRE_TAREA}'" in script and "-Force" in script


def test_una_comilla_en_la_ruta_no_rompe_el_script(tmp_path):
    raiz = tmp_path / "O'Brien"
    script = script_registrar("08:00", python="py", raiz=raiz)
    assert "O''Brien" in script


def test_interpretar_estado_vacio_es_tarea_inexistente():
    assert interpretar_estado("") == programacion.EstadoTarea(existe=False)
    assert interpretar_estado("  \n") == programacion.EstadoTarea(existe=False)


def test_interpretar_estado_lee_hora_proxima_y_resultado():
    salida = (
        '{"estado":"Ready","hora":"2026-09-15T08:00:00","proxima":"2026-09-16T08:00:00",'
        '"ultima":"2026-09-15T08:00:02","resultado":0}'
    )
    estado = interpretar_estado(salida)
    assert estado.existe and estado.estado == "Ready"
    assert estado.hora == "08:00"
    assert estado.proxima == datetime(2026, 9, 16, 8, 0)
    assert estado.ultima == datetime(2026, 9, 15, 8, 0, 2)
    assert estado.ultimo_resultado == 0
    assert not estado.ultima_fallo


def test_una_tarea_que_nunca_corrio_no_tiene_ultima():
    """El Programador de tareas dice 'nunca' con el 30-11-1999 (medido el
    2026-09-15 al registrar la tarea) y el código 267011."""
    salida = (
        '{"estado":"Ready","hora":"2026-09-15T08:00:00","proxima":"2026-09-16T08:00:00",'
        '"ultima":"1999-11-30T00:00:00","resultado":267011}'
    )
    estado = interpretar_estado(salida)
    assert estado.ultima is None
    assert not estado.ultima_fallo


def test_una_ultima_corrida_con_codigo_distinto_de_cero_es_un_fallo():
    salida = (
        '{"estado":"Ready","hora":"2026-09-15T08:00:00","proxima":"2026-09-16T08:00:00",'
        '"ultima":"2026-09-15T08:00:02","resultado":1}'
    )
    assert interpretar_estado(salida).ultima_fallo


def test_ejecutar_corrida_escribe_el_log_y_devuelve_el_codigo(tmp_path):
    """`--ejecutar` es lo que la tarea llama: el código del pipeline tiene que
    llegar al Programador tal cual, y la salida quedar en el log."""
    log = tmp_path / "corrida.log"
    comando = [sys.executable, "-c", "import os; print('cwd', os.getcwd()); raise SystemExit(3)"]

    codigo = ejecutar_corrida(comando=comando, cwd=tmp_path, log_path=log)

    assert codigo == 3
    contenido = log.read_text(encoding="utf-8")
    assert "Corrida programada lanzada" in contenido
    assert f"cwd {tmp_path}" in contenido
    assert "Terminó con código 3" in contenido


# --- Bot de Telegram --------------------------------------------------------

def test_el_bot_corre_sin_ventana_y_con_guardian_que_no_despierta_el_equipo(tmp_path):
    venv = tmp_path / "venv"
    venv.mkdir()
    (venv / "python.exe").touch()
    (venv / "pythonw.exe").touch()

    script = programacion.script_registrar_bot(python=str(venv / "python.exe"), raiz=tmp_path)

    # pythonw: con python.exe quedaría una consola abierta todo el día.
    assert f"-Execute '{venv / 'pythonw.exe'}'" in script
    assert f"-Argument '\"{tmp_path / 'scripts' / 'bot_telegram.py'}\" --servicio'" in script
    assert f"-WorkingDirectory '{tmp_path}'" in script
    # El guardián: un disparo repetido que no hace nada si el bot ya corre.
    assert f"-RepetitionInterval (New-TimeSpan -Minutes {programacion.MINUTOS_GUARDIAN_BOT})" in script
    assert "-MultipleInstances IgnoreNew" in script
    assert "-ExecutionTimeLimit ([TimeSpan]::Zero)" in script
    assert "-AllowStartIfOnBatteries -DontStopIfGoingOnBatteries" in script
    # Despertar el equipo cada cinco minutos sería tenerlo despierto siempre.
    assert "WakeToRun" not in script
    # Reinstalar reemplaza la instancia vieja, que seguiría con el código anterior.
    assert script.index("Stop-ScheduledTask") < script.index("Start-ScheduledTask")


def test_sin_pythonw_usa_el_python_normal(tmp_path):
    script = programacion.script_registrar_bot(python=str(tmp_path / "python.exe"), raiz=tmp_path)
    assert f"-Execute '{tmp_path / 'python.exe'}'" in script


def test_quitar_detiene_antes_de_eliminar():
    """Eliminar la tarea no mata el proceso: el bot seguiría escuchando huérfano."""
    script = programacion.script_quitar(programacion.NOMBRE_TAREA_BOT)
    assert script.index("Stop-ScheduledTask") < script.index("Unregister-ScheduledTask")
    assert f"'{programacion.NOMBRE_TAREA_BOT}'" in script


# --- Servidor de la app web (2026-12-08) ------------------------------------

def test_el_servidor_usa_el_mismo_guardian_que_el_bot(tmp_path):
    venv = tmp_path / "venv"
    venv.mkdir()
    (venv / "python.exe").touch()
    (venv / "pythonw.exe").touch()

    script = programacion.script_registrar_servidor(python=str(venv / "python.exe"), raiz=tmp_path)

    assert f"-Execute '{venv / 'pythonw.exe'}'" in script
    assert f"-Argument '\"{tmp_path / 'scripts' / 'servidor.py'}\" --servicio'" in script
    assert f"'{programacion.NOMBRE_TAREA_SERVIDOR}'" in script
    assert "-MultipleInstances IgnoreNew" in script and "WakeToRun" not in script
    assert script.index("Stop-ScheduledTask") < script.index("Start-ScheduledTask")
    # La del bot no cambió con la extracción del guardián.
    bot = programacion.script_registrar_bot(python=str(venv / "python.exe"), raiz=tmp_path)
    assert bot.replace("bot_telegram.py", "X").replace(programacion.NOMBRE_TAREA_BOT, "T").split("-Description")[0] == \
        script.replace("servidor.py", "X").replace(programacion.NOMBRE_TAREA_SERVIDOR, "T").split("-Description")[0]


def test_el_servicio_se_retira_si_el_puerto_ya_esta_tomado(monkeypatch):
    """El guardián lo lanza cada 5 minutos: con un servidor abierto a mano no debe pelear el puerto."""
    import importlib.util
    import socket
    import sys
    from pathlib import Path

    ruta = Path(__file__).resolve().parent.parent / "scripts" / "servidor.py"
    spec = importlib.util.spec_from_file_location("servidor_script", ruta)
    servidor = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(servidor)

    with socket.socket() as ocupado:
        ocupado.bind(("127.0.0.1", 0))
        ocupado.listen()
        puerto = ocupado.getsockname()[1]
        assert servidor.puerto_ocupado(puerto)
        # Sin --servicio intentaría levantar uvicorn; con él, se retira antes (sin abrir el log:
        # se redirige solo al cargar el script con --servicio en argv, y aquí se cargó sin él).
        monkeypatch.setattr(sys, "argv", ["servidor.py", "--servicio", "--puerto", str(puerto)])
        monkeypatch.chdir(Path.cwd())
        assert servidor.main() == 0
    assert not servidor.puerto_ocupado(puerto)
