"""La colección desde la API web (`src/api/rutas/coleccion.py`, F2b de `coleccion-mazos.md`).

Con la base sembrada por el pipeline de `tests/test_api.py`, el CSV real del fixture de
ManaBox y las líneas reales del pricelist de Card Kingdom. Sin catálogo de Scryfall: el
nombre y el set salen del archivo, como cuando el catálogo no está cargado.
"""
from pathlib import Path

import pytest

from src.analytics import valor_coleccion
from src.db import catalogo as db_catalogo
from tests.test_api import _cliente, base, entorno  # noqa: F401  (fixtures)

FIXTURES = Path(__file__).parent / "fixtures" / "manabox"
CSV = (FIXTURES / "coleccion.csv").read_text(encoding="utf-8")


@pytest.fixture
def pricelist(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(valor_coleccion, "ARCHIVO_PRICELIST", FIXTURES / "ck_pricelist.json")
    monkeypatch.setattr(db_catalogo, "sesion_si_hay_catalogo", lambda: None)


def test_una_coleccion_vacia_ofrece_a_pepe_y_a_mari(base, entorno, pricelist) -> None:
    with _cliente(base, entorno) as cliente:
        datos = cliente.get("/api/coleccion").json()
    assert datos["duenos"][:2] == ["Pepe", "Mari"]
    assert datos["dueno"] == "Pepe" and datos["copias"] == [] and datos["valor_clp"] == 0


def test_la_vista_previa_no_guarda_y_guardar_valoriza(base, entorno, pricelist) -> None:
    with _cliente(base, entorno) as cliente:
        previa = cliente.post("/api/coleccion/importar",
                              json={"texto": CSV, "dueno": "Mari", "lista": "Todo"}).json()
        vacia = cliente.get("/api/coleccion", params={"dueno": "Mari"}).json()
        guardada = cliente.post("/api/coleccion/importar",
                                json={"texto": CSV, "dueno": "Mari", "lista": "Todo", "guardar": True}).json()
        mari = cliente.get("/api/coleccion", params={"dueno": "Mari"}).json()

    assert previa["guardado"] is False and previa["cambios"]["copias"] == 15
    assert vacia["copias"] == []
    assert guardada["guardado"] is True and guardada["errores"] == []
    assert mari["resumen"]["Mari"] == {"copias": 15, "cartas": 7, "listas": 1}
    assert mari["listas"][0]["lista"] == "Todo" and mari["listas"][0]["copias"] == 15
    # Las 9 filas encuentran su impresión exacta en el pricelist real.
    assert all(c["origen_precio"] == "impresion" for c in mari["copias"])
    damn = next(c for c in mari["copias"] if c["carta_nombre"] == "Damn")
    assert damn["precio_usd"] == 3.99  # el etched, no el foil de 4,99 de la misma impresión
    assert mari["valor_clp"] == sum(c["valor_clp"] for c in mari["copias"]) > 0
    assert mari["pricelist"] == "2026-11-15 07:06:07"


def test_un_csv_que_no_es_de_manabox_se_rechaza_con_el_motivo(base, entorno, pricelist) -> None:
    with _cliente(base, entorno) as cliente:
        respuesta = cliente.post("/api/coleccion/importar",
                                 json={"texto": "Name,Quantity\nSol Ring,1\n", "dueno": "Pepe", "lista": "x"})
    assert respuesta.status_code == 422 and "ManaBox" in respuesta.json()["detail"]


def test_borrar_una_lista(base, entorno, pricelist) -> None:
    with _cliente(base, entorno) as cliente:
        cliente.post("/api/coleccion/importar", json={"texto": CSV, "dueno": "Pepe", "lista": "Todo", "guardar": True})
        borrada = cliente.post("/api/coleccion/borrar-lista", json={"dueno": "Pepe", "lista": "Todo"})
        otra_vez = cliente.post("/api/coleccion/borrar-lista", json={"dueno": "Pepe", "lista": "Todo"})
        pepe = cliente.get("/api/coleccion", params={"dueno": "Pepe"}).json()
    assert borrada.json() == {"borradas": 9}
    assert otra_vez.status_code == 404
    assert pepe["copias"] == []
