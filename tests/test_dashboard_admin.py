"""Pruebas de la pestaña de Administración del dashboard.

Dos niveles:
* La lógica de persistencia del `st.data_editor`, que vive en
  `src.db.wishlist` y se prueba directamente sobre una base en memoria.
  **No se importa `dashboard` acá**: importarlo ejecuta el script de Streamlit
  y deja contexto colgando que después rompe los `AppTest` de este mismo
  archivo.
* El render y los formularios, ejercitados con `AppTest`, que corre
  `dashboard.py` headless. Ahí se apunta la app a una base temporal: la suite
  nunca debe escribir en `mtg_tracker.db`.
"""

from datetime import date, datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.db.models import Base, TasaCambio, Wishlist

# Prefijo de las llaves de los interruptores del tablero (ver `dashboard.py`).
CLAVE_INCLUIR = "incluir_tienda::"
from src.db.tiendas import registrar_tienda
from src.db.wishlist import aplicar_cambios_activa, agregar_a_wishlist, listar_wishlist


@pytest.fixture
def session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    sesion = sessionmaker(bind=engine)()
    yield sesion
    sesion.close()


def _grilla(session) -> list:
    """Las mismas filas, en el mismo orden, que el dashboard dibuja en la grilla."""
    return [
        {
            "id": f.id,
            "carta_nombre": f.carta_nombre,
            "mazo": f.mazo or "",
            "activa": bool(f.activa),
        }
        for f in listar_wishlist(session)
    ]


# --------------------------------------------------------------------------
# Persistencia de los toggles de la grilla
# --------------------------------------------------------------------------

def test_desactivar_desde_la_grilla_afecta_a_la_carta_de_esa_fila(session):
    """El riesgo real del editor es el off-by-one: Streamlit entrega la
    posición de la fila, no el id, y desactivar la carta de al lado sería
    invisible hasta la próxima corrida."""
    for nombre in ["Aaa Carta", "Bbb Carta", "Ccc Carta"]:
        agregar_a_wishlist(session, nombre, "Mazo Test")

    filas = _grilla(session)
    # `listar_wishlist` ordena por mazo y nombre: la posición 1 es "Bbb Carta".
    activadas, desactivadas = aplicar_cambios_activa(
        session, {1: {"activa": False}}, filas
    )

    assert (activadas, desactivadas) == ([], ["Bbb Carta"])
    estados = {w.carta_nombre: w.activa for w in listar_wishlist(session)}
    assert estados == {"Aaa Carta": True, "Bbb Carta": False, "Ccc Carta": True}


def test_reactivar_desde_la_grilla_conserva_el_mazo(session):
    """`agregar_a_wishlist` reescribe el mazo, así que la reactivación tiene
    que devolverle el que ya tenía en vez de dejarlo en NULL."""
    agregar_a_wishlist(session, "Defile", "Sheoldred, the Apocalypse", activa=False)

    filas = _grilla(session)
    activadas, _ = aplicar_cambios_activa(session, {0: {"activa": True}}, filas)

    assert activadas == ["Defile"]
    fila = session.query(Wishlist).one()
    assert (fila.activa, fila.mazo) == (True, "Sheoldred, the Apocalypse")


def test_varias_filas_editadas_en_un_solo_guardado(session):
    agregar_a_wishlist(session, "Aaa Carta", "Mazo Test")
    agregar_a_wishlist(session, "Bbb Carta", "Mazo Test")
    agregar_a_wishlist(session, "Ccc Carta", "Mazo Test", activa=False)

    filas = _grilla(session)
    activadas, desactivadas = aplicar_cambios_activa(
        session, {0: {"activa": False}, 2: {"activa": True}}, filas
    )

    assert desactivadas == ["Aaa Carta"]
    assert activadas == ["Ccc Carta"]


def test_una_edicion_de_otra_columna_se_ignora(session):
    """`carta_nombre` y `mazo` van deshabilitados en la grilla; si igual
    llegara una edición de esas columnas, no debe tocar nada."""
    agregar_a_wishlist(session, "Defile", "Sheoldred, the Apocalypse")
    filas = _grilla(session)

    activadas, desactivadas = aplicar_cambios_activa(
        session, {0: {"mazo": "Otro Mazo"}}, filas
    )

    assert (activadas, desactivadas) == ([], [])
    assert session.query(Wishlist).one().mazo == "Sheoldred, the Apocalypse"


def test_la_grilla_filtrada_mapea_contra_las_filas_visibles(session):
    """Con el buscador activo las posiciones son las del subconjunto: si se
    resolvieran contra la wishlist completa, se tocaría otra carta."""
    for nombre in ["Sol Ring", "Skullclamp", "Solemn Simulacrum"]:
        agregar_a_wishlist(session, nombre, "Mazo Test")

    completa = _grilla(session)
    visibles = [f for f in completa if "sol" in f["carta_nombre"].lower()]
    assert [f["carta_nombre"] for f in visibles] == ["Sol Ring", "Solemn Simulacrum"]

    _, desactivadas = aplicar_cambios_activa(session, {1: {"activa": False}}, visibles)

    assert desactivadas == ["Solemn Simulacrum"]
    assert session.query(Wishlist).filter_by(carta_nombre="Skullclamp").one().activa is True


# --------------------------------------------------------------------------
# Render y formularios (AppTest)
# --------------------------------------------------------------------------

