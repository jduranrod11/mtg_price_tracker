"""Pruebas de `dim_tienda_entrega`: cómo llega la carta y cuánto cuesta.

La entrega dejó de ser un par de columnas de `dim_tiendas` porque no es un
atributo de la tienda: son varias filas. Lo que se prueba acá es que la
modalidad **preferida** sea la que arma el `Precio_Total_CLP` — que es lo que el
viejo `retiro_en_tienda` no lograba, porque era informativo y no descontaba
nada.
"""

from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.analytics.dolar_efectivo import calcular_precio_total, cargar_precios_vigentes
from src.db import ejecuciones
from src.db.ejecuciones import abrir_ejecucion, cerrar_ejecucion
from src.db.entregas import (
    ModalidadDesconocida,
    aplicar_cambios_entregas,
    eliminar_entrega,
    entrega_preferida,
    guardar_entrega,
    listar_entregas,
    tiendas_sin_entrega,
)
from src.db.models import Base, Carta, HistorialPrecio, Tienda


@pytest.fixture
def engine():
    motor = create_engine("sqlite://")
    Base.metadata.create_all(motor)
    return motor


@pytest.fixture
def session(engine):
    sesion = sessionmaker(bind=engine)()
    sesion.add_all([
        Tienda(id=1, nombre="cerca.cl", url_base="https://cerca.cl"),
        Tienda(id=2, nombre="lejos.cl", url_base="https://lejos.cl"),
        Carta(id=1, nombre="Sol Ring", mazo="Mazo"),
    ])
    sesion.commit()
    yield sesion
    sesion.close()


# --- Alta y actualización ---------------------------------------------------

def test_guardar_da_de_alta_la_modalidad(session):
    entrega = guardar_entrega(
        session, 1, "retiro_tienda", costo=0, comuna=" Providencia ", preferida=True
    )

    assert entrega.modalidad == "retiro_tienda"
    assert entrega.comuna == "Providencia"  # sin espacios de sobra
    assert entrega.preferida is True


def test_guardar_dos_veces_actualiza_en_vez_de_duplicar(session):
    """Una fila por tienda y modalidad: dos "envío a domicilio" con precios
    distintos serían dos verdades sobre lo mismo."""
    guardar_entrega(session, 1, "envio_domicilio", costo=4000)
    guardar_entrega(session, 1, "envio_domicilio", costo=3500)

    entregas = listar_entregas(session, 1)
    assert len(entregas) == 1
    assert entregas[0].costo == 3500


def test_una_modalidad_inventada_no_se_guarda(session):
    """Un string suelto no rompe nada visible: simplemente la analítica nunca lo
    elige y la tienda queda comparándose como si la entrega fuera gratis."""
    with pytest.raises(ModalidadDesconocida):
        guardar_entrega(session, 1, "paloma_mensajera", costo=100)

    assert listar_entregas(session, 1) == []


def test_eliminar_una_modalidad_que_no_estaba_no_revienta(session):
    assert eliminar_entrega(session, 1, "punto_despacho") is False


# --- La preferida, que es la que decide -------------------------------------

def test_solo_una_modalidad_queda_preferida(session):
    """Si conviven dos, cuál gana lo decide el desempate por precio: la tabla
    diría una cosa y el ranking haría otra."""
    guardar_entrega(session, 1, "envio_domicilio", costo=4000, preferida=True)
    guardar_entrega(session, 1, "retiro_tienda", costo=0, preferida=True)

    preferidas = [e.modalidad for e in listar_entregas(session, 1) if e.preferida]
    assert preferidas == ["retiro_tienda"]


def test_sin_preferida_declarada_gana_la_mas_barata(session):
    guardar_entrega(session, 1, "envio_domicilio", costo=4000)
    guardar_entrega(session, 1, "punto_despacho", costo=2500)

    assert entrega_preferida(session, 1).modalidad == "punto_despacho"


def test_la_preferida_gana_aunque_sea_la_mas_cara(session):
    """Es una decisión del comprador, no una optimización: si prefiere que se lo
    manden, el ranking tiene que reflejar lo que va a pagar."""
    guardar_entrega(session, 1, "retiro_tienda", costo=0)
    guardar_entrega(session, 1, "envio_domicilio", costo=4000, preferida=True)

    assert entrega_preferida(session, 1).modalidad == "envio_domicilio"


def test_una_tienda_sin_modalidades_no_tiene_preferida(session):
    assert entrega_preferida(session, 1) is None


def test_las_tiendas_sin_entrega_se_pueden_listar(session):
    """Se comparan como si la entrega fuera gratis, así que quedan favorecidas
    en el ranking sin que nadie lo haya decidido: el dashboard lo avisa."""
    guardar_entrega(session, 1, "envio_domicilio", costo=4000)

    assert tiendas_sin_entrega(session) == ["lejos.cl"]


# --- Edición desde la grilla ------------------------------------------------

def _grilla(session):
    return [
        {"id": e.id, "tienda": e.tienda_id, "modalidad": e.modalidad}
        for e in listar_entregas(session)
    ]


def test_la_grilla_persiste_los_cambios(session):
    guardar_entrega(session, 1, "envio_domicilio", costo=4000)
    filas = _grilla(session)

    aplicados, errores = aplicar_cambios_entregas(
        session, {0: {"costo": 3500, "gratis_desde": 25000, "plazo_dias": 3}}, filas
    )

    entrega = listar_entregas(session, 1)[0]
    assert errores == []
    assert len(aplicados) == 3
    assert (entrega.costo, entrega.gratis_desde, entrega.plazo_dias) == (3500, 25000, 3)


