"""Condiciones comerciales de cada tienda y su efecto en el Dólar Efectivo.

El precio publicado no es lo que sale la carta: hay despacho por pedido y, en el
marketplace, una comisión sobre el precio. Estos casos fijan cómo entran esos
costos en el indicador (prorrateados) y en el carrito (una vez por tienda).
"""
import numpy as np
import pandas as pd
import pytest

from src.analytics.dolar_efectivo import (
    CANASTA_CARTAS,
    calcular_benchmark_dolar_efectivo,
    calcular_precio_total,
    resumen_carrito,
)


def _fila(carta, tienda, precio_clp, envio=0.0, comision=0.0, gratis_desde=None, descuento=0.0):
    return {
        'Descuento_Pct': descuento,
        'Carta': carta,
        'Mazo': 'Mazo Test',
        'Tienda': tienda,
        'Edicion': 'TST',
        'Acabado': 'No Foil',
        'Idioma': 'EN',
        'Estado': 'NM',
        'Variantes': None,
        'Precio_CLP': precio_clp,
        'Costo_Entrega': envio,
        'Entrega_Gratis_Desde': gratis_desde,
        'Comision_Pct': comision,
        'Fecha_Registro': '2026-08-22 12:00:00',
    }


# --- Costo total por carta --------------------------------------------------

def test_el_descuento_se_resta_antes_de_la_comision():
    """oasisgames al 15% por código (2026-09-15): el ranking tiene que verlo.
    La comisión va sobre lo rebajado, que es lo que cobra la tienda."""
    df = calcular_precio_total(pd.DataFrame([_fila('X', 'oasisgames.cl', 10000, descuento=15.0, comision=10.0)]))
    fila = df.iloc[0]
    assert fila['Descuento_CLP'] == pytest.approx(1500.0)
    assert fila['Comision_CLP'] == pytest.approx(850.0)   # 10% de 8.500, no de 10.000
    assert fila['Precio_Total_CLP'] == pytest.approx(9350.0)


def test_el_envio_gratis_se_mide_con_el_precio_ya_rebajado():
    """Con 15% sobre $10.000 la canasta de 6 vale $51.000: no llega a $52.000."""
    df = calcular_precio_total(
        pd.DataFrame([_fila('X', 'oasisgames.cl', 10000, envio=3000, gratis_desde=52000, descuento=15.0)]),
        canasta=6,
    )
    assert df.iloc[0]['Entrega_Prorrateada_CLP'] == pytest.approx(500.0)


def test_sin_la_columna_de_descuento_no_se_rebaja_nada():
    fila = _fila('X', 'tienda.cl', 10000)
    del fila['Descuento_Pct']
    df = calcular_precio_total(pd.DataFrame([fila]))
    assert df.iloc[0]['Descuento_CLP'] == 0.0
    assert df.iloc[0]['Precio_Total_CLP'] == pytest.approx(10000.0)


def test_la_comision_se_suma_sobre_el_precio_publicado():
    """El 5% del marketplace lo paga el comprador y no está en la etiqueta."""
    df = calcular_precio_total(pd.DataFrame([_fila('X', 'marketplace.scry.cl', 10000, comision=5.0)]))
    fila = df.iloc[0]
    assert fila['Comision_CLP'] == pytest.approx(500.0)
    assert fila['Precio_Total_CLP'] == pytest.approx(10500.0)


def test_el_envio_se_reparte_entre_las_cartas_de_la_canasta():
    """Se cobra por pedido: con 6 cartas, $4.000 pesan $666,67 cada una."""
    df = calcular_precio_total(
        pd.DataFrame([_fila('X', 'reino-eldrazi.cl', 1800, envio=4000)]), canasta=6
    )
    assert df.iloc[0]['Entrega_Prorrateada_CLP'] == pytest.approx(4000 / 6)
    assert df.iloc[0]['Precio_Total_CLP'] == pytest.approx(1800 + 4000 / 6)


def test_con_canasta_de_una_carta_el_envio_pesa_entero():
    """El peor caso: comprar la carta sola."""
    df = calcular_precio_total(
        pd.DataFrame([_fila('X', 'reino-eldrazi.cl', 1800, envio=4000)]), canasta=1
    )
    assert df.iloc[0]['Precio_Total_CLP'] == pytest.approx(5800.0)