@pytest.fixture
def app(tmp_path, monkeypatch):
    """Corre `dashboard.py` headless contra una base temporal ya migrada."""
    from streamlit.testing.v1 import AppTest

    import src.db as db

    engine_temp = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    Base.metadata.create_all(engine_temp)
    Sesion = sessionmaker(bind=engine_temp)

    with Sesion() as sesion:
        registrar_tienda(sesion, "https://www.oasisgames.cl")
        registrar_tienda(sesion, "https://www.catlotus.cl")
        registrar_tienda(sesion, "https://huntercardtcg.com", activa=False)
        agregar_a_wishlist(sesion, "Defile", "Sheoldred, the Apocalypse")
        agregar_a_wishlist(sesion, "Skullclamp", "The Unbeatable Squirrel Girl", activa=False)
        sesion.add(TasaCambio(fecha_vigencia=date(2026, 1, 1), valor_clp=800.0))
        sesion.commit()

    # El dashboard hace `from src.db import SessionLocal, engine`, así que se
    # parchan los atributos del paquete antes de que AppTest ejecute el script.
    monkeypatch.setattr(db, "SessionLocal", Sesion)
    monkeypatch.setattr(db, "engine", engine_temp)
    # La pestaña de actualización consulta el Programador de tareas por
    # PowerShell: la suite no sale del proceso, así que responde "sin tarea".
    import src.programacion as programacion
    monkeypatch.setattr(programacion, "_powershell", lambda script: "")

    # Ruta absoluta: `from_file` resuelve las relativas contra el archivo que
    # la llama, que acá es este test y no la raíz del repo.
    ruta_dashboard = Path(__file__).resolve().parent.parent / "dashboard.py"
    return AppTest.from_file(str(ruta_dashboard), default_timeout=120).run(), Sesion


def test_el_dashboard_renderiza_las_cinco_pestanas_sin_errores(app):
    at, _ = app

    assert not at.exception
    assert [t.label for t in at.tabs] == [
        "📈 Análisis de Mercado",
        "🔎 Buscar carta",
        "📉 Evolución",
        "🔄 Actualizar precios",
        "⚙️ Administración",
    ]


def test_una_oferta_ganadora_sin_enlace_no_tumba_el_analisis(tmp_path, monkeypatch):
    """catlotus no publica enlace (214 de 2.511 ofertas vigentes el 2026-09-15):
    su `URL_Oferta` llega como NaN, que para Python es verdadero, y
    `st.link_button` reventaba con un float en el Top 5."""
    from streamlit.testing.v1 import AppTest

    import src.db as db
    from src.db.ejecuciones import abrir_ejecucion, cerrar_ejecucion
    from src.pipeline import cargar_precios, sincronizar_dimensiones

    engine_temp = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    Base.metadata.create_all(engine_temp)
    Sesion = sessionmaker(bind=engine_temp)
    tiendas = ["https://www.catlotus.cl", "https://www.cardkingdom.com"]

    with Sesion() as sesion:
        for url in tiendas:
            registrar_tienda(sesion, url)
        agregar_a_wishlist(sesion, "Defile", "Sheoldred, the Apocalypse")
        sesion.add(TasaCambio(fecha_vigencia=date(2026, 1, 1), valor_clp=800.0))
        sesion.commit()
        sincronizar_dimensiones(sesion, tiendas, {"Defile": "Sheoldred, the Apocalypse"})
        abrir_ejecucion(sesion, "20260915_120000", tasa_usd_clp=800.0, tiendas_pedidas=2)
        cargar_precios(sesion, [
            {"tienda_url": tiendas[0], "carta_nombre": "Defile", "precio_clp": 500.0,
             "titulo_tienda": "Defile [Dominaria United] - Inglés NM No Foil",
             "stock": 3, "url_oferta": None},
            {"tienda_url": tiendas[1], "carta_nombre": "Defile", "precio_clp": 1600.0,
             "titulo_tienda": "Defile [Dominaria United] - EN NM No Foil",
             "stock": 1, "url_oferta": "https://www.cardkingdom.com/mtg/x/defile"},
        ], "20260915_120000")
        # Una corrida `en_curso` nunca es el snapshot vigente (Reglas #8).
        cerrar_ejecucion(sesion, "20260915_120000", tiendas_con_datos=2, filas_cargadas=2)

    monkeypatch.setattr(db, "SessionLocal", Sesion)
    monkeypatch.setattr(db, "engine", engine_temp)
    # La pestaña de actualización consulta el Programador de tareas por
    # PowerShell: la suite no sale del proceso, así que responde "sin tarea".
    import src.programacion as programacion
    monkeypatch.setattr(programacion, "_powershell", lambda script: "")
    # Los AppTest anteriores dejan en `st.cache_data` el snapshot (vacío) de
    # su propia base, con TTL de 60 s: sin limpiarla este render lo hereda.
    import streamlit as st
    st.cache_data.clear()
    # El Top 5 pide la imagen a Scryfall; la suite no toca la red. Con la
    # sesión caída la función cae a su URL de respaldo, que no se descarga.
    import requests

    def _sin_red(*args, **kwargs):
        raise requests.ConnectionError("sin red en la suite")

    monkeypatch.setattr(requests.Session, "get", _sin_red)
    ruta_dashboard = Path(__file__).resolve().parent.parent / "dashboard.py"
    at = AppTest.from_file(str(ruta_dashboard), default_timeout=120).run()

    assert not at.exception
    assert any("Defile" in m.value for m in at.markdown)


