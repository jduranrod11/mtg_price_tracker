"""Mazos completos y mazo armado → colección (F3 de `coleccion-mazos.md`), sin red.

`tests/fixtures/moxfield/mazo_priest.json` es el mazo real de Pepe en Moxfield
("Priest of Phyrexia", bajado el 2026-11-15), recortado a 9 entradas y a los campos que
se leen: comandante foil, un foil del principal, 29 Plains en phyrexiano (`lang: ph`),
cartas de The List (`plst`, números como `DIS-173`), una del sideboard y una de las
"considerando". `default_cards.jsonl` y `oracle_cards.jsonl` son sus líneas de Scryfall.
"""
import json
from pathlib import Path
from typing import Iterator

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from src import catalogo_scryfall as cs
from src.coleccion import ORIGEN_MAZO, armar_mazo, desarmar_mazo
from src.db import catalogo as db_catalogo
from src.db import mazos as db_mazos
from src.db.models import Base, Copia, Mazo
from src.db import coleccion as db_coleccion
from src.db.wishlist import cambiar_dueno_mazo, membresias
from src.mazos import COMANDANTE, MAINBOARD, importar_a_wishlist, parsear_moxfield

FIXTURES = Path(__file__).parent / "fixtures" / "moxfield"
DATOS = json.loads((FIXTURES / "mazo_priest.json").read_text(encoding="utf-8"))
NOMBRE = "Priest of Phyrexia | Phyrexian Themed (duplicated from fawk)"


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


def _importar(sesion: Session, datos: dict = DATOS) -> int:
    importar_a_wishlist(sesion, parsear_moxfield(datos), dueno="Pepe")
    return sesion.query(Mazo).filter_by(nombre=NOMBRE).one().id


def test_moxfield_trae_la_impresion_y_el_acabado() -> None:
    cartas = {c.nombre: c for c in parsear_moxfield(DATOS).cartas}
    ekthi = cartas["Ekthi, Contaminator Priest"]
    assert (ekthi.seccion, ekthi.acabado, ekthi.set_code, ekthi.numero) == (COMANDANTE, "foil", "mbc", "1")
    assert ekthi.scryfall_id and not ekthi.proxy
    plains = cartas["Plains"]
    assert (plains.cantidad, plains.idioma, plains.set_code, plains.seccion) == (29, "ph", "one", MAINBOARD)
    assert cartas["Ghost Quarter"].numero == "DIS-173"


def test_la_lista_completa_guarda_basicas_y_cantidades_aunque_la_wishlist_no(sesion: Session) -> None:
    mazo_id = _importar(sesion)
    entradas = {e.carta_nombre: e for e in db_mazos.entradas_de(sesion, mazo_id)}
    # Solo las secciones importadas (comandante y principal), con las 29 Plains.
    assert set(entradas) == {"Ekthi, Contaminator Priest", "Sword of Fire and Ice", "Commander's Plate",
                             "Plains", "Shadowspear", "Ghost Quarter", "Darksteel Citadel"}
    assert entradas["Plains"].cantidad == 29
    # La wishlist sigue sin básicas.
    assert "Plains" not in membresias(sesion)


def test_armar_pasa_el_mazo_a_la_coleccion_con_su_impresion(sesion: Session, catalogo: Session) -> None:
    mazo_id = _importar(sesion)
    resultado = armar_mazo(sesion, mazo_id, catalogo)

    assert resultado.errores == [] and resultado.sin_catalogo == 0
    assert resultado.cambios == {"copias": 35, "filas": 7, "nuevas": 35, "quitadas": 0}
    copias = {c.carta_nombre: c for c in sesion.query(Copia).filter_by(dueno="Pepe", origen=ORIGEN_MAZO, lista=NOMBRE)}
    assert copias["Ekthi, Contaminator Priest"].acabado == "foil"
    assert (copias["Plains"].cantidad, copias["Plains"].idioma) == (29, "ph")
    assert sesion.get(Mazo, mazo_id).armado_utc is not None
    # Las 6 no básicas ya no le faltan a Pepe, y dejan de buscarse.
    assert len(resultado.ya_no_le_faltan) == 6 and resultado.dejan_de_buscarse == resultado.ya_no_le_faltan
    assert not any(m.pendiente for suyas in membresias(sesion).values() for m in suyas)


