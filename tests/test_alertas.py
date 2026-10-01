"""Pruebas de las alertas por Telegram (`src.alertas`).

Se prueba la parte pura —qué entra en cada sección y cómo se escribe— con
series armadas a mano, y el envío contra un transporte simulado de httpx: la
suite no toca la red.
"""

import json
from datetime import date, timedelta

import httpx
import numpy as np
import pandas as pd
import pytest

from src.alertas import (
    LARGO_MAXIMO,
    Alertas,
    ConfigTelegram,
    ResumenCorrida,
    armar_alertas,
    enviar_telegram,
    formatear_mensaje,
    leer_config,
)


def _serie(*puntos) -> pd.DataFrame:
    """(fecha, carta, tienda, precio_total, dolar_efectivo, evaluación, url)."""
    return pd.DataFrame([
        {
            'Fecha': f, 'Carta': c, 'Mazo': 'Mazo', 'Tipo': 'carta', 'Tienda': t,
            'Precio_Total_CLP': p, 'Dolar_Efectivo': de, 'Evaluación': ev, 'URL_Oferta': url,
        }
        for f, c, t, p, de, ev, url in puntos
    ])


AYER, HOY = date(2026, 9, 14), date(2026, 9, 15)
CORRIDA = ResumenCorrida("20260915_120000", estado="ok", tiendas_pedidas=11, tiendas_con_datos=11, duracion_min=32.0)


def test_una_carta_que_cruza_a_conveniente_es_una_oportunidad_nueva():
    serie = _serie(
        (AYER, "Dark Deal", "paytowin.cl", 3900, 878, "🔴 Sobreprecio", None),
        (HOY, "Dark Deal", "paytowin.cl", 2600, 592, "🟢 Conveniente", "https://paytowin.cl/x"),
        # Ya era conveniente ayer: no es novedad.
        (AYER, "Fog", "catlotus.cl", 400, 700, "🟢 Conveniente", None),
        (HOY, "Fog", "catlotus.cl", 400, 700, "🟢 Conveniente", None),
    )
    alertas = armar_alertas(serie, pd.DataFrame(), CORRIDA, hoy=HOY)

    assert list(alertas.nuevas_oportunidades['Carta']) == ["Dark Deal"]
    assert alertas.nuevas_oportunidades.iloc[0]['Dolar_Efectivo_Anterior'] == 878
    # La baja del 33% no se repite en "Bajas": ya está como oportunidad.
    assert alertas.bajas.empty
    assert alertas.hay_novedades


def test_una_baja_grande_que_sigue_cara_va_en_bajas():
    serie = _serie(
        (AYER, "Mana Vault", "catlotus.cl", 185400, 1690, "🔴 Sobreprecio", None),
        (HOY, "Mana Vault", "cartasmagicsur.cl", 100730, 916, "🔴 Sobreprecio", None),
    )
    alertas = armar_alertas(serie, pd.DataFrame(), CORRIDA, hoy=HOY)
    assert alertas.nuevas_oportunidades.empty
    assert list(alertas.bajas['Carta']) == ["Mana Vault"]
    assert alertas.bajas.iloc[0]['Variacion_Pct'] == pytest.approx(-0.4567, abs=1e-3)


def test_una_carta_que_vuelve_a_tener_oferta():
    serie = _serie(
        (AYER, "Otra", "catlotus.cl", 100, 800, "🟡 Mercado", None),
        (HOY, "Otra", "catlotus.cl", 100, 800, "🟡 Mercado", None),
        (HOY, "Construct Token", "oasisgames.cl", 425, 1214, "🔴 Sobreprecio", None),
    )
    alertas = armar_alertas(serie, pd.DataFrame(), CORRIDA, hoy=HOY)
    assert list(alertas.vuelven['Carta']) == ["Construct Token"]


def test_sin_dos_snapshots_no_hay_comparacion_pero_si_salud_y_benchmark():
    serie = _serie((HOY, "Fog", "catlotus.cl", 400, 700, "🟢 Conveniente", None))
    salud = pd.DataFrame([
        {'Tienda': 'cardnexus.cl', 'Diagnostico': 'caída', 'Tendencia_Pct': -0.9},
        {'Tienda': 'oasisgames.cl', 'Diagnostico': 'en baja', 'Tendencia_Pct': -0.28},
        {'Tienda': 'catlotus.cl', 'Diagnostico': 'sana', 'Tendencia_Pct': 0.0},
    ])
    corrida = ResumenCorrida("20260915_120000", benchmark_fecha=HOY - timedelta(days=16))
    alertas = armar_alertas(serie, salud, corrida, hoy=HOY)

    assert alertas.nuevas_oportunidades.empty
    assert alertas.tiendas_caidas == ["cardnexus.cl"]
    assert alertas.tiendas_en_baja == {"oasisgames.cl": -0.28}
    assert alertas.dias_benchmark == 16
    assert alertas.hay_novedades


