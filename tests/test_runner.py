"""Pruebas del disparo del pipeline como subproceso (`src/runner.py`).

Nunca se ejecuta el pipeline real: se le inyecta al ejecutor un comando de
mentira (un `python -c` que imprime y sale con el código que se le pida), así
que la suite sigue sin tocar la red ni tardar minutos.
"""

import sys
import time

import pytest

from src.runner import (
    COMANDO_RENOVAR_PASE,
    LOG_ULTIMA_EJECUCION,
    LOG_ULTIMA_RENOVACION,
    RAIZ_PROYECTO,
    EjecutorPipeline,
    PipelineEnCurso,
    obtener_ejecutor,
    obtener_ejecutor_pase,
    reiniciar_ejecutor,
    resumir_avance,
)


def _comando_python(codigo: str) -> list:
    return [sys.executable, "-c", codigo]


def _esperar_fin(ejecutor: EjecutorPipeline, limite: float = 20.0) -> None:
    """Espera a que el subproceso termine, sin dormir de más."""
    empezo = time.monotonic()
    while ejecutor.esta_corriendo():
        if time.monotonic() - empezo > limite:
            ejecutor.cancelar()
            pytest.fail("El subproceso de prueba no terminó a tiempo.")
        time.sleep(0.05)


@pytest.fixture
def log_tmp(tmp_path):
    return tmp_path / "ultima_ejecucion.log"


def test_una_corrida_exitosa_queda_marcada_como_tal(log_tmp):
    ejecutor = EjecutorPipeline(
        log_path=log_tmp,
        comando=_comando_python("print('=== PIPELINE FINALIZADO ===')"),
    )

    assert not ejecutor.estado().hubo_corrida

    ejecutor.iniciar()
    _esperar_fin(ejecutor)

    estado = ejecutor.estado()
    assert estado.exitosa
    assert not estado.fallida
    assert not estado.corriendo
    assert estado.duracion_segundos >= 0
    assert "=== PIPELINE FINALIZADO ===" in "\n".join(ejecutor.leer_log())


def test_una_corrida_que_falla_se_reporta_como_fallida(log_tmp):
    """El pipeline sale con código != 0 cuando falta la wishlist o la tasa: eso
    tiene que llegar a la interfaz como error, no como corrida exitosa."""
    ejecutor = EjecutorPipeline(
        log_path=log_tmp,
        comando=_comando_python("import sys; print('faltan datos'); sys.exit(1)"),
    )

    ejecutor.iniciar()
    _esperar_fin(ejecutor)

    estado = ejecutor.estado()
    assert estado.fallida
    assert not estado.exitosa
    assert estado.codigo_salida == 1


def test_no_se_pueden_lanzar_dos_corridas_a_la_vez(log_tmp):
    """Dos pipelines simultáneos escribirían dos snapshots del mismo día y se
    pelearían el lock de escritura de SQLite."""
    ejecutor = EjecutorPipeline(
        log_path=log_tmp,
        comando=_comando_python("import time; time.sleep(10)"),
    )

    ejecutor.iniciar()
    try:
        assert ejecutor.esta_corriendo()
        with pytest.raises(PipelineEnCurso):
            ejecutor.iniciar()
    finally:
        ejecutor.cancelar()


def test_cancelar_corta_la_corrida_en_curso(log_tmp):
    ejecutor = EjecutorPipeline(
        log_path=log_tmp,
        comando=_comando_python("import time; time.sleep(30)"),
    )

    ejecutor.iniciar()
    assert ejecutor.esta_corriendo()

    assert ejecutor.cancelar() is True

    estado = ejecutor.estado()
    assert not estado.corriendo
    assert estado.cancelada
    # Cancelar no es éxito: la corrida quedó a medias.
    assert not estado.exitosa


def test_cancelar_sin_corrida_no_revienta(log_tmp):
    assert EjecutorPipeline(log_path=log_tmp).cancelar() is False


def test_se_puede_relanzar_despues_de_terminar(log_tmp):
    ejecutor = EjecutorPipeline(log_path=log_tmp, comando=_comando_python("print('uno')"))

    ejecutor.iniciar()
    _esperar_fin(ejecutor)

    ejecutor.comando = _comando_python("print('dos')")
    ejecutor.iniciar()
    _esperar_fin(ejecutor)

    estado = ejecutor.estado()
    assert estado.exitosa
    assert not estado.cancelada  # el estado de la corrida anterior no se arrastra
    # El log se sobrescribe: es la ventana de la última corrida, no un histórico.
    salida = "\n".join(ejecutor.leer_log())
    assert "dos" in salida and "uno" not in salida


def test_leer_log_sin_archivo_devuelve_vacio(log_tmp):
    assert EjecutorPipeline(log_path=log_tmp).leer_log() == []


