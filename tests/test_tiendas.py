"""Pruebas de la selección de tiendas (`dim_tiendas.activa`).

Dos niveles de exclusión, que es lo que se prueba acá:
* Permanente: el flag `activa`, para las que quedan caídas por tiempo
  indefinido (huntercardtcg bajó su stock hasta nuevo aviso).
* Puntual: una selección explícita para una corrida, que no toca el flag.
"""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.db.models import Base, Tienda
from src.db.tiendas import (
    SinTiendasActivas,
    aplicar_cambios_activa_tiendas,
    aplicar_cambios_condiciones_tiendas,
    listar_tiendas,
    normalizar_url,
    obtener_tiendas_activas,
    registrar_tienda,
    resolver_seleccion,
)

TIENDAS = [
    "https://www.oasisgames.cl",
    "https://www.catlotus.cl",
    "https://gamequest.cl",
]


@pytest.fixture
def session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    sesion = sessionmaker(bind=engine)()
    for url in TIENDAS:
        registrar_tienda(sesion, url)
    yield sesion
    sesion.close()


def _grilla(session) -> list:
    """Las mismas filas, en el mismo orden, que dibuja la grilla de tiendas."""
    return [
        {"id": t.id, "nombre": t.nombre, "url_base": t.url_base, "activa": bool(t.activa)}
        for t in listar_tiendas(session)
    ]


# --- Alta y estado ---------------------------------------------------------

def test_registrar_deriva_el_nombre_desde_la_url(session):
    tienda = registrar_tienda(session, "https://www.rhysticbazaar.cl/")

    assert tienda.nombre == "rhysticbazaar.cl"
    # La barra final se recorta: `BaseExtractor` la quita al construir cada
    # resultado, así que sin normalizar el cruce con `fact_precios` no calzaría.
    assert tienda.url_base == "https://www.rhysticbazaar.cl"


def test_registrar_dos_veces_no_duplica(session):
    registrar_tienda(session, "https://www.oasisgames.cl")

    assert session.query(Tienda).filter_by(url_base="https://www.oasisgames.cl").count() == 1


def test_solo_se_recorren_las_activas(session):
    registrar_tienda(session, "https://huntercardtcg.com", activa=False)

    activas = obtener_tiendas_activas(session)

    assert "https://huntercardtcg.com" not in activas
    assert len(activas) == len(TIENDAS)


def test_sin_tiendas_activas_aborta(session):
    for tienda in listar_tiendas(session):
        tienda.activa = False
    session.commit()

    with pytest.raises(SinTiendasActivas):
        obtener_tiendas_activas(session)


def test_desactivar_una_tienda_no_borra_su_historial(session):
    """La tienda sigue en la dimensión: sus precios viejos cuelgan de ahí."""
    registrar_tienda(session, "https://huntercardtcg.com", activa=False)

    assert len(listar_tiendas(session)) == len(TIENDAS) + 1
    assert len(listar_tiendas(session, solo_activas=True)) == len(TIENDAS)


# --- Toggles de la grilla --------------------------------------------------

def test_la_grilla_desactiva_la_tienda_de_esa_fila(session):
    filas = _grilla(session)
    # `listar_tiendas` ordena por nombre: catlotus, gamequest, oasisgames.
    assert [f["nombre"] for f in filas] == ["catlotus.cl", "gamequest.cl", "oasisgames.cl"]

    activadas, desactivadas = aplicar_cambios_activa_tiendas(
        session, {1: {"activa": False}}, filas
    )

    assert (activadas, desactivadas) == ([], ["gamequest.cl"])
    assert "https://gamequest.cl" not in obtener_tiendas_activas(session)