def test_la_grilla_rechaza_un_costo_negativo_sin_perder_el_resto(session):
    """La grilla manda varias celdas juntas: una mala no debe llevarse las buenas."""
    guardar_entrega(session, 1, "envio_domicilio", costo=4000)
    filas = _grilla(session)

    aplicados, errores = aplicar_cambios_entregas(
        session, {0: {"costo": -500, "plazo_dias": 2}}, filas
    )

    entrega = listar_entregas(session, 1)[0]
    assert len(errores) == 1 and "costo" in errores[0]
    assert entrega.costo == 4000  # quedó como estaba
    assert entrega.plazo_dias == 2  # esta sí se aplicó


def test_la_grilla_rechaza_un_plazo_absurdo(session):
    guardar_entrega(session, 1, "envio_domicilio", costo=4000)
    filas = _grilla(session)

    _, errores = aplicar_cambios_entregas(session, {0: {"plazo_dias": 900}}, filas)

    assert len(errores) == 1
    assert listar_entregas(session, 1)[0].plazo_dias is None


def test_marcar_preferida_en_la_grilla_desmarca_a_la_otra(session):
    guardar_entrega(session, 1, "envio_domicilio", costo=4000, preferida=True)
    guardar_entrega(session, 1, "retiro_tienda", costo=0)

    # `listar_entregas` pone la preferida primero: la posición 1 es el retiro.
    filas = _grilla(session)
    aplicar_cambios_entregas(session, {1: {"preferida": True}}, filas)

    preferidas = [e.modalidad for e in listar_entregas(session, 1) if e.preferida]
    assert preferidas == ["retiro_tienda"]


def test_una_celda_vaciada_vuelve_al_valor_neutro(session):
    """El editor manda None al borrar: obligatoria -> 0, opcional -> NULL."""
    guardar_entrega(session, 1, "envio_domicilio", costo=4000, gratis_desde=25000)
    filas = _grilla(session)

    aplicar_cambios_entregas(session, {0: {"costo": None, "gratis_desde": None}}, filas)

    entrega = listar_entregas(session, 1)[0]
    assert entrega.costo == 0
    assert entrega.gratis_desde is None


# --- El efecto en el ranking, que es el punto --------------------------------

def _precio(session, tienda_id: int, precio: float) -> None:
    session.add(HistorialPrecio(
        ejecucion_id="20260822_100000", carta_id=1, tienda_id=tienda_id,
        edicion="Ed", idioma="EN", acabado="Normal", estado="NM", variantes="Normal",
        precio_clp=precio, fecha_extraccion=datetime.now(timezone.utc),
    ))
    session.commit()


def test_el_retiro_gratis_preferido_le_gana_al_despacho_caro(session, engine):
    """El caso que el modelo viejo no sabía representar.

    `cerca.cl` publica más caro pero se retira gratis a la vuelta; `lejos.cl`
    publica más barato y despacha por $4.000. Con `retiro_en_tienda` como flag
    informativo ganaba `lejos.cl`, porque el retiro no descontaba nada.
    """
    abrir_ejecucion(session, "20260822_100000", tasa_usd_clp=950.0, tiendas_pedidas=2)
    cerrar_ejecucion(session, "20260822_100000", estado=ejecuciones.OK, tiendas_con_datos=2)
    _precio(session, 1, 5200.0)
    _precio(session, 2, 5000.0)

    guardar_entrega(session, 1, "retiro_tienda", costo=0, comuna="Providencia", preferida=True)
    guardar_entrega(session, 2, "envio_domicilio", costo=4000, preferida=True)

    df = calcular_precio_total(cargar_precios_vigentes(engine), canasta=6)
    ganadora = df.sort_values("Precio_Total_CLP").iloc[0]

    assert ganadora["Tienda"] == "cerca.cl"
    assert ganadora["Modalidad_Entrega"] == "retiro_tienda"
    assert ganadora["Precio_Total_CLP"] == pytest.approx(5200.0)  # entrega cero


def test_una_tienda_sin_modalidad_se_compara_sin_costo_de_entrega(session, engine):
    """Es lo que hacía antes de existir la tabla, y por eso conviene completarlas:
    la tienda queda favorecida sin que nadie lo haya decidido."""
    abrir_ejecucion(session, "20260822_100000", tasa_usd_clp=950.0, tiendas_pedidas=1)
    cerrar_ejecucion(session, "20260822_100000", estado=ejecuciones.OK, tiendas_con_datos=1)
    _precio(session, 1, 5000.0)

    fila = calcular_precio_total(cargar_precios_vigentes(engine)).iloc[0]

    assert fila["Modalidad_Entrega"] is None
    assert fila["Costo_Entrega"] == 0
    assert fila["Precio_Total_CLP"] == pytest.approx(5000.0)


def test_el_benchmark_no_cuenta_como_tienda_sin_entrega(session):
    """A Card Kingdom nunca se le aplican costos (Reglas de Negocio #7): pedir su
    modalidad sería pedir un dato que nadie va a usar."""
    session.add(Tienda(id=3, nombre="cardkingdom.com", url_base="https://www.cardkingdom.com"))
    session.commit()

    assert "cardkingdom.com" not in tiendas_sin_entrega(session)
