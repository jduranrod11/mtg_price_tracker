"""Pruebas del tablero de avance (`src/progreso.py`).

El formato de las líneas es contrato entre `BaseExtractor._procesar_tienda` y
el dashboard: acá se fija con líneas copiadas tal cual del log real.
"""

from src.progreso import (
    BUSCANDO,
    EN_ESPERA,
    TERMINADA,
    analizar_log,
    marcar_pendientes,
)

# Líneas reales de una corrida (`ultima_ejecucion.log`).
BUSCANDO_1 = "2026-08-21 20:23:55 | INFO | src.extractors.base | [catlotus.cl] Buscando (1/126): 'Akroma's Memorial'"
BUSCANDO_2 = "2026-08-21 20:23:57 | INFO | src.extractors.base | [catlotus.cl] Buscando (2/126): 'All Is Dust'"
ENCONTRADAS = "2026-08-21 20:23:57 | INFO | src.extractors.base | [catlotus.cl] Encontradas 3 ofertas de 'All Is Dust'"
TERMINADA_LOG = (
    "2026-08-21 20:29:00 | INFO | src.extractors.base | [catlotus.cl] Tienda terminada: "
    "42/126 cartas con stock, 118 ofertas en total."
)
BLOQUEO = (
    "2026-08-21 20:29:52 | WARNING | src.extractors.base | Bloqueo HTTP 429 en "
    "https://gamequest.cl/search?q=Patchwork%20Banner&page=1. Reintentando en 1s..."
)


def test_una_tienda_en_curso_reporta_su_avance():
    corrida = analizar_log([BUSCANDO_1, BUSCANDO_2])

    tienda = corrida.tiendas["catlotus.cl"]
    assert tienda.estado == BUSCANDO
    assert (tienda.buscadas, tienda.total) == (2, 126)
    assert tienda.ultima_carta == "All Is Dust"


def test_el_avance_cuenta_lo_resuelto_y_no_lo_que_esta_en_curso():
    """La línea se emite ANTES de consultar la carta: contar `i/total` mostraría
    avance por una carta que todavía no se buscó."""
    corrida = analizar_log([BUSCANDO_1])

    assert corrida.tiendas["catlotus.cl"].fraccion == 0.0


def test_se_acumulan_las_cartas_con_stock_y_las_ofertas():
    corrida = analizar_log([BUSCANDO_1, BUSCANDO_2, ENCONTRADAS, ENCONTRADAS])

    tienda = corrida.tiendas["catlotus.cl"]
    assert tienda.cartas_con_stock == 2
    assert tienda.ofertas == 6


def test_la_linea_de_cierre_fija_los_totales_de_la_tienda():
    corrida = analizar_log([BUSCANDO_1, ENCONTRADAS, TERMINADA_LOG])

    tienda = corrida.tiendas["catlotus.cl"]
    assert tienda.estado == TERMINADA
    assert tienda.fraccion == 1.0
    # Gana el total del cierre, no la cuenta parcial que se venía acumulando.
    assert (tienda.cartas_con_stock, tienda.ofertas) == (42, 118)


def test_una_tienda_terminada_no_retrocede_con_lineas_posteriores():
    """Las tiendas corren en paralelo y el log queda intercalado: una línea
    vieja no debe reabrir una tienda ya cerrada."""
    corrida = analizar_log([TERMINADA_LOG, BUSCANDO_1, ENCONTRADAS])

    tienda = corrida.tiendas["catlotus.cl"]
    assert tienda.estado == TERMINADA
    assert tienda.cartas_con_stock == 42


def test_los_bloqueos_se_asocian_a_la_tienda_por_dominio():
    """El 429 llega con la URL, no con el nombre corto de la tienda."""
    linea_gamequest = BUSCANDO_1.replace("catlotus.cl", "gamequest.cl")
    corrida = analizar_log([linea_gamequest, BLOQUEO, BLOQUEO])

    assert corrida.tiendas["gamequest.cl"].bloqueos == 2


def test_un_bloqueo_de_una_tienda_desconocida_no_revienta():
    corrida = analizar_log([BLOQUEO])

    assert corrida.tiendas == {}


def test_varias_tiendas_se_cuentan_por_separado():
    corrida = analizar_log(
        [BUSCANDO_1, ENCONTRADAS, BUSCANDO_1.replace("catlotus.cl", "paytowin.cl")]
    )

    assert set(corrida.tiendas) == {"catlotus.cl", "paytowin.cl"}
    assert corrida.tiendas["paytowin.cl"].cartas_con_stock == 0
    assert corrida.cartas_con_stock == 1


