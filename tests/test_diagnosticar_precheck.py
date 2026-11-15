"""`--precheck` de la skill diagnosticar-corrida: el filtro de la automatización de Orca.

`anomalias` es pura: las corridas, la tarea, las degradadas y lo que dice el log entran
armados a mano. Lo que lee el log (`es_cancelacion`, `fue_cancelada`, `pasos_de_cierre`)
se prueba con las líneas reales, en el orden en que de verdad las escriben los procesos.
Los casos salen de lo que pasó entre el 2026-11-07 y el 2026-11-15 (ver
`.claude/rules/agentes.md`, fase 3).
"""

import importlib.util
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Callable, Optional

import pandas as pd
import pytest

RUTA = Path(__file__).resolve().parent.parent / ".claude" / "skills" / "diagnosticar-corrida" / "scripts" / "diagnosticar.py"


def _cargar() -> ModuleType:
    spec = importlib.util.spec_from_file_location("diagnosticar", RUTA)
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


diagnosticar = _cargar()

# 2026-11-15 22:30 en Chile (UTC-3): la hora de la automatización.
AHORA = datetime(2026, 11, 16, 1, 30, tzinfo=timezone.utc)
CANCELADA = 3221225786


def corrida(eid: str, minutos: int = 30, estado: str = "ok", modo: str = "completa", proceso: str = "",
            pid: Optional[int] = None) -> SimpleNamespace:
    inicio = datetime.strptime(eid, "%Y%m%d_%H%M%S").replace(tzinfo=timezone.utc)
    fin = None if estado == "en_curso" else (inicio + timedelta(minutes=minutos)).isoformat()
    return SimpleNamespace(id=eid, inicio=inicio.isoformat(), fin=fin, estado=estado, modo=modo,
                           proceso=proceso, pid=pid)


def tarea(ultima_utc: datetime, codigo: int = 0, estado: str = "Ready") -> SimpleNamespace:
    """Como la deja `src/programacion.py`: la hora local sin zona."""
    ultima = ultima_utc.astimezone().replace(tzinfo=None)
    return SimpleNamespace(existe=True, estado=estado, ultima=ultima, ultimo_resultado=codigo,
                           ultima_fallo=codigo not in (0, 267009, 267011))


FINALIZADO = ["2026-11-15 19:31:20 | INFO     | src.pipeline | === PIPELINE FINALIZADO ==="]


def evaluar(lista: list, estado: Optional[SimpleNamespace] = None, degradadas: Optional[list] = None,
            leer_cierre: Callable[[str], Optional[list]] = lambda _e: FINALIZADO,
            cancelada: Callable[[str], bool] = lambda _e: False, ahora: datetime = AHORA) -> tuple:
    return diagnosticar.anomalias(lista, estado, degradadas or [], leer_cierre, cancelada, ahora)


# --- anomalias -------------------------------------------------------------------

def test_una_corrida_diaria_sana_no_despierta_al_agente() -> None:
    lista = [corrida("20261115_220002")]
    raras, en_marcha = evaluar(lista, tarea(datetime(2026, 11, 15, 22, 0, 2, tzinfo=timezone.utc)))
    assert (raras, en_marcha) == ([], [])


def test_sin_corrida_completa_en_26_horas_es_raro() -> None:
    # El 2026-11-13 no hubo corrida completa: la tarea no corrió y nadie lo notó.
    raras, _ = evaluar([corrida("20261114_165413")])
    assert len(raras) == 1 and "Ninguna corrida completa" in raras[0] and "20261114_165413" in raras[0]


def test_una_corrida_viva_reciente_solo_suspende_su_propio_juicio() -> None:
    # Una corrida lanzada desde la app a las 22:15 no puede callar lo demás: lo que se
    # calla a las 22:30 ya no entra en la ventana de mañana.
    lista = [corrida("20261116_011500", estado="en_curso", proceso="VIVA (pid 1)", pid=1),
             corrida("20261115_220002", estado="fallida")]
    raras, en_marcha = evaluar(lista, degradadas=[("reino-eldrazi.cl", "20261115_220002")])
    assert en_marcha == ["20261116_011500 (hace 0.2 h)"]
    assert any("20261115_220002 (completa) cerró como fallida" in r for r in raras)
    assert any("reino-eldrazi.cl" in r for r in raras)
    assert not any("Ninguna corrida completa" in r for r in raras)


