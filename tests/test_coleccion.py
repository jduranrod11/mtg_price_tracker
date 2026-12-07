"""Colección con copias e importación de ManaBox (F2 de `coleccion-mazos.md`), sin red.

`tests/fixtures/manabox/coleccion.csv` son 9 filas reales de la exportación de ManaBox
del usuario (2026-11-15), elegidas por caso: normal, foil, etched, en español, de dos
caras, sin precio de compra (un token Treasure), varias copias y la misma impresión en
dos acabados. `default_cards.jsonl` y `oracle_cards.jsonl` son las líneas reales de
Scryfall de esas impresiones y sus cartas, para resolverlas contra un catálogo local.
"""
from pathlib import Path
from typing import Iterator

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from src import catalogo_scryfall as cs
from src.coleccion import importar_manabox, leer_csv_manabox
from src.db import catalogo as db_catalogo
from src.db import coleccion as db_coleccion
from src.db.models import Base, Copia
from src.db.wishlist import agregar_a_wishlist, coleccion_de, marcar_en_coleccion, membresias, obtener_wishlist_activa

FIXTURES = Path(__file__).parent / "fixtures" / "manabox"
CSV = (FIXTURES / "coleccion.csv").read_text(encoding="utf-8")
MAZO = "Mazo de Pepe"


@pytest.fixture
def catalogo() -> Iterator[Session]:
    motor = create_engine("sqlite://")
    db_catalogo.asegurar_esquema(motor)
    with Session(motor) as s:
        cs.cargar_archivo(s, "oracle_cards", FIXTURES / "oracle_cards.jsonl", "v1")
        cs.cargar_archivo(s, "default_cards", FIXTURES / "default_cards.jsonl", "v1")
        yield s


@pytest.fixture
def sesion() -> Iterator[Session]:
    motor = create_engine("sqlite://")
    Base.metadata.create_all(motor)
    s = sessionmaker(bind=motor)()
    yield s
    s.close()


# --- Leer el CSV ---------------------------------------------------------------------------

def test_lee_las_nueve_filas_reales_sin_catalogo() -> None:
    lectura = leer_csv_manabox(CSV)
    assert len(lectura.copias) == 9 and lectura.errores == [] and lectura.sin_catalogo == 9
    por_nombre = {(c["carta_nombre"], c["acabado"]): c for c in lectura.copias}
    assert por_nombre[("Damn", "etched")]["estado"] == "NM"
    assert por_nombre[("Yuna's Decision", "nonfoil")]["idioma"] == "en"
    amalgam = por_nombre[("Drownyard Amalgam", "foil")]
    assert (amalgam["idioma"], amalgam["cantidad"]) == ("es", 3)
    treasure = por_nombre[("Treasure", "foil")]
    assert treasure["precio_compra"] is None and treasure["moneda_compra"] == "USD"
    assert amalgam["agregada_utc"].tzinfo is not None
    # La misma impresión de Plains en dos acabados son dos copias distintas.
    assert {c["acabado"] for c in lectura.copias if c["carta_nombre"] == "Plains"} == {"foil", "nonfoil"}


def test_con_el_catalogo_nombre_y_set_salen_de_scryfall(catalogo: Session) -> None:
    lectura = leer_csv_manabox(CSV, catalogo)
    assert lectura.sin_catalogo == 0
    assert all(c["oracle_id"] for c in lectura.copias)
    zanarkand = next(c for c in lectura.copias if "Zanarkand" in c["carta_nombre"])
    assert zanarkand["carta_nombre"] == "Zanarkand, Ancient Metropolis // Lasting Fayth"
    assert zanarkand["set_code"] == "fin"


def test_un_formato_distinto_no_se_adivina() -> None:
    with pytest.raises(ValueError, match="Scryfall ID"):
        leer_csv_manabox("Name,Set code,Quantity\nSol Ring,CMM,1\n")


def test_un_estado_o_acabado_desconocido_queda_como_error_con_su_linea() -> None:
    # Las filas son reales; solo se cambia el valor a uno que ManaBox ofrece pero que no
    # tiene un equivalente seguro en la escala NM/LP/MP/HP/DM.
    lineas = CSV.splitlines()
    lineas[1] = lineas[1].replace("near_mint", "excellent")
    lineas[2] = lineas[2].replace(",foil,", ",holo,", 1)
    lectura = leer_csv_manabox("\n".join(lineas))
    assert [linea for linea, _ in lectura.errores] == [2, 3]
    assert "excellent" in lectura.errores[0][1] and "holo" in lectura.errores[1][1]
    assert len(lectura.copias) == 7


# --- Importar: reemplaza la lista y apaga lo que los mazos piden ------------------------

def test_importar_apaga_lo_que_el_mazo_de_esa_persona_pide(sesion: Session) -> None:
    agregar_a_wishlist(sesion, "Damn", MAZO, dueno="Pepe")
    agregar_a_wishlist(sesion, "Sol Ring", MAZO, dueno="Pepe")
    agregar_a_wishlist(sesion, "Damn", "Mazo de Mari", dueno="Mari")

    resultado = importar_manabox(sesion, CSV, "Pepe", "Todo")

    assert resultado.cambios == {"copias": 15, "filas": 9, "nuevas": 15, "quitadas": 0}
    # Ya no le falta a Pepe, pero se sigue buscando: Mari también la necesita. Las dos
    # listas son distintas a propósito (la primera versión las confundía).
    assert resultado.ya_no_le_faltan == ["Damn"]
    assert resultado.dejan_de_buscarse == []
    assert resultado.siguen_buscandose == ["Damn"]
    damn = {m.dueno: m.pendiente for m in membresias(sesion)["Damn"]}
    assert damn == {"Pepe": False, "Mari": True}  # la copia de Pepe no apaga la de Mari
    assert "Damn" in obtener_wishlist_activa(sesion)
    assert coleccion_de(sesion)["Damn"] == {"Pepe"}


