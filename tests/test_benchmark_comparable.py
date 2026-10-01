"""Pruebas del emparejamiento del benchmark: contra qué impresión de Card
Kingdom se compara cada carta local.

Antes se tomaba la impresión más barata de la carta, cualquiera fuera, y eso
metía un sesgo con dirección conocida: una copia LP vale menos que el NM contra
el que se la medía, así que su Dólar Efectivo salía artificialmente bajo y la
carta aparecía como oportunidad **por estar gastada**. Con una foil pasaba lo
contrario y quedaba castigada.
"""

import pandas as pd
import pytest

from src.analytics.dolar_efectivo import calcular_benchmark_dolar_efectivo

TASA = 800.0


def _fila(tienda, precio, acabado="Normal", estado="NM", idioma="EN", carta="Sol Ring"):
    return {
        'Carta': carta,
        'Mazo': 'Mazo',
        'Tienda': tienda,
        'Edicion': 'Ed',
        'Acabado': acabado,
        'Idioma': idioma,
        'Estado': estado,
        'Variantes': 'Normal',
        'Precio_CLP': precio,
        'Comision_Pct': 0.0,
        'Costo_Entrega': 0.0,
        'Entrega_Gratis_Desde': None,
    }


def _benchmark(*filas):
    return calcular_benchmark_dolar_efectivo(pd.DataFrame(list(filas)), tasa_ref=TASA)


def test_una_copia_lp_se_compara_contra_el_precio_lp_de_ck():
    """El caso que motivó el cambio.

    La copia local está LP y vale $8.000. Card Kingdom cotiza esa carta a $10.000
    en NM y $8.000 en LP. Comparándola contra el NM parecía una ganga (el
    indicador daba 640); contra su propio estado, está exactamente a precio.
    """
    df = _benchmark(
        _fila('tienda.cl', 8000, estado='LP'),
        _fila('cardkingdom.com', 10000, estado='NM'),
        _fila('cardkingdom.com', 8000, estado='LP'),
    )

    fila = df.iloc[0]
    assert fila['Precio_CK_CLP'] == 8000
    assert fila['Dolar_Efectivo'] == pytest.approx(800.0)
    assert fila['Comparabilidad'] == 'exacta'


def test_una_foil_no_se_compara_contra_la_impresion_normal_barata():
    """El sesgo en la otra dirección: una foil medida contra un no-foil de $250
    daba un Dólar Efectivo disparatado y la carta aparecía como sobreprecio."""
    df = _benchmark(
        _fila('tienda.cl', 20000, acabado='Foil'),
        _fila('cardkingdom.com', 250, acabado='Normal'),
        _fila('cardkingdom.com', 25000, acabado='Foil'),
    )

    fila = df.iloc[0]
    assert fila['Precio_CK_CLP'] == 25000
    assert fila['Dolar_Efectivo'] == pytest.approx(640.0)
    assert fila['Comparabilidad'] == 'exacta'


def test_dentro_de_la_impresion_equivalente_gana_la_mas_barata_de_ck():
    """El benchmark sigue siendo el mínimo: lo que cambió es sobre qué conjunto.
    La edición no se empareja (deuda conocida), así que compiten todas."""
    df = _benchmark(
        _fila('tienda.cl', 5000),
        _fila('cardkingdom.com', 9000),
        _fila('cardkingdom.com', 6000),
        _fila('cardkingdom.com', 3000, acabado='Foil'),  # otra impresión: no aplica
    )

    assert df.iloc[0]['Precio_CK_CLP'] == 6000


def test_sin_impresion_equivalente_se_usa_el_respaldo_y_queda_declarado():
    """Perder la referencia dejaría la carta en "⚪ Sin Ref." y fuera del ranking:
    es peor que una comparación aproximada y anunciada."""
    df = _benchmark(
        _fila('tienda.cl', 20000, acabado='Foil'),
        _fila('cardkingdom.com', 12000, acabado='Normal'),
    )

    fila = df.iloc[0]
    assert fila['Precio_CK_CLP'] == 12000
    assert fila['Comparabilidad'] == 'sin impresión equivalente'
    assert fila['Evaluación'] != "⚪ Sin Ref."


def test_una_carta_en_espanol_se_compara_cruzada_y_se_avisa():
    """El pricelist de Card Kingdom es solo en inglés: el idioma no se puede
    emparejar nunca, así que la comparación se conserva pero se declara."""
    df = _benchmark(
        _fila('tienda.cl', 8000, idioma='ES'),
        _fila('cardkingdom.com', 10000, idioma='EN'),
    )

    assert df.iloc[0]['Comparabilidad'] == 'idioma distinto'


def test_las_salvedades_se_acumulan():
    """Una foil en español sin foil en el benchmark arrastra los dos sesgos."""
    df = _benchmark(
        _fila('tienda.cl', 8000, acabado='Foil', idioma='ES'),
        _fila('cardkingdom.com', 10000, acabado='Normal', idioma='EN'),
    )

    assert df.iloc[0]['Comparabilidad'] == 'sin impresión equivalente + idioma distinto'


def test_sin_benchmark_la_carta_queda_sin_referencia():
    """Sin Card Kingdom no hay con qué comparar, y eso tiene que decirse: el
    indicador no puede inventarse un denominador."""
    df = _benchmark(_fila('tienda.cl', 8000))

    fila = df.iloc[0]
    assert pd.isna(fila['Precio_CK_CLP'])
    assert fila['Evaluación'] == "⚪ Sin Ref."
    assert fila['Comparabilidad'] == 'sin benchmark'


def test_el_ganador_local_sigue_siendo_el_mas_barato():
    """Lo que cambió es el benchmark, no la elección de la oferta local: el
    ranking sigue apuntando a la copia que realmente vas a comprar."""
    df = _benchmark(
        _fila('cara.cl', 9000),
        _fila('barata.cl', 5000),
        _fila('cardkingdom.com', 10000),
    )

    assert df.iloc[0]['Tienda'] == 'barata.cl'
