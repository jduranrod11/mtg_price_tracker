"""Elegir la versión de una carta en *Buscar carta* (Fase 2 del feedback de los amigos, 2026-12-07).

Un amigo buscó una carta y le salió la de Universes Beyond. La versión se elige después de
buscar y solo cambia cómo se clasifica cada oferta: cualquiera, solo Universes Within (no UB),
solo Universes Beyond, o una impresión en particular. Los datos son reales: las impresiones de
Scryfall (`include_extras`) y las ofertas que trajeron las tiendas ese día.
"""

import json
from pathlib import Path

import pytest

from src import busqueda as b
from src.utils.parsers import parsear_atributos_carta

FIXTURES = Path(__file__).parent / "fixtures" / "versiones"
IMPRESIONES = json.loads((FIXTURES / "impresiones_scryfall.json").read_text(encoding="utf-8"))["data"]
OFERTAS = json.loads((FIXTURES / "ofertas_tiendas.json").read_text(encoding="utf-8"))


def _carta(nombre: str) -> b.CartaResuelta:
    return b.CartaResuelta(nombre=nombre, versiones=b.versiones_de(nombre, [i for i in IMPRESIONES if i["name"] == nombre]))


def _motivos(nombre: str, version: str) -> dict:
    """{(tienda, título): motivo} de las ofertas reales, con la versión elegida."""
    carta = b.carta_para_version(_carta(nombre), version)
    salida = {}
    for r in OFERTAS[nombre]:
        edicion = parsear_atributos_carta(r["titulo_tienda"])["edicion"]
        salida[(r["tienda_url"].split("//")[1].replace("www.", ""), r["titulo_tienda"])] = (
            b.clasificar_version(r["titulo_tienda"], edicion, r["url_oferta"], carta)
        )
    return salida


def test_las_versiones_marcan_universes_beyond_y_dejan_fuera_lo_digital():
    mystic = _carta("Mystic Confluence")
    assert {(v.set_code, v.numero) for v in mystic.versiones if v.ub} == {("mar", "12"), ("ltc", "193")}
    tomb = _carta("Ancient Tomb")
    # La de Vintage Masters es solo de MTGO; las de Kai Budde (WC99) llegan por `include_extras`.
    assert ("vma", "289") not in {(v.set_code, v.numero) for v in tomb.versiones}
    assert {"kb315", "mlp315"} <= {v.numero for v in tomb.versiones if v.set_code == "wc99"}
    # La más reciente primero.
    assert tomb.versiones[0].lanzada >= tomb.versiones[-1].lanzada


def test_el_nombre_impreso_de_una_version_se_guarda():
    """La Secret Lair de The Walking Dead imprime otro nombre: no es `flavor_name` sino `printed_name`."""
    greymond = _carta("Greymond, Avacyn's Stalwart")
    rick = [v for v in greymond.versiones if v.nombre == "Rick, Steadfast Leader"]
    assert rick and all(v.ub for v in rick)
    assert all(v.nombre is None for v in greymond.versiones if not v.ub)
    tomb = _carta("Ancient Tomb")
    assert {v.nombre for v in tomb.versiones if v.ub} == {"Balin's Tomb"}


def test_solo_universes_beyond_con_titulos_reales():
    motivos = _motivos("Mystic Confluence", b.VERSION_UB)
    compiten = {k for k, m in motivos.items() if m == ""}
    # Cada tienda escribe el set de LOTR distinto, y Card Kingdom le agrega "Commander Decks".
    assert ("cardnexus.cl", "Mystic Confluence [Tales of Middle-earth Commander] - Inglés NM No Foil") in compiten
    assert any(t == "paytowin.cl" and "The Lord of the Rings" in titulo for t, titulo in compiten)
    assert any(t == "paytowin.cl" and "Marvel Universe: Eternal-Legal" in titulo for t, titulo in compiten)
    assert any(t == "cardkingdom.com" and "Marvel Eternal-Legal" in titulo for t, titulo in compiten)
    assert any(t == "cardkingdom.com" and "Commander Decks" in titulo for t, titulo in compiten)
    assert ("marketplace.scry.cl", "Mystic Confluence [LTC] - Inglés NM No Foil") in compiten
    # Commander Masters no es UB.
    assert motivos[("cardnexus.cl", "Mystic Confluence [Commander Masters] - Inglés NM No Foil")] == b.MOTIVO_IMPRESION
    # Un set que la carta no tiene en Scryfall no se adivina.
    assert motivos[("paytowin.cl", "Mystic Confluence [Mystery Booster] - Near Mint")] == b.MOTIVO_SIN_NUMERO


