"""Copias que se mueven entre mazos y corregir la impresión de una carta del mazo.

Pedidos del usuario del 2026-11-15, después de armar sus 7 mazos reales
(`coleccion-mazos.md`, *Ajustes después de la F3*): una carta que está en varios mazos
armados no es una copia por mazo, la va moviendo; y una carta cargada con otra edición
se tiene que poder corregir.
"""
import json
from pathlib import Path
from typing import Iterator

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from src import catalogo_scryfall as cs
from src.coleccion import ORIGEN_MAZO, armar_mazo, corregir_entrada
from src.db import catalogo as db_catalogo
from src.db import coleccion as db_coleccion
from src.db import mazos as db_mazos
from src.db.models import Base, Copia, Mazo
from src.mazos import importar_a_wishlist, parsear_moxfield

MOXFIELD = Path(__file__).parent / "fixtures" / "moxfield"
DATOS = json.loads((MOXFIELD / "mazo_priest.json").read_text(encoding="utf-8"))
NOMBRE = "Priest of Phyrexia | Phyrexian Themed (duplicated from fawk)"
CITADEL_FDC = "b379ba64-adf5-4a64-9f28-ace36f1b887b"  # la otra impresión real del fixture


def _copia(lista: str, nombre: str, scryfall_id: str, set_code: str, numero: str, acabado: str = "nonfoil",
           origen: str = ORIGEN_MAZO) -> dict:
    return {"dueno": "Pepe", "origen": origen, "lista": lista, "carta_nombre": nombre, "scryfall_id": scryfall_id,
            "set_code": set_code, "numero": numero, "acabado": acabado, "idioma": "en", "estado": "NM",
            "cantidad": 1, "proxy": False, "firmada": False, "alterada": False, "mal_impresa": False}


# Las copias reales de los mazos armados del usuario (2026-11-15).
ANCIENT_TOMB = [
    _copia("sheoldred irl", "Ancient Tomb", "3afebe8a-9f21-4260-8e93-1ab1dff13c09", "eos", "1"),
    _copia("jin irl", "Ancient Tomb", "bd3d4b4b-cf31-4f89-8140-9650edb03c7b", "uma", "236"),
    _copia("k'rrik irl", "Ancient Tomb", "bd3d4b4b-cf31-4f89-8140-9650edb03c7b", "uma", "236"),
    _copia("zhulodok irl", "Ancient Tomb", "bd3d4b4b-cf31-4f89-8140-9650edb03c7b", "uma", "236"),
]


def test_la_misma_impresion_en_varios_mazos_es_una_sola_copia() -> None:
    fisicas = db_coleccion.fisicas(ANCIENT_TOMB)
    # Ancient Tomb está en 4 mazos con 2 impresiones: 2 copias físicas, no 4.
    assert sorted((c["set_code"], c["cantidad"], tuple(c["mazos"])) for c in fisicas) == [
        ("eos", 1, ("sheoldred irl",)),
        ("uma", 1, ("jin irl", "k'rrik irl", "zhulodok irl")),
    ]


def test_lo_que_no_viene_de_un_mazo_se_suma_aparte() -> None:
    suelta = _copia("Sueltas", "Ancient Tomb", "bd3d4b4b-cf31-4f89-8140-9650edb03c7b", "uma", "236", origen="manual")
    fisicas = db_coleccion.fisicas([*ANCIENT_TOMB, suelta])
    assert sum(c["cantidad"] for c in fisicas) == 3 and [c["mazos"] for c in fisicas if c["origen"] == "manual"] == [[]]


def test_el_acabado_distingue_la_copia() -> None:
    foil = _copia("atraxa irl", "Ancient Tomb", "bd3d4b4b-cf31-4f89-8140-9650edb03c7b", "uma", "236", acabado="foil")
    assert len(db_coleccion.fisicas([*ANCIENT_TOMB, foil])) == 3


# --- Corregir la impresión de una carta del mazo -------------------------------------------

@pytest.fixture
def catalogo() -> Iterator[Session]:
    motor = create_engine("sqlite://")
    db_catalogo.asegurar_esquema(motor)
    with Session(motor) as s:
        cs.cargar_archivo(s, "oracle_cards", MOXFIELD / "oracle_cards.jsonl", "v1")
        cs.cargar_archivo(s, "default_cards", MOXFIELD / "default_cards.jsonl", "v1")
        yield s


