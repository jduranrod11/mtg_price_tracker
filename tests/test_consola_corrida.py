"""La ventana de la corrida programada (`src/consola_corrida.py` y `ejecutar_corrida_programada`).

El caso que la motivó, el 2026-11-14: la ventana de la tarea quedaba en blanco y
el usuario la cerraba cuando ya había corrido una a mano. La corrida quedaba
`en_curso` para siempre y el único rastro era el código 0xC000013A de la tarea.

Nada abre una consola real: la pantalla escribe en un `StringIO`, el teclado y la
espera se reemplazan, y el "pipeline" es un `python -c` corto.
"""
import io
import sys
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src import consola_corrida as consola
from src.db.ejecuciones import EN_CURSO, FALLIDA, abrir_ejecucion, cerrar_ejecucion
from src.db.models import Base, Ejecucion
from src.db.tiendas import registrar_tienda
from src.programacion import ejecutar_corrida_programada
from src.progreso import analizar_log, marcar_pendientes

# Líneas con el formato real de `BaseExtractor` (contrato de `src/progreso.py`).
LOG_REAL = [
    "2026-11-14 13:54:13 | INFO     | src.pipeline | === INICIANDO PIPELINE MTG TRACKER | RUN ID: 20261114_165413 ===",
    "2026-11-14 13:54:20 | INFO     | src.extractors.base | [catlotus.cl] Buscando (1/158): 'Acorn Harvest'",
    "2026-11-14 13:54:21 | INFO     | src.extractors.base | [catlotus.cl] Encontradas 3 ofertas de 'Acorn Harvest'",
    "2026-11-14 13:55:00 | INFO     | src.extractors.base | [catlotus.cl] Tienda terminada: 110/158 cartas con stock, 980 ofertas en total.",
    "2026-11-14 13:54:17 | INFO     | src.extractors.base | [paytowin.cl] Buscando (35/158): 'Bolas's Citadel'",
    "2026-11-14 13:54:18 | WARNING  | src.extractors.base | Bloqueo HTTP 429 en https://www.paytowin.cl/api/2026-10/graphql.json. Reintentando en 60.0s (1/3)...",
    "2026-11-14 13:56:29 | ERROR    | src.extractors.base | [reino-eldrazi.cl] Tienda abandonada tras 8 fallos definitivos "
    "seguidos: se saltan las 150 cartas restantes. Lo que alcanzó a traer se carga igual, y su cobertura baja queda registrada.",
    "2026-11-14 13:56:29 | INFO     | src.extractors.base | [reino-eldrazi.cl] Tienda terminada: 0/158 cartas con stock, 0 ofertas en total.",
]


@pytest.fixture
def sesiones(tmp_path):
    """Una base en archivo: la función abre y cierra varias sesiones y todas ven lo mismo."""
    engine = create_engine(f"sqlite:///{tmp_path / 'tracker.db'}")
    Base.metadata.create_all(engine)
    fabrica = sessionmaker(bind=engine)
    s = fabrica()
    for url in ("https://www.catlotus.cl", "https://www.paytowin.cl", "https://www.reino-eldrazi.cl"):
        registrar_tienda(s, url)
    s.close()
    return fabrica


def _corrida(fabrica, ejecucion_id: str, hace: timedelta, estado: str, modo: str = "completa") -> None:
    s = fabrica()
    abrir_ejecucion(s, ejecucion_id, 950.0, 3, modo=modo)
    fila = s.get(Ejecucion, ejecucion_id)
    fila.inicio_utc = (datetime.now(timezone.utc) - hace).replace(tzinfo=None)
    s.commit()
    if estado != EN_CURSO:
        cerrar_ejecucion(s, ejecucion_id, estado=estado, tiendas_con_datos=3, filas_cargadas=100)
    s.close()


# --- ¿Se salta? -----------------------------------------------------------------