def test_una_carta_desactivada_no_se_ofrece_para_comprar(tmp_path, monkeypatch):
    """Se compró Skullclamp y se desactivó: sin una corrida nueva, el snapshot
    vigente todavía la trae, y el Top 5 la seguía recomendando."""
    from streamlit.testing.v1 import AppTest

    import src.db as db
    from src.db.ejecuciones import abrir_ejecucion, cerrar_ejecucion
    from src.pipeline import cargar_precios, sincronizar_dimensiones

    engine_temp = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    Base.metadata.create_all(engine_temp)
    Sesion = sessionmaker(bind=engine_temp)
    tiendas = ["https://www.catlotus.cl", "https://www.cardkingdom.com"]
    mazo = "Sheoldred, the Apocalypse"

    with Sesion() as sesion:
        for url in tiendas:
            registrar_tienda(sesion, url)
        agregar_a_wishlist(sesion, "Defile", mazo)
        agregar_a_wishlist(sesion, "Skullclamp", mazo)
        sesion.add(TasaCambio(fecha_vigencia=date(2026, 1, 1), valor_clp=800.0))
        sesion.commit()
        sincronizar_dimensiones(sesion, tiendas, {"Defile": mazo, "Skullclamp": mazo})
        abrir_ejecucion(sesion, "20260915_120000", tasa_usd_clp=800.0, tiendas_pedidas=2)
        cargar_precios(sesion, [
            {"tienda_url": url, "carta_nombre": carta, "precio_clp": precio, "stock": 1,
             "titulo_tienda": f"{carta} [Dominaria United] - Inglés NM No Foil",
             "url_oferta": f"{url}/{carta.lower()}"}
            for url, carta, precio in [
                (tiendas[0], "Defile", 500.0), (tiendas[1], "Defile", 1600.0),
                (tiendas[0], "Skullclamp", 900.0), (tiendas[1], "Skullclamp", 2400.0),
            ]
        ], "20260915_120000")
        cerrar_ejecucion(sesion, "20260915_120000", tiendas_con_datos=2, filas_cargadas=4)
        # Desactivada DESPUÉS de la corrida: el snapshot vigente todavía la trae.
        aplicar_cambios_activa(sesion, {1: {"activa": False}}, _grilla(sesion))

    monkeypatch.setattr(db, "SessionLocal", Sesion)
    monkeypatch.setattr(db, "engine", engine_temp)
    import src.programacion as programacion
    monkeypatch.setattr(programacion, "_powershell", lambda script: "")
    import streamlit as st
    st.cache_data.clear()
    import requests

    def _sin_red(*args, **kwargs):
        raise requests.ConnectionError("sin red en la suite")

    monkeypatch.setattr(requests.Session, "get", _sin_red)
    ruta_dashboard = Path(__file__).resolve().parent.parent / "dashboard.py"
    at = AppTest.from_file(str(ruta_dashboard), default_timeout=120).run()

    def _en_top5(carta: str) -> bool:
        return any(f"· {carta}**" in m.value for m in at.markdown)

    assert not at.exception
    assert _en_top5("Defile")
    assert not _en_top5("Skullclamp")
    assert any("1 carta(s) inactiva(s) oculta(s)" in c.value for c in at.sidebar.caption)

    next(t for t in at.toggle if t.label == "Incluir cartas inactivas").set_value(True).run()

    assert not at.exception
    assert _en_top5("Skullclamp")


def test_agregar_una_carta_desde_el_formulario_la_deja_en_la_base(app):
    at, Sesion = app

    entrada_nombre = next(t for t in at.text_input if t.label == "Nombre de la carta o token")
    combo_mazo = next(s for s in at.selectbox if s.label == "Mazo")
    entrada_nombre.set_value("Sol Ring")
    combo_mazo.set_value("Sheoldred, the Apocalypse")

    boton = next(b for b in at.button if b.label == "Agregar al catálogo")
    boton.click().run()

    assert not at.exception
    with Sesion() as sesion:
        fila = sesion.query(Wishlist).filter_by(carta_nombre="Sol Ring").one()
        assert (fila.mazo, fila.activa) == ("Sheoldred, the Apocalypse", True)


def test_agregar_un_token_lo_canoniza_y_lo_guarda_sin_mazo(app):
    """Un token se escribe pelado ("Bird") y queda con la marca ("Bird Token"),
    con las cartas que lo generan y sin mazo: no pertenece a ninguno."""
    at, Sesion = app

    next(r for r in at.radio if r.label == "Tipo").set_value("token")
    next(t for t in at.text_input if t.label == "Nombre de la carta o token").set_value("Bird")
    next(t for t in at.text_input if t.label == "Generado por (solo tokens)").set_value("Swan Song")
    next(s for s in at.selectbox if s.label == "Mazo").set_value("Sheoldred, the Apocalypse")

    next(b for b in at.button if b.label == "Agregar al catálogo").click().run()

    assert not at.exception
    with Sesion() as sesion:
        fila = sesion.query(Wishlist).filter_by(carta_nombre="Bird Token").one()
        assert (fila.tipo, fila.mazo, fila.generado_por, fila.activa) == (
            "token", None, "Swan Song", True
        )
    # El aviso reporta el nombre que quedó en la base, no el que se tipeó.
    assert any("`Bird Token`" in s.value for s in at.success)


