"""Sondear un set desde la app web (`src/api/rutas/sondeos.py`).

Como en el resto de las pruebas de la API, el subproceso es un `python -c` que
duerme y las carpetas de resultados se escriben en una temporal.
"""

import sys

import pandas as pd
import pytest

from src.sondeo_set import CartaDelSet, ResultadoSondeo, guardar
from tests.test_api import _cliente, base, entorno  # noqa: F401  (fixtures)

EKTHI = CartaDelSet("Ekthi, Contaminator Priest", "1", "rare", reimpresion=False, usd=44.31)
COLUMNAS = ["Fuente", "En_Sistema", "N", "Carta", "Titulo", "Edicion", "Acabado", "Idioma",
            "Estado", "Precio_CLP", "Stock", "URL", "Del_Set", "Motivo"]


def _oferta(precio: float, del_set: bool = True, motivo: str = "") -> list:
    return ["catlotus.cl", True, "1", EKTHI.nombre, f"Ekthi [MBC] - Inglés NM {precio}", "MBC", "Normal",
            "EN", "NM", precio, None, f"https://www.catlotus.cl/ekthi-{precio}", del_set, motivo]


def _guardar(ofertas: list, ref: int, ahora, parcial: bool = False, avisos=()) -> None:
    from datetime import datetime

    resultado = ResultadoSondeo(
        "mbc", "Mystery Booster Commander Edition", [EKTHI], pd.DataFrame(ofertas, columns=COLUMNAS),
        [{"numero": "1", "precio_ref": ref, "publicaciones": 0, "url": "https://tcgmatch.cl/producto/catalogo/1"}],
        list(avisos),
    )
    guardar(resultado, parcial=parcial, ahora=datetime.fromisoformat(ahora))


@pytest.fixture
def reportes(monkeypatch, tmp_path, entorno):  # noqa: F811
    import src.sondeo_set as sondeo_set
    import src.runner as runner

    monkeypatch.setattr(sondeo_set, "CARPETA_REPORTES", tmp_path / "reportes")
    monkeypatch.setattr(runner, "COMANDO_SONDEO", [sys.executable, "-c", "import time; time.sleep(30)"])
    monkeypatch.setattr(runner, "LOG_ULTIMO_SONDEO", tmp_path / "sondeo.log")
    runner.reiniciar_ejecutor()
    yield
    runner.obtener_ejecutor_sondeo().cancelar()


def test_sin_sondeos_la_lista_viene_vacia_y_el_detalle_da_404(base, entorno, reportes):  # noqa: F811
    with _cliente(base, entorno) as cliente:
        assert cliente.get("/api/sondeos").json() == {"sets": []}
        assert cliente.get("/api/sondeos/mbc").status_code == 404


def test_el_detalle_compara_con_el_ultimo_completo_y_no_con_uno_parcial(base, entorno, reportes):  # noqa: F811
    _guardar([], 39033, "2026-11-02T13:20")
    _guardar([], 1, "2026-11-03T10:00", parcial=True)
    _guardar([_oferta(35000.0)], 38034, "2026-11-05T20:00", avisos=["tcgmatch: 79 de 80 fichas encontradas"])

    with _cliente(base, entorno) as cliente:
        lista = cliente.get("/api/sondeos").json()
        detalle = cliente.get("/api/sondeos/MBC").json()

    assert lista == {"sets": [{"set_code": "mbc", "ultimo": "2026-11-05_2000"}]}
    assert detalle["set_nombre"] == "Mystery Booster Commander Edition"
    assert detalle["cartas_con_oferta"] == 1 and detalle["cartas"] == 1
    assert detalle["del_set"][0]["precio"] == 35000.0
    assert detalle["avisos"] == ["tcgmatch: 79 de 80 fichas encontradas"]
    assert detalle["guardados"] == ["2026-11-05_2000", "2026-11-03_1000_parcial", "2026-11-02_1320"]
    comparacion = detalle["comparacion"]
    assert comparacion["contra"] == "2026-11-02_1320"
    assert len(comparacion["nuevas"]) == 1
    assert comparacion["referencias"][0]["antes"] == 39033