def test_una_corrida_viva_por_horas_es_rara() -> None:
    # 20261114_132932 quedó "viva" 15 h porque su PID lo heredó otro proceso (Reglas #8).
    lista = [corrida("20261115_200000", estado="en_curso", proceso="VIVA (pid 7)", pid=7)]
    raras, en_marcha = evaluar(lista)
    assert en_marcha == [] and any("lleva 5.5 h viva" in r for r in raras)


def test_una_corrida_muerta_reciente_es_rara_y_una_vieja_no() -> None:
    lista = [corrida("20261115_220002"),
             corrida("20261115_133000", estado="en_curso", proceso="MUERTA sin cerrar (pid 9)", pid=9),
             corrida("20261107_132710", estado="en_curso", proceso="MUERTA sin cerrar (pid None)")]
    raras, _ = evaluar(lista)
    assert raras == ["La corrida 20261115_133000 murió sin cerrar (pid 9)."]


def test_una_fallida_cancelada_segun_su_log_no_es_rara() -> None:
    lista = [corrida("20261115_220002", estado="fallida"), corrida("20261115_160000")]
    raras, _ = evaluar(lista, cancelada=lambda e: e == "20261115_220002")
    assert raras == []


def test_la_fallida_de_la_tarea_con_codigo_de_cancelacion_no_es_rara() -> None:
    # 20261114_220002: el usuario la cortó (0xC000013A), y se cerró a mano como fallida.
    lista = [corrida("20261114_220002", minutos=398, estado="fallida"), corrida("20261115_120000")]
    estado = tarea(datetime(2026, 11, 14, 22, 0, 0, tzinfo=timezone.utc), codigo=CANCELADA)
    raras, _ = evaluar(lista, estado, ahora=datetime(2026, 11, 15, 15, 0, tzinfo=timezone.utc))
    assert raras == []


def test_una_cancelacion_que_hubo_que_matar_no_deja_el_codigo_como_raro() -> None:
    # Si el pipeline no muere en 15 s tras el Ctrl+C se lo mata, y la tarea queda con 1.
    lista = [corrida("20261115_220002", estado="fallida"), corrida("20261115_160000")]
    estado = tarea(datetime(2026, 11, 15, 22, 0, 2, tzinfo=timezone.utc), codigo=1)
    raras, _ = evaluar(lista, estado, cancelada=lambda e: e == "20261115_220002")
    assert raras == []


def test_una_fallida_sin_cancelacion_es_rara() -> None:
    lista = [corrida("20261115_220002", estado="fallida"), corrida("20261115_160000")]
    raras, _ = evaluar(lista, tarea(datetime(2026, 11, 15, 22, 0, 2, tzinfo=timezone.utc), codigo=1))
    assert any("20261115_220002 (completa) cerró como fallida" in r for r in raras)
    assert any("código 1" in r for r in raras)


def test_un_fallo_del_cierre_es_raro_aunque_la_corrida_cerro_bien() -> None:
    # Reglas #10: un fallo de las alertas no marca la corrida fallida; solo queda en el log.
    pasos = ["2026-11-15 19:30:00 | INFO     | src.db.ejecuciones | Corrida 20261115_220002 cerrada como 'ok'",
             "2026-11-15 19:31:09 | ERROR    | src.pipeline | No se pudieron enviar las alertas por Telegram: "
             "ReadTimeout", *FINALIZADO]
    raras, _ = evaluar([corrida("20261115_220002")], leer_cierre=lambda _e: pasos)
    assert len(raras) == 1 and "No se pudieron enviar las alertas" in raras[0]