def test_una_canasta_invalida_no_divide_por_cero():
    df = calcular_precio_total(
        pd.DataFrame([_fila('X', 'tienda.cl', 1000, envio=3000)]), canasta=0
    )
    assert df.iloc[0]['Entrega_Prorrateada_CLP'] == pytest.approx(3000.0)


def test_el_envio_gratis_se_evalua_con_el_valor_estimado_de_la_canasta():
    """6 cartas a $5.000 son $30.000: supera el umbral de $25.000."""
    df = calcular_precio_total(
        pd.DataFrame([_fila('X', 'tienda.cl', 5000, envio=4000, gratis_desde=25000)]), canasta=6
    )
    assert df.iloc[0]['Entrega_Prorrateada_CLP'] == 0.0
    assert df.iloc[0]['Precio_Total_CLP'] == pytest.approx(5000.0)


def test_sin_umbral_declarado_el_envio_se_cobra_siempre():
    """`Entrega_Gratis_Desde` en NULL significa que el beneficio no existe."""
    df = calcular_precio_total(
        pd.DataFrame([_fila('X', 'tienda.cl', 90000, envio=4000, gratis_desde=None)]), canasta=6
    )
    assert df.iloc[0]['Entrega_Prorrateada_CLP'] == pytest.approx(4000 / 6)


def test_una_tienda_sin_condiciones_declaradas_no_cobra_nada_extra():
    df = calcular_precio_total(pd.DataFrame([_fila('X', 'tienda.cl', 2500)]))
    assert df.iloc[0]['Precio_Total_CLP'] == pytest.approx(2500.0)


def test_un_dataframe_sin_las_columnas_de_condiciones_no_revienta():
    """Compatibilidad: las pruebas y vistas viejas arman filas sin esas columnas."""
    fila = _fila('X', 'tienda.cl', 2500)
    for columna in ('Costo_Entrega', 'Entrega_Gratis_Desde', 'Comision_Pct'):
        fila.pop(columna)
    df = calcular_precio_total(pd.DataFrame([fila]))
    assert df.iloc[0]['Precio_Total_CLP'] == pytest.approx(2500.0)


def test_un_dataframe_vacio_devuelve_las_columnas_igual():
    df = calcular_precio_total(pd.DataFrame(columns=['Precio_CLP']))
    assert df.empty
    assert 'Precio_Total_CLP' in df.columns


# --- Efecto sobre el indicador ----------------------------------------------

def test_el_costo_real_decide_cual_es_la_tienda_mas_barata():
    """La razón de ser del cambio: la etiqueta más baja no es la mejor compra.

    reino-eldrazi publica más barato ($1.800 contra $2.100), pero cobra $4.000 de
    despacho: repartido entre 6 cartas queda en $2.467 contra $2.100.
    """
    df = pd.DataFrame([
        _fila('Sol Ring', 'cardkingdom.com', 8000),
        _fila('Sol Ring', 'reino-eldrazi.cl', 1800, envio=4000),
        _fila('Sol Ring', 'oasisgames.cl', 2100),
    ])
    resultado = calcular_benchmark_dolar_efectivo(df, tasa_ref=800, canasta=6)

    assert len(resultado) == 1
    assert resultado.iloc[0]['Tienda'] == 'oasisgames.cl'
    assert resultado.iloc[0]['Precio_Total_CLP'] == pytest.approx(2100.0)


def test_el_dolar_efectivo_se_calcula_sobre_el_costo_real_no_sobre_la_etiqueta():
    """CK a 10 USD (8.000 CLP a tasa 800). Local $8.000 + 5% = $8.400 -> DE 840."""
    df = pd.DataFrame([
        _fila('X', 'cardkingdom.com', 8000),
        _fila('X', 'marketplace.scry.cl', 8000, comision=5.0),
    ])
    resultado = calcular_benchmark_dolar_efectivo(df, tasa_ref=800, canasta=6)
    assert resultado.iloc[0]['Dolar_Efectivo'] == pytest.approx(840.0)
    # Con la etiqueta pelada habría dado 800 justo y otra evaluación.
    assert resultado.iloc[0]['Evaluación'] == "🟡 Mercado"


