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
    borrar_mazo,
    cambiar_dueno_mazo,
    cambiar_mazo_activo,
    coleccion_de,
    desactivar_carta,
    listar_duenos,
    listar_mazos,
    listar_wishlist,
    marcar_en_coleccion,
    membresias,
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
    # El interruptor rige las cartas sueltas (y los tokens): Skullclamp no tiene mazo.
    agregar_a_wishlist(session, "Defile", "Sheoldred, the Apocalypse")
    agregar_a_wishlist(session, "Skullclamp")

    assert desactivar_carta(session, "Skullclamp") is True

    catalogo = obtener_wishlist_activa(session)
    assert catalogo == {"Defile": "Sheoldred, the Apocalypse"}
    # Desactivar no borra: la carta sigue en la tabla con su mazo.
    assert len(listar_wishlist(session)) == 2


def test_todas_inactivas_equivale_a_wishlist_vacia(session):
    agregar_a_wishlist(session, "Defile")
    desactivar_carta(session, "Defile")

    with pytest.raises(WishlistVacia):
        obtener_wishlist_activa(session)


def test_desactivar_una_carta_ausente_no_revienta(session):
    assert desactivar_carta(session, "Carta Que No Existe") is False


def test_agregarla_a_otro_mazo_la_deja_en_los_dos_sin_duplicar(session):
    """Hasta el 2026-11-08 una carta tenía UN mazo, y darla de alta en otro se lo
    cambiaba: se perdía que el primero también la necesitaba."""
    agregar_a_wishlist(session, "Solemn Simulacrum", "Zhulodok, Void Gorger")
    agregar_a_wishlist(session, "Solemn Simulacrum", "Otro Mazo")

    assert session.query(Wishlist).count() == 1
    assert obtener_wishlist_activa(session) == {"Solemn Simulacrum": "Otro Mazo · Zhulodok, Void Gorger"}


def test_reactivar_una_carta_desactivada(session):
    # Suelta: el interruptor solo decide por las cartas sin mazo (2026-12-07).
    agregar_a_wishlist(session, "Fog")
    desactivar_carta(session, "Fog")
    assert "Fog" not in {w.carta_nombre for w in listar_wishlist(session, solo_activas=True)}
    agregar_a_wishlist(session, "Fog", activa=True)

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

    assert (entrada.carta_nombre, entrada.tipo, entrada.generado_por) == ("Bird Token", "token", "Swan Song")
    assert membresias(session) == {}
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
    assert (fila.activa, fila.tipo, fila.generado_por) == (True, "token", "Swan Song")
    assert membresias(session) == {}


def test_los_tokens_se_listan_despues_de_las_cartas(session):
    agregar_a_wishlist(session, "Bird", tipo=TIPO_TOKEN)
    agregar_a_wishlist(session, "Zzz Carta", "Un Mazo")

    assert [f.carta_nombre for f in listar_wishlist(session)] == ["Zzz Carta", "Bird Token"]


# --- Cambios de `activa` hechos sobre una grilla (por posición) --------------

def _grilla(session) -> list:
    """Las filas tal como las entrega una grilla: en el orden de `listar_wishlist`."""
    return [
        {
            "id": f.id,
            "carta_nombre": f.carta_nombre,
            "activa": bool(f.activa),
        }
        for f in listar_wishlist(session)
    ]


# --------------------------------------------------------------------------
# Persistencia de los toggles de la grilla
# --------------------------------------------------------------------------

def test_desactivar_desde_la_grilla_afecta_a_la_carta_de_esa_fila(session):
    """El riesgo real de una grilla es el off-by-one: llega la posición de la
    fila, no el id, y desactivar la carta de al lado sería invisible hasta la
    próxima corrida. La API llama a este helper con una sola fila, pero el
    contrato sigue siendo por posición."""
    for nombre in ["Aaa Carta", "Bbb Carta", "Ccc Carta"]:
        agregar_a_wishlist(session, nombre, "Mazo Test")

    filas = _grilla(session)
    # `listar_wishlist` ordena por tipo y nombre: la posición 1 es "Bbb Carta".
    activadas, desactivadas = aplicar_cambios_activa(
        session, {1: {"activa": False}}, filas
    )

    assert (activadas, desactivadas) == ([], ["Bbb Carta"])
    estados = {w.carta_nombre: w.activa for w in listar_wishlist(session)}
    assert estados == {"Aaa Carta": True, "Bbb Carta": False, "Ccc Carta": True}