def test_un_nombre_con_barra_simple_se_rechaza(app):
    """Con una sola barra el nombre no calza con ninguna tienda y la carta se
    perdería en silencio (CLAUDE.md, Catálogo de cartas)."""
    at, Sesion = app

    next(t for t in at.text_input if t.label == "Nombre de la carta o token").set_value(
        "Malakir Rebirth / Malakir Mire"
    )
    next(b for b in at.button if b.label == "Agregar al catálogo").click().run()

    assert not at.exception
    assert any("barra simple" in e.value for e in at.error)
    with Sesion() as sesion:
        assert sesion.query(Wishlist).filter(
            Wishlist.carta_nombre.like("%Malakir%")
        ).count() == 0


def test_un_nombre_vacio_se_rechaza(app):
    at, Sesion = app

    next(b for b in at.button if b.label == "Agregar al catálogo").click().run()

    assert not at.exception
    assert any("no puede ir vacío" in e.value for e in at.error)
    with Sesion() as sesion:
        assert sesion.query(Wishlist).count() == 2


def test_guardar_la_tasa_la_registra_con_la_fecha_de_hoy(app):
    at, Sesion = app

    entrada = next(n for n in at.number_input if n.label == "Tasa CLP/USD")
    assert entrada.value == 800.0  # arranca en la vigente

    entrada.set_value(975.0)
    next(b for b in at.button if b.label == "Guardar tasa").click().run()

    assert not at.exception
    with Sesion() as sesion:
        tasa = sesion.query(TasaCambio).filter_by(fecha_vigencia=datetime.now(timezone.utc).date()).one()
        assert tasa.valor_clp == 975.0
        # No pisa el historial: la semilla original sigue ahí.
        assert sesion.query(TasaCambio).count() == 2


def test_el_campo_mazo_sugiere_los_mazos_que_ya_existen(app):
    """La sugerencia sale de la tabla: escribir el mazo a mano hacía convivir
    'Zhulodok, Void Gorger' y 'Zhulodok Void Gorger' como grupos distintos."""
    at, _ = app

    combo_mazo = next(s for s in at.selectbox if s.label == "Mazo")

    assert list(combo_mazo.options) == [
        "Sheoldred, the Apocalypse",
        "The Unbeatable Squirrel Girl",
    ]
    # Arranca vacío: el mazo es opcional y no debe quedar preseleccionado.
    assert combo_mazo.value is None


def test_los_filtros_de_la_grilla_acotan_lo_que_se_muestra(app):
    at, _ = app

    filtro_mazo = next(s for s in at.selectbox if s.label == "Filtrar por mazo")
    assert "Todos los mazos" in filtro_mazo.options

    filtro_mazo.set_value("Sheoldred, the Apocalypse").run()

    assert not at.exception
    assert any("Mostrando 1 de 2 cartas" in c.value for c in at.caption)


def test_el_filtro_de_estado_encuentra_las_inactivas(app):
    """Con 100+ cartas, dar con la que quedó desactivada a mano era imposible."""
    at, _ = app

    next(s for s in at.selectbox if s.label == "Estado").set_value("Solo inactivas").run()

    assert not at.exception
    assert any("Mostrando 1 de 2 cartas" in c.value for c in at.caption)


def test_sin_coincidencias_avisa_en_vez_de_mostrar_una_grilla_vacia(app):
    at, _ = app

    next(t for t in at.text_input if t.label == "Buscar en el catálogo").set_value("zzzz").run()

    assert not at.exception
    assert any("Ninguna carta coincide" in i.value for i in at.info)


# --------------------------------------------------------------------------
# Feedback visible (mensajes que sobreviven al rerun)
# --------------------------------------------------------------------------

def test_el_aviso_del_alta_sobrevive_al_rerun(app):
    """Regresión: `st.success()` seguido de `st.rerun()` alcanzaba a pintarse y
    desaparecía en el acto, así que la confirmación era ilegible."""
    at, _ = app

    next(t for t in at.text_input if t.label == "Nombre de la carta o token").set_value("Sol Ring")
    next(b for b in at.button if b.label == "Agregar al catálogo").click().run()

    assert not at.exception
    assert any("Sol Ring" in s.value for s in at.success)
    # Y además queda el toast de esquina, visible aunque la grilla esté scrolleada.
    assert any("Sol Ring" in t.value for t in at.toast)


def test_el_aviso_se_consume_y_no_queda_pegado(app):
    """El mensaje dura hasta la próxima interacción, no para siempre."""
    at, _ = app

    next(t for t in at.text_input if t.label == "Nombre de la carta o token").set_value("Sol Ring")
    next(b for b in at.button if b.label == "Agregar al catálogo").click().run()
    assert any("Sol Ring" in s.value for s in at.success)

    # Cualquier interacción posterior vuelve a correr el script: el aviso ya se consumió.
    next(s for s in at.selectbox if s.label == "Estado").set_value("Todas").run()

    assert not at.exception
    assert not any("Sol Ring" in s.value for s in at.success)


def test_el_aviso_de_la_tasa_sobrevive_al_rerun(app):
    at, _ = app

    next(n for n in at.number_input if n.label == "Tasa CLP/USD").set_value(975.0)
    next(b for b in at.button if b.label == "Guardar tasa").click().run()

    assert not at.exception
    assert any("975" in s.value for s in at.success)
    assert any("975" in t.value for t in at.toast)