def test_la_grilla_reactiva_una_tienda(session):
    registrar_tienda(session, "https://huntercardtcg.com", activa=False)
    filas = _grilla(session)
    posicion = next(i for i, f in enumerate(filas) if f["nombre"] == "huntercardtcg.com")

    activadas, _ = aplicar_cambios_activa_tiendas(session, {posicion: {"activa": True}}, filas)

    assert activadas == ["huntercardtcg.com"]
    assert "https://huntercardtcg.com" in obtener_tiendas_activas(session)


def test_una_edicion_de_otra_columna_se_ignora(session):
    filas = _grilla(session)

    activadas, desactivadas = aplicar_cambios_activa_tiendas(
        session, {0: {"nombre": "otro"}}, filas
    )

    assert (activadas, desactivadas) == ([], [])
    assert len(obtener_tiendas_activas(session)) == len(TIENDAS)


# --- Selección puntual de una corrida --------------------------------------

def test_la_seleccion_puntual_no_toca_el_flag_activa(session):
    seleccion = resolver_seleccion(session, ["https://www.catlotus.cl"])

    assert seleccion == ["https://www.catlotus.cl"]
    # Las otras siguen activas: se saltaron solo en esa corrida.
    assert len(obtener_tiendas_activas(session)) == len(TIENDAS)


def test_la_seleccion_normaliza_la_barra_final(session):
    assert resolver_seleccion(session, ["https://www.catlotus.cl/"]) == [
        "https://www.catlotus.cl"
    ]


def test_una_tienda_desconocida_falla_antes_de_salir_a_la_red(session):
    """Un dominio mal tipeado tiene que reventar al arrancar y no después de
    diez minutos de corrida."""
    with pytest.raises(SinTiendasActivas) as error:
        resolver_seleccion(session, ["https://tienda-que-no-existe.cl"])

    assert "no está en `dim_tiendas`" in str(error.value)


def test_una_seleccion_vacia_falla(session):
    with pytest.raises(SinTiendasActivas):
        resolver_seleccion(session, [])


def test_se_puede_seleccionar_una_tienda_desactivada(session):
    """Reintentar a mano una tienda apagada es legítimo: el flag es el default
    de la corrida, no una prohibición."""
    registrar_tienda(session, "https://huntercardtcg.com", activa=False)

    assert resolver_seleccion(session, ["https://huntercardtcg.com"]) == [
        "https://huntercardtcg.com"
    ]


def test_normalizar_url_es_idempotente():
    assert normalizar_url("https://x.cl/") == normalizar_url("https://x.cl") == "https://x.cl"


# --- Condiciones comerciales ------------------------------------------------
# Acá queda solo la comisión: los costos de entrega se mudaron a
# `dim_tienda_entrega` (ver `tests/test_entregas.py`), porque una tienda ofrece
# varias formas de recibir la carta y cada una tiene su precio. La comisión se
# aplica sobre el precio y no depende de cómo llegue, así que sigue siendo una
# columna de la tienda.
#
# Un valor corrupto acá no falla solo: se propaga callado al `Precio_Total_CLP`
# y al ranking de oportunidades de toda la tienda.

def test_guarda_el_descuento_y_su_codigo(session):
    filas = _grilla(session)
    aplicados, errores = aplicar_cambios_condiciones_tiendas(
        session, {0: {"descuento_pct": 15.0, "descuento_nota": "código PROMO15"}}, filas
    )
    tienda = session.get(Tienda, filas[0]["id"])
    assert errores == []
    assert (tienda.descuento_pct, tienda.descuento_nota) == (15.0, "código PROMO15")

    # Terminó la promoción: cero y sin nota.
    aplicar_cambios_condiciones_tiendas(session, {0: {"descuento_pct": None, "descuento_nota": ""}}, filas)
    session.refresh(tienda)
    assert (tienda.descuento_pct, tienda.descuento_nota) == (0.0, None)


def test_rechaza_un_descuento_fuera_del_rango_0_100(session):
    filas = _grilla(session)
    _, errores = aplicar_cambios_condiciones_tiendas(session, {0: {"descuento_pct": 150.0}}, filas)
    assert errores and "descuento_pct" in errores[0]
    assert session.get(Tienda, filas[0]["id"]).descuento_pct == 0.0