def test_sin_cambios_lo_dice_pero_igual_informa():
    """El día quieto es el caso que motivó la refactorización: antes llegaba
    como una cabecera sola y ahora igual trae la foto del mercado."""
    serie = _serie(
        (AYER, "Fog", "catlotus.cl", 400, 700, "🟢 Conveniente", None),
        (HOY, "Fog", "catlotus.cl", 405, 705, "🟢 Conveniente", None),
    )
    alertas = armar_alertas(serie, pd.DataFrame(), CORRIDA, hoy=HOY)
    mensaje = formatear_mensaje(alertas)

    assert not alertas.hay_novedades
    assert "Sin cambios contra el 14-09" in mensaje
    # Y aun así el mensaje dice cómo está el mercado y qué conviene comprar.
    assert "📊 Hoy 15-09" in mensaje
    assert "🟢 Conveniente 1" in mensaje
    assert "⭐ Mejor dólar efectivo hoy (1)" in mensaje


def test_el_mensaje_lleva_enlaces_y_escapa_html():
    serie = _serie(
        (AYER, "R&D's Secret Lair", "tienda", 3900, 878, "🔴 Sobreprecio", None),
        (HOY, "R&D's Secret Lair", "tienda", 2600, 592, "🟢 Conveniente", "https://t.cl/a?b=1&c=2"),
    )
    mensaje = formatear_mensaje(armar_alertas(serie, pd.DataFrame(), CORRIDA, hoy=HOY))

    assert "<b>🟢 Nuevas oportunidades vs. 14-09 (1)</b>" in mensaje
    assert '<a href="https://t.cl/a?b=1&amp;c=2">R&amp;D&#x27;s Secret Lair</a>' in mensaje
    assert "$2.600 en tienda · DE $592 (antes $878)" in mensaje
    assert "corrida del 15-09" in mensaje and "✅ ok · 11/11 tiendas · 32 min" in mensaje


def test_el_benchmark_viejo_pide_renovar_el_pase():
    corrida = ResumenCorrida("20260915_120000", benchmark_fecha=date(2026, 8, 30))
    alertas = armar_alertas(pd.DataFrame(), pd.DataFrame(), corrida, hoy=HOY)
    mensaje = formatear_mensaje(alertas)
    assert "benchmark de Card Kingdom es del 30-08 (16 días)" in mensaje
    assert "renovar_pase.py" in mensaje


def test_un_benchmark_fresco_no_molesta():
    corrida = ResumenCorrida("20260915_120000", benchmark_fecha=HOY)
    alertas = armar_alertas(pd.DataFrame(), pd.DataFrame(), corrida, hoy=HOY)
    assert "renovar_pase" not in formatear_mensaje(alertas)


def test_las_secciones_largas_se_recortan():
    puntos = []
    for i in range(12):
        puntos.append((AYER, f"Carta {i:02d}", "t", 1000, 900, "🔴 Sobreprecio", None))
        puntos.append((HOY, f"Carta {i:02d}", "t", 600, 540, "🔴 Sobreprecio", None))
    mensaje = formatear_mensaje(armar_alertas(_serie(*puntos), pd.DataFrame(), CORRIDA, hoy=HOY))
    assert "<b>📉 Bajas vs. 14-09 (12)</b>" in mensaje
    assert "… y 4 más" in mensaje


# --- La foto del mercado (va siempre) ---------------------------------------

