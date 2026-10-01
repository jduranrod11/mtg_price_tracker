"""Qué ofertas pueden ganar: impresiones del token y rechazos a mano.

Los datos son los reales del 2026-09-17, que es cuando se destapó el problema:
`Plant Token` ganaba con un `TBFZ` a $300 —el Plant 0/1 de Battle for
Zendikar— mientras el que servía, el 0/2 de Dowsing Dagger, estaba a $500 en
oasisgames. El nombre los agrupa a los dos y el ranking se queda con el más
barato, así que el tablero recomendaba comprar el token equivocado.
"""

import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.analytics.dolar_efectivo import (
    MOTIVO_HOMONIMA,
    MOTIVO_IMPRESION,
    MOTIVO_RECHAZADA,
    MOTIVO_SIN_EDICION,
    calcular_benchmark_dolar_efectivo,
    elegir_mejor_oferta,
    marcar_elegibilidad,
    solo_elegibles,
)
from src.db.exclusiones import clave_oferta, excluir_oferta, claves_excluidas, listar_exclusiones
from src.db.impresiones import (
    alias_de_impresion,
    alias_locales_por_token,
    alias_por_token,
    aplicar_cambios_impresiones,
    borrar_impresiones,
    guardar_identidad,
    listar_impresiones,
    tokens_sin_identidad,
)
from src.db.models import Base, TokenImpresion, Wishlist
from src.db.wishlist import agregar_a_wishlist
from src.identidad_tokens import IdentidadToken, Impresion
from src.utils.parsers import normalizar_edicion


@pytest.fixture
def session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    sesion = sessionmaker(bind=engine)()
    yield sesion
    sesion.close()


# Las formas en que las tiendas escriben la MISMA impresión, medidas: el código
# del set de tokens, su nombre (que normaliza igual que el del set padre) y el
# código del padre.
ALIAS_PLANT_IXALAN = {"txln", "ixalan", "xln"}


def _ofertas(*filas) -> pd.DataFrame:
    """(carta, tienda, edicion, precio, url)."""
    return pd.DataFrame([
        {
            'Carta': c, 'Tienda': t, 'Edicion': e, 'Idioma': 'EN', 'Estado': 'NM',
            'Acabado': 'Normal', 'Precio_CLP': p, 'Precio_Total_CLP': p, 'URL_Oferta': u,
        }
        for c, t, e, p, u in filas
    ])


# --- Los alias: cada tienda escribe la impresión distinto ------------------

def test_la_misma_impresion_se_escribe_de_tres_formas():
    """`TXLN` (marketplace, catlotus, magic4ever), "Ixalan Tokens" (oasisgames)
    e "Ixalan" (Card Kingdom) son la misma impresión."""
    assert normalizar_edicion("Ixalan Tokens") == normalizar_edicion("Ixalan") == "ixalan"
    assert normalizar_edicion("TXLN") == "txln"
    # Y no colapsa lo que sí es distinto.
    assert normalizar_edicion("Battle for Zendikar") != normalizar_edicion("Ixalan")


def test_los_alias_de_una_impresion_cubren_set_y_padre():
    impresion = TokenImpresion(
        carta_nombre="Plant Token", set_code="TXLN", set_nombre="Ixalan Tokens",
        padre_code="XLN", padre_nombre="Ixalan", numero="6",
    )
    assert alias_de_impresion(impresion) == ALIAS_PLANT_IXALAN


# --- El filtro sobre el snapshot ------------------------------------------

def test_solo_la_impresion_declarada_puede_ganar():
    """El caso real: el Plant de $300 no es el buscado y no puede ganar."""
    df = marcar_elegibilidad(
        _ofertas(
            ("Plant Token", "magic4ever.cl", "TBFZ", 300, None),
            ("Plant Token", "marketplace.scry.cl", "TZNR", 400, "https://m.cl/a"),
            ("Plant Token", "oasisgames.cl", "Ixalan Tokens", 500, "https://o.cl/b"),
            ("Plant Token", "cardkingdom.com", "Ixalan", 440, "https://ck.com/c"),
        ),
        alias_por_token={"Plant Token": ALIAS_PLANT_IXALAN},
    )

    estado = dict(zip(df['Edicion'], zip(df['Elegible'], df['Motivo_Descarte'])))
    assert estado["TBFZ"] == (False, MOTIVO_IMPRESION)
    assert estado["TZNR"] == (False, MOTIVO_IMPRESION)
    assert estado["Ixalan Tokens"] == (True, "")
    # Card Kingdom publica el token bajo el set padre, y también tiene que calzar.
    assert estado["Ixalan"] == (True, "")


