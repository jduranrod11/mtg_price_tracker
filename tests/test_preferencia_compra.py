"""Preferencia de compra entre ofertas de la misma carta.

El orden lo puso el usuario: inglés antes que español, y dentro del idioma NM
antes que LP. No es una regla de mercado sino cómo compra él, así que el precio
solo cede dentro de un tope (`TOLERANCIA_PREFERENCIA`).

Los casos con nombres y montos reales salen del snapshot del 2026-08-30, que es
el que se midió para elegir el 15%.
"""

import pandas as pd
import pytest

from src.analytics.dolar_efectivo import (
    ORDEN_PREFERENCIA,
    TOLERANCIA_PREFERENCIA,
    elegir_mejor_oferta,
)


def _ofertas(*filas) -> pd.DataFrame:
    """DataFrame mínimo: (carta, idioma, estado, precio total)."""
    return pd.DataFrame(
        [
            {"Carta": c, "Idioma": i, "Estado": e, "Precio_Total_CLP": float(p)}
            for c, i, e, p in filas
        ]
    )


def _elegida(df, carta: str):
    fila = df[df.Carta == carta].iloc[0]
    return fila.Idioma, fila.Estado, fila.Precio_Total_CLP


def test_a_igual_estado_gana_el_ingles():
    """El caso que motivó todo: mismo estado, se compra la inglesa."""
    df = _ofertas(
        ("Nature's Lore", "ES", "NM", 4600),
        ("Nature's Lore", "EN", "NM", 4620),
    )

    assert _elegida(elegir_mejor_oferta(df), "Nature's Lore") == ("EN", "NM", 4620)


def test_el_idioma_pesa_mas_que_el_estado():
    """Una EN/LP se prefiere a una ES/NM: así lo pidió el usuario."""
    df = _ofertas(
        ("Sol Ring", "ES", "NM", 1000),
        ("Sol Ring", "EN", "LP", 1050),
    )

    assert _elegida(elegir_mejor_oferta(df), "Sol Ring")[:2] == ("EN", "LP")


def test_dentro_del_mismo_idioma_gana_nm_sobre_lp():
    df = _ofertas(
        ("Dark Deal", "EN", "LP", 2600),
        ("Dark Deal", "EN", "NM", 2700),
    )

    assert _elegida(elegir_mejor_oferta(df), "Dark Deal")[:2] == ("EN", "NM")


def test_una_preferida_demasiado_cara_no_gana():
    """`Tribute to the World Tree`: la inglesa cuesta 32% más y no compensa."""
    df = _ofertas(
        ("Tribute to the World Tree", "ES", "NM", 15900),
        ("Tribute to the World Tree", "EN", "NM", 20992),
    )

    elegida = _elegida(elegir_mejor_oferta(df), "Tribute to the World Tree")
    assert elegida == ("ES", "NM", 15900)


def test_la_tolerancia_es_el_limite_exacto():
    """Justo en el tope entra; un peso más y queda afuera."""
    en_el_limite = _ofertas(("X", "ES", "NM", 1000), ("X", "EN", "NM", 1150))
    pasada = _ofertas(("X", "ES", "NM", 1000), ("X", "EN", "NM", 1151))

    assert _elegida(elegir_mejor_oferta(en_el_limite, tolerancia=0.15), "X")[0] == "EN"
    assert _elegida(elegir_mejor_oferta(pasada, tolerancia=0.15), "X")[0] == "ES"


def test_con_tolerancia_cero_manda_el_precio():
    """Es el comportamiento anterior, y sirve para comparar contra él."""
    df = _ofertas(("X", "ES", "NM", 1000), ("X", "EN", "NM", 1001))

    assert _elegida(elegir_mejor_oferta(df, tolerancia=0.0), "X")[0] == "ES"


def test_a_igual_precio_desempata_la_preferencia():
    """Con tolerancia cero el empate igual lo resuelve el ranking, no el orden
    en que vinieron las filas."""
    df = _ofertas(("X", "ES", "NM", 1000), ("X", "EN", "NM", 1000))

    assert _elegida(elegir_mejor_oferta(df, tolerancia=0.0), "X")[0] == "EN"