def test_guarda_la_comision_editada(session):
    filas = _grilla(session)
    aplicados, errores = aplicar_cambios_condiciones_tiendas(
        session, {0: {"comision_pct": 5.0}}, filas
    )

    assert errores == []
    assert len(aplicados) == 1
    assert session.get(Tienda, filas[0]["id"]).comision_pct == 5.0


@pytest.mark.parametrize("valor", [101, 500, -1])
def test_rechaza_una_comision_fuera_del_rango_0_100(session, valor):
    filas = _grilla(session)
    _, errores = aplicar_cambios_condiciones_tiendas(
        session, {0: {"comision_pct": valor}}, filas
    )
    assert len(errores) == 1
    assert session.get(Tienda, filas[0]["id"]).comision_pct == 0


def test_una_celda_numerica_vaciada_vuelve_al_valor_neutro(session):
    """El editor manda None al borrar; la comisión es obligatoria, así que vuelve a 0."""
    filas = _grilla(session)
    aplicar_cambios_condiciones_tiendas(session, {0: {"comision_pct": 5.0}}, filas)
    aplicar_cambios_condiciones_tiendas(session, {0: {"comision_pct": None}}, filas)

    assert session.get(Tienda, filas[0]["id"]).comision_pct == 0


def test_ignora_las_columnas_que_no_son_condiciones(session):
    """Comparte el `edited_rows` con el toggle de `activa`: cada helper toma lo suyo."""
    filas = _grilla(session)
    aplicados, errores = aplicar_cambios_condiciones_tiendas(
        session, {0: {"activa": False}}, filas
    )
    assert (aplicados, errores) == ([], [])
    assert session.get(Tienda, filas[0]["id"]).activa is True


def test_las_dos_ediciones_conviven_en_el_mismo_cambio(session):
    """Es lo que hace el callback del dashboard con una sola edición de grilla."""
    filas = _grilla(session)
    cambios = {0: {"activa": False, "comision_pct": 3.5}}

    _, desactivadas = aplicar_cambios_activa_tiendas(session, cambios, filas)
    aplicados, errores = aplicar_cambios_condiciones_tiendas(session, cambios, filas)

    tienda = session.get(Tienda, filas[0]["id"])
    assert desactivadas and tienda.activa is False
    assert aplicados and errores == []
    assert tienda.comision_pct == 3.5


# --- Mudanza de dominio ----------------------------------------------------

def test_cambiar_la_url_conserva_la_fila_y_su_nombre(session):
    """reino-eldrazi.cl pasó a `www.` el 2026-11-14: misma tienda, mismo id."""
    from src.db.tiendas import cambiar_url_tienda

    tienda = registrar_tienda(session, "https://reino-eldrazi.cl")
    tienda.comision_pct = 3.0
    session.commit()
    id_original = tienda.id

    cambiar_url_tienda(session, "https://reino-eldrazi.cl/", "https://www.reino-eldrazi.cl/")

    movida = session.get(Tienda, id_original)
    assert movida.url_base == "https://www.reino-eldrazi.cl"
    assert movida.nombre == "reino-eldrazi.cl"
    assert movida.comision_pct == 3.0
    assert "https://www.reino-eldrazi.cl" in obtener_tiendas_activas(session)


def test_cambiar_la_url_de_una_tienda_desconocida_falla(session):
    from src.db.tiendas import cambiar_url_tienda

    with pytest.raises(ValueError):
        cambiar_url_tienda(session, "https://no-existe.cl", "https://www.no-existe.cl")


def test_no_se_puede_mover_una_tienda_a_la_url_de_otra(session):
    from src.db.tiendas import cambiar_url_tienda

    with pytest.raises(ValueError):
        cambiar_url_tienda(session, "https://gamequest.cl", "https://www.catlotus.cl")