def test_una_oferta_sin_edicion_se_muestra_pero_no_gana():
    """Tres vendedores del marketplace no declaran edición. No se puede saber si
    es el token correcto, y comprar el equivocado es lo que se está evitando."""
    df = marcar_elegibilidad(
        _ofertas(
            ("Plant Token", "marketplace.scry.cl", "", 360, "https://m.cl/zanahoria/plant"),
            ("Plant Token", "oasisgames.cl", "Ixalan Tokens", 500, None),
        ),
        alias_por_token={"Plant Token": ALIAS_PLANT_IXALAN},
    )

    sin_edicion = df[df['Edicion'] == ""].iloc[0]
    assert not sin_edicion['Elegible']
    assert sin_edicion['Motivo_Descarte'] == MOTIVO_SIN_EDICION
    # Sigue en la tabla: desaparecer sin explicación parece un filtro roto.
    assert len(df) == 2


def test_un_token_sin_impresiones_declaradas_compite_como_antes():
    """La tabla es una restricción que se agrega token por token, no un
    requisito: mientras no se declare nada, nada cambia."""
    df = marcar_elegibilidad(
        _ofertas(("Bird Token", "catlotus.cl", "TMKM", 750, None)),
        alias_por_token={"Plant Token": ALIAS_PLANT_IXALAN},
    )
    assert bool(df.iloc[0]['Elegible'])


def test_el_ganador_sale_de_las_elegibles_y_el_presupuesto_tambien():
    """Si la oferta descartada entrara al mínimo, la tolerancia de preferencia
    se calcularía sobre un precio que no es de esta carta."""
    df = marcar_elegibilidad(
        _ofertas(
            ("Plant Token", "magic4ever.cl", "TBFZ", 300, None),
            ("Plant Token", "oasisgames.cl", "Ixalan Tokens", 500, None),
        ),
        alias_por_token={"Plant Token": ALIAS_PLANT_IXALAN},
    )

    ganadora = elegir_mejor_oferta(df)
    assert list(ganadora['Edicion']) == ["Ixalan Tokens"]
    assert list(ganadora['Precio_Total_CLP']) == [500]


def test_una_carta_sin_ninguna_oferta_elegible_desaparece_del_ranking():
    """No es "la más barata de lo que hay": si ninguna es el token, no hay."""
    df = marcar_elegibilidad(
        _ofertas(("Plant Token", "magic4ever.cl", "TBFZ", 300, None)),
        alias_por_token={"Plant Token": ALIAS_PLANT_IXALAN},
    )
    assert elegir_mejor_oferta(df).empty


def test_el_benchmark_tambien_se_mide_contra_la_impresion_correcta():
    """El Plant más barato de Card Kingdom es otro Plant: comparar contra él
    inventa un Dólar Efectivo de una carta que no es la que se compra."""
    df = marcar_elegibilidad(
        _ofertas(
            ("Plant Token", "oasisgames.cl", "Ixalan Tokens", 500, None),
            ("Plant Token", "cardkingdom.com", "Battle for Zendikar", 248, None),
            ("Plant Token", "cardkingdom.com", "Ixalan", 440, None),
        ),
        alias_por_token={"Plant Token": ALIAS_PLANT_IXALAN},
    )

    benchmark = calcular_benchmark_dolar_efectivo(df, tasa_ref=800, canasta=1)

    assert len(benchmark) == 1
    # Contra el Plant de Ixalan ($440 = US$0,55), no contra el de BFZ ($248).
    assert benchmark.iloc[0]['Precio_CK_CLP'] == 440
    assert benchmark.iloc[0]['Dolar_Efectivo'] == pytest.approx(500 / (440 / 800))


def test_sin_la_marca_de_elegibilidad_todo_compite():
    """Los DataFrames armados a mano (y las vistas viejas) no traen la columna."""
    df = _ofertas(("Sol Ring", "catlotus.cl", "CMM", 2000, None))
    assert len(solo_elegibles(df)) == 1
    assert list(elegir_mejor_oferta(df)['Carta']) == ["Sol Ring"]