@pytest.fixture
def sesion() -> Iterator[Session]:
    motor = create_engine("sqlite://")
    Base.metadata.create_all(motor)
    s = sessionmaker(bind=motor)()
    yield s
    s.close()


def _armado(sesion: Session, catalogo: Session) -> int:
    importar_a_wishlist(sesion, parsear_moxfield(DATOS), dueno="Pepe")
    mazo_id = sesion.query(Mazo).filter_by(nombre=NOMBRE).one().id
    armar_mazo(sesion, mazo_id, catalogo)
    return mazo_id


def _citadel(sesion: Session, mazo_id: int):
    return next(e for e in db_mazos.entradas_de(sesion, mazo_id) if e.carta_nombre == "Darksteel Citadel")


def test_corregir_la_impresion_cambia_la_copia_del_mazo_armado(sesion: Session, catalogo: Session) -> None:
    mazo_id = _armado(sesion, catalogo)
    entrada = _citadel(sesion, mazo_id)
    assert (entrada.set_code, entrada.numero) == ("plst", "C14-290")

    corregir_entrada(sesion, mazo_id, entrada.id, catalogo, CITADEL_FDC, "nonfoil", "en", False)

    entrada = _citadel(sesion, mazo_id)
    assert (entrada.set_code, entrada.numero, entrada.editada) == ("fdc", "300", True)
    copias = [(c.set_code, c.numero, c.cantidad) for c in sesion.query(Copia).filter_by(carta_nombre="Darksteel Citadel")]
    assert copias == [("fdc", "300", 1)]  # la de The List salió; la colección no queda con las dos


def test_no_acepta_la_impresion_de_otra_carta_ni_un_acabado_que_no_existe(sesion: Session, catalogo: Session) -> None:
    mazo_id = _armado(sesion, catalogo)
    entrada = _citadel(sesion, mazo_id)
    sword = next(e for e in db_mazos.entradas_de(sesion, mazo_id) if e.carta_nombre == "Sword of Fire and Ice")
    with pytest.raises(ValueError, match="no es de 'Darksteel Citadel'"):
        corregir_entrada(sesion, mazo_id, entrada.id, catalogo, sword.scryfall_id, "nonfoil", "en", False)
    with pytest.raises(ValueError, match="no existe en etched"):
        corregir_entrada(sesion, mazo_id, entrada.id, catalogo, CITADEL_FDC, "etched", "en", False)


def test_volver_a_importar_respeta_lo_corregido(sesion: Session, catalogo: Session) -> None:
    mazo_id = _armado(sesion, catalogo)
    corregir_entrada(sesion, mazo_id, _citadel(sesion, mazo_id).id, catalogo, CITADEL_FDC, "nonfoil", "en", False)

    importar_a_wishlist(sesion, parsear_moxfield(DATOS), dueno="Pepe")  # Moxfield sigue diciendo The List

    entrada = _citadel(sesion, mazo_id)
    assert (entrada.set_code, entrada.numero, entrada.editada) == ("fdc", "300", True)
    plates = [e for e in db_mazos.entradas_de(sesion, mazo_id) if e.carta_nombre == "Commander's Plate"]
    assert [p.editada for p in plates] == [False]


def test_una_suelta_se_puede_sacar_pero_una_de_mazo_no(sesion: Session, catalogo: Session) -> None:
    _armado(sesion, catalogo)
    suelta = {k: v for k, v in _copia("", "Ancient Tomb", "bd3d4b4b-cf31-4f89-8140-9650edb03c7b", "uma", "236").items()
              if k not in ("dueno", "origen", "lista")}
    db_coleccion.agregar_copia(sesion, "Pepe", {**suelta, "set_nombre": "Ultimate Masters", "oracle_id": None,
                                                "precio_compra": None, "moneda_compra": None, "agregada_utc": None})
    id_suelta = sesion.query(Copia).filter_by(origen="manual").one().id
    id_de_mazo = sesion.query(Copia).filter_by(origen=ORIGEN_MAZO).first().id

    assert db_coleccion.quitar_copia_suelta(sesion, id_suelta) == 0
    with pytest.raises(ValueError, match="se editan en el mazo"):
        db_coleccion.quitar_copia_suelta(sesion, id_de_mazo)