def test_el_mensaje_cuenta_como_esta_el_mercado_aunque_no_haya_con_que_comparar():
    """Un solo snapshot no da diff, pero sí da estado: cuántas cartas tienen
    oferta, cómo queda el semáforo y cuáles son las mejores de hoy."""
    serie = _serie(
        (HOY, "Fog", "catlotus.cl", 400, 700, "🟢 Conveniente", None),
        (HOY, "Mutilate", "paytowin.cl", 1100, 1111, "🔴 Sobreprecio", None),
        (HOY, "Pontiff of Blight", "catlotus.cl", 500, np.nan, "⚪ Sin Ref.", None),
    )
    mensaje = formatear_mensaje(
        armar_alertas(serie, pd.DataFrame(), CORRIDA, hoy=HOY, cartas_seguidas=117)
    )

    assert "3 de 117 cartas con oferta" in mensaje
    assert "🟢 Conveniente 1 · 🔴 Sobreprecio 1 · ⚪ Sin Ref. 1" in mensaje
    assert "💰 Lote completo $2.000" in mensaje
    # Las dos con referencia: la mediana de 700 y 1.111.
    assert "DE mediano $906" in mensaje
    # Ordenadas por Dólar Efectivo, no por precio: "Fog" cuesta menos que
    # "Mutilate" y además conviene más; la sin referencia queda fuera.
    assert "⭐ Mejor dólar efectivo hoy (2)" in mensaje
    assert mensaje.index("Fog") < mensaje.index("Mutilate")
    assert "Pontiff" not in mensaje.split("⭐")[1]


def test_el_lote_se_compara_contra_el_snapshot_anterior():
    serie = _serie(
        (AYER, "Fog", "catlotus.cl", 1000, 700, "🟢 Conveniente", None),
        (HOY, "Fog", "catlotus.cl", 800, 560, "🟢 Conveniente", None),
    )
    mercado = armar_alertas(serie, pd.DataFrame(), CORRIDA, hoy=HOY).mercado

    assert (mercado.costo_total, mercado.costo_total_anterior) == (800.0, 1000.0)
    assert mercado.fecha_anterior == AYER


def test_las_mejores_distinguen_un_precio_quieto_de_uno_que_bajo():
    """"Mínimo de 16 días" en un precio que nunca se movió no dice nada: hay
    que poder separar "bajó a su mínimo" de "está igual desde siempre"."""
    serie = _serie(
        # Quieta: el mismo precio los tres días.
        (HOY - timedelta(days=2), "Fog", "catlotus.cl", 400, 700, "🟢 Conveniente", None),
        (AYER, "Fog", "catlotus.cl", 400, 700, "🟢 Conveniente", None),
        (HOY, "Fog", "catlotus.cl", 400, 700, "🟢 Conveniente", None),
        # Bajó hoy a su mínimo del período.
        (HOY - timedelta(days=2), "Dark Deal", "paytowin.cl", 1000, 900, "🔴 Sobreprecio", None),
        (AYER, "Dark Deal", "paytowin.cl", 1000, 900, "🔴 Sobreprecio", None),
        (HOY, "Dark Deal", "paytowin.cl", 700, 630, "🟢 Conveniente", None),
    )
    mensaje = formatear_mensaje(armar_alertas(serie, pd.DataFrame(), CORRIDA, hoy=HOY))

    assert "Dark Deal" in mensaje and "mínimo en 3 días" in mensaje
    assert "Fog" in mensaje and "sin cambios en 3 días" in mensaje


# --- Contexto de la corrida -------------------------------------------------

def test_una_segunda_corrida_del_dia_avisa_que_puede_repetirse():
    """La serie es diaria: la corrida de la tarde vuelve a comparar contra ayer
    y repite lo que ya avisó la de la mañana. Decirlo evita leerlo como nuevo."""
    serie = _serie(
        (AYER, "Dark Deal", "paytowin.cl", 3900, 878, "🔴 Sobreprecio", None),
        (HOY, "Dark Deal", "paytowin.cl", 2600, 592, "🟢 Conveniente", None),
    )
    corrida = ResumenCorrida("20260915_200000", estado="ok", anterior_id="20260915_120000")
    mensaje = formatear_mensaje(armar_alertas(serie, pd.DataFrame(), corrida, hoy=HOY))

    assert "Hoy ya hubo otra corrida" in mensaje
    assert "contra el 14-09" in mensaje


def test_la_corrida_anterior_de_otro_dia_no_genera_aviso():
    corrida = ResumenCorrida("20260915_120000", estado="ok", anterior_id="20260914_120000")
    mensaje = formatear_mensaje(armar_alertas(pd.DataFrame(), pd.DataFrame(), corrida, hoy=HOY))

    assert "ya hubo otra corrida" not in mensaje


def test_una_corrida_acotada_lo_declara():
    """1/1 tiendas no es una corrida a la que le faltaron diez, y el resto del
    mensaje se lee distinto sabiéndolo."""
    corrida = ResumenCorrida(
        "20260915_120000", estado="ok", tiendas_pedidas=1, tiendas_con_datos=1,
        modo="seleccion", tasa_usd_clp=980.0,
    )
    mensaje = formatear_mensaje(armar_alertas(pd.DataFrame(), pd.DataFrame(), corrida, hoy=HOY))

    assert "1/1 tiendas (acotada)" in mensaje
    assert "tasa $980" in mensaje
    assert "Corrida acotada:" in mensaje


