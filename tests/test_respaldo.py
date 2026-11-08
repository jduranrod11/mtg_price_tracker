"""Respaldo automático de la base y revisión periódica de índices.

Hasta el 2026-11-08 la base (82 días de historia de precios, la wishlist y la
configuración) no tenía respaldo. Todo corre sobre bases temporales en disco:
`conftest.py` apunta las carpetas reales a `tmp_path`.
"""
import sqlite3
import zipfile
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import create_engine

from src.db import indices, respaldo
from src.db.models import Base


# --- Rotación -----------------------------------------------------------------

def test_conserva_el_mas_nuevo_de_cada_dia_y_de_cada_semana():
    """Tres corridas al día durante 40 días: quedan 7 diarios + las semanas viejas."""
    inicio = datetime(2026, 9, 28)  # lunes
    fechas = [inicio + timedelta(days=d, hours=h) for d in range(40) for h in (9, 15, 21)]

    conservados = respaldo.elegir_conservados(fechas, dias=7, semanas=4)

    ultimo = inicio + timedelta(days=39, hours=21)
    diarios = {ultimo - timedelta(days=d) for d in range(7)}
    assert diarios <= conservados
    # Las semanas: el más nuevo (domingo 21:00) de cada una de las 4 últimas.
    semanas = {f for f in conservados if f not in diarios}
    assert all(f.hour == 21 for f in conservados)
    assert len(conservados) <= 7 + 4
    assert len(semanas) >= 2  # las semanas más viejas que la ventana diaria


def test_cuenta_dias_con_respaldo_no_del_calendario():
    """Un equipo apagado una semana no borra todo lo anterior por viejo."""
    fechas = [datetime(2026, 10, 1, 19), datetime(2026, 10, 2, 19), datetime(2026, 10, 20, 19)]
    assert respaldo.elegir_conservados(fechas, dias=7, semanas=0) == set(fechas)


def test_la_rotacion_no_toca_archivos_ajenos(tmp_path):
    for fecha in ("20261101_190000", "20261102_190000", "20261103_190000"):
        (tmp_path / f"mtg_tracker_{fecha}.zip").write_bytes(b"x")
    (tmp_path / "notas.txt").write_text("mío")
    (tmp_path / "mtg_tracker_copia_a_mano.zip").write_bytes(b"x")

    borrados = respaldo.rotar(tmp_path, dias=1, semanas=0)

    assert [b.name for b in borrados] == ["mtg_tracker_20261101_190000.zip", "mtg_tracker_20261102_190000.zip"]
    assert (tmp_path / "notas.txt").exists()
    assert (tmp_path / "mtg_tracker_copia_a_mano.zip").exists()


# --- Copia --------------------------------------------------------------------

@pytest.fixture
def base_con_wal(tmp_path):
    """Una base en modo WAL con filas que todavía viven solo en el `-wal`."""
    ruta = tmp_path / "mtg_tracker.db"
    conexion = sqlite3.connect(ruta)
    conexion.execute("PRAGMA journal_mode=WAL")
    conexion.execute("PRAGMA wal_autocheckpoint=0")  # que nada pase al .db
    conexion.execute("CREATE TABLE fact_precios (id INTEGER PRIMARY KEY, precio INTEGER)")
    conexion.executemany("INSERT INTO fact_precios (precio) VALUES (?)", [(i,) for i in range(500)])
    conexion.commit()
    yield ruta
    conexion.close()


def test_el_respaldo_trae_lo_que_todavia_esta_en_el_wal(base_con_wal, tmp_path):
    """Copiar solo el `.db` perdería las últimas corridas: siguen en el `-wal`."""
    assert (tmp_path / "mtg_tracker.db-wal").stat().st_size > 0

    hecho = respaldo.respaldar(base_con_wal, tmp_path / "respaldos", ahora=datetime(2026, 11, 8, 19, 30))

    assert hecho.ruta.name == "mtg_tracker_20261108_193000.zip"
    destino = tmp_path / "restaurada"
    with zipfile.ZipFile(hecho.ruta) as zip_:
        zip_.extract(respaldo.NOMBRE_DENTRO_DEL_ZIP, destino)
    restaurada = sqlite3.connect(destino / respaldo.NOMBRE_DENTRO_DEL_ZIP)
    assert restaurada.execute("SELECT COUNT(*) FROM fact_precios").fetchone()[0] == 500
    restaurada.close()


def test_no_deja_zips_a_medias(base_con_wal, tmp_path):
    respaldo.respaldar(base_con_wal, tmp_path / "respaldos", ahora=datetime(2026, 11, 8, 19))
    assert not list((tmp_path / "respaldos").glob("*.parcial"))