def test_reactivar_desde_la_grilla_conserva_sus_mazos(session):
    agregar_a_wishlist(session, "Defile", "Sheoldred, the Apocalypse", activa=False)

    filas = _grilla(session)
    activadas, _ = aplicar_cambios_activa(session, {0: {"activa": True}}, filas)

    assert activadas == ["Defile"]
    assert session.query(Wishlist).one().activa is True
    assert [m.mazo for m in membresias(session)["Defile"]] == ["Sheoldred, the Apocalypse"]


def test_varias_filas_editadas_en_un_solo_guardado(session):
    agregar_a_wishlist(session, "Aaa Carta", "Mazo Test")
    agregar_a_wishlist(session, "Bbb Carta", "Mazo Test")
    agregar_a_wishlist(session, "Ccc Carta", "Mazo Test", activa=False)

    filas = _grilla(session)
    activadas, desactivadas = aplicar_cambios_activa(
        session, {0: {"activa": False}, 2: {"activa": True}}, filas
    )

    assert desactivadas == ["Aaa Carta"]
    assert activadas == ["Ccc Carta"]


def test_una_edicion_de_otra_columna_se_ignora(session):
    """`carta_nombre` y `mazo` van deshabilitados en la grilla; si igual
    llegara una edición de esas columnas, no debe tocar nada."""
    agregar_a_wishlist(session, "Defile", "Sheoldred, the Apocalypse")
    filas = _grilla(session)

    activadas, desactivadas = aplicar_cambios_activa(
        session, {0: {"mazo": "Otro Mazo"}}, filas
    )

    assert (activadas, desactivadas) == ([], [])
    assert [m.mazo for m in membresias(session)["Defile"]] == ["Sheoldred, the Apocalypse"]


def test_la_grilla_filtrada_mapea_contra_las_filas_visibles(session):
    """Con el buscador activo las posiciones son las del subconjunto: si se
    resolvieran contra la wishlist completa, se tocaría otra carta."""
    for nombre in ["Sol Ring", "Skullclamp", "Solemn Simulacrum"]:
        agregar_a_wishlist(session, nombre, "Mazo Test")

    completa = _grilla(session)
    visibles = [f for f in completa if "sol" in f["carta_nombre"].lower()]
    assert [f["carta_nombre"] for f in visibles] == ["Sol Ring", "Solemn Simulacrum"]

    _, desactivadas = aplicar_cambios_activa(session, {1: {"activa": False}}, visibles)

    assert desactivadas == ["Solemn Simulacrum"]
    assert session.query(Wishlist).filter_by(carta_nombre="Skullclamp").one().activa is True


# ---------- Mazos encendidos y apagados (`dim_mazo`) ----------

SHEOLDRED = "Sheoldred, the Apocalypse"
SQUIRREL = "The Unbeatable Squirrel Girl"


def _dos_mazos(session) -> None:
    agregar_a_wishlist(session, "Defile", SHEOLDRED)
    agregar_a_wishlist(session, "Bloodchief's Thirst", SHEOLDRED)
    agregar_a_wishlist(session, "Skullclamp", SQUIRREL)
    agregar_a_wishlist(session, "Bird", tipo=TIPO_TOKEN, generado_por="Swan Song")


def test_apagar_un_mazo_saca_todas_sus_cartas_de_la_corrida(session):
    _dos_mazos(session)

    assert cambiar_mazo_activo(session, SHEOLDRED, False) == 2

    # Los tokens no tienen mazo: un mazo apagado no los alcanza.
    assert obtener_wishlist_activa(session) == {"Skullclamp": SQUIRREL, "Bird Token": None}
    assert {w.carta_nombre for w in listar_wishlist(session, solo_activas=True)} == {"Skullclamp", "Bird Token"}
    # Apagar el mazo no toca el interruptor de cada carta ni borra nada.
    assert all(w.activa for w in listar_wishlist(session))