def test_leer_log_acota_a_las_ultimas_lineas(log_tmp):
    ejecutor = EjecutorPipeline(
        log_path=log_tmp,
        comando=_comando_python("[print(f'linea {i}') for i in range(50)]"),
    )

    ejecutor.iniciar()
    _esperar_fin(ejecutor)

    ultimas = ejecutor.leer_log(ultimas_lineas=5)
    assert len(ultimas) == 5
    assert ultimas[-1] == "linea 49"


# --------------------------------------------------------------------------
# El asistente del pase, el otro subproceso que dispara la interfaz
# --------------------------------------------------------------------------

def test_el_asistente_del_pase_va_por_su_propio_ejecutor():
    """Compartir el ejecutor con la corrida haría que lanzar uno pisara al otro,
    y son dos procesos que pueden convivir."""
    reiniciar_ejecutor()
    try:
        pase = obtener_ejecutor_pase()

        assert pase is not obtener_ejecutor()
        assert pase is obtener_ejecutor_pase()  # singleton, como el de la corrida
        assert pase.comando == COMANDO_RENOVAR_PASE
        # Log aparte: el tablero de avance lee el de la corrida y se confundiría
        # con el texto del asistente.
        assert pase.log_path == LOG_ULTIMA_RENOVACION != LOG_ULTIMA_EJECUCION
    finally:
        reiniciar_ejecutor()


def test_el_comando_del_asistente_apunta_a_un_script_que_existe():
    """La ruta es un string suelto: si el script se renombra, el botón del
    dashboard fallaría recién al hacer clic."""
    assert (RAIZ_PROYECTO / COMANDO_RENOVAR_PASE[1]).exists()


def test_el_rechazo_dice_cual_de_los_dos_procesos_esta_en_marcha(log_tmp):
    """Con dos cosas que la interfaz puede lanzar, un 'ya hay una en marcha' sin
    decir cuál no le sirve a nadie."""
    ejecutor = EjecutorPipeline(
        log_path=log_tmp,
        comando=_comando_python("import time; time.sleep(10)"),
        etiqueta="renovación del pase",
    )

    ejecutor.iniciar()
    try:
        with pytest.raises(PipelineEnCurso, match="renovación del pase"):
            ejecutor.iniciar()
    finally:
        ejecutor.cancelar()


def test_resumir_avance_toma_la_ultima_carta_buscada():
    lineas = [
        "2026-08-21 10:00:00 | INFO | src.pipeline | Lanzando todos los extractores...",
        "2026-08-21 10:00:05 | INFO | src.extractors.base | [oasisgames.cl] Buscando (1/119): 'Defile'",
        "2026-08-21 10:00:08 | INFO | src.extractors.base | [catlotus.cl] Buscando (7/119): 'Sol Ring'",
    ]

    assert resumir_avance(lineas) == "[catlotus.cl] Buscando (7/119): 'Sol Ring'"


def test_resumir_avance_sin_progreso_devuelve_none():
    assert resumir_avance(["algo que no es progreso"]) is None
    assert resumir_avance([]) is None


def test_la_seleccion_de_tiendas_viaja_como_argumentos(log_tmp):
    """El selector del dashboard se traduce a `--tienda` por cada una."""
    ejecutor = EjecutorPipeline(
        log_path=log_tmp,
        comando=_comando_python("import sys; print(' '.join(sys.argv[1:]))"),
    )

    ejecutor.iniciar(tiendas=["https://www.catlotus.cl", "https://gamequest.cl"])
    _esperar_fin(ejecutor)

    salida = "\n".join(ejecutor.leer_log())
    assert "--tienda https://www.catlotus.cl --tienda https://gamequest.cl" in salida


def test_sin_seleccion_no_se_agregan_argumentos(log_tmp):
    """Equivale a `uv run main.py` a secas: recorre todas las activas."""
    ejecutor = EjecutorPipeline(
        log_path=log_tmp,
        comando=_comando_python("import sys; print(f'args={sys.argv[1:]}')"),
    )

    ejecutor.iniciar()
    _esperar_fin(ejecutor)

    assert "args=[]" in "\n".join(ejecutor.leer_log())


def test_la_seleccion_no_queda_pegada_para_la_corrida_siguiente(log_tmp):
    ejecutor = EjecutorPipeline(
        log_path=log_tmp,
        comando=_comando_python("import sys; print(f'args={sys.argv[1:]}')"),
    )

    ejecutor.iniciar(tiendas=["https://www.catlotus.cl"])
    _esperar_fin(ejecutor)

    ejecutor.iniciar()
    _esperar_fin(ejecutor)

    assert "args=[]" in "\n".join(ejecutor.leer_log())
