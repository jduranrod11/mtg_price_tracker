"""Las alertas y el bot dibujados como imagen (`src.imagenes_telegram`).

Se prueba que el dibujo sale (un PNG del ancho esperado) en los casos borde
—sin datos, sin imágenes de cartas, nombres largos, muchas filas— y las piezas
de texto que llevan una decisión. Cómo se ve se revisa a ojo: no hay prueba
que diga si una imagen se entiende. Sin red: la descarga va contra un
transporte simulado.
"""
import io
from datetime import date

import httpx
import numpy as np
import pandas as pd
from PIL import Image

from src.alertas import Alertas, ResumenCorrida, armar_alertas
from src.busqueda import CartaResuelta, ResultadoBusqueda
from src.imagenes_telegram import (
    ANCHO,
    ESCALA,
    MAXIMO_CAMBIOS,
    _Lienzo,
    _fuente,
    _pie_corrida,
    bajar_imagen,
    dibujar_busqueda,
    dibujar_corrida,
    impresion_corta,
    separar_ofertas,
)

AYER, HOY = date(2026, 9, 14), date(2026, 9, 15)
CORRIDA = ResumenCorrida(
    "20260915_120000", estado="ok", tiendas_pedidas=11, tiendas_con_datos=11, duracion_min=32.0,
    benchmark_fecha=date(2026, 9, 1), tasa_usd_clp=950.0,
)


def _serie(*puntos) -> pd.DataFrame:
    """(fecha, carta, tienda, precio_total, dolar_efectivo, evaluación)."""
    return pd.DataFrame([
        {
            'Fecha': f, 'Carta': c, 'Mazo': 'Mazo', 'Tipo': 'carta', 'Tienda': t, 'Edicion': 'WOE',
            'Idioma': 'Inglés', 'Estado': 'NM', 'Acabado': 'Normal', 'Precio_Total_CLP': p,
            'Dolar_Efectivo': de, 'Evaluación': ev, 'URL_Oferta': None,
        }
        for f, c, t, p, de, ev in puntos
    ])


def _png(datos: bytes) -> Image.Image:
    imagen = Image.open(io.BytesIO(datos))
    assert imagen.format == "PNG"
    assert imagen.width == ANCHO * ESCALA
    return imagen


def test_la_corrida_se_dibuja_aunque_no_haya_datos():
    _png(dibujar_corrida(Alertas(corrida=CORRIDA)))


def test_la_corrida_se_dibuja_con_y_sin_imagenes_de_cartas():
    serie = _serie(
        (AYER, "Dark Deal", "paytowin.cl", 3900, 878, "🔴 Sobreprecio"),
        (HOY, "Dark Deal", "paytowin.cl", 2600, 592, "🟢 Conveniente"),
        (HOY, "Pontiff of Blight", "catlotus.cl", 500, np.nan, "⚪ Sin Ref."),
        (HOY, "Asmoranomardicadaistinaculdacar, the Name Nobody Can Remember", "catlotus.cl", 900, 1500,
         "🔴 Sobreprecio"),
    )
    alertas = armar_alertas(serie, pd.DataFrame(), CORRIDA, hoy=HOY, cartas_seguidas=3)
    sin_imagenes = _png(dibujar_corrida(alertas))
    carta = Image.new("RGB", (488, 680), "#335577")
    con_imagenes = _png(dibujar_corrida(alertas, {"Dark Deal": carta}))
    assert con_imagenes.height == sin_imagenes.height


def test_los_cambios_tienen_tope_de_filas():
    """Un día con muchas bajas no puede convertir la imagen en una lista eterna."""
    puntos = []
    for i in range(MAXIMO_CAMBIOS + 4):
        puntos += [
            (AYER, f"Carta {i}", "catlotus.cl", 2000, 2000, "🔴 Sobreprecio"),
            (HOY, f"Carta {i}", "catlotus.cl", 1000, 1000, "🔴 Sobreprecio"),
        ]
    muchas = armar_alertas(_serie(*puntos), pd.DataFrame(), CORRIDA, hoy=HOY)
    pocas = armar_alertas(_serie(*puntos[: 2 * MAXIMO_CAMBIOS]), pd.DataFrame(), CORRIDA, hoy=HOY)
    # Las mismas filas visibles, más la línea de "… y N cambios más".
    alto_extra = _png(dibujar_corrida(muchas)).height - _png(dibujar_corrida(pocas)).height
    assert 0 < alto_extra < 40 * ESCALA