def test_las_terminadas_van_al_final_y_lo_que_avanza_arriba():
    corrida = analizar_log(
        [
            TERMINADA_LOG,
            BUSCANDO_1.replace("catlotus.cl", "paytowin.cl").replace("(1/126)", "(90/126)"),
            BUSCANDO_1.replace("catlotus.cl", "gamequest.cl").replace("(1/126)", "(10/126)"),
        ]
    )

    assert [t.nombre for t in corrida.ordenadas] == [
        "paytowin.cl",
        "gamequest.cl",
        "catlotus.cl",
    ]


def test_las_tiendas_sin_lineas_quedan_en_espera():
    """Cada tienda aparece en el log recién con su primera petición: sin esto
    el tablero las iría agregando de a una y saltaría en pantalla."""
    corrida = marcar_pendientes(analizar_log([BUSCANDO_1]), ["catlotus.cl", "paytowin.cl"])

    assert corrida.tiendas["paytowin.cl"].estado == EN_ESPERA
    assert corrida.tiendas["paytowin.cl"].fraccion == 0.0
    assert corrida.tiendas["catlotus.cl"].estado == BUSCANDO


def test_un_log_vacio_o_con_ruido_no_revienta():
    assert analizar_log([]).tiendas == {}
    assert analizar_log(["", "una línea cualquiera", "[incompleta"]).tiendas == {}


def test_un_log_viejo_sin_las_lineas_nuevas_igual_da_avance():
    """Compatibilidad con corridas anteriores a las líneas de conteo: se
    muestra el progreso y los contadores quedan en cero, sin fallar."""
    corrida = analizar_log([BUSCANDO_1, BUSCANDO_2])

    tienda = corrida.tiendas["catlotus.cl"]
    assert tienda.buscadas == 2
    assert tienda.cartas_con_stock == 0


# --- Regresión: el productor de las líneas, no solo su formato ---------------
#
# El formato ya estaba bien fijado, pero Card Kingdom nunca lo emitía: su
# `extraer_precios_batch` no pasa por el template method de la base, así que su
# tarjeta se quedaba en "Conectando…" toda la corrida aunque terminara en un
# segundo. Estas pruebas cierran el lazo productor → tablero.


def _lineas(caplog) -> list:
    return [r.getMessage() for r in caplog.records]


def test_los_helpers_de_la_base_emiten_lo_que_el_tablero_entiende(caplog):
    from src.extractors.base import BaseExtractor

    with caplog.at_level("INFO"):
        BaseExtractor._log_buscando("catlotus.cl", 1, 2, "All Is Dust")
        BaseExtractor._log_encontradas("catlotus.cl", 3, "All Is Dust")
        BaseExtractor._log_tienda_terminada("catlotus.cl", 1, 2, 3)

    corrida = analizar_log(_lineas(caplog))
    tienda = corrida.tiendas["catlotus.cl"]
    assert tienda.estado == TERMINADA
    assert (tienda.cartas_con_stock, tienda.ofertas) == (1, 3)


def test_el_nombre_del_tablero_coincide_con_dim_tiendas():
    """El dashboard dibuja las tarjetas con `dim_tiendas.nombre`: si el extractor
    nombra distinto, el log crea una segunda tarjeta y la original nunca avanza."""
    from src.extractors.base import BaseExtractor

    assert BaseExtractor._nombre_tablero("https://www.cardkingdom.com") == "cardkingdom.com"
    assert BaseExtractor._nombre_tablero("https://catlotus.cl/") == "catlotus.cl"


def test_card_kingdom_reporta_avance_al_tablero(caplog):
    import asyncio

    from src.extractors.cardkingdom import CardKingdomExtractor

    extractor = CardKingdomExtractor(delay_entre_peticiones=0, tasa_usd_clp=800.0)
    # Índice armado a mano: la prueba no baja el pricelist ni toca la red.
    extractor._indexar_datos(
        {
            "data": [
                {
                    "name": "Sol Ring",
                    "edition": "Commander 2021",
                    "is_foil": "false",
                    "url": "mtg/commander-2021/sol-ring",
                    "condition_values": {"nm_price": "2.99", "nm_qty": "12"},
                }
            ]
        }
    )

    with caplog.at_level("INFO"):
        asyncio.run(
            extractor.extraer_precios_batch(
                ["https://www.cardkingdom.com"], ["Sol Ring", "Llanowar Elves"]
            )
        )

    corrida = analizar_log(_lineas(caplog))
    tienda = corrida.tiendas["cardkingdom.com"]
    assert tienda.estado == TERMINADA
    assert tienda.fraccion == 1.0
    # Dos cartas buscadas, una con oferta: la que no está en el índice no cuenta.
    assert (tienda.cartas_con_stock, tienda.total) == (1, 2)


def test_la_ultima_carta_conserva_sus_apostrofos():
    """Regresión con la línea real: la carta se leía "s Memorial"."""
    corrida = analizar_log([BUSCANDO_1])
    assert corrida.tiendas["catlotus.cl"].ultima_carta == "Akroma's Memorial"