# --- Rechazo manual --------------------------------------------------------

def test_la_clave_de_una_oferta_es_su_url_y_si_no_su_edicion():
    """catlotus no publica enlace: sin la edición no habría con qué señalarla."""
    assert clave_oferta("https://o.cl/x", "TXLN") == "https://o.cl/x"
    assert clave_oferta(None, "TMKM") == "edicion:TMKM"
    assert clave_oferta("   ", "") == "edicion:"


def test_una_oferta_rechazada_deja_de_competir(session):
    excluir_oferta(session, "Plant Token", "marketplace.scry.cl", "https://m.cl/zanahoria/plant")

    df = marcar_elegibilidad(
        _ofertas(
            ("Plant Token", "marketplace.scry.cl", "TXLN", 300, "https://m.cl/zanahoria/plant"),
            ("Plant Token", "oasisgames.cl", "Ixalan Tokens", 500, None),
        ),
        alias_por_token={"Plant Token": ALIAS_PLANT_IXALAN},
        excluidas=claves_excluidas(session),
    )

    rechazada = df[df['Tienda'] == "marketplace.scry.cl"].iloc[0]
    assert not rechazada['Elegible']
    assert rechazada['Motivo_Descarte'] == MOTIVO_RECHAZADA
    assert list(elegir_mejor_oferta(df)['Tienda']) == ["oasisgames.cl"]


def test_rechazar_dos_veces_la_misma_oferta_no_duplica(session):
    for _ in range(2):
        excluir_oferta(session, "Sol Ring", "catlotus.cl", "edicion:CMM")
    assert len(listar_exclusiones(session)) == 1


def test_un_rechazo_desactivado_vuelve_a_competir(session):
    fila = excluir_oferta(session, "Sol Ring", "catlotus.cl", "edicion:CMM")
    fila.activa = False
    session.commit()

    assert claves_excluidas(session) == set()


# --- Persistencia de la identidad -----------------------------------------

def _identidad(*sets) -> IdentidadToken:
    return IdentidadToken(
        carta_nombre="Plant Token",
        nombre_scryfall="Plant",
        ficha="Plant 0/2 · Token Creature — Plant",
        oracle_id="639d5f0d",
        impresiones=[
            Impresion(set_code=s, set_nombre=f"{s} nombre", padre_code=s[1:], padre_nombre="Padre")
            for s in sets
        ],
    )


def test_guardar_la_identidad_escribe_la_ficha_en_la_wishlist(session):
    agregar_a_wishlist(session, "Plant", tipo="token", generado_por="Dowsing Dagger")

    guardar_identidad(session, _identidad("TXLN", "PLST"))

    fila = session.query(Wishlist).filter_by(carta_nombre="Plant Token").one()
    assert fila.ficha.startswith("Plant 0/2")
    assert fila.scryfall_oracle_id == "639d5f0d"
    assert {i.set_code for i in listar_impresiones(session, "Plant Token")} == {"TXLN", "PLST"}


def test_volver_a_identificar_conserva_lo_que_apagaste(session):
    """Scryfall vuelve a listar todas las impresiones; un "esta no la quiero"
    es una decisión del usuario y no puede deshacerse sola."""
    agregar_a_wishlist(session, "Plant", tipo="token", generado_por="Dowsing Dagger")
    guardar_identidad(session, _identidad("TXLN", "PLST"))

    filas = [{"id": i.id} for i in listar_impresiones(session, "Plant Token")]
    posicion = next(n for n, i in enumerate(listar_impresiones(session, "Plant Token"))
                    if i.set_code == "PLST")
    aplicar_cambios_impresiones(session, {posicion: {"aceptada": False}}, filas)

    guardar_identidad(session, _identidad("TXLN", "PLST"))

    estados = {i.set_code: i.aceptada for i in listar_impresiones(session, "Plant Token")}
    assert estados == {"TXLN": True, "PLST": False}


def test_una_impresion_apagada_no_entra_en_los_alias(session):
    agregar_a_wishlist(session, "Plant", tipo="token", generado_por="Dowsing Dagger")
    guardar_identidad(session, _identidad("TXLN", "PLST"))

    assert "plst" in alias_por_token(session)["Plant Token"]

    filas = [{"id": i.id} for i in listar_impresiones(session, "Plant Token")]
    posicion = next(n for n, i in enumerate(listar_impresiones(session, "Plant Token"))
                    if i.set_code == "PLST")
    aplicar_cambios_impresiones(session, {posicion: {"aceptada": False}}, filas)

    assert "plst" not in alias_por_token(session)["Plant Token"]


