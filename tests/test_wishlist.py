"""Pruebas del catálogo dinámico (`dim_wishlist`).

Reemplaza al diccionario `CARTAS_TARGET` que vivía en `main.py`, así que lo
que se prueba es que entregue la misma forma de dato, que respete el flag
`activa` y que una wishlist vacía no deje pasar una corrida en blanco.
"""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.db.models import Base, Wishlist
from src.db.wishlist import (
    TIPO_TOKEN,
    WishlistVacia,
    agregar_a_wishlist,
    aplicar_cambios_activa,
    desactivar_carta,
    listar_wishlist,
    obtener_wishlist_activa,
    tipos_wishlist,
)


@pytest.fixture
def session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    sesion = sessionmaker(bind=engine)()
    yield sesion
    sesion.close()


def test_wishlist_vacia_aborta(session):
    with pytest.raises(WishlistVacia):
        obtener_wishlist_activa(session)


def test_devuelve_el_mismo_formato_que_cartas_target(session):
    agregar_a_wishlist(session, "Defile", "Sheoldred, the Apocalypse")
    agregar_a_wishlist(session, "Skullclamp", "The Unbeatable Squirrel Girl")

    assert obtener_wishlist_activa(session) == {
        "Defile": "Sheoldred, the Apocalypse",
        "Skullclamp": "The Unbeatable Squirrel Girl",
    }


def test_las_cartas_inactivas_no_se_buscan(session):
    agregar_a_wishlist(session, "Defile", "Sheoldred, the Apocalypse")
    agregar_a_wishlist(session, "Skullclamp", "The Unbeatable Squirrel Girl")

    assert desactivar_carta(session, "Skullclamp") is True

    catalogo = obtener_wishlist_activa(session)
    assert catalogo == {"Defile": "Sheoldred, the Apocalypse"}
    # Desactivar no borra: la carta sigue en la tabla con su mazo.
    assert len(listar_wishlist(session)) == 2


def test_todas_inactivas_equivale_a_wishlist_vacia(session):
    agregar_a_wishlist(session, "Defile", "Sheoldred, the Apocalypse")
    desactivar_carta(session, "Defile")

    with pytest.raises(WishlistVacia):
        obtener_wishlist_activa(session)


def test_desactivar_una_carta_ausente_no_revienta(session):
    assert desactivar_carta(session, "Carta Que No Existe") is False


def test_reagregar_actualiza_el_mazo_sin_duplicar(session):
    agregar_a_wishlist(session, "Solemn Simulacrum", "Zhulodok, Void Gorger")
    agregar_a_wishlist(session, "Solemn Simulacrum", "Otro Mazo")

    assert session.query(Wishlist).count() == 1
    assert obtener_wishlist_activa(session) == {"Solemn Simulacrum": "Otro Mazo"}


def test_reactivar_una_carta_desactivada(session):
    agregar_a_wishlist(session, "Fog", "The Unbeatable Squirrel Girl")
    desactivar_carta(session, "Fog")
    agregar_a_wishlist(session, "Fog", "The Unbeatable Squirrel Girl", activa=True)

    assert "Fog" in obtener_wishlist_activa(session)


def test_los_nombres_de_cartas_dobles_viajan_intactos(session):
    """El ` // ` es la diferencia entre encontrar la carta y perderla en
    silencio (CLAUDE.md, Catálogo de cartas): la tabla no debe normalizarlo."""
    nombre = "Growing Rites of Itlimoc // Itlimoc, Cradle of the Sun"
    agregar_a_wishlist(session, nombre, "The Unbeatable Squirrel Girl")

    assert nombre in obtener_wishlist_activa(session)


# ---------- Tokens y emblemas ----------

def test_un_token_se_guarda_con_la_marca_y_sin_mazo(session):
    """Se tipea "Bird" y queda "Bird Token": la marca es lo que hace que los
    extractores lo comparen como token. No pertenece a un mazo: lo genera
    cualquier carta con el efecto, y eso va en `generado_por`."""
    entrada = agregar_a_wishlist(
        session, "Bird", "Un Mazo", tipo=TIPO_TOKEN, generado_por="Swan Song"
    )

    assert (entrada.carta_nombre, entrada.tipo, entrada.mazo, entrada.generado_por) == (
        "Bird Token", "token", None, "Swan Song"
    )
    assert obtener_wishlist_activa(session) == {"Bird Token": None}


def test_un_token_de_doble_cara_lleva_la_marca_en_cada_cara(session):
    entrada = agregar_a_wishlist(session, "Elephant // Zombie", tipo=TIPO_TOKEN)
    assert entrada.carta_nombre == "Elephant Token // Zombie Token"


def test_un_emblema_conserva_su_nombre(session):
    entrada = agregar_a_wishlist(
        session, "Ral, Crackling Wit Emblem", tipo=TIPO_TOKEN, generado_por="Ral, Crackling Wit"
    )
    assert entrada.carta_nombre == "Ral, Crackling Wit Emblem"


def test_bird_y_bird_token_son_la_misma_entrada(session):
    agregar_a_wishlist(session, "Bird", tipo=TIPO_TOKEN, generado_por="Swan Song")
    agregar_a_wishlist(session, "Bird Token", tipo=TIPO_TOKEN, generado_por="Swan Song, Battle Screech")

    assert session.query(Wishlist).count() == 1
    assert listar_wishlist(session)[0].generado_por == "Swan Song, Battle Screech"


def test_una_carta_no_guarda_generado_por(session):
    entrada = agregar_a_wishlist(session, "Swan Song", "Un Mazo", generado_por="nadie")
    assert (entrada.tipo, entrada.generado_por) == ("carta", None)


def test_un_tipo_desconocido_se_rechaza(session):
    with pytest.raises(ValueError):
        agregar_a_wishlist(session, "Bird", tipo="ficha")


def test_tipos_wishlist_resuelve_lo_que_esta_y_asume_carta_para_el_resto(session):
    agregar_a_wishlist(session, "Bird", tipo=TIPO_TOKEN)
    agregar_a_wishlist(session, "Swan Song", "Un Mazo")

    assert tipos_wishlist(session, ["Bird Token", "Swan Song", "Sol Ring"]) == {
        "Bird Token": "token", "Swan Song": "carta", "Sol Ring": "carta",
    }
    assert tipos_wishlist(session, []) == {}


def test_reactivar_un_token_desde_la_grilla_conserva_tipo_y_origen(session):
    agregar_a_wishlist(session, "Bird", tipo=TIPO_TOKEN, generado_por="Swan Song", activa=False)
    filas = [
        {"carta_nombre": "Bird Token", "mazo": "", "tipo": "token", "generado_por": "Swan Song"}
    ]

    aplicar_cambios_activa(session, {0: {"activa": True}}, filas)

    fila = session.query(Wishlist).filter_by(carta_nombre="Bird Token").one()
    assert (fila.activa, fila.tipo, fila.generado_por, fila.mazo) == (True, "token", "Swan Song", None)


def test_los_tokens_se_listan_despues_de_las_cartas(session):
    agregar_a_wishlist(session, "Bird", tipo=TIPO_TOKEN)
    agregar_a_wishlist(session, "Zzz Carta", "Un Mazo")

    assert [f.carta_nombre for f in listar_wishlist(session)] == ["Zzz Carta", "Bird Token"]