def test_una_corrida_completa_reciente_reemplaza_a_la_programada(sesiones):
    """El caso del 2026-11-14: a mano a las 13:54, programada a las 19:00."""
    _corrida(sesiones, "20261114_165413", timedelta(hours=5), "parcial")
    s = sesiones()
    assert consola.corrida_reciente(s).ejecucion_id == "20261114_165413"
    s.close()


@pytest.mark.parametrize("hace, estado, modo", [
    (timedelta(hours=9), "ok", "completa"),       # fuera de la ventana
    (timedelta(hours=1), "fallida", "completa"),  # no dejó precios
    (timedelta(hours=1), "en_curso", "completa"),
    (timedelta(hours=1), "ok", "seleccion"),      # unas pocas tiendas no reemplazan la diaria
])
def test_lo_que_no_reemplaza_a_la_programada(sesiones, hace, estado, modo):
    _corrida(sesiones, "20261114_120000", hace, estado, modo)
    s = sesiones()
    assert consola.corrida_reciente(s) is None
    s.close()


# --- Lo que se ve ---------------------------------------------------------------

def test_progreso_lee_el_motivo_de_una_tienda_abandonada():
    progreso = analizar_log(LOG_REAL)
    reino = progreso.tiendas["reino-eldrazi.cl"]
    assert reino.abandonada == "tras 8 fallos definitivos seguidos"
    assert progreso.tiendas["catlotus.cl"].abandonada is None


def test_el_cuadro_pone_arriba_lo_que_pide_atencion():
    progreso = marcar_pendientes(analizar_log(LOG_REAL), ["catlotus.cl", "paytowin.cl", "reino-eldrazi.cl", "gamequest.cl"])
    lineas = consola.cuadro(progreso, "20261114_165413", timedelta(minutes=7, seconds=5))

    assert "20261114_165413 · 7 min 05 s" in lineas[0]
    assert "2/4 tiendas terminadas (1 abandonada) · 110 cartas con stock · 980 ofertas" in lineas[1]
    filas = [l.split()[0] for l in lineas[4:8]]
    assert filas == ["reino-eldrazi.cl", "paytowin.cl", "gamequest.cl", "catlotus.cl"]
    reino, paytowin, gamequest, catlotus = lineas[4:8]
    assert "ABANDONADA" in reino and "tras 8 fallos definitivos seguidos" in reino
    assert "34/158" in paytowin and "1 bloqueo" in paytowin
    assert "en espera" in gamequest
    assert "terminada" in catlotus and "980" in catlotus
    assert "Ctrl+C" in lineas[-1]


def test_el_resumen_avisa_lo_que_hay_que_revisar():
    progreso = analizar_log(LOG_REAL)
    lineas = consola.resumen_final(None, progreso, 0, LOG_REAL)
    texto = "\n".join(lineas)
    assert "reino-eldrazi.cl: abandonada tras 8 fallos definitivos seguidos" in texto
    assert "diagnosticar.py" in texto


# --- La corrida entera ----------------------------------------------------------

def _pipeline_falso(tmp_path, cuerpo: str) -> list:
    script = tmp_path / "pipeline_falso.py"
    script.write_text(cuerpo, encoding="utf-8")
    return [sys.executable, str(script)]


def _correr(tmp_path, sesiones, comando, **kw):
    salida = io.StringIO()
    codigo = ejecutar_corrida_programada(
        comando=comando, cwd=tmp_path, log_path=tmp_path / "programada.log",
        pantalla=consola.Pantalla(salida, redibujar=False), sesiones=sesiones,
        segundos_para_saltar=kw.pop("segundos_para_saltar", 1), segundos_para_cerrar=0,
        segundos_entre_cuadros=0.05, dormir=kw.pop("dormir", lambda s: None),
        tecla=kw.pop("tecla", lambda: False), **kw,
    )
    return codigo, salida.getvalue(), (tmp_path / "programada.log").read_text(encoding="utf-8")