def test_solo_universes_within_es_el_espejo():
    ub = _motivos("Mystic Confluence", b.VERSION_UB)
    uw = _motivos("Mystic Confluence", b.VERSION_UW)
    for clave, motivo in ub.items():
        if motivo == "":
            assert uw[clave] == b.MOTIVO_IMPRESION, clave
        elif motivo == b.MOTIVO_IMPRESION:
            assert uw[clave] == "", clave
        else:
            assert uw[clave] == motivo, clave


def test_el_nombre_impreso_en_la_url_delata_la_version():
    """Card Kingdom no dice el número, pero su URL trae "balins-tomb": es la de LOTR."""
    motivos = _motivos("Ancient Tomb", b.VERSION_UB)
    ck = [m for (t, titulo), m in motivos.items() if t == "cardkingdom.com" and "Tales of Middle-earth" in titulo]
    assert ck and all(m == "" for m in ck)
    # magic4ever no declara la edición: no se sabe cuál es.
    sin_edicion = [m for (t, _), m in motivos.items() if t == "magic4ever.cl"]
    assert sin_edicion and all(m == b.MOTIVO_SIN_EDICION for m in sin_edicion)
    # Tempest no es UB.
    assert motivos[("paytowin.cl", "Ancient Tomb [Tempest] - Lightly Played")] == b.MOTIVO_IMPRESION


def test_una_impresion_en_particular():
    carta = b.carta_para_version(_carta("Mystic Confluence"), "cmm:108")
    assert carta.impresion == b.ImpresionBuscada("cmm", "Commander Masters", "108", None)
    assert carta.otros_numeros == ("492",)
    assert b.codigo_version(carta) == "cmm:108"
    # tiendalacomarca escribe set y número: la #108 se confirma y la de The List no es.
    assert b.clasificar_impresion("Mystic Confluence [CMM - 108] - Near Mint / English / Normal", "CMM - 108", None, carta) == ""
    assert b.clasificar_impresion("Mystic Confluence [Battlebond] - Near Mint", "Battlebond", None, carta) == b.MOTIVO_IMPRESION


def test_volver_a_cualquiera_y_una_version_ajena():
    pedida = b.carta_para_version(_carta("Mystic Confluence"), "ltc:193")
    cualquiera = b.carta_para_version(pedida, b.VERSION_CUALQUIERA)
    assert cualquiera.impresion is None and cualquiera.grupo is None
    assert b.codigo_version(cualquiera) == "cualquiera"
    assert b.carta_para_version(pedida, None) is pedida
    with pytest.raises(ValueError):
        b.carta_para_version(pedida, "cmm:999")


def test_las_versiones_viajan_con_el_historial():
    carta = _carta("Ancient Tomb")
    vuelta = b.carta_desde_dict(json.loads(json.dumps(b.carta_a_dict(carta))))
    assert vuelta.versiones == carta.versiones
    # Una búsqueda guardada antes de las versiones se sigue abriendo.
    vieja = b.carta_desde_dict({"nombre": "Ancient Tomb", "nombres_alternos": [], "impresion": None})
    assert vieja.versiones == ()


def test_card_kingdom_universes_beyond_calza_con_scryfall():
    assert b._edicion_calza_set("Universes Beyond: Warhammer 40,000", "40k", "Warhammer 40,000 Commander")
    assert b._edicion_calza_set("Commander Masters Variants", "cmm", "Commander Masters")
    # Lo que ya no calzaba sigue sin calzar.
    assert not b._edicion_calza_set("Battlebond", "cmm", "Commander Masters")


def _ofertas(nombre: str) -> "pd.DataFrame":
    import pandas as pd
    condiciones = pd.DataFrame({"_url": [], "Tienda": []})
    df, _ = b.armar_ofertas(OFERTAS[nombre], _carta(nombre), condiciones)
    return df.assign(Elegible=True, Motivo_Descarte="")