def test_refrescar_datos_confirma_la_recarga(app):
    """Antes el botón limpiaba el caché sin decir nada: no se distinguía de un
    clic que no hizo efecto."""
    at, _ = app

    next(b for b in at.button if b.label == "🔄 Refrescar datos").click().run()

    assert not at.exception
    assert any("recargados" in i.value for i in at.info)


# --------------------------------------------------------------------------
# Pestaña de actualización de precios
# --------------------------------------------------------------------------

@pytest.fixture
def app_con_ejecutor_falso(app, monkeypatch, tmp_path):
    """La app, pero con un ejecutor que lanza un proceso de mentira.

    Nunca se dispara el pipeline real: tardaría minutos y saldría a las tiendas.
    Se sustituyen las constantes de `src.runner` en vez de importar `dashboard`
    (importarlo ejecuta el script de Streamlit y rompe los AppTest siguientes).
    """
    import sys

    import src.runner as runner

    at, _ = app

    monkeypatch.setattr(
        runner,
        "COMANDO_PIPELINE",
        [sys.executable, "-c", "import time; print('corriendo'); time.sleep(30)"],
    )
    monkeypatch.setattr(runner, "LOG_ULTIMA_EJECUCION", tmp_path / "corrida.log")
    # El singleton ya se creó durante el primer render, con el comando real.
    runner.reiniciar_ejecutor()

    yield at, runner

    runner.obtener_ejecutor().cancelar()
    runner.reiniciar_ejecutor()


def test_el_boton_lanza_la_actualizacion_y_muestra_el_avance(app_con_ejecutor_falso):
    at, runner = app_con_ejecutor_falso

    assert not runner.obtener_ejecutor().esta_corriendo()

    next(b for b in at.button if "Actualizar precios ahora" in b.label).click().run()

    assert not at.exception
    assert runner.obtener_ejecutor().esta_corriendo()
    # En modo "en vivo" aparece el botón de cancelar y desaparece el de lanzar.
    etiquetas = [b.label for b in at.button]
    assert any("Cancelar" in e for e in etiquetas)
    assert not any("Actualizar precios ahora" in e for e in etiquetas)


def test_cancelar_desde_la_interfaz_corta_la_corrida(app_con_ejecutor_falso):
    at, runner = app_con_ejecutor_falso

    next(b for b in at.button if "Actualizar precios ahora" in b.label).click().run()
    assert runner.obtener_ejecutor().esta_corriendo()

    next(b for b in at.button if "Cancelar" in b.label).click().run()

    assert not at.exception
    assert not runner.obtener_ejecutor().esta_corriendo()
    assert runner.obtener_ejecutor().estado().cancelada


def test_los_chequeos_previos_avisan_lo_que_falta(app_con_ejecutor_falso):
    """Descubrir que faltaba la tasa después de diez minutos de corrida es la
    peor forma de enterarse."""
    at, _ = app_con_ejecutor_falso

    metricas = {m.label: m.value for m in at.metric}
    assert metricas["Cartas a buscar"] == "1"  # solo "Defile" está activa en la fixture
    assert "Tasa CLP/USD" in metricas
    assert "Caché Card Kingdom" in metricas


def test_el_tablero_da_una_tarjeta_por_tienda_activa(app_con_ejecutor_falso):
    """huntercardtcg está desactivada en la fixture: se muestra, pero sin
    interruptor, para que no entre por accidente en una corrida."""
    at, _ = app_con_ejecutor_falso

    conmutables = sorted(t.key.replace(CLAVE_INCLUIR, "") for t in at.toggle)

    assert conmutables == ["catlotus.cl", "oasisgames.cl"]
    # Arrancan todas incluidas: el caso normal es correr con las activas.
    assert all(t.value for t in at.toggle)


def test_apagar_una_tarjeta_acota_la_corrida(app_con_ejecutor_falso):
    at, runner = app_con_ejecutor_falso

    next(t for t in at.toggle if t.key == f"{CLAVE_INCLUIR}oasisgames.cl").set_value(False).run()

    next(b for b in at.button if "Actualizar precios ahora" in b.label).click().run()

    assert not at.exception
    ejecutor = runner.obtener_ejecutor()
    assert ejecutor.esta_corriendo()
    # Se lanzó acotada a esa tienda, no con todas las activas.
    assert ejecutor.ultimo_comando[-2:] == ["--tienda", "https://www.catlotus.cl"]
    assert "oasisgames" not in " ".join(ejecutor.ultimo_comando)


def test_sin_tiendas_seleccionadas_no_se_puede_lanzar(app_con_ejecutor_falso):
    at, runner = app_con_ejecutor_falso

    # El atajo "Ninguna" apaga todas las tarjetas de una.
    next(b for b in at.button if b.label == "Ninguna").click().run()

    assert not at.exception
    boton = next(b for b in at.button if "Actualizar precios ahora" in b.label)
    assert boton.disabled
    assert not runner.obtener_ejecutor().esta_corriendo()


def test_la_grilla_de_tiendas_lista_activas_e_inactivas(app):
    at, Sesion = app

    metricas = {m.label: m.value for m in at.metric}
    assert metricas["Tiendas activas"] == "2 / 3"


def test_el_tablero_en_espera_muestra_una_tarjeta_por_tienda(app_con_ejecutor_falso):
    """Antes de arrancar, las activas quedan 'en espera' (🕒) y la desactivada
    aparece igual (🚫) para que se vea por qué no participa."""
    at, _ = app_con_ejecutor_falso

    tarjetas = [m.value for m in at.markdown]
    assert "🕒 **catlotus.cl**" in tarjetas
    assert "🕒 **oasisgames.cl**" in tarjetas
    assert "🚫 **huntercardtcg.com**" in tarjetas


