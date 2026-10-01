"""El marketplace no es una tienda: cada vendedor es un pedido aparte.

marketplace.scry.cl agrega decenas de vendedores chilenos bajo un dominio, y
`fact_precios` los carga todos contra la misma fila de `dim_tiendas` porque no
hay dónde guardar el vendedor. Para el Dólar Efectivo eso está bien (el mejor
precio del marketplace es el mejor precio al que se consigue la carta ahí), pero
para **totalizar un pedido** es falso: comprarle a dos vendedores del mismo
sitio son dos transacciones, con dos despachos y dos coordinaciones.

Medido el 2026-08-30: 54 de las 76 cartas ganadoras salían del marketplace,
repartidas entre 27 vendedores, 16 de los cuales vendían UNA carta. El carrito
las mostraba como un pedido con un despacho.
"""

import pandas as pd
import pytest

from src.analytics.dolar_efectivo import (
    CANASTA_MARKETPLACE,
    calcular_precio_total,
    resumen_carrito,
    unidad_de_pedido,
    vendedor_de_url,
)

MP = "marketplace.scry.cl"


def _fila(tienda, precio, url=None, carta="Sol Ring", entrega=0.0, gratis=None, comision=0.0):
    return {
        "Carta": carta, "Tienda": tienda, "Precio_CLP": float(precio),
        "URL_Oferta": url, "Comision_Pct": comision,
        "Costo_Entrega": entrega, "Entrega_Gratis_Desde": gratis,
    }


# --- El vendedor sale de la URL -------------------------------------------

@pytest.mark.parametrize("url,esperado", [
    # URLs reales del reporte del 2026-08-30.
    ("https://marketplace.scry.cl/tienda-coton/shamanic-revelation-frf-138-en-nm", "tienda-coton"),
    ("https://marketplace.scry.cl/junkyard-cards/undying-malice-fdn-528-en-nm", "junkyard-cards"),
    ("https://www.marketplace.scry.cl/zanahoria/firdoch-core-ecl-255-en-nm", "zanahoria"),
])
def test_el_vendedor_se_recupera_de_la_url(url, esperado):
    assert vendedor_de_url(url) == esperado


@pytest.mark.parametrize("url", [
    None, "", 123,
    "https://www.paytowin.cl/products/feign-death",   # otra tienda
    "https://marketplace.scry.cl/",                    # sin vendedor
])
def test_una_url_que_no_es_del_marketplace_no_da_vendedor(url):
    assert vendedor_de_url(url) is None


# --- La unidad de pedido ---------------------------------------------------

def test_dos_vendedores_del_marketplace_son_dos_pedidos():
    df = pd.DataFrame([
        _fila(MP, 100, f"https://{MP}/zanahoria/a"),
        _fila(MP, 200, f"https://{MP}/grafitos/b"),
    ])

    assert unidad_de_pedido(df).nunique() == 2


def test_una_tienda_normal_sigue_siendo_un_solo_pedido():
    df = pd.DataFrame([
        _fila("paytowin.cl", 100, "https://www.paytowin.cl/products/a"),
        _fila("paytowin.cl", 200, "https://www.paytowin.cl/products/b"),
    ])

    assert list(unidad_de_pedido(df).unique()) == ["paytowin.cl"]


def test_sin_vendedor_identificable_se_cae_a_la_tienda():
    """Si el marketplace cambia el formato de sus enlaces, se vuelve al
    comportamiento viejo para esa fila en vez de inventar un pedido."""
    df = pd.DataFrame([_fila(MP, 100, f"https://{MP}/")])

    assert list(unidad_de_pedido(df)) == [MP]


def test_sin_columna_de_url_no_revienta():
    df = pd.DataFrame([{"Carta": "X", "Tienda": MP, "Precio_CLP": 100.0}])

    assert list(unidad_de_pedido(df)) == [MP]


# --- El carrito ------------------------------------------------------------

def test_el_carrito_cobra_un_despacho_por_vendedor():
    """El corazón del arreglo: dos vendedores, dos despachos."""
    df = pd.DataFrame([
        _fila(MP, 1000, f"https://{MP}/zanahoria/a", entrega=3000),
        _fila(MP, 1000, f"https://{MP}/grafitos/b", carta="Otra", entrega=3000),
    ])

    carrito = resumen_carrito(calcular_precio_total(df))
    total = carrito[carrito.Tienda == "TOTAL"].iloc[0]

    assert total.Entrega_CLP == 6000.0   # antes daba 3000
    assert len(carrito) == 3             # dos pedidos + TOTAL


def test_el_carrito_nombra_al_vendedor_para_que_se_pueda_coordinar():
    df = pd.DataFrame([_fila(MP, 1000, f"https://{MP}/zanahoria/a")])

    carrito = resumen_carrito(calcular_precio_total(df))

    assert f"{MP} · zanahoria" in set(carrito.Tienda)


def test_el_envio_gratis_se_mide_contra_el_subtotal_de_cada_vendedor():
    """Juntar los subtotales de vendedores distintos regalaba envíos gratis que
    nadie iba a dar: son pedidos separados."""
    df = pd.DataFrame([
        _fila(MP, 6000, f"https://{MP}/zanahoria/a", entrega=3000, gratis=10000),
        _fila(MP, 6000, f"https://{MP}/grafitos/b", carta="Otra", entrega=3000, gratis=10000),
    ])

    carrito = resumen_carrito(calcular_precio_total(df))
    total = carrito[carrito.Tienda == "TOTAL"].iloc[0]

    # Ninguno de los dos llega solo a $10.000, así que ambos pagan.
    assert total.Entrega_CLP == 6000.0


def test_una_tienda_normal_conserva_su_pedido_unico():
    """No se rompe lo que ya funcionaba: reino-eldrazi paga un solo despacho."""
    df = pd.DataFrame([
        _fila("reino-eldrazi.cl", 1000, "https://reino-eldrazi.cl/products/a", entrega=4000),
        _fila("reino-eldrazi.cl", 1000, "https://reino-eldrazi.cl/products/b",
              carta="Otra", entrega=4000),
    ])

    carrito = resumen_carrito(calcular_precio_total(df))
    total = carrito[carrito.Tienda == "TOTAL"].iloc[0]

    assert total.Entrega_CLP == 4000.0


# --- El prorrateo al comparar cartas sueltas -------------------------------

def test_al_marketplace_no_se_le_reparte_el_despacho_entre_seis_cartas():
    """A un vendedor suelto no se le compran seis cartas: la canasta general no
    aplica. Con la canasta del marketplace el despacho pesa entero."""
    df = pd.DataFrame([
        _fila(MP, 1000, f"https://{MP}/zanahoria/a", entrega=3000),
        _fila("paytowin.cl", 1000, "https://www.paytowin.cl/products/a",
              carta="Otra", entrega=3000),
    ])

    r = calcular_precio_total(df, canasta=6).set_index("Tienda")

    assert r.loc[MP, "Entrega_Prorrateada_CLP"] == 3000 / CANASTA_MARKETPLACE
    assert r.loc["paytowin.cl", "Entrega_Prorrateada_CLP"] == 3000 / 6


def test_la_canasta_del_marketplace_es_configurable():
    df = pd.DataFrame([_fila(MP, 1000, f"https://{MP}/zanahoria/a", entrega=3000)])

    r = calcular_precio_total(df, canasta=6, canasta_marketplace=2)

    assert r.iloc[0]["Entrega_Prorrateada_CLP"] == 1500.0