def test_card_kingdom_sin_numero_sirve_de_referencia_si_no_hay_otra():
    """Card Kingdom no publica el número: elegir Commander Masters #108 dejaba la búsqueda sin
    Dólar Efectivo. Sus filas del set correcto vuelven como referencia; las tiendas sin número no."""
    carta = b.carta_para_version(_carta("Mystic Confluence"), "cmm:108")
    df = b.marcar_impresion(_ofertas("Mystic Confluence"), carta)
    ck = df[df["Tienda"].str.contains("cardkingdom")]
    elegibles_ck = set(ck[ck["Elegible"]]["Edicion"])
    # Las dos de Commander Masters: Card Kingdom no distingue la #108 de la #492 (Extended Art)
    # más que por "Variants", y en estos títulos no escribe el marco. LOTR y Marvel, fuera.
    assert elegibles_ck == {"Commander Masters", "Commander Masters Variants"}
    # Y se declara: es una referencia aproximada.
    assert ck[ck["Elegible"]]["Referencia_Aproximada"].eq(True).all()
    tiendas = df[~df["Tienda"].str.contains("cardkingdom")]
    assert (tiendas[tiendas["Edicion"] == "Commander Masters"]["Motivo_Descarte"] == b.MOTIVO_SIN_NUMERO).all()


def test_con_una_familia_no_hay_referencia_aproximada():
    """Regresión (`revisor-reglas`): sin las filas de LOTR y Marvel en Card Kingdom, el respaldo
    traía Promotional y The List (Mystic Confluence) o la Expedition (Ancient Tomb), que no son UB."""
    for nombre, confirmadas in [("Mystic Confluence", ("Tales of Middle-earth", "Marvel")),
                                ("Ancient Tomb", ("Tales of Middle-earth",))]:
        df = _ofertas(nombre)
        df = df[~(df["Tienda"].str.contains("cardkingdom") & df["Edicion"].str.contains("|".join(confirmadas)))]
        carta = b.carta_para_version(_carta(nombre), b.VERSION_UB)
        marcado = b.marcar_impresion(df, carta)
        assert not (marcado["Tienda"].str.contains("cardkingdom") & marcado["Elegible"]).any(), nombre


def test_las_art_series_no_son_una_version():
    sol = _carta("Sol Ring")
    assert sol.versiones and not any(v.set_code in ("acmm", "altr") for v in sol.versiones)


def test_impresiones_pide_los_extras():
    """Sin `include_extras` faltaban las de los World Championship Decks (Kai Budde)."""
    pedidos = []

    class Sesion:
        def get(self, url, params=None, timeout=None):
            pedidos.append(params)

            class Respuesta:
                status_code = 200
                def raise_for_status(self): pass
                def json(self): return {"data": [], "has_more": False}
            return Respuesta()

    b._impresiones(Sesion(), {"oracle_id": "x", "name": "Ancient Tomb"})
    assert pedidos and pedidos[0]["include_extras"] == "true"


def test_una_busqueda_guardada_antes_de_las_versiones():
    """Regresión (`revisor-reglas`): el veredicto llega con la versión que se mira y la búsqueda
    vieja no trae versiones: daba 422."""
    vieja = b.carta_desde_dict({
        "nombre": "Heliod, Sun-Crowned", "nombres_alternos": ["Dwight Schrute, Hay King"], "otros_numeros": ["214"],
        "impresion": {"set_code": "sld", "set_nombre": "Secret Lair Drop", "numero": "2165",
                      "nombre_alterno": "Dwight Schrute, Hay King"},
    })
    assert b.carta_para_version(vieja, "sld:2165") is vieja
    with pytest.raises(ValueError):
        b.carta_para_version(vieja, b.VERSION_UB)


def test_commander_decks_a_secas_no_calza_con_cualquier_commander():
    assert not b._edicion_calza_set("Commander Decks", "cmm", "Commander Masters")
    assert b._edicion_calza_set("Bloomburrow Commander Decks", "blc", "Bloomburrow Commander")