def test_encender_el_mazo_no_revive_la_carta_ya_comprada(session):
    """Por eso el mazo es un flag aparte: escribirlo sobre las cartas borraba el
    "ya la compré" de las que se habían marcado una por una."""
    _dos_mazos(session)
    marcar_en_coleccion(session, "Pepe", "Defile", True)

    cambiar_mazo_activo(session, SHEOLDRED, False)
    cambiar_mazo_activo(session, SHEOLDRED, True)

    assert "Defile" not in obtener_wishlist_activa(session)
    assert "Bloodchief's Thirst" in obtener_wishlist_activa(session)


def test_todos_los_mazos_apagados_equivale_a_wishlist_vacia(session):
    agregar_a_wishlist(session, "Defile", SHEOLDRED)
    cambiar_mazo_activo(session, SHEOLDRED, False)

    with pytest.raises(WishlistVacia):
        obtener_wishlist_activa(session)


def test_un_mazo_que_no_existe_no_se_puede_apagar(session):
    """Un nombre mal escrito no deja una fila que apague un mazo futuro."""
    agregar_a_wishlist(session, "Defile", SHEOLDRED)

    with pytest.raises(ValueError):
        cambiar_mazo_activo(session, "Sheoldred the Apocalypse", False)


def test_listar_mazos_cuenta_sus_cartas_y_dice_si_esta_encendido(session):
    _dos_mazos(session)
    marcar_en_coleccion(session, "Pepe", "Defile", True)
    cambiar_mazo_activo(session, SQUIRREL, False)

    comun = {"dueno": "Pepe", "fuente_url": None, "salieron": 0}
    assert [{k: v for k, v in m.items() if k != "id"} for m in listar_mazos(session)] == [
        {"nombre": SHEOLDRED, "activo": True, "cartas": 2, "pendientes": 1, **comun},
        # Apagado igual dice lo que pediría encendido.
        {"nombre": SQUIRREL, "activo": False, "cartas": 1, "pendientes": 1, **comun},
    ]


# ---------- Mazos de varias personas (2026-11-08) ----------

PEDRO = "Mazo de Pedro"


def _mio_y_de_pedro(session) -> None:
    """Sol Ring en un mazo mío y en uno de Pedro; Skullclamp solo en el mío."""
    agregar_a_wishlist(session, "Sol Ring", SHEOLDRED)
    agregar_a_wishlist(session, "Skullclamp", SHEOLDRED)
    agregar_a_wishlist(session, "Sol Ring", PEDRO, dueno="Pedro")


def test_una_carta_en_dos_mazos_sabe_que_la_necesitan_los_dos(session):
    """El problema que lo motivó: al importar el mazo de un amigo, las cartas
    repetidas quedaban con el mío y se perdía que él también las necesitaba."""
    _mio_y_de_pedro(session)

    sol_ring = membresias(session)["Sol Ring"]
    assert [(m.mazo, m.dueno, m.pendiente) for m in sol_ring] == [
        (PEDRO, "Pedro", True), (SHEOLDRED, "Pepe", True),
    ]
    assert listar_duenos(session) == ["Pepe", "Pedro"]


def test_comprar_mi_copia_no_apaga_la_que_necesita_pedro(session):
    _mio_y_de_pedro(session)

    marcar_en_coleccion(session, "Pepe", "Sol Ring", True)

    # Se sigue buscando: Pedro todavía no la tiene.
    assert obtener_wishlist_activa(session)["Sol Ring"] == PEDRO
    sol_ring = {m.dueno: m.pendiente for m in membresias(session)["Sol Ring"]}
    assert sol_ring == {"Pepe": False, "Pedro": True}

    # Cuando Pedro también la tiene, deja de buscarse.
    marcar_en_coleccion(session, "Pedro", "Sol Ring", True)
    assert "Sol Ring" not in obtener_wishlist_activa(session)
    assert "Skullclamp" in obtener_wishlist_activa(session)