def test_una_carta_que_se_queda_sin_oferta_se_avisa():
    """Se agotó: si estaba en la lista de compra hay que buscarla en otra parte."""
    serie = _serie(
        (AYER, "Snuff Out", "oasisgames.cl", 156757, 1200, "🔴 Sobreprecio", None),
        (AYER, "Fog", "catlotus.cl", 400, 700, "🟢 Conveniente", None),
        (HOY, "Fog", "catlotus.cl", 400, 700, "🟢 Conveniente", None),
    )
    alertas = armar_alertas(serie, pd.DataFrame(), CORRIDA, hoy=HOY)

    assert list(alertas.sin_oferta['Carta']) == ["Snuff Out"]
    assert alertas.hay_novedades
    mensaje = formatear_mensaje(alertas)
    assert "<b>🚫 Se quedaron sin oferta (1)</b>" in mensaje
    assert "la tenía oasisgames.cl a $156.757" in mensaje


def test_el_mensaje_se_recorta_por_lineas_enteras():
    """Cortar por caracteres partía una etiqueta HTML al medio y Telegram
    rechazaba el mensaje entero con 400."""
    url = "https://unatienda.cl/products/una-carta-con-handle-largo?variant=30987614158934"
    puntos = []
    for i in range(12):
        # Cruzan a conveniente, bajan sin cruzar, y aparecen de la nada: tres
        # secciones llenas, que es cuando un mensaje real se pasa del tope.
        puntos.append((AYER, f"Cruza el umbral {i:02d}", "unatienda.cl", 10000, 900, "🔴 Sobreprecio", url))
        puntos.append((HOY, f"Cruza el umbral {i:02d}", "unatienda.cl", 1000, 90, "🟢 Conveniente", url))
        puntos.append((AYER, f"Baja pero sigue cara {i:02d}", "unatienda.cl", 10000, 2000, "🔴 Sobreprecio", url))
        puntos.append((HOY, f"Baja pero sigue cara {i:02d}", "unatienda.cl", 5000, 1000, "🔴 Sobreprecio", url))
        puntos.append((HOY, f"Aparece de la nada {i:02d}", "unatienda.cl", 3000, 950, "🔴 Sobreprecio", url))
    mensaje = formatear_mensaje(armar_alertas(_serie(*puntos), pd.DataFrame(), CORRIDA, hoy=HOY))

    assert len(mensaje) <= LARGO_MAXIMO
    assert mensaje.endswith("… (mensaje recortado)")
    assert mensaje.count("<b>") == mensaje.count("</b>")
    assert mensaje.count("<a ") == mensaje.count("</a>")


# --- Configuración y envío --------------------------------------------------

def test_leer_config(tmp_path):
    ruta = tmp_path / "telegram.env"
    assert leer_config(ruta) is None

    ruta.write_text("# bot\nbot_token = '123:ABC'\nchat_id=\"42\"\n", encoding="utf-8")
    assert leer_config(ruta) == ConfigTelegram("123:ABC", "42")

    ruta.write_text("bot_token=123:ABC\n", encoding="utf-8")
    assert leer_config(ruta) is None


def test_enviar_telegram_manda_html_al_chat_configurado():
    recibido = {}

    def manejador(request: httpx.Request) -> httpx.Response:
        recibido['url'] = str(request.url)
        recibido['json'] = json.loads(request.content)
        return httpx.Response(200, json={"ok": True})

    enviar_telegram(ConfigTelegram("123:ABC", "42"), "<b>hola</b>", transporte=httpx.MockTransport(manejador))

    assert recibido['url'] == "https://api.telegram.org/bot123:ABC/sendMessage"
    assert recibido['json']['chat_id'] == "42"
    assert recibido['json']['text'] == "<b>hola</b>"
    assert recibido['json']['parse_mode'] == "HTML"


def test_un_rechazo_de_telegram_levanta():
    transporte = httpx.MockTransport(lambda r: httpx.Response(400, json={"ok": False, "description": "chat not found"}))
    with pytest.raises(RuntimeError, match="400"):
        enviar_telegram(ConfigTelegram("123:ABC", "42"), "hola", transporte=transporte)
