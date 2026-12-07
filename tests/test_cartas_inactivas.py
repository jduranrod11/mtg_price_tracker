"""Una carta desactivada en la wishlist deja de ofrecerse para comprar.

Desactivar es la forma de decir "ya la compré": las próximas corridas no la
buscan, pero el snapshot vigente de cada tienda puede ser de antes, y ahí la
carta seguía apareciendo en el ranking, el Top 5, el reporte y las alertas.
"""

from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.analytics.dolar_efectivo import cargar_precios_vigentes, solo_activas
from src.analytics.historico import cargar_historial
from src.db.ejecuciones import abrir_ejecucion, cerrar_ejecucion
from src.db.models import Base, TasaCambio
from src.db.tiendas import registrar_tienda
from src.db.wishlist import DUENO_POR_DEFECTO, agregar_a_wishlist, cambiar_mazo_activo, marcar_en_coleccion
from src.pipeline import cargar_precios, sincronizar_dimensiones

TIENDA = "https://www.catlotus.cl"
CK = "https://www.cardkingdom.com"
MAZO = "Sheoldred, the Apocalypse"


def _oferta(tienda: str, carta: str, precio: float) -> dict:
    return {
        "tienda_url": tienda, "carta_nombre": carta, "precio_clp": precio,
        "titulo_tienda": f"{carta} [Dominaria United] - Inglés NM No Foil",
        "stock": 1, "url_oferta": f"{tienda}/{carta.lower().replace(' ', '-')}",
    }


def _corrida(Sesion, run_id: str, ofertas: list) -> None:
    with Sesion() as sesion:
        abrir_ejecucion(sesion, run_id, tasa_usd_clp=800.0, tiendas_pedidas=2)
        cargar_precios(sesion, ofertas, run_id)
        cerrar_ejecucion(sesion, run_id, tiendas_con_datos=2, filas_cargadas=len(ofertas))


@pytest.fixture
def base(tmp_path):
    """Defile activa, Skullclamp activa y Sol Ring fuera de la wishlist, con una corrida."""
    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    Base.metadata.create_all(engine)
    Sesion = sessionmaker(bind=engine)
    with Sesion() as sesion:
        for url in (TIENDA, CK):
            registrar_tienda(sesion, url)
        agregar_a_wishlist(sesion, "Defile", MAZO)
        agregar_a_wishlist(sesion, "Skullclamp", MAZO)
        sesion.add(TasaCambio(fecha_vigencia=date(2026, 1, 1), valor_clp=800.0))
        sesion.commit()
        # Sol Ring tiene historial pero ninguna fila en la wishlist: no se busca.
        sincronizar_dimensiones(
            sesion, [TIENDA, CK], {"Defile": MAZO, "Skullclamp": MAZO, "Sol Ring": MAZO}
        )
    _corrida(Sesion, "20260915_120000", [
        _oferta(TIENDA, "Defile", 500.0), _oferta(CK, "Defile", 1600.0),
        _oferta(TIENDA, "Skullclamp", 900.0), _oferta(CK, "Skullclamp", 2400.0),
        _oferta(TIENDA, "Sol Ring", 1000.0),
    ])
    return engine, Sesion


def _desactivar(Sesion, carta: str) -> None:
    """"Ya la compré" de una carta de mazo: desde el 2026-12-07 es la marca de su dueño, no el
    interruptor de la wishlist (que no decide por los mazos)."""
    with Sesion() as sesion:
        marcar_en_coleccion(sesion, DUENO_POR_DEFECTO, carta, True)


# ---------- Consulta ----------

def test_el_snapshot_vigente_dice_si_la_carta_sigue_activa(base):
    engine, Sesion = base
    _desactivar(Sesion, "Skullclamp")

    df = cargar_precios_vigentes(engine)
    activa = df.groupby("Carta")["Activa"].first().to_dict()

    # Sin fila en la wishlist tampoco se busca: cuenta como inactiva.
    assert activa == {"Defile": 1, "Skullclamp": 0, "Sol Ring": 0}


def test_desactivar_saca_la_carta_aunque_la_ultima_corrida_sea_de_antes(base):
    """El caso de uso: se compró Skullclamp y se desactivó. No hubo corrida
    nueva, así que el snapshot vigente todavía la trae; igual no se ofrece."""
    engine, Sesion = base
    _desactivar(Sesion, "Skullclamp")

    df = solo_activas(cargar_precios_vigentes(engine))

    assert sorted(df["Carta"].unique()) == ["Defile"]
    # Se van las ofertas locales y también el benchmark de la carta.
    assert sorted(df["Tienda"].unique()) == sorted(
        cargar_precios_vigentes(engine).query("Carta == 'Defile'")["Tienda"].unique()
    )


def test_apagar_el_mazo_saca_sus_cartas_aunque_la_ultima_corrida_sea_de_antes(base):
    """Mismo caso que desactivar una carta, para el mazo entero: el snapshot
    vigente todavía trae sus ofertas, y apagado ya no se ofrecen."""
    engine, Sesion = base
    with Sesion() as sesion:
        cambiar_mazo_activo(sesion, MAZO, False)

    df = cargar_precios_vigentes(engine)
    assert df.groupby("Carta")["Activa"].first().to_dict() == {"Defile": 0, "Skullclamp": 0, "Sol Ring": 0}
    assert solo_activas(df).empty

    with Sesion() as sesion:
        cambiar_mazo_activo(sesion, MAZO, True)
    assert sorted(solo_activas(cargar_precios_vigentes(engine))["Carta"].unique()) == ["Defile", "Skullclamp"]