def test_un_cierre_cortado_antes_de_pipeline_finalizado_es_raro() -> None:
    pasos = ["2026-11-15 19:30:00 | INFO     | src.db.ejecuciones | Corrida 20261115_220002 cerrada como 'ok'"]
    raras, _ = evaluar([corrida("20261115_220002")], leer_cierre=lambda _e: pasos)
    assert len(raras) == 1 and "PIPELINE FINALIZADO" in raras[0]
    # Sin su cierre en el log (log rotado) no se puede saber: no se inventa.
    assert evaluar([corrida("20261115_220002")], leer_cierre=lambda _e: None)[0] == []


def test_las_degradadas_son_raras() -> None:
    # reino-eldrazi.cl se mudó a www. el 2026-11-14 y salió 0/158.
    raras, _ = evaluar([corrida("20261115_220002")], degradadas=[("reino-eldrazi.cl", "20261114_165413")])
    assert raras == ["Tiendas degradadas en su última corrida (la app sigue con la anterior): "
                     "reino-eldrazi.cl (20261114_165413)."]


def test_la_tarea_que_no_corre_o_esta_deshabilitada_es_rara() -> None:
    lista = [corrida("20261115_220002")]
    raras, _ = evaluar(lista, tarea(datetime(2026, 11, 12, 22, 0, 0, tzinfo=timezone.utc)))
    assert any("no corre desde" in r for r in raras)
    raras, _ = evaluar(lista, tarea(datetime(2026, 11, 15, 22, 0, 2, tzinfo=timezone.utc), estado="Disabled"))
    assert any("deshabilitada" in r for r in raras)
    raras, _ = evaluar(lista, SimpleNamespace(existe=False))
    assert any("no está registrada" in r for r in raras)


# --- degradadas: la última corrida de cada tienda ---------------------------------

def test_una_corrida_acotada_posterior_no_calla_las_degradadas_de_la_diaria(monkeypatch: pytest.MonkeyPatch) -> None:
    # Reglas #2: la última de cada tienda, nunca la última global.
    df = pd.DataFrame([
        {"Ejecucion": "20261115_220002", "Tienda": "reino-eldrazi.cl", "Degradada": True},
        {"Ejecucion": "20261115_220002", "Tienda": "catlotus.cl", "Degradada": False},
        {"Ejecucion": "20261116_003000", "Tienda": "cardkingdom.com", "Degradada": False},
        {"Ejecucion": "20261110_220003", "Tienda": "paytowin.cl", "Degradada": True},
    ])
    monkeypatch.setattr(diagnosticar, "cargar_cobertura", lambda _c: df)
    desde = AHORA - timedelta(hours=diagnosticar.HORAS_PRECHECK)
    assert diagnosticar.degradadas_recientes(None, desde) == [("reino-eldrazi.cl", "20261115_220002")]


# --- lo que se lee del log, con las líneas reales -------------------------------------

# tracker.log, 2026-11-14: quien cancela cierra la corrida primero y lo anota después.
TRACKER_CANCELADA = [
    "2026-11-14 19:59:38 | INFO     | src.pipeline | RUN ID: 20261114_220002 (completa)",
    "2026-11-14 19:59:38 | INFO     | src.db.ejecuciones | Corrida 20261114_220002 abierta: 3 tienda(s), tasa 950.0, modo completa.",
    "2026-11-14 19:59:38 | INFO     | src.db.ejecuciones | Corrida 20261114_220002 cerrada como 'fallida': None fila(s), None/3 tienda(s) con datos.",
    "2026-11-14 19:59:38 | WARNING  | src.programacion | Corrida programada cancelada por el usuario (Ctrl+C): 20261114_220002 cerrada como fallida; lo que había traído no se carga.",
    "2026-11-14 19:59:39 | INFO     | src.extractors.base | [catlotus.cl] Buscando (1/2): 'All Is Dust'",
]


@pytest.fixture
def logs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    def escribir(tracker: list, propio: Optional[list] = None) -> None:
        (tmp_path / "tracker.log").write_text("\n".join(tracker), encoding="utf-8")
        propios = []
        if propio is not None:
            (tmp_path / "ultima_corrida_programada.log").write_text("\n".join(propio), encoding="utf-8")
            propios.append(tmp_path / "ultima_corrida_programada.log")
        monkeypatch.setattr(diagnosticar, "LOG", tmp_path / "tracker.log")
        monkeypatch.setattr(diagnosticar, "LOGS_PROPIOS", propios)
        diagnosticar._leer.cache_clear()
    return escribir