def test_card_kingdom_no_recibe_costos_porque_es_el_benchmark():
    """Es el valor de mercado de la carta, no una compra que se vaya a hacer.

    Si a CK se le sumara la comisión, el denominador subiría y el Dólar Efectivo
    bajaría en todas las cartas a la vez, moviendo el indicador entero.
    """
    df = pd.DataFrame([
        _fila('X', 'cardkingdom.com', 8000, envio=9999, comision=50.0),
        _fila('X', 'tiendalocal.cl', 8000),
    ])
    resultado = calcular_benchmark_dolar_efectivo(df, tasa_ref=800, canasta=6)
    assert resultado.iloc[0]['CK_USD'] == pytest.approx(10.0)
    assert resultado.iloc[0]['Dolar_Efectivo'] == pytest.approx(800.0)


def test_la_canasta_cambia_el_ganador_sin_tocar_los_datos():
    """Comprando de a una gana la barata sin envío; en volumen gana la otra."""
    df = pd.DataFrame([
        _fila('X', 'cardkingdom.com', 8000),
        _fila('X', 'conenvio.cl', 5000, envio=4000),
        _fila('X', 'sinenvio.cl', 5600),
    ])
    sola = calcular_benchmark_dolar_efectivo(df, tasa_ref=800, canasta=1)
    volumen = calcular_benchmark_dolar_efectivo(df, tasa_ref=800, canasta=10)

    assert sola.iloc[0]['Tienda'] == 'sinenvio.cl'
    assert volumen.iloc[0]['Tienda'] == 'conenvio.cl'


# --- Carrito ----------------------------------------------------------------

def test_el_carrito_cobra_el_envio_una_sola_vez_por_tienda():
    """En un pedido real el despacho no se multiplica por carta."""
    benchmark = calcular_benchmark_dolar_efectivo(
        pd.DataFrame([
            _fila('A', 'cardkingdom.com', 8000),
            _fila('B', 'cardkingdom.com', 8000),
            _fila('A', 'reino-eldrazi.cl', 3000, envio=4000),
            _fila('B', 'reino-eldrazi.cl', 2000, envio=4000),
        ]),
        tasa_ref=800,
    )
    carrito = resumen_carrito(benchmark)

    tienda = carrito[carrito['Tienda'] == 'reino-eldrazi.cl'].iloc[0]
    assert tienda['Cartas'] == 2
    assert tienda['Subtotal_CLP'] == pytest.approx(5000.0)
    assert tienda['Entrega_CLP'] == pytest.approx(4000.0)  # una vez, no dos
    assert tienda['Total_CLP'] == pytest.approx(9000.0)


def test_el_carrito_aplica_el_envio_gratis_con_el_subtotal_real():
    """Acá el umbral se mide contra lo que realmente se lleva, no contra la canasta."""
    benchmark = calcular_benchmark_dolar_efectivo(
        pd.DataFrame([
            _fila('A', 'cardkingdom.com', 8000),
            _fila('A', 'tienda.cl', 30000, envio=4000, gratis_desde=25000),
        ]),
        tasa_ref=800,
    )
    carrito = resumen_carrito(benchmark)
    assert carrito.iloc[0]['Entrega_CLP'] == 0.0


def test_el_carrito_suma_la_comision_al_subtotal():
    benchmark = calcular_benchmark_dolar_efectivo(
        pd.DataFrame([
            _fila('A', 'cardkingdom.com', 8000),
            _fila('A', 'marketplace.scry.cl', 10000, comision=5.0),
        ]),
        tasa_ref=800,
    )
    carrito = resumen_carrito(benchmark)
    assert carrito.iloc[0]['Subtotal_CLP'] == pytest.approx(10500.0)


def test_el_carrito_cierra_con_una_fila_de_total():
    benchmark = calcular_benchmark_dolar_efectivo(
        pd.DataFrame([
            _fila('A', 'cardkingdom.com', 8000),
            _fila('A', 'unatienda.cl', 3000, envio=2000),
            _fila('B', 'cardkingdom.com', 8000),
            _fila('B', 'otratienda.cl', 1000, envio=1000),
        ]),
        tasa_ref=800, canasta=6,
    )
    carrito = resumen_carrito(benchmark)

    total = carrito.iloc[-1]
    assert total['Tienda'] == 'TOTAL'
    assert total['Cartas'] == 2
    assert total['Entrega_CLP'] == pytest.approx(3000.0)
    assert total['Total_CLP'] == pytest.approx(7000.0)


def test_el_carrito_vacio_no_revienta():
    carrito = resumen_carrito(pd.DataFrame())
    assert carrito.empty
    assert list(carrito.columns) == ['Tienda', 'Cartas', 'Subtotal_CLP', 'Entrega_CLP', 'Total_CLP']