def test_se_puede_pedir_un_sondeo_viejo_pero_no_una_ruta_cualquiera(base, entorno, reportes):  # noqa: F811
    _guardar([], 39033, "2026-11-02T13:20")
    _guardar([_oferta(35000.0)], 38034, "2026-11-05T20:00")

    with _cliente(base, entorno) as cliente:
        viejo = cliente.get("/api/sondeos/mbc", params={"sondeo": "2026-11-02_1320"}).json()
        afuera = cliente.get("/api/sondeos/mbc", params={"sondeo": "../../secreto"})

    assert viejo["sondeo"] == "2026-11-02_1320" and viejo["comparacion"] is None
    assert afuera.status_code == 404


def test_las_dudosas_van_aparte_de_las_del_set(base, entorno, reportes):  # noqa: F811
    _guardar([_oferta(990.0, del_set=False, motivo="impresión sin confirmar"),
              _oferta(1990.0, del_set=False, motivo="otra impresión")], 100, "2026-11-05T20:00")

    with _cliente(base, entorno) as cliente:
        detalle = cliente.get("/api/sondeos/mbc").json()

    assert detalle["del_set"] == [] and [d["precio"] for d in detalle["dudosas"]] == [990.0]


def test_lanzar_pasa_el_codigo_al_comando_y_es_exclusivo(base, entorno, reportes):  # noqa: F811
    _, runner = entorno
    with _cliente(base, entorno) as cliente:
        lanzado = cliente.post("/api/sondeos", json={"set_code": " MBC ", "solo_sistema": True})
        repetido = cliente.post("/api/sondeos", json={"set_code": "mbc"})
        corrida = cliente.post("/api/corridas", json={"tiendas": None})
        cancelado = cliente.delete("/api/sondeos/actual")

    assert lanzado.status_code == 202
    cuerpo = lanzado.json()
    assert cuerpo["corriendo"] is True and cuerpo["set_code"] == "mbc"
    assert runner.obtener_ejecutor_sondeo().ultimo_comando[-2:] == ["mbc", "--solo-sistema"]
    # Solo las tiendas activas, sin el benchmark, y sin las externas.
    assert {t["nombre"] for t in cuerpo["tiendas"]} == {"catlotus.cl", "paytowin.cl"}
    assert repetido.status_code == 409
    assert corrida.status_code == 409 and "sondeo" in corrida.json()["detail"]
    assert cancelado.status_code == 200 and cancelado.json()["corriendo"] is False


def test_no_se_lanza_con_una_corrida_andando(base, entorno, reportes):  # noqa: F811
    with _cliente(base, entorno) as cliente:
        assert cliente.post("/api/corridas", json={"tiendas": None}).status_code == 202
        respuesta = cliente.post("/api/sondeos", json={"set_code": "mbc"})

    assert respuesta.status_code == 409 and "corrida" in respuesta.json()["detail"]


@pytest.mark.parametrize("codigo", ["", "a", "mbc;rm", "../x", "--carta", "demasiadolargo"])
def test_un_codigo_raro_no_llega_al_subproceso(base, entorno, reportes, codigo):  # noqa: F811
    _, runner = entorno
    with _cliente(base, entorno) as cliente:
        respuesta = cliente.post("/api/sondeos", json={"set_code": codigo})

    assert respuesta.status_code == 422
    assert not runner.obtener_ejecutor_sondeo().esta_corriendo()


def test_no_se_lanza_un_segundo_sondeo_si_hay_uno_de_consola_vivo(base, entorno, reportes, monkeypatch):  # noqa: F811
    """El ejecutor de la app no ve un sondeo de consola, ni uno suyo de antes de
    reiniciarse el servidor; el cerrojo de `src/cerrojo_sondeo.py` sí."""
    import src.api.rutas.sondeos as rutas

    monkeypatch.setattr(rutas, "sondeo_vivo", lambda: {"pid": 1, "set_code": "mbc"})
    with _cliente(base, entorno) as cliente:
        respuesta = cliente.post("/api/sondeos", json={"set_code": "mbc"})
    assert respuesta.status_code == 409


def test_no_se_lanza_una_corrida_si_hay_un_sondeo_de_consola_vivo(base, entorno, reportes, monkeypatch):  # noqa: F811
    """La app no ve un sondeo de consola por su ejecutor; por el cerrojo sí."""
    import src.api.rutas.operacion as operacion

    monkeypatch.setattr(operacion, "sondeo_vivo", lambda: {"pid": 1, "set_code": "mbc"})
    with _cliente(base, entorno) as cliente:
        respuesta = cliente.post("/api/corridas", json={})
    assert respuesta.status_code == 409