def test_apagar_todas_las_impresiones_no_descarta_todo(session):
    """Sin ninguna aceptada no hay con qué filtrar: apagarlas todas no puede
    significar "ninguna oferta sirve"."""
    agregar_a_wishlist(session, "Plant", tipo="token", generado_por="Dowsing Dagger")
    guardar_identidad(session, _identidad("TXLN"))

    filas = [{"id": i.id} for i in listar_impresiones(session, "Plant Token")]
    aplicar_cambios_impresiones(session, {0: {"aceptada": False}}, filas)

    assert "Plant Token" not in alias_por_token(session)


def test_borrar_la_identidad_devuelve_el_token_a_competir_por_precio(session):
    agregar_a_wishlist(session, "Plant", tipo="token", generado_por="Dowsing Dagger")
    guardar_identidad(session, _identidad("TXLN"))

    assert borrar_impresiones(session, "Plant Token") == 1
    assert alias_por_token(session) == {}
    assert session.query(Wishlist).filter_by(carta_nombre="Plant Token").one().ficha is None


def test_los_tokens_sin_identidad_son_los_que_faltan(session):
    agregar_a_wishlist(session, "Plant", tipo="token", generado_por="Dowsing Dagger")
    agregar_a_wishlist(session, "Bird", tipo="token", generado_por="Swan Song")
    agregar_a_wishlist(session, "Sol Ring", "Mazo")  # una carta no entra

    guardar_identidad(session, _identidad("TXLN"))

    assert [w.carta_nombre for w in tokens_sin_identidad(session)] == ["Bird Token"]


def test_el_optimizador_no_revienta_si_ninguna_oferta_es_elegible():
    """Antes de esto, un token cuyas ofertas quedaban todas fuera dejaba al
    solver con un vector de costos vacío y `milp` levantaba ValueError, o sea
    que la pestaña entera se caía por un token mal etiquetado."""
    from src.analytics.dolar_efectivo import calcular_precio_total
    from src.analytics.optimizador import optimizar_pedido

    df = _ofertas(("Plant Token", "magic4ever.cl", "TBFZ", 300, None))
    df['Comision_Pct'] = 0.0
    df['Descuento_Pct'] = 0.0
    df['Costo_Entrega'] = 0.0
    df['Entrega_Gratis_Desde'] = None
    df['Modalidad_Entrega'] = "retiro_tienda"
    marcado = marcar_elegibilidad(df, alias_por_token={"Plant Token": ALIAS_PLANT_IXALAN})

    resultado = optimizar_pedido(calcular_precio_total(marcado, canasta=1))

    assert resultado.asignacion.empty
    assert resultado.total == 0.0


# --- Un set con varias ilustraciones del mismo token -----------------------

def test_guardar_dos_impresiones_del_mismo_set_no_revienta(session):
    """El Hero de Final Fantasy son 16 impresiones en `TFIN`. Si llegaran
    repetidas, `uq_token_impresion` hacía caer la tanda entera (2026-09-26)."""
    agregar_a_wishlist(session, "Hero", tipo="token",
                       generado_por="Zanarkand, Ancient Metropolis")
    identidad = IdentidadToken(
        carta_nombre="Hero Token", nombre_scryfall="Hero",
        ficha="Hero 1/1 · Token Creature — Hero", oracle_id="hero",
        impresiones=[
            Impresion("TFIN", "Final Fantasy Tokens", "FIN", "Final Fantasy", "2"),
            Impresion("TFIN", "Final Fantasy Tokens", "FIN", "Final Fantasy", "3"),
        ],
    )

    assert guardar_identidad(session, identidad) == 1
    assert [i.set_code for i in listar_impresiones(session, "Hero Token")] == ["TFIN"]


# --- Token homónimo de una carta: Coruscation Mage -------------------------

def test_la_normalizacion_estricta_no_confunde_el_set_de_tokens_con_el_padre():
    assert normalizar_edicion("Bloomburrow Tokens") == normalizar_edicion("Bloomburrow")
    assert (normalizar_edicion("Bloomburrow Tokens", estricta=True)
            != normalizar_edicion("Bloomburrow", estricta=True))