def test_apagar_una_tarjeta_la_marca_como_saltada(app_con_ejecutor_falso):
    at, _ = app_con_ejecutor_falso

    next(t for t in at.toggle if t.key == f"{CLAVE_INCLUIR}catlotus.cl").set_value(False).run()

    assert not at.exception
    tarjetas = [m.value for m in at.markdown]
    assert "⏸️ **catlotus.cl**" in tarjetas
    assert "🕒 **oasisgames.cl**" in tarjetas  # la otra sigue incluida


def test_el_atajo_todas_vuelve_a_incluirlas(app_con_ejecutor_falso):
    at, _ = app_con_ejecutor_falso

    next(b for b in at.button if b.label == "Ninguna").click().run()
    assert not any(t.value for t in at.toggle)

    next(b for b in at.button if b.label == "Todas").click().run()

    assert not at.exception
    assert all(t.value for t in at.toggle)


def test_durante_la_corrida_el_tablero_muestra_el_avance_de_cada_tienda(
    app_con_ejecutor_falso, tmp_path
):
    """El tablero se alimenta del log del subproceso: se le escribe uno a mano
    con dos tiendas en distinto estado y se comprueba que lo refleje."""
    at, runner = app_con_ejecutor_falso

    next(b for b in at.button if "Actualizar precios ahora" in b.label).click().run()
    ejecutor = runner.obtener_ejecutor()
    assert ejecutor.esta_corriendo()

    ejecutor.log_path.write_text(
        "\n".join(
            [
                "2026-08-21 20:23:55 | INFO | src.extractors.base | "
                "[catlotus.cl] Buscando (40/126): 'All Is Dust'",
                "2026-08-21 20:23:57 | INFO | src.extractors.base | "
                "[catlotus.cl] Encontradas 3 ofertas de 'All Is Dust'",
                "2026-08-21 20:29:00 | INFO | src.extractors.base | "
                "[oasisgames.cl] Tienda terminada: 42/126 cartas con stock, 118 ofertas en total.",
            ]
        ),
        encoding="utf-8",
    )
    at.run()

    assert not at.exception
    tarjetas = [m.value for m in at.markdown]
    assert "🔎 **catlotus.cl**" in tarjetas   # en curso
    assert "✅ **oasisgames.cl**" in tarjetas  # terminada

    # Contadores por tienda, en el pie de cada tarjeta.
    pies = [c.value for c in at.caption]
    assert "🃏 **1** con stock · 🏷️ **3** ofertas" in pies
    assert "🃏 **42** con stock · 🏷️ **118** ofertas" in pies

    metricas = {m.label: m.value for m in at.metric}
    assert metricas["🏪 Tiendas listas"] == "1/2"
    assert metricas["🃏 Cartas con stock"] == "43"  # 1 de catlotus + 42 de oasisgames
    assert metricas["🏷️ Ofertas"] == "121"


def test_el_registro_abierto_no_se_cierra_cuando_llegan_lineas_nuevas(
    app_con_ejecutor_falso,
):
    """El bloque en vivo es un fragmento que se redibuja cada dos segundos.

    Con un `st.expander` eso volvía a aplicar `expanded=False` en cada pasada y
    el registro se cerraba solo justo mientras el usuario lo leía. El toggle
    guarda su estado en `session_state` y sobrevive al refresco.
    """
    at, runner = app_con_ejecutor_falso

    next(b for b in at.button if "Actualizar precios ahora" in b.label).click().run()
    ejecutor = runner.obtener_ejecutor()

    ejecutor.log_path.write_text("linea uno\nlinea dos", encoding="utf-8")
    at.run()

    registro = next(t for t in at.toggle if "Registro de la corrida" in t.label)
    assert not registro.value  # arranca cerrado
    assert not at.code

    registro.set_value(True).run()
    assert not at.exception
    assert any("linea dos" in c.value for c in at.code)

    # Llegan líneas nuevas y el fragmento se vuelve a dibujar: tiene que seguir abierto.
    ejecutor.log_path.write_text("linea uno\nlinea dos\nlinea tres", encoding="utf-8")
    at.run()

    assert not at.exception
    assert next(t for t in at.toggle if "Registro de la corrida" in t.label).value
    assert any("linea tres" in c.value for c in at.code)


# --------------------------------------------------------------------------
# Tokens: qué impresión es la que se busca
# --------------------------------------------------------------------------

def test_la_seccion_de_tokens_muestra_la_ficha_y_sus_impresiones(app):
    """El tablero tiene que decir QUÉ token es cada fila: con el nombre solo,
    "Plant" son tres cartas distintas y no hay forma de revisar si la oferta
    que ganó es la buscada."""
    from src.db.impresiones import guardar_identidad
    from src.db.wishlist import agregar_a_wishlist
    from src.identidad_tokens import IdentidadToken, Impresion

    at, Sesion = app
    with Sesion() as sesion:
        agregar_a_wishlist(sesion, "Plant", tipo="token", generado_por="Dowsing Dagger")
        guardar_identidad(sesion, IdentidadToken(
            carta_nombre="Plant Token", nombre_scryfall="Plant",
            ficha="Plant 0/2 · Token Creature — Plant", oracle_id="639d5f0d",
            impresiones=[Impresion("TXLN", "Ixalan Tokens", "XLN", "Ixalan", "6")],
        ))

    at.run()

    assert not at.exception
    assert any("Tokens: cuál es el que buscas" in s.value for s in at.subheader)
    tablas = [d.value for d in at.dataframe if "ficha" in getattr(d.value, "columns", [])]
    assert tablas and "Plant 0/2 · Token Creature — Plant" in list(tablas[0]["ficha"])
    # Y debajo va la grilla donde se apaga una impresión sin perder el resto
    # (lo que persiste está probado sobre `src/db/impresiones.py`: la lógica no
    # vive en la vista, justamente para poder probarla sin importar `dashboard`).
    assert any("Destilda una para excluirla" in c.value for c in at.caption)