def test_una_copia_alcanza_para_todos_los_mazos_de_una_persona(session):
    """Decisión del usuario: la carta se mueve entre mazos."""
    agregar_a_wishlist(session, "Sol Ring", SHEOLDRED)
    agregar_a_wishlist(session, "Sol Ring", SQUIRREL)

    marcar_en_coleccion(session, "Pepe", "Sol Ring", True)

    with pytest.raises(WishlistVacia):
        obtener_wishlist_activa(session)


def test_la_coleccion_se_puede_deshacer_y_no_duplica(session):
    _mio_y_de_pedro(session)
    assert marcar_en_coleccion(session, "Pepe", "Skullclamp", True) is True
    assert marcar_en_coleccion(session, "Pepe", "Skullclamp", True) is False
    assert "Skullclamp" not in obtener_wishlist_activa(session)
    assert marcar_en_coleccion(session, "Pepe", "Skullclamp", False) is True
    assert "Skullclamp" in obtener_wishlist_activa(session)


def test_el_dueno_de_un_mazo_decide_de_quien_es_la_necesidad(session):
    _mio_y_de_pedro(session)
    marcar_en_coleccion(session, "Pepe", "Skullclamp", True)

    # El mazo de Sheoldred pasa a ser de Pedro: él no tiene Skullclamp.
    cambiar_dueno_mazo(session, SHEOLDRED, "Pedro")

    assert "Skullclamp" in obtener_wishlist_activa(session)


def test_un_dueno_con_coma_se_rechaza(session):
    """La consulta de precios separa a los dueños con coma."""
    with pytest.raises(ValueError):
        agregar_a_wishlist(session, "Sol Ring", PEDRO, dueno="Pedro, Juan")


def _id_mazo(session, nombre):
    return next(m["id"] for m in listar_mazos(session) if m["nombre"] == nombre)


def test_borrar_un_mazo_deja_de_seguir_lo_que_solo_estaba_en_el(session):
    """Regresión del 2026-11-08: un mazo propio importado con el dueño de otra
    persona. Borrarlo no puede dejar sus cartas como sueltas que se siguen buscando."""
    _mio_y_de_pedro(session)
    agregar_a_wishlist(session, "Mana Vault", PEDRO)
    marcar_en_coleccion(session, "Pedro", "Mana Vault", True)

    resultado = borrar_mazo(session, _id_mazo(session, PEDRO))

    assert resultado == {"mazo": PEDRO, "cartas": 2, "sin_mazo": ["Mana Vault"]}
    assert [m["nombre"] for m in listar_mazos(session)] == [SHEOLDRED]
    # Sol Ring sigue en mi mazo: se sigue buscando por él, y ya no por Pedro.
    assert obtener_wishlist_activa(session)["Sol Ring"] == SHEOLDRED
    # Mana Vault solo estaba en el de Pedro: queda en la wishlist, sin seguirse.
    mana_vault = next(w for w in listar_wishlist(session) if w.carta_nombre == "Mana Vault")
    assert mana_vault.activa is False
    assert "Mana Vault" not in obtener_wishlist_activa(session)
    # La colección de Pedro no se toca.
    assert coleccion_de(session) == {"Mana Vault": {"Pedro"}}


def test_borrar_un_mazo_que_no_existe_avisa(session):
    with pytest.raises(ValueError):
        borrar_mazo(session, 999)


def test_el_interruptor_no_saca_una_carta_de_mazo(session):
    """Decisión del usuario (2026-12-07): el interruptor de *Ajustes* no decide por los mazos de
    nadie. Sol Ring sigue buscándose mientras le falte a alguien; cada uno dice "ya la tengo"."""
    _mio_y_de_pedro(session)
    desactivar_carta(session, "Sol Ring")
    assert "Sol Ring" in obtener_wishlist_activa(session)
    marcar_en_coleccion(session, "Pepe", "Sol Ring", True)
    marcar_en_coleccion(session, "Pedro", "Sol Ring", True)
    assert "Sol Ring" not in obtener_wishlist_activa(session)