def test_el_pie_no_confunde_el_guion_de_una_tienda_con_un_signo():
    """'reino-eldrazi.cl' salía como 'reino−eldrazi.cl' al formatear el porcentaje."""
    alertas = Alertas(corrida=CORRIDA, tiendas_en_baja={"reino-eldrazi.cl": -0.28, "paytowin.cl": 0.05})
    [_, en_baja] = _pie_corrida(alertas)
    assert "reino-eldrazi.cl −28%" in en_baja
    assert "paytowin.cl +5%" in en_baja


def test_un_nombre_que_no_cabe_se_corta_con_puntos_suspensivos():
    lienzo = _Lienzo()
    fuente = _fuente("semi", 15)
    largo = "Asmoranomardicadaistinaculdacar, the Name Nobody Can Remember"
    corto = lienzo.recortar(largo, fuente, 150)
    assert corto.endswith("…") and lienzo.ancho(corto, fuente) <= 150
    assert lienzo.recortar("Fog", fuente, 150) == "Fog"


def test_impresion_corta():
    fila = {"Edicion": "SLD", "Idioma": "Español", "Estado": "LP", "Acabado": "Foil"}
    assert impresion_corta(fila) == "SLD ES/LP Foil"
    assert impresion_corta({**fila, "Edicion": None, "Acabado": "Normal"}) == "ES/LP"


# --- La carta buscada ------------------------------------------------------------

def _oferta(tienda, precio, estado="NM", acabado="Normal", elegible=True, motivo=""):
    return {
        "Tienda": tienda, "Edicion": "PCY", "Idioma": "Inglés", "Estado": estado, "Acabado": acabado,
        "Precio_CLP": precio, "Precio_Total_CLP": precio, "Dolar_Efectivo": precio / 90,
        "Evaluación": "🟢 Conveniente", "Comparabilidad": "exacta", "URL_Oferta": None,
        "Elegible": elegible, "Motivo_Descarte": motivo,
    }


def test_las_referencias_de_card_kingdom_van_normal_y_nm_primero():
    ofertas = pd.DataFrame([
        _oferta("cardkingdom.com", 90_000, "LP", "Foil"),
        _oferta("cardkingdom.com", 70_000, "LP"),
        _oferta("cardkingdom.com", 99_000, "NM", "Foil"),
        _oferta("cardkingdom.com", 80_000, "NM"),
    ])
    resultado = ResultadoBusqueda(CartaResuelta("Rhystic Study"), ofertas, None, 800.0)
    ck = separar_ofertas(resultado)["ck"]
    assert list(zip(ck["Acabado"], ck["Estado"])) == [
        ("Normal", "NM"), ("Normal", "LP"), ("Foil", "NM"), ("Foil", "LP"),
    ]


def test_la_busqueda_se_dibuja_sin_ofertas_y_sin_imagen():
    resultado = ResultadoBusqueda(CartaResuelta("Fog"), pd.DataFrame(), None, 800.0)
    _png(dibujar_busqueda(resultado))


def test_la_busqueda_se_dibuja_con_ofertas_avisos_y_nombre_largo():
    ofertas = pd.DataFrame([
        _oferta("catlotus.cl", 66_000),
        _oferta("paytowin.cl", 70_000, "LP"),
        _oferta("magic4ever.cl", 50_000, elegible=False, motivo="impresión sin confirmar"),
        _oferta("cardkingdom.com", 72_000),
    ])
    mejor = pd.Series(_oferta("catlotus.cl", 66_000))
    resultado = ResultadoBusqueda(
        CartaResuelta("Asmoranomardicadaistinaculdacar, the Name Nobody Can Remember Twice Over"),
        ofertas, mejor, 800.0, date(2026, 9, 30), errores=["cardkingdom.com: sin pricelist"],
    )
    carta = Image.new("RGB", (488, 680), "#335577")
    _png(dibujar_busqueda(resultado, carta, pedido_hace_min=210))


# --- Bajar la imagen --------------------------------------------------------------

def test_bajar_imagen_devuelve_none_si_scryfall_no_la_tiene():
    transporte = httpx.MockTransport(lambda r: httpx.Response(404))
    assert bajar_imagen("https://cards.scryfall.io/x.jpg", transporte=transporte) is None


def test_bajar_imagen_sigue_la_redireccion_de_scryfall():
    """`/cards/{set}/{n}?format=image` responde con una redirección al CDN."""
    salida = io.BytesIO()
    Image.new("RGB", (10, 14), "red").save(salida, format="JPEG")

    def manejador(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.scryfall.com":
            return httpx.Response(302, headers={"Location": "https://cards.scryfall.io/n.jpg"})
        return httpx.Response(200, content=salida.getvalue())

    imagen = bajar_imagen("https://api.scryfall.com/cards/sld/2165?format=image",
                          transporte=httpx.MockTransport(manejador))
    assert imagen is not None and imagen.size == (10, 14)