def test_volver_a_importar_reemplaza_la_lista(sesion: Session) -> None:
    agregar_a_wishlist(sesion, "Damn", MAZO, dueno="Pepe")
    importar_manabox(sesion, CSV, "Pepe", "Todo")
    sin_damn = "\n".join(l for l in CSV.splitlines() if not l.startswith("Damn,"))

    resultado = importar_manabox(sesion, sin_damn, "Pepe", "Todo")

    assert resultado.cambios["quitadas"] == 1 and resultado.cambios["nuevas"] == 0
    assert resultado.le_vuelven_a_faltar == ["Damn"]
    assert resultado.vuelven_a_buscarse == ["Damn"]  # nadie más la pedía
    assert sesion.query(Copia).count() == 8


def test_las_listas_y_los_duenos_no_se_pisan(sesion: Session) -> None:
    importar_manabox(sesion, CSV, "Pepe", "Todo")
    importar_manabox(sesion, CSV, "Mari", "Todo")
    importar_manabox(sesion, CSV, "Pepe", "Carpeta roja")
    assert db_coleccion.resumen_por_dueno(sesion) == {
        "Mari": {"copias": 15, "cartas": 7, "listas": 1},
        "Pepe": {"copias": 30, "cartas": 7, "listas": 2},
    }


def test_la_vista_previa_no_guarda(sesion: Session) -> None:
    agregar_a_wishlist(sesion, "Damn", MAZO, dueno="Pepe")
    resultado = importar_manabox(sesion, CSV, "Pepe", "Todo", guardar=False)
    assert resultado.ya_no_le_faltan == resultado.dejan_de_buscarse == ["Damn"]
    assert sesion.query(Copia).count() == 0
    assert {m.dueno: m.pendiente for m in membresias(sesion)["Damn"]} == {"Pepe": True}


def test_un_proxy_no_cuenta_como_tenerla(sesion: Session) -> None:
    agregar_a_wishlist(sesion, "Damn", MAZO, dueno="Pepe")
    con_proxy = "\n".join(l.replace(",false,USD,", ",true,USD,") if l.startswith("Damn,") else l
                          for l in CSV.splitlines())
    resultado = importar_manabox(sesion, con_proxy, "Pepe", "Todo")
    assert resultado.ya_no_le_faltan == [] and resultado.dejan_de_buscarse == []
    assert db_coleccion.resumen_por_dueno(sesion)["Pepe"]["copias"] == 14


def test_dos_filas_con_la_misma_clave_se_suman(sesion: Session) -> None:
    # En el CSV real no hay ninguna; si ManaBox separara copias que solo difieren en el
    # precio de compra o la fecha, se suman en vez de tumbar la importación entera.
    damn = next(l for l in CSV.splitlines() if l.startswith("Damn,"))
    repetida = damn.replace("2026-", "2025-", 1)
    lectura = leer_csv_manabox(CSV + "\n" + repetida)
    assert next(c for c in lectura.copias if c["carta_nombre"] == "Damn")["cantidad"] == 2
    assert importar_manabox(sesion, CSV + "\n" + repetida, "Pepe", "Todo").cambios["copias"] == 16


def test_una_fecha_sin_zona_queda_en_utc() -> None:
    lineas = CSV.splitlines()
    lineas[1] = lineas[1].replace(".558Z", "")
    copia = leer_csv_manabox("\n".join(lineas)).copias[0]
    assert copia["agregada_utc"].tzinfo is not None


def test_no_se_puede_desmarcar_a_mano_lo_que_la_coleccion_importada_trae(sesion: Session) -> None:
    agregar_a_wishlist(sesion, "Damn", MAZO, dueno="Pepe")
    importar_manabox(sesion, CSV, "Pepe", "Todo")
    with pytest.raises(ValueError, match="ManaBox"):
        marcar_en_coleccion(sesion, "Pepe", "Damn", False)


def test_un_dueno_con_separador_se_rechaza(sesion: Session) -> None:
    with pytest.raises(ValueError):
        importar_manabox(sesion, CSV, "Pepe, Mari", "Todo")


def test_una_carta_de_mazo_apagada_a_mano_igual_se_buscaba(sesion: Session) -> None:
    # Medido con el CSV real del usuario: 18 cartas de sus mazos ya estaban apagadas a mano.
    # Hasta el 2026-12-07 eso las sacaba de la búsqueda; desde entonces el interruptor no decide
    # por los mazos, así que se buscaban por el suyo y la colección las deja de buscar.
    from src.db.wishlist import desactivar_carta

    agregar_a_wishlist(sesion, "Damn", MAZO, dueno="Pepe")
    agregar_a_wishlist(sesion, "Sol Ring", MAZO, dueno="Pepe")
    desactivar_carta(sesion, "Damn")
    resultado = importar_manabox(sesion, CSV, "Pepe", "Todo")
    assert resultado.ya_no_le_faltan == ["Damn"]
    assert resultado.dejan_de_buscarse == ["Damn"] and resultado.siguen_buscandose == []


def test_las_listas_y_copias_vuelven_con_su_zona_utc(sesion: Session) -> None:
    importar_manabox(sesion, CSV, "Pepe", "Todo")
    [lista] = db_coleccion.listas_de(sesion, "Pepe")
    assert lista["importada"].tzinfo is not None
    assert all(c["importada_utc"].tzinfo is not None and c["agregada_utc"].tzinfo is not None
               for c in db_coleccion.copias_de(sesion, "Pepe"))