def test_la_historia_conserva_la_marca_pero_no_se_filtra_sola(base):
    """La serie histórica sigue siendo cierta: quien quiera filtrarla lo pide."""
    engine, Sesion = base
    _desactivar(Sesion, "Skullclamp")

    historial = cargar_historial(engine, dias=None)

    assert "Skullclamp" in set(historial["Carta"])
    assert "Skullclamp" not in set(solo_activas(historial)["Carta"])


def test_sin_la_columna_no_filtra_nada():
    import pandas as pd

    df = pd.DataFrame({"Carta": ["Defile"]})
    assert solo_activas(df) is df


# ---------- Reporte ----------

def test_el_reporte_no_recomienda_una_carta_desactivada(base, tmp_path, monkeypatch):
    import reporte_oportunidades

    engine, Sesion = base
    _desactivar(Sesion, "Skullclamp")
    monkeypatch.setattr(reporte_oportunidades, "SessionLocal", Sesion)
    monkeypatch.chdir(tmp_path)

    ruta = reporte_oportunidades.generar_reporte(engine=engine)
    contenido = Path(ruta).read_text(encoding="utf-8")

    assert "Defile" in contenido
    assert "Skullclamp" not in contenido


# ---------- Alertas ----------

@pytest.mark.parametrize("desactivada, avisa", [(False, True), (True, False)])
def test_desactivar_una_carta_no_la_anuncia_como_agotada(base, monkeypatch, desactivada, avisa):
    """Al día siguiente de desactivarla la corrida ya no la busca: sin el filtro,
    Telegram la anunciaba como "se quedó sin oferta", como si se hubiera agotado."""
    import src.alertas as alertas

    engine, Sesion = base
    if desactivada:
        _desactivar(Sesion, "Skullclamp")
    _corrida(Sesion, "20260916_120000", [
        _oferta(TIENDA, "Defile", 500.0), _oferta(CK, "Defile", 1600.0),
    ])
    monkeypatch.setattr(alertas, "SessionLocal", Sesion)

    resultado = alertas.construir_alertas(engine, "20260916_120000", dias=None)

    sin_oferta = set(resultado.sin_oferta["Carta"]) if not resultado.sin_oferta.empty else set()
    assert ("Skullclamp" in sin_oferta) is avisa
    if desactivada:
        # "N de M con oferta": M son las activas, y N ya no cuenta a la desactivada.
        assert resultado.mercado.cartas_con_oferta <= resultado.mercado.cartas_seguidas


def test_el_predicado_de_python_y_el_de_sql_dicen_lo_mismo(tmp_path):
    """`se_busca` y la columna `Activa` son la misma regla (2026-12-07): una carta de mazo se
    busca si le falta a alguien en un mazo encendido, esté como esté su interruptor; una suelta
    o un token, según su interruptor. Lo destapó `revisor-reglas`: tras el cambio ninguna prueba
    llevaba al SQL una carta de mazo apagada."""
    from src.db.models import MazoCarta
    from src.db.wishlist import TIPO_TOKEN, desactivar_carta, listar_wishlist

    engine = create_engine(f"sqlite:///{tmp_path / 'paridad.db'}")
    Base.metadata.create_all(engine)
    Sesion = sessionmaker(bind=engine)
    with Sesion() as s:
        for url in (TIENDA, CK):
            registrar_tienda(s, url)
        s.add(TasaCambio(fecha_vigencia=date(2026, 1, 1), valor_clp=800.0))
        s.commit()
        agregar_a_wishlist(s, "SueltaOn")
        agregar_a_wishlist(s, "SueltaOff")
        desactivar_carta(s, "SueltaOff")
        agregar_a_wishlist(s, "MazoOff", "M1", dueno="Mari")
        desactivar_carta(s, "MazoOff")
        agregar_a_wishlist(s, "MazoOn", "M1", dueno="Mari")
        agregar_a_wishlist(s, "SalioOn", "M1", dueno="Mari")
        agregar_a_wishlist(s, "SalioOff", "M1", dueno="Mari")
        desactivar_carta(s, "SalioOff")
        s.query(MazoCarta).filter(MazoCarta.carta_nombre.in_(["SalioOn", "SalioOff"])).update(
            {"en_mazo": False}, synchronize_session=False)
        agregar_a_wishlist(s, "PausadoOff", "M2", dueno="Mari")
        desactivar_carta(s, "PausadoOff")
        cambiar_mazo_activo(s, "M2", False)
        agregar_a_wishlist(s, "TieneOff", "M1", dueno="Mari")
        desactivar_carta(s, "TieneOff")
        marcar_en_coleccion(s, "Mari", "TieneOff", True)
        agregar_a_wishlist(s, "Bird", tipo=TIPO_TOKEN)
        agregar_a_wishlist(s, "Elk", tipo=TIPO_TOKEN)
        desactivar_carta(s, "Elk Token")
        s.commit()
        nombres = [w.carta_nombre for w in listar_wishlist(s)] + ["SinFila"]
        sincronizar_dimensiones(s, [TIENDA, CK], {n: None for n in nombres})
        en_python = {w.carta_nombre for w in listar_wishlist(s, solo_activas=True)}
    _corrida(Sesion, "20260915_120000", [
        _oferta(url, n, precio) for n in nombres for url, precio in ((TIENDA, 500.0), (CK, 1600.0))
    ])

    en_sql = cargar_precios_vigentes(engine).groupby("Carta")["Activa"].first().to_dict()
    assert {n for n, v in en_sql.items() if v == 1} == en_python
    assert en_python == {"SueltaOn", "MazoOff", "MazoOn", "Bird Token"}