def test_la_cancelacion_de_la_tarea_se_lee_despues_del_cierre(logs: Callable[..., None]) -> None:
    logs(TRACKER_CANCELADA)
    assert diagnosticar.fue_cancelada("20261114_220002", {"20261114_220002"})


def test_la_cancelacion_en_la_salida_propia_va_con_mayuscula(logs: Callable[..., None]) -> None:
    propio = [
        "=== Corrida programada lanzada el 2026-11-14 19:00:00 ===",
        "2026-11-14 19:00:02 | INFO     | src.pipeline | RUN ID: 20261114_220002 (completa)",
        "2026-11-14 19:00:05 | INFO     | src.extractors.base | [catlotus.cl] Buscando (1/158): 'Acorn Harvest'",
        "=== Cancelada por el usuario: Ctrl+C ===",
        "=== Terminó con código 3221225786 ===",
    ]
    logs([], propio)
    assert diagnosticar.fue_cancelada("20261114_220002", {"20261114_220002"})


def test_la_cancelacion_desde_la_app_no_lleva_el_id(logs: Callable[..., None]) -> None:
    tracker = [
        "2026-11-15 01:51:30 | INFO     | src.pipeline | RUN ID: 20261115_045000 (completa)",
        "2026-11-15 01:51:35 | INFO     | src.db.ejecuciones | Corrida 20261115_045000 cerrada como 'fallida': None fila(s)",
        "2026-11-15 01:51:36 | WARNING  | src.runner | La actualización de precios lanzada desde la interfaz fue cancelada por el usuario.",
    ]
    logs(tracker)
    assert diagnosticar.fue_cancelada("20261115_045000", {"20261115_045000"})


def test_una_cancelacion_ajena_minutos_despues_no_cuenta(logs: Callable[..., None]) -> None:
    tracker = [
        "2026-11-15 19:00:02 | INFO     | src.pipeline | RUN ID: 20261115_220002 (completa)",
        "2026-11-15 19:20:00 | ERROR    | src.pipeline | Fallo crítico en el pipeline: x",
        "2026-11-15 19:20:00 | INFO     | src.db.ejecuciones | Corrida 20261115_220002 cerrada como 'fallida'",
        "2026-11-15 19:40:00 | WARNING  | src.runner | La actualización de precios lanzada desde la interfaz fue cancelada por el usuario.",
    ]
    logs(tracker)
    assert not diagnosticar.fue_cancelada("20261115_220002", {"20261115_220002"})
    # Ni la cancelación de un sondeo, que comparte el texto pero no es una corrida.
    assert not diagnosticar.es_cancelacion(
        ["2026-11-15 19:20:01 | WARNING  | src.runner | La sondeo del set lanzada desde la interfaz fue cancelada por el usuario."],
        "20261115_220002",
    )


def test_los_pasos_de_cierre_se_leen_hasta_pipeline_finalizado(logs: Callable[..., None]) -> None:
    logs([
        "2026-11-15 19:00:02 | INFO     | src.pipeline | RUN ID: 20261115_220002 (completa)",
        "2026-11-15 19:30:00 | INFO     | src.db.ejecuciones | Corrida 20261115_220002 cerrada como 'ok': 14 tiendas",
        "2026-11-15 19:30:05 | ERROR    | src.pipeline | No se pudo publicar la foto para el móvil: x",
        "2026-11-15 19:30:09 | INFO     | src.pipeline | === PIPELINE FINALIZADO ===",
        "2026-11-15 19:40:00 | ERROR    | src.pipeline | No se pudo generar el reporte de oportunidades: de otro",
    ])
    pasos = diagnosticar.pasos_de_cierre("20261115_220002", {"20261115_220002"})
    assert pasos is not None and len(pasos) == 3
    assert pasos[-1].endswith("PIPELINE FINALIZADO ===") and not any("de otro" in p for p in pasos)
    assert diagnosticar.pasos_de_cierre("20261101_220002", {"20261101_220002"}) is None