def test_las_copias_de_un_mazo_armado_son_una_foto(sesion: Session, catalogo: Session) -> None:
    mazo_id = _importar(sesion)
    armar_mazo(sesion, mazo_id, catalogo)
    # El mazo cambia en Moxfield: sale Shadowspear.
    sin_shadowspear = json.loads(json.dumps(DATOS))
    principal = sin_shadowspear["boards"]["mainboard"]["cards"]
    for clave in [k for k, e in principal.items() if e["card"]["name"] == "Shadowspear"]:
        del principal[clave]
    _importar(sesion, sin_shadowspear)

    assert sesion.query(Copia).filter_by(carta_nombre="Shadowspear").count() == 1  # no se tocó
    resultado = armar_mazo(sesion, mazo_id, catalogo)  # volver a armarlo la actualiza
    assert resultado.cambios["quitadas"] == 1
    assert sesion.query(Copia).filter_by(carta_nombre="Shadowspear").count() == 0


def test_la_vista_previa_y_desarmar(sesion: Session, catalogo: Session) -> None:
    mazo_id = _importar(sesion)
    previa = armar_mazo(sesion, mazo_id, catalogo, guardar=False)
    assert previa.cambios["copias"] == 35
    assert sesion.query(Copia).count() == 0 and sesion.get(Mazo, mazo_id).armado_utc is None

    armar_mazo(sesion, mazo_id, catalogo)
    assert desarmar_mazo(sesion, mazo_id) == 7
    assert sesion.query(Copia).count() == 0 and sesion.get(Mazo, mazo_id).armado_utc is None
    assert any(m.pendiente for m in membresias(sesion)["Shadowspear"])


def test_sin_catalogo_cada_carta_queda_como_error(sesion: Session) -> None:
    mazo_id = _importar(sesion)
    resultado = armar_mazo(sesion, mazo_id, None, guardar=False)
    assert len(resultado.errores) == 7 and resultado.cambios["copias"] == 0


def test_sin_impresion_en_la_fuente_se_usa_set_y_numero_o_la_carta(catalogo: Session) -> None:
    # Una lista pegada trae set y número; Archidekt (todavía) solo el nombre.
    impresion, _, como = db_catalogo.resolver_impresion(catalogo, "Ghost Quarter", None, "plst", "DIS-173")
    assert como == "set" and impresion.set_code == "plst"
    impresion, carta, como = db_catalogo.resolver_impresion(catalogo, "Shadowspear")
    assert como == "carta" and carta.nombre == "Shadowspear" and impresion is not None
    assert db_catalogo.resolver_impresion(catalogo, "No Existe") == (None, None, "")


# --- Lo que destapó revisor-reglas: un mazo armado que cambia de dueño o de nombre ----------

def _listas(sesion: Session) -> set:
    return {(c.dueno, c.origen, c.lista) for c in sesion.query(Copia)}


def test_un_mazo_armado_que_cambia_de_dueno_se_lleva_sus_copias(sesion: Session, catalogo: Session) -> None:
    mazo_id = _importar(sesion)
    armar_mazo(sesion, mazo_id, catalogo)
    cambiar_dueno_mazo(sesion, NOMBRE, "Mari")
    # Antes quedaban con Pepe: desarmar no las encontraba y seguían apagando la wishlist de Pepe.
    assert _listas(sesion) == {("Mari", ORIGEN_MAZO, NOMBRE)}
    assert desarmar_mazo(sesion, mazo_id) == 7 and sesion.query(Copia).count() == 0


def test_un_mazo_armado_renombrado_al_reimportarlo_se_lleva_sus_copias(sesion: Session, catalogo: Session) -> None:
    descargado = parsear_moxfield(DATOS)
    descargado.url = "https://moxfield.com/decks/J66hAYatT3yGS_koIQXXEw"
    importar_a_wishlist(sesion, descargado, dueno="Pepe")
    mazo_id = sesion.query(Mazo).filter_by(nombre=NOMBRE).one().id
    armar_mazo(sesion, mazo_id, catalogo)

    importar_a_wishlist(sesion, descargado, nombre_mazo="Ekthi", dueno="Pepe")

    assert sesion.get(Mazo, mazo_id).nombre == "Ekthi"
    assert _listas(sesion) == {("Pepe", ORIGEN_MAZO, "Ekthi")}


def test_sacar_la_lista_de_un_mazo_desde_la_coleccion_lo_desarma(sesion: Session, catalogo: Session) -> None:
    mazo_id = _importar(sesion)
    armar_mazo(sesion, mazo_id, catalogo)
    db_coleccion.borrar_lista(sesion, "Pepe", ORIGEN_MAZO, NOMBRE)
    assert sesion.get(Mazo, mazo_id).armado_utc is None


def test_moxfield_trae_su_bracket_y_queda_en_el_mazo(sesion: Session) -> None:
    # F4: `autoBracket` y `bracket` del mazo real (2 y 2 el 2026-11-15).
    importado = parsear_moxfield(DATOS)
    assert (importado.bracket_moxfield, importado.bracket_declarado) == (2, 2)
    mazo = sesion.get(Mazo, _importar(sesion))
    assert (mazo.bracket_moxfield, mazo.bracket_declarado) == (2, 2)