def test_la_columna_declara_cuando_gano_el_precio():
    """Una elección rara tiene que poder explicarse sin abrir la base."""
    df = _ofertas(
        ("Barata", "ES", "NM", 1000),
        ("Barata", "EN", "NM", 1010),
        ("Cara", "ES", "NM", 15900),
        ("Cara", "EN", "NM", 20992),
    )

    r = elegir_mejor_oferta(df).set_index("Carta")["Preferencia"]
    assert r["Barata"] == "preferida"
    assert r["Cara"] == "más barata"


def test_una_carta_sin_alternativa_es_siempre_la_preferida():
    """Si solo hay una oferta, no se la puede marcar como concesión."""
    df = _ofertas(("Sola", "ES", "LP", 900))

    assert elegir_mejor_oferta(df).iloc[0]["Preferencia"] == "preferida"


def test_el_acabado_no_entra_al_ranking():
    """Decisión explícita: entre foil y normal gana el precio."""
    df = _ofertas(("X", "EN", "NM", 5000), ("X", "EN", "NM", 4000))
    df["Acabado"] = ["Foil", "Normal"]

    assert _elegida(elegir_mejor_oferta(df), "X")[2] == 4000
    assert ("EN", "NM", "Foil") not in ORDEN_PREFERENCIA


@pytest.mark.parametrize("idioma,estado", [("PT", "NM"), ("EN", "MP"), ("", "")])
def test_un_idioma_o_estado_desconocido_cae_al_final(idioma, estado):
    """`parsear_atributos_carta` no reconoce portugués ni italiano (deuda
    conocida): esas filas no pueden ganarle a una EN/NM."""
    df = _ofertas(("X", idioma, estado, 1000), ("X", "EN", "NM", 1100))

    assert _elegida(elegir_mejor_oferta(df, tolerancia=0.15), "X")[:2] == ("EN", "NM")


def test_cada_carta_se_resuelve_por_su_cuenta():
    df = _ofertas(
        ("A", "ES", "NM", 1000), ("A", "EN", "NM", 1050),
        ("B", "ES", "NM", 1000), ("B", "EN", "NM", 5000),
    )

    r = elegir_mejor_oferta(df).set_index("Carta")
    assert r.loc["A", "Idioma"] == "EN"
    assert r.loc["B", "Idioma"] == "ES"


def test_un_dataframe_vacio_no_revienta():
    assert elegir_mejor_oferta(pd.DataFrame()).empty


def test_la_tolerancia_por_defecto_es_la_medida():
    assert TOLERANCIA_PREFERENCIA == 0.15


# --------------------------------------------------------------------------
# Integración con el cálculo completo
# --------------------------------------------------------------------------

def _fila(tienda, precio, idioma="EN", estado="NM", carta="Sol Ring"):
    return {
        "Carta": carta, "Mazo": "Mazo", "Tienda": tienda, "Edicion": "Ed",
        "Acabado": "Normal", "Idioma": idioma, "Estado": estado, "Variantes": "Normal",
        "Precio_CLP": precio, "Comision_Pct": 0.0,
        "Costo_Entrega": 0.0, "Entrega_Gratis_Desde": None,
    }


def test_la_tolerancia_llega_hasta_el_calculo_del_dolar_efectivo():
    """El cableado del slider: si esto se corta, el control deja de hacer nada
    y el síntoma sería que mover la barra no cambia el ranking."""
    from src.analytics.dolar_efectivo import calcular_benchmark_dolar_efectivo

    filas = pd.DataFrame([
        _fila("catlotus.cl", 1000, idioma="ES"),
        _fila("paytowin.cl", 1100, idioma="EN"),
        _fila("cardkingdom.com", 1000),
    ])

    con_pref = calcular_benchmark_dolar_efectivo(filas, tasa_ref=800.0, tolerancia=0.15)
    sin_pref = calcular_benchmark_dolar_efectivo(filas, tasa_ref=800.0, tolerancia=0.0)

    assert con_pref.iloc[0]["Idioma"] == "EN"
    assert sin_pref.iloc[0]["Idioma"] == "ES"
    # Y el Dólar Efectivo se mueve con ella, que es el punto del indicador.
    assert con_pref.iloc[0]["Dolar_Efectivo"] > sin_pref.iloc[0]["Dolar_Efectivo"]