def test_sin_tokens_identificados_la_seccion_ofrece_identificarlos(app):
    from src.db.wishlist import agregar_a_wishlist

    at, Sesion = app
    with Sesion() as sesion:
        agregar_a_wishlist(sesion, "Bird", tipo="token", generado_por="Swan Song")

    at.run()

    assert not at.exception
    assert any("Identificar" in b.label for b in at.button)


def test_la_seccion_de_rechazos_explica_donde_se_rechaza(app):
    """Sin rechazos todavía, la sección tiene que decir dónde se hace: el botón
    vive en el ranking, no acá."""
    at, _ = app

    assert not at.exception
    assert any("Ofertas rechazadas" in s.value for s in at.subheader)
    assert any("Análisis de Mercado" in i.value for i in at.info)


# --------------------------------------------------------------------------
# Renovación del pase de Card Kingdom desde la interfaz
# --------------------------------------------------------------------------

@pytest.fixture
def app_con_pase_falso(app_con_ejecutor_falso, monkeypatch, tmp_path):
    """La app con los DOS subprocesos falseados: la corrida y el asistente.

    El asistente real abre una ventana de Chrome y espera a Cloudflare, así que
    acá se lo reemplaza por un proceso que solo duerme. `leer_pase` responde
    "no hay pase" para que el bloque no dependa del `ck_clearance.txt` de la
    máquina donde corre la suite.
    """
    import sys

    import src.extractors.cardkingdom as cardkingdom

    at, runner = app_con_ejecutor_falso

    monkeypatch.setattr(
        runner,
        "COMANDO_RENOVAR_PASE",
        [sys.executable, "-c", "import time; print('abriendo Chrome'); time.sleep(30)"],
    )
    monkeypatch.setattr(runner, "LOG_ULTIMA_RENOVACION", tmp_path / "renovacion.log")
    monkeypatch.setattr(cardkingdom, "leer_pase", lambda *a, **k: None)
    runner.reiniciar_ejecutor()
    # La app ya se dibujó una vez con el pase real de esta máquina: se redibuja
    # para que lo que ven las pruebas sea el estado que acaban de fijar.
    at.run()

    yield at, runner

    runner.obtener_ejecutor_pase().cancelar()
    runner.reiniciar_ejecutor()


def test_el_boton_renueva_el_pase_sin_pasar_por_la_consola(app_con_pase_falso):
    at, runner = app_con_pase_falso

    next(b for b in at.button if "Renovar el pase" in b.label).click().run()

    assert not at.exception
    assert runner.obtener_ejecutor_pase().esta_corriendo()
    # En vivo: avisa que la ventana está abierta y ofrece cancelar.
    assert any("ventana de Google Chrome" in i.value for i in at.info)
    assert any("Cancelar la renovación" in b.label for b in at.button)


def test_mientras_se_renueva_no_se_puede_lanzar_la_corrida(app_con_pase_falso):
    """Una corrida lanzada ahí leería el pase viejo: el extractor de Card
    Kingdom lo lee al arrancar, antes de que Chrome termine de mintear el nuevo."""
    at, runner = app_con_pase_falso

    next(b for b in at.button if "Renovar el pase" in b.label).click().run()

    assert not at.exception
    assert next(b for b in at.button if "Actualizar precios ahora" in b.label).disabled
    assert not runner.obtener_ejecutor().esta_corriendo()


def test_cancelar_la_renovacion_avisa_que_el_pase_anterior_queda(app_con_pase_falso):
    at, runner = app_con_pase_falso

    next(b for b in at.button if "Renovar el pase" in b.label).click().run()
    next(b for b in at.button if "Cancelar la renovación" in b.label).click().run()

    assert not at.exception
    assert not runner.obtener_ejecutor_pase().esta_corriendo()
    assert any("queda intacto" in w.value for w in at.warning)


def test_una_renovacion_exitosa_lo_confirma_despues_del_rerun(app_con_pase_falso):
    """El aviso se encola y se dibuja en el rerun siguiente, dentro del bloque
    del pase: un `st.success()` antes del rerun parpadea sin llegar a leerse."""
    import sys
    import time

    at, runner = app_con_pase_falso

    ejecutor = runner.obtener_ejecutor_pase()
    ejecutor.comando = [sys.executable, "-c", "print('Pase renovado')"]
    ejecutor.iniciar()
    limite = time.monotonic() + 20
    while ejecutor.esta_corriendo():
        assert time.monotonic() < limite, "el proceso de prueba no terminó"
        time.sleep(0.05)

    at.run()

    assert not at.exception
    assert any("Pase renovado" in e.value for e in at.success)
    assert any("Pase renovado" in t.value for t in at.toast)


