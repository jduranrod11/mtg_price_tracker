"""`/api/whatsapp`: tus cartas en venta en los grupos, los mazos completos y el
estado de cada grupo, sobre una base temporal sembrada con los helpers de
`src/db/whatsapp.py` (sin red: las listas se cargan como si se hubieran bajado).
"""
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.api.app import crear_app
from src.db.models import Base
from src.db.whatsapp import guardar_descarga, guardar_publicaciones, registrar_grupo
from src.db.wishlist import agregar_a_wishlist
from src.listas_venta import CartaEnLista
from src.whatsapp import MANABOX, MOXFIELD, TIPO_CARTAS, TIPO_MAZO, Publicacion

AHORA = datetime.now(timezone.utc)
AUTOR = "+56 9 1234 5678"


@pytest.fixture
def cliente(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'api_whatsapp.db'}")
    Base.metadata.create_all(engine)
    sesiones = sessionmaker(bind=engine)
    with sesiones() as s:
        agregar_a_wishlist(s, "Noble Hierarch", "Ezuri")
        agregar_a_wishlist(s, "Smothering Tithe", "Ezuri")
        grupo = registrar_grupo(s, "Magic Chile", AHORA - timedelta(hours=1), 200, AHORA - timedelta(days=5))
        guardar_publicaciones(s, grupo, [
            Publicacion("https://manabox.app/decks/A", MANABOX, AUTOR, AHORA - timedelta(days=1), "venta",
                        TIPO_CARTAS, 750.0, texto="Vendo CK750"),
            Publicacion("https://moxfield.com/decks/M", MOXFIELD, AUTOR, AHORA - timedelta(days=2), "venta",
                        TIPO_MAZO, None, 70_000.0, texto="Precon Urza 70k"),
            # Vieja: ya no se considera en venta.
            Publicacion("https://manabox.app/decks/VIEJA", MANABOX, AUTOR, AHORA - timedelta(days=20), "venta",
                        TIPO_CARTAS, 500.0),
        ])
        guardar_descarga(s, 1, "Stock", [
            CartaEnLista("Noble Hierarch", "mm2", "151", False, 1, 15.99),
            CartaEnLista("Llanowar Elves", "m19", "314", False, 4, 0.5),
        ])
        guardar_descarga(s, 2, "Precon Urza", [CartaEnLista("Urza, Chief Artificer", "brc", "4", False, 1, 3.0)])
        guardar_descarga(s, 3, "Vieja", [CartaEnLista("Smothering Tithe", "cmm", "57", False, 1, 70.0)])
    app = crear_app(engine=engine, sesiones=sesiones, vigilar=False, web_dist=None)
    with TestClient(app) as c:
        yield c
    engine.dispose()


def test_cartas_de_la_wishlist_en_venta(cliente):
    datos = cliente.get("/api/whatsapp").json()
    assert [c["carta"] for c in datos["cartas"]] == ["Noble Hierarch"]
    noble = datos["cartas"][0]
    assert noble["mejor"]["precio"] == 11_992
    assert noble["mejor"]["factor"] == 750
    assert noble["mejor"]["contacto"] == "https://wa.me/56912345678"
    # Sin tasa ni precios de tiendas no hay contra qué comparar.
    assert noble["tienda"] is None
    assert datos["listas"]["en_venta"] == 2


def test_mazos_completos_aparte(cliente):
    mazos = cliente.get("/api/whatsapp").json()["mazos"]
    assert [(m["nombre"], m["precio"], m["cartas"]) for m in mazos] == [("Precon Urza", 70_000, 1)]


def test_privado_no_lleva_datos_de_terceros(cliente):
    datos = cliente.get("/api/whatsapp?privado=true").json()
    oferta = datos["cartas"][0]["mejor"]
    assert "autor" not in oferta and "contacto" not in oferta
    assert all("autor" not in m and "texto" not in m and "contacto" not in m for m in datos["mazos"])


def test_estado_de_los_grupos(cliente):
    (grupo,) = cliente.get("/api/whatsapp").json()["grupos"]
    assert grupo["grupo"] == "Magic Chile"
    assert grupo["exportar"] is True and grupo["perdiendo"] is False


def test_todas_las_cartas_en_venta_y_no_solo_las_de_la_wishlist(cliente):
    datos = cliente.get("/api/whatsapp?alcance=todas").json()
    cartas = {c["carta"]: c for c in datos["cartas"]}
    assert set(cartas) == {"Noble Hierarch", "Llanowar Elves"}
    assert cartas["Noble Hierarch"]["en_wishlist"] is True
    llanowar = cartas["Llanowar Elves"]
    assert llanowar["en_wishlist"] is False and llanowar["mazo"] is None
    assert llanowar["mejor"]["precio"] == 375  # CK750 × US$0,50
    # Las más caras primero: es lo que vale la pena mirar.
    assert [c["carta"] for c in datos["cartas"]] == ["Noble Hierarch", "Llanowar Elves"]
    assert (datos["listas"]["distintas"], datos["listas"]["de_wishlist"]) == (2, 1)


def test_un_alcance_desconocido_es_un_error(cliente):
    assert cliente.get("/api/whatsapp?alcance=otra").status_code == 422