def _identidad_coruscation(homonima: bool) -> IdentidadToken:
    return IdentidadToken(
        carta_nombre="Coruscation Mage Token", nombre_scryfall="Coruscation Mage",
        ficha="Coruscation Mage 1/1 · Token Creature — Otter Wizard",
        oracle_id="49371b7f-2e7a-427d-9d63-392bd3a19aec",
        impresiones=[Impresion("TBLB", "Bloomburrow Tokens", "BLB", "Bloomburrow", "17")],
        homonima=homonima,
    )


def test_los_alias_locales_existen_solo_para_los_homonimos(session):
    agregar_a_wishlist(session, "Coruscation Mage", tipo="token", generado_por="Coruscation Mage")
    agregar_a_wishlist(session, "Plant", tipo="token", generado_por="Dowsing Dagger")
    guardar_identidad(session, _identidad_coruscation(homonima=True))
    guardar_identidad(session, _identidad("TXLN"))

    assert alias_locales_por_token(session) == {
        "Coruscation Mage Token": {"tblb", "bloomburrowtokens"},
    }
    fila = session.query(Wishlist).filter_by(carta_nombre="Coruscation Mage Token").one()
    assert fila.token_homonimo

    borrar_impresiones(session, "Coruscation Mage Token")
    assert alias_locales_por_token(session) == {}


def test_la_carta_homonima_no_gana_como_token():
    """El caso real del 2026-09-26: la wishlist busca el token de Coruscation
    Mage (TBLB #17) y ganaba la CARTA (BLB #131) a $1.800 en el marketplace,
    porque BLB es el set padre del token y ese alias estaba para Card Kingdom.
    Card Kingdom sí se sigue midiendo con el padre: su índice de tokens exige
    la palabra "Token" en el producto."""
    alias = {"tblb", "bloomburrow", "blb"}
    df = marcar_elegibilidad(
        _ofertas(
            ("Coruscation Mage Token", "marketplace.scry.cl", "BLB", 1800,
             "https://marketplace.scry.cl/mana-surge/coruscation-mage-blb-131-en-nm"),
            ("Coruscation Mage Token", "gamequest.cl", "BLB", 2200,
             "https://gamequest.cl/coruscation-mage-ingles-nm-blb"),
            ("Coruscation Mage Token", "oasisgames.cl", "Bloomburrow", 2440,
             "https://www.oasisgames.cl/products/coruscation-mage-bloomburrow"),
            ("Coruscation Mage Token", "marketplace.scry.cl", "TBLB", 2610,
             "https://marketplace.scry.cl/zanahoria/coruscation-mage-tblb-17-en-nm"),
            ("Coruscation Mage Token", "paytowin.cl", "Bloomburrow Tokens", 2700, None),
            ("Coruscation Mage Token", "cardkingdom.com", "Bloomburrow", 2792,
             "https://www.cardkingdom.com/mtg/bloomburrow/coruscation-mage-token"),
        ),
        alias_por_token={"Coruscation Mage Token": alias},
        alias_locales={"Coruscation Mage Token": {"tblb", "bloomburrowtokens"}},
    )

    estado = dict(zip(df['Precio_CLP'], zip(df['Elegible'], df['Motivo_Descarte'])))
    assert estado[1800] == (False, MOTIVO_HOMONIMA)
    assert estado[2200] == (False, MOTIVO_HOMONIMA)
    assert estado[2440] == (False, MOTIVO_HOMONIMA)
    assert estado[2610] == (True, "")
    assert estado[2700] == (True, "")
    assert estado[2792] == (True, "")

    ganador = elegir_mejor_oferta(solo_elegibles(df[df['Tienda'] != "cardkingdom.com"]))
    assert ganador['Precio_CLP'].tolist() == [2610]


def test_un_token_no_homonimo_sigue_aceptando_el_set_padre():
    """catlotus publica el Hero de Final Fantasy como "Final Fantasy" (el padre):
    sin carta homónima, eso sigue siendo el token."""
    df = marcar_elegibilidad(
        _ofertas(("Hero Token", "catlotus.cl", "Final Fantasy", 500, None)),
        alias_por_token={"Hero Token": {"tfin", "finalfantasy", "fin"}},
        alias_locales={},
    )
    assert bool(df.iloc[0]['Elegible'])
