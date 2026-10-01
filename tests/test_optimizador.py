"""Pruebas del optimizador de pedido (`src.analytics.optimizador`).

Casos chicos armados a mano donde el óptimo se calcula de cabeza: consolidar
para alcanzar un envío gratis, consolidar para no abrir un pedido extra, que
cada vendedor del marketplace sea un pedido aparte, que la preferencia de
compra decida dentro de un pedido y que un tope de pedidos infactible no
invente una asignación.
"""

import pandas as pd
import pytest

from src.analytics.optimizador import optimizar_pedido


def _oferta(carta, tienda, precio, entrega=0.0, gratis=None, idioma="EN", estado="NM", url=None):
    return {
        'Carta': carta, 'Tienda': tienda, 'Edicion': 'Ed', 'Idioma': idioma, 'Estado': estado,
        'Acabado': 'Normal', 'Precio_CLP': float(precio), 'Descuento_CLP': 0.0, 'Comision_CLP': 0.0,
        'Costo_Entrega': float(entrega), 'Entrega_Gratis_Desde': gratis, 'URL_Oferta': url,
    }


def _total(resultado):
    return resultado.total


def test_consolida_para_alcanzar_el_envio_gratis():
    """A retira gratis; B despacha por 3.000 pero es gratis desde 10.000. Carta
    por carta: A, A y B suelta = 10.000 + 6.000 + 3.000 = 19.000. Mover UNA
    carta a B alcanza el umbral: 5.000 + 5.200 + 6.000 = 16.200 sin despacho
    (mover las dos costaría 200 más sin ganar nada)."""
    df = pd.DataFrame([
        _oferta("C1", "a.cl", 5000), _oferta("C1", "b.cl", 5200, entrega=3000, gratis=10000),
        _oferta("C2", "a.cl", 5000), _oferta("C2", "b.cl", 5200, entrega=3000, gratis=10000),
        _oferta("C3", "b.cl", 6000, entrega=3000, gratis=10000),
    ])
    r = optimizar_pedido(df)

    assert r.optimo
    assert r.total == pytest.approx(16200)
    assert r.total_ranking == pytest.approx(19000)
    assert r.ahorro == pytest.approx(2800)
    assert r.cambios == 1
    pedido = r.pedidos.set_index('Tienda').loc["b.cl"]
    assert pedido['Entrega_CLP'] == 0 and pedido['Cartas'] == 2


def test_consolida_para_no_abrir_un_pedido_extra():
    """Las dos tiendas cobran 4.000 de despacho. Pagar 100 más por dos cartas
    en B ahorra un despacho entero."""
    df = pd.DataFrame([
        _oferta("C1", "a.cl", 1000, entrega=4000), _oferta("C1", "b.cl", 1100, entrega=4000),
        _oferta("C2", "a.cl", 1000, entrega=4000), _oferta("C2", "b.cl", 1100, entrega=4000),
        _oferta("C3", "b.cl", 500, entrega=4000),
    ])
    r = optimizar_pedido(df)
    assert r.total == pytest.approx(2700 + 4000)
    assert r.total_ranking == pytest.approx(2500 + 8000)
    fila = r.asignacion.set_index('Carta').loc["C1"]
    assert fila['Pedido'] == "b.cl" and fila['Sobreprecio_CLP'] == 100 and bool(fila['Cambio'])


def test_no_consolida_cuando_no_conviene():
    df = pd.DataFrame([
        _oferta("C1", "a.cl", 1000, entrega=4000), _oferta("C1", "b.cl", 9000, entrega=4000),
        _oferta("C2", "b.cl", 500, entrega=4000),
    ])
    r = optimizar_pedido(df)
    assert r.total == pytest.approx(1500 + 8000)
    assert r.cambios == 0


def test_cada_vendedor_del_marketplace_es_un_pedido_aparte():
    """Dos vendedores del mismo marketplace son dos despachos (Reglas #7)."""
    df = pd.DataFrame([
        _oferta("C1", "marketplace.scry.cl", 1000, entrega=4000, url="https://marketplace.scry.cl/v1/c1"),
        _oferta("C1", "marketplace.scry.cl", 1200, entrega=4000, url="https://marketplace.scry.cl/v2/c1"),
        _oferta("C2", "marketplace.scry.cl", 1000, entrega=4000, url="https://marketplace.scry.cl/v2/c2"),
    ])
    r = optimizar_pedido(df)
    # Todo con v2: 2.200 + 4.000. Con v1 y v2: 2.000 + 8.000.
    assert r.total == pytest.approx(6200)
    assert set(r.asignacion['Pedido']) == {"marketplace.scry.cl · v2"}


def test_la_preferencia_decide_dentro_del_pedido():
    """En la tienda hay una española a 1.000 y una inglesa a 1.100: dentro del
    15% gana la inglesa, igual que en el ranking."""
    df = pd.DataFrame([
        _oferta("C1", "a.cl", 1000, idioma="ES"), _oferta("C1", "a.cl", 1100, idioma="EN"),
    ])
    r = optimizar_pedido(df, tolerancia=0.15)
    assert r.asignacion.iloc[0]['Idioma'] == "EN"
    assert r.total == pytest.approx(1100)

    r0 = optimizar_pedido(df, tolerancia=0.0)
    assert r0.asignacion.iloc[0]['Idioma'] == "ES"


def test_el_tope_de_pedidos_acota_y_si_es_infactible_no_inventa():
    df = pd.DataFrame([
        _oferta("C1", "a.cl", 1000, entrega=1000), _oferta("C1", "b.cl", 2500, entrega=1000),
        _oferta("C2", "b.cl", 1000, entrega=1000),
        _oferta("C3", "c.cl", 1000, entrega=1000),
    ])
    # Libre: tres pedidos, 3.000 + 3.000. Juntar C1 en B costaría 1.500 más
    # para ahorrar 1.000 de despacho: no conviene.
    libre = optimizar_pedido(df)
    assert libre.total == pytest.approx(6000)
    assert len(libre.pedidos) - 1 == 3

    # Con tope de dos pedidos se paga la comodidad: 4.500 + 2.000.
    dos = optimizar_pedido(df, max_pedidos=2)
    assert dos.total == pytest.approx(6500)
    assert len(dos.pedidos) - 1 == 2

    uno = optimizar_pedido(df, max_pedidos=1)
    assert not uno.optimo
    assert uno.asignacion.empty
    assert uno.sin_oferta == ["C1", "C2", "C3"]


def test_vacio():
    r = optimizar_pedido(pd.DataFrame())
    assert r.asignacion.empty and r.total == 0