def test_corre_el_pipeline_y_muestra_cada_tienda(tmp_path, sesiones):
    lineas = "\n".join(LOG_REAL)
    comando = _pipeline_falso(tmp_path, f"import time\nprint({lineas!r}, flush=True)\ntime.sleep(0.3)\n")

    codigo, pantalla, log = _correr(tmp_path, sesiones, comando)

    assert codigo == 0
    assert "Parte en 1 s" in pantalla
    assert "reino-eldrazi.cl" in pantalla and "ABANDONADA" in pantalla
    assert "Para revisar:" in pantalla
    assert "Terminó con código 0" in log


def test_con_una_corrida_reciente_no_lanza_nada(tmp_path, sesiones):
    _corrida(sesiones, "20261114_165413", timedelta(hours=5), "parcial")
    marca = tmp_path / "corrio.txt"
    comando = _pipeline_falso(tmp_path, f"open({str(marca)!r}, 'w').write('si')\n")

    codigo, pantalla, log = _correr(tmp_path, sesiones, comando)

    assert codigo == 0
    assert not marca.exists()
    assert "esta se salta" in pantalla and "20261114_165413" in log


def test_repetir_corre_aunque_haya_una_reciente(tmp_path, sesiones):
    _corrida(sesiones, "20261114_165413", timedelta(hours=5), "parcial")
    marca = tmp_path / "corrio.txt"
    comando = _pipeline_falso(tmp_path, f"open({str(marca)!r}, 'w').write('si')\n")

    _correr(tmp_path, sesiones, comando, saltar_si_reciente=False)

    assert marca.exists()


def test_ctrl_c_antes_de_empezar_la_salta_sin_tocar_la_base(tmp_path, sesiones):
    marca = tmp_path / "corrio.txt"
    comando = _pipeline_falso(tmp_path, f"open({str(marca)!r}, 'w').write('si')\n")

    def ctrl_c():
        raise KeyboardInterrupt

    codigo, pantalla, log = _correr(tmp_path, sesiones, comando, tecla=ctrl_c)

    assert codigo == 0
    assert not marca.exists()
    assert "saltada por el usuario" in log
    s = sesiones()
    assert s.query(Ejecucion).count() == 0
    s.close()


def test_ctrl_c_a_mitad_de_camino_cierra_la_corrida_como_fallida(tmp_path, sesiones, caplog):
    """Antes quedaba `en_curso` para siempre: el pipeline no atrapa KeyboardInterrupt."""
    import logging

    comando = _pipeline_falso(tmp_path, "import time\nprint('RUN ID: 20261114_220002', flush=True)\ntime.sleep(0.5)\n")
    llamadas = []

    def dormir(segundos):
        # Primer cuadro: el pipeline "abrió" su corrida; ahí llega el Ctrl+C.
        llamadas.append(segundos)
        if len(llamadas) == 1:
            _corrida(sesiones, "20261114_220002", timedelta(0), EN_CURSO)
            raise KeyboardInterrupt

    # El aviso va solo a tracker.log (no propaga, para no duplicarse en la ventana).
    registro = logging.getLogger("src.programacion.ventana")
    registro.addHandler(caplog.handler)
    try:
        codigo, pantalla, log = _correr(tmp_path, sesiones, comando, segundos_para_saltar=0, dormir=dormir)
    finally:
        registro.removeHandler(caplog.handler)

    s = sesiones()
    assert s.get(Ejecucion, "20261114_220002").estado == FALLIDA
    s.close()
    assert "Cancelada por el usuario: Ctrl+C" in log
    assert "cerrada como fallida" in pantalla
    assert any("cancelada por el usuario (Ctrl+C): 20261114_220002" in r.getMessage() for r in caplog.records)


def test_enter_parte_sin_esperar_la_cuenta_completa():
    salida = io.StringIO()
    esperas = []
    assert consola.cuenta_regresiva(
        consola.Pantalla(salida, redibujar=False), 30, lambda r: f"Parte en {r} s",
        dormir=esperas.append, tecla=lambda: True,
    )
    assert esperas == []