def test_una_copia_que_no_pasa_la_verificacion_no_se_guarda(base_con_wal, tmp_path, monkeypatch):
    monkeypatch.setattr(respaldo, "verificar", lambda copia: "row 3 missing from index ix_fact_precios_carta")

    with pytest.raises(respaldo.RespaldoInvalido):
        respaldo.respaldar(base_con_wal, tmp_path / "respaldos")
    assert respaldo.listar(tmp_path / "respaldos") == []


def test_una_base_en_memoria_no_se_respalda():
    assert respaldo.respaldar_motor(create_engine("sqlite://")) is None


def test_la_carpeta_sale_de_respaldo_env(tmp_path):
    config = tmp_path / "respaldo.env"
    config.write_text('# comentario\nCARPETA="D:\\Respaldos MTG"\n', encoding="utf-8")
    assert str(respaldo.carpeta_respaldos(config)) == "D:\\Respaldos MTG"
    assert respaldo.carpeta_respaldos(tmp_path / "no-existe.env") == respaldo.CARPETA_POR_DEFECTO


def test_un_fallo_del_mantenimiento_no_tumba_la_corrida(monkeypatch, caplog):
    """Como las alertas: la corrida ya cargó, un respaldo fallido no la marca fallida."""
    from src import pipeline

    def revienta(*args, **kwargs):
        raise OSError("disco lleno")

    llamadas = []
    monkeypatch.setattr(indices, "actualizar_estadisticas", lambda engine: llamadas.append("stats"))
    monkeypatch.setattr(respaldo, "respaldar_motor", revienta)
    monkeypatch.setattr(indices, "revisar_si_toca", lambda engine: llamadas.append("indices"))

    pipeline._mantener_base()

    assert llamadas == ["stats", "indices"]  # el paso que falla no corta los demás
    assert any("No se pudo respaldar la base: disco lleno" in r.getMessage() for r in caplog.records)


# --- Índices ------------------------------------------------------------------

@pytest.fixture
def motor_temporal(tmp_path):
    engine = create_engine(f"sqlite:///{(tmp_path / 'mtg_tracker.db').as_posix()}")
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


def test_la_revision_mide_las_consultas_reales_de_la_analitica(motor_temporal):
    revision = indices.revisar(motor_temporal, hoy=date(2026, 11, 8))
    assert {c.nombre for c in revision.consultas} == set(indices.TOPES_SEGUNDOS)
    assert all(c.plan for c in revision.consultas)
    assert "fact_precios" in revision.filas_por_tabla


def test_las_estadisticas_se_actualizan_sin_error(motor_temporal):
    indices.actualizar_estadisticas(motor_temporal)


def test_revisa_una_vez_al_mes(motor_temporal, tmp_path):
    carpeta = tmp_path / "indices"
    assert indices.revisar_si_toca(motor_temporal, hoy=date(2026, 11, 8), carpeta=carpeta) is not None
    assert indices.revisar_si_toca(motor_temporal, hoy=date(2026, 11, 20), carpeta=carpeta) is None
    assert indices.revisar_si_toca(motor_temporal, hoy=date(2026, 12, 8), carpeta=carpeta) is not None
    assert len(list(carpeta.glob("*.json"))) == 2


def _revision(segundos: float, plan=("SEARCH p USING INDEX ix_fact_precios_carta (carta_id=?)",)):
    lecturas = [p for p in plan if indices._LECTURA_COMPLETA.match(p)]
    consulta = indices.MedicionConsulta("precios_vigentes", segundos, 4164, list(plan), lecturas)
    return indices.Revision("2026-11-08", None, {}, [consulta])


def test_avisa_si_una_consulta_pasa_su_tope():
    avisos = indices.comparar(_revision(2.5), None)
    assert avisos == ["precios_vigentes tardó 2.50 s, sobre su tope de 2 s."]


def test_avisa_si_una_consulta_se_duplico_desde_la_revision_anterior():
    avisos = indices.comparar(_revision(0.5), _revision(0.18))
    assert len(avisos) == 1 and "pasó de 0.18 s a 0.50 s" in avisos[0]


def test_avisa_si_el_plan_lee_la_tabla_de_hechos_entera():
    avisos = indices.comparar(_revision(0.2, plan=("SCAN fact_precios",)), None)
    assert avisos == ["precios_vigentes lee fact_precios entera: SCAN fact_precios."]


def test_una_lectura_por_indice_o_de_un_cte_no_es_una_lectura_completa():
    """`SCAN p` es el CTE `Cobertura p` de la consulta vigente: no se puede indexar."""
    for plan in ("SCAN fact_precios USING COVERING INDEX ix_fact_precios_tienda_ejecucion", "SCAN p"):
        assert not indices._LECTURA_COMPLETA.match(plan)