def test_una_renovacion_fallida_muestra_el_motivo(app_con_pase_falso):
    """El asistente falla por cosas que solo dice su salida (sin Chrome, ventana
    cerrada, desafío sin resolver): sin mostrarla, el botón parece no hacer nada."""
    import sys
    import time

    at, runner = app_con_pase_falso

    ejecutor = runner.obtener_ejecutor_pase()
    ejecutor.comando = [
        sys.executable,
        "-c",
        "import sys; print('ERROR | Cloudflare no emitió el pase'); sys.exit(1)",
    ]
    ejecutor.iniciar()
    limite = time.monotonic() + 20
    while ejecutor.esta_corriendo():
        assert time.monotonic() < limite, "el proceso de prueba no terminó"
        time.sleep(0.05)

    at.run()

    assert not at.exception
    assert any("No se pudo renovar el pase" in e.value for e in at.error)
    assert any("Cloudflare no emitió el pase" in c.value for c in at.code)


def test_el_atajo_actualiza_solo_card_kingdom(tmp_path, monkeypatch):
    """Con el pase recién renovado, el paso que sigue es bajar el pricelist.

    El atajo lanza la corrida acotada a esa tienda y deja los interruptores del
    tablero en sintonía: si no, el avance mostraría a las otras tiendas
    esperando su turno en una corrida que consulta una sola.
    """
    import sys

    from streamlit.testing.v1 import AppTest

    import src.db as db
    import src.extractors.cardkingdom as cardkingdom
    import src.programacion as programacion
    import src.runner as runner
    from src.extractors.cardkingdom import PaseCloudflare

    engine_temp = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    Base.metadata.create_all(engine_temp)
    Sesion = sessionmaker(bind=engine_temp)

    with Sesion() as sesion:
        registrar_tienda(sesion, "https://www.catlotus.cl")
        registrar_tienda(sesion, "https://www.cardkingdom.com")
        agregar_a_wishlist(sesion, "Defile", "Sheoldred, the Apocalypse")
        sesion.add(TasaCambio(fecha_vigencia=date(2026, 1, 1), valor_clp=800.0))
        sesion.commit()

    monkeypatch.setattr(db, "SessionLocal", Sesion)
    monkeypatch.setattr(db, "engine", engine_temp)
    monkeypatch.setattr(programacion, "_powershell", lambda script: "")
    # Pase recién minteado y caché vieja: es el único caso en que el atajo
    # aparece, porque es el único en que la corrida bajaría un pricelist nuevo.
    monkeypatch.setattr(
        cardkingdom,
        "leer_pase",
        lambda *a, **k: PaseCloudflare("abc", "Chrome/151", datetime.now(timezone.utc)),
    )
    monkeypatch.setattr(runner, "antiguedad_cache_ck", lambda *a, **k: 50.0)
    monkeypatch.setattr(runner, "fecha_pricelist_cache", lambda *a, **k: date(2026, 8, 30))
    monkeypatch.setattr(
        runner, "COMANDO_PIPELINE", [sys.executable, "-c", "import time; time.sleep(30)"]
    )
    monkeypatch.setattr(runner, "LOG_ULTIMA_EJECUCION", tmp_path / "corrida.log")
    runner.reiniciar_ejecutor()

    import streamlit as st
    st.cache_data.clear()

    ruta_dashboard = Path(__file__).resolve().parent.parent / "dashboard.py"
    at = AppTest.from_file(str(ruta_dashboard), default_timeout=120).run()
    assert not at.exception

    try:
        next(b for b in at.button if "solo Card Kingdom" in b.label).click().run()

        assert not at.exception
        ejecutor = runner.obtener_ejecutor()
        assert ejecutor.esta_corriendo()
        assert ejecutor.ultimo_comando[-2:] == ["--tienda", "https://www.cardkingdom.com"]
        # El tablero en vivo dibuja lo que digan los interruptores.
        assert at.session_state[f"{CLAVE_INCLUIR}cardkingdom.com"] is True
        assert at.session_state[f"{CLAVE_INCLUIR}catlotus.cl"] is False
    finally:
        runner.obtener_ejecutor().cancelar()
        runner.reiniciar_ejecutor()


def test_importar_un_mazo_pegado_desde_el_dashboard(app):
    """El flujo completo del importador con una lista pegada (sin red): cargar,
    elegir secciones —por defecto comandante y mazo principal— y dar de alta."""
    at, Sesion = app

    next(t for t in at.text_area if t.label == "…o pega la lista").set_value(
        "Commander\n1 Frodo, Adventurous Hobbit\nDeck\n1 Sol Ring\n10 Forest\nSideboard\n1 Naturalize"
    )
    next(t for t in at.text_input if t.label == "Nombre del mazo (si pegas la lista)").set_value("Frodo")
    next(b for b in at.button if b.label == "Cargar mazo").click().run()
    assert not at.exception

    boton = next(b for b in at.button if b.label.startswith("➕ Agregar"))
    assert boton.label == "➕ Agregar 3 cartas a la wishlist"
    boton.click().run()
    assert not at.exception

    with Sesion() as sesion:
        filas = {w.carta_nombre: w.mazo for w in sesion.query(Wishlist).all()}
    assert filas["Frodo, Adventurous Hobbit"] == "Frodo"
    assert filas["Sol Ring"] == "Frodo"
    assert "Forest" not in filas          # tierra básica
    assert "Naturalize" not in filas      # sideboard, no elegido
