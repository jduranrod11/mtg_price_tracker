"""Pruebas de la etapa de carga del pipeline (`src.pipeline`).

No tocan la red: alimentan `cargar_precios` con registros con la misma forma
que devuelve `BaseExtractor._construir_resultado` y verifican tanto el
resultado en `fact_precios` como que la carga ya no haga N+1.
"""

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

from src.db.ejecuciones import abrir_ejecucion
from src.db.models import Base, Carta, HistorialPrecio, Tienda
from src.pipeline import cargar_precios, sincronizar_dimensiones

TIENDAS = ["https://www.oasisgames.cl", "https://cardnexus.cl"]
CARTAS = {"Defile": "Sheoldred, the Apocalypse", "Skullclamp": "The Unbeatable Squirrel Girl"}
RUN_ID = "20260821_120000"


@pytest.fixture
def session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    sesion = sessionmaker(bind=engine)()
    sincronizar_dimensiones(sesion, TIENDAS, CARTAS)
    # `fact_precios.ejecucion_id` es clave foránea contra `dim_ejecucion` y las
    # FK se aplican de verdad (PRAGMA en `src/db/session.py`): cargar hechos de
    # una corrida que nunca se abrió es exactamente lo que la FK impide.
    abrir_ejecucion(sesion, RUN_ID, tasa_usd_clp=950.0, tiendas_pedidas=len(TIENDAS))
    yield sesion
    sesion.close()


def _registro(tienda: str, carta: str, titulo: str, precio: float, **extra) -> dict:
    return {
        "tienda_url": tienda,
        "carta_nombre": carta,
        "titulo_tienda": titulo,
        "precio_clp": precio,
        "stock": extra.get("stock"),
        "url_oferta": extra.get("url_oferta"),
    }


def contar_consultas(session) -> list:
    """Acumula el SQL emitido por la sesión, para auditar el N+1."""
    sentencias: list = []
    event.listen(
        session.get_bind(),
        "before_cursor_execute",
        lambda conn, cursor, statement, *args: sentencias.append(statement),
    )
    return sentencias


def test_carga_resuelve_las_claves_de_las_dimensiones(session):
    cargar_precios(
        session,
        [
            _registro(TIENDAS[0], "Defile", "Defile [Dark Ascension] - NM", 500.0),
            _registro(TIENDAS[1], "Skullclamp", "Skullclamp [Double Masters] - Foil NM", 12000.0),
        ],
        RUN_ID,
    )

    filas = session.execute(select(HistorialPrecio)).scalars().all()
    assert len(filas) == 2

    id_oasis = session.query(Tienda.id).filter_by(url_base=TIENDAS[0]).scalar()
    id_defile = session.query(Carta.id).filter_by(nombre="Defile").scalar()
    defile = next(f for f in filas if f.precio_clp == 500.0)
    assert (defile.tienda_id, defile.carta_id) == (id_oasis, id_defile)
    assert defile.ejecucion_id == RUN_ID
    assert defile.edicion == "Dark Ascension"
    assert defile.fecha_extraccion is not None  # el default del modelo sigue aplicando

    skullclamp = next(f for f in filas if f.precio_clp == 12000.0)
    assert skullclamp.acabado == "Foil"


def test_descarta_estados_e_idiomas_fuera_del_alcance(session):
    insertadas = cargar_precios(
        session,
        [
            _registro(TIENDAS[0], "Defile", "Defile [Dark Ascension] - NM", 500.0),
            _registro(TIENDAS[0], "Defile", "Defile [Dark Ascension] - Heavily Played", 200.0),
            _registro(TIENDAS[0], "Defile", "Defile [Dark Ascension] - NM Japanese", 900.0),
        ],
        RUN_ID,
    )

    assert insertadas == 1
    assert session.query(HistorialPrecio).count() == 1


def test_un_registro_huerfano_no_tumba_la_corrida(session):
    """Antes `carta.id` sobre None reventaba y se perdía la carga completa."""
    insertadas = cargar_precios(
        session,
        [
            _registro("https://tienda-desconocida.cl", "Defile", "Defile [DKA] - NM", 500.0),
            _registro(TIENDAS[0], "Carta Que No Rastreamos", "Carta Que No Rastreamos - NM", 300.0),
            _registro(TIENDAS[0], "Defile", "Defile [Dark Ascension] - NM", 700.0),
        ],
        RUN_ID,
    )

    assert insertadas == 1
    assert session.query(HistorialPrecio).one().precio_clp == 700.0


def test_la_carga_no_consulta_una_vez_por_fila(session):
    """Regresión del N+1: el SQL emitido no debe crecer con el número de filas."""
    registros = [
        _registro(TIENDAS[i % 2], "Defile", f"Defile [Dark Ascension] - NM #{i}", 100.0 + i)
        for i in range(200)
    ]

    sentencias = contar_consultas(session)
    cargar_precios(session, registros, RUN_ID)

    selects = [s for s in sentencias if s.lstrip().upper().startswith("SELECT")]
    # Dos SELECT: uno por dimensión precargada. La versión anterior emitía 400.
    assert len(selects) == 2
    assert session.query(HistorialPrecio).count() == 200


def test_sincronizar_dimensiones_es_idempotente_y_actualiza_el_mazo(session):
    sincronizar_dimensiones(session, TIENDAS, {**CARTAS, "Defile": "Otro Mazo"})

    assert session.query(Tienda).count() == len(TIENDAS)
    assert session.query(Carta).count() == len(CARTAS)
    assert session.query(Carta).filter_by(nombre="Defile").one().mazo == "Otro Mazo"


def test_sincronizar_dimensiones_hereda_el_tipo_de_la_wishlist(session):
    """`dim_cartas.tipo` sale de `dim_wishlist`; un nombre que no está ahí
    (una corrida acotada a mano) es una carta."""
    from src.db.wishlist import TIPO_TOKEN, agregar_a_wishlist

    agregar_a_wishlist(session, "Bird", tipo=TIPO_TOKEN, generado_por="Swan Song")
    sincronizar_dimensiones(session, TIENDAS, {**CARTAS, "Bird Token": None})

    assert session.query(Carta).filter_by(nombre="Bird Token").one().tipo == "token"
    assert session.query(Carta).filter_by(nombre="Defile").one().tipo == "carta"


def test_la_tasa_de_la_corrida_baja_hasta_el_extractor_de_card_kingdom():
    """Regresión: la tasa se resuelve por corrida desde `dim_tasa_cambio` y
    viaja por parámetro. Si alguien vuelve a leerla de una constante, este
    valor dejaría de propagarse."""
    from src.extractors.factory import ExtractorFactory

    ck = ExtractorFactory.obtener_extractor("https://www.cardkingdom.com", 973.5)
    assert ck.tasa_usd_clp == 973.5

    # El resto de las tiendas cotiza en CLP y la ignora, pero se instancia igual.
    shopify = ExtractorFactory.obtener_extractor("https://www.oasisgames.cl", 973.5)
    assert shopify.__class__.__name__ == "ShopifyExtractor"


def test_agrupar_tiendas_por_motor_propaga_la_tasa():
    from src.pipeline import agrupar_tiendas_por_motor

    grupos = agrupar_tiendas_por_motor(
        ["https://www.cardkingdom.com", "https://www.oasisgames.cl"], 973.5
    )

    assert grupos["CardKingdomExtractor"]["instancia"].tasa_usd_clp == 973.5


def _pipeline_sobre_base_temporal(monkeypatch):
    """Apunta el pipeline a una base en memoria, sin tocar `mtg_tracker.db`."""
    from src import pipeline

    engine_temp = create_engine("sqlite://")
    Base.metadata.create_all(engine_temp)
    monkeypatch.setattr(pipeline, "engine", engine_temp)
    monkeypatch.setattr(pipeline, "SessionLocal", sessionmaker(bind=engine_temp))
    return pipeline, engine_temp


def test_el_pipeline_aborta_ruidosamente_sin_wishlist(monkeypatch):
    """Una corrida sin cartas escribiría cero filas sin romper nada visible:
    tiene que fallar con excepción, no anotarse en el log y salir 'exitosa'."""
    from src.db.tiendas import registrar_tienda
    from src.db.wishlist import WishlistVacia

    pipeline, engine_temp = _pipeline_sobre_base_temporal(monkeypatch)
    # Una tienda sin extractor asociado: alcanza para pasar el chequeo de
    # tiendas activas sin que la corrida llegue a salir a la red.
    with sessionmaker(bind=engine_temp)() as sesion:
        registrar_tienda(sesion, "https://ejemplo.cl")

    with pytest.raises(WishlistVacia):
        pipeline.ejecutar_pipeline(generar_reporte_final=False)


def test_el_pipeline_aborta_ruidosamente_sin_tasa(monkeypatch):
    """Sin tasa no se puede convertir el benchmark de CK: antes de inventar un
    valor, la corrida se cae."""
    from src.db.tasas import TasaCambioNoDisponible
    from src.db.tiendas import registrar_tienda
    from src.db.wishlist import agregar_a_wishlist

    pipeline, engine_temp = _pipeline_sobre_base_temporal(monkeypatch)
    with sessionmaker(bind=engine_temp)() as sesion:
        registrar_tienda(sesion, "https://ejemplo.cl")
        agregar_a_wishlist(sesion, "Defile", "Sheoldred, the Apocalypse")

    with pytest.raises(TasaCambioNoDisponible):
        pipeline.ejecutar_pipeline(generar_reporte_final=False)


def test_main_acepta_repetir_tienda_en_la_linea_de_comandos():
    """El dashboard lanza `main.py --tienda ... --tienda ...`; si el parseo
    cambia, la selección se pierde en silencio y se recorren todas."""
    from main import parsear_argumentos

    args = parsear_argumentos(["--tienda", "https://a.cl", "--tienda", "https://b.cl"])
    assert args.tiendas == ["https://a.cl", "https://b.cl"]


def test_main_sin_argumentos_no_acota_las_tiendas():
    from main import parsear_argumentos

    assert parsear_argumentos([]).tiendas is None


# --- Grano declarado de `fact_precios` --------------------------------------

def test_las_ofertas_identicas_se_colapsan_sumando_el_stock(session):
    """Dos vendedores del marketplace con la misma carta al mismo precio son
    indistinguibles en `fact_precios`: entran como una fila con stock 3.

    Antes entraban las dos y la base terminó con 607 filas idénticas, sin forma
    de saber si eran copias reales o un duplicado de la extracción.
    """
    insertadas = cargar_precios(
        session,
        [
            _registro(TIENDAS[0], "Defile", "Defile [Dark Ascension] - NM", 500.0, stock=1),
            _registro(TIENDAS[0], "Defile", "Defile [Dark Ascension] - NM", 500.0, stock=2),
        ],
        RUN_ID,
    )

    assert insertadas == 1
    assert session.query(HistorialPrecio).one().stock == 3


def test_el_mismo_precio_sin_stock_declarado_no_inventa_cantidades(session):
    """None es "la tienda no publica la cantidad", no cero: sumar Nones daría
    cero y cero significa agotado."""
    cargar_precios(
        session,
        [
            _registro(TIENDAS[0], "Defile", "Defile [Dark Ascension] - NM", 500.0),
            _registro(TIENDAS[0], "Defile", "Defile [Dark Ascension] - NM", 500.0),
        ],
        RUN_ID,
    )

    assert session.query(HistorialPrecio).one().stock is None


def test_la_misma_impresion_a_precios_distintos_son_ofertas_distintas(session):
    """El precio es parte del grano a propósito: catlotus lista 10 copias de la
    misma impresión entre $750 y $4.150, y aplanarlas al mínimo borraría la
    dispersión que dice si el mejor precio es una ganga aislada."""
    insertadas = cargar_precios(
        session,
        [
            _registro(TIENDAS[0], "Defile", "Defile [Dark Ascension] - NM", 750.0),
            _registro(TIENDAS[0], "Defile", "Defile [Dark Ascension] - NM", 4150.0),
        ],
        RUN_ID,
    )

    assert insertadas == 2
    assert sorted(f.precio_clp for f in session.query(HistorialPrecio)) == [750.0, 4150.0]


def test_el_stock_y_el_enlace_llegan_hasta_la_tabla(session):
    """Los dos datos que los extractores tenían en la mano y tiraban."""
    cargar_precios(
        session,
        [
            _registro(
                TIENDAS[0], "Defile", "Defile [Dark Ascension] - NM", 500.0,
                stock=4, url_oferta="https://www.oasisgames.cl/products/defile?variant=1",
            )
        ],
        RUN_ID,
    )

    fila = session.query(HistorialPrecio).one()
    assert fila.stock == 4
    assert fila.url_oferta == "https://www.oasisgames.cl/products/defile?variant=1"


def test_al_colapsar_se_conserva_algun_enlace(session):
    """Una de las dos ofertas idénticas puede no traer enlace; quedarse sin
    ninguno sería peor que quedarse con el de cualquiera."""
    cargar_precios(
        session,
        [
            _registro(TIENDAS[0], "Defile", "Defile [Dark Ascension] - NM", 500.0),
            _registro(
                TIENDAS[0], "Defile", "Defile [Dark Ascension] - NM", 500.0,
                url_oferta="https://www.oasisgames.cl/products/defile",
            ),
        ],
        RUN_ID,
    )

    assert session.query(HistorialPrecio).one().url_oferta == (
        "https://www.oasisgames.cl/products/defile"
    )


def test_la_base_rechaza_una_oferta_repetida_de_la_misma_corrida(session):
    """El índice único es lo que hace cumplir el grano: si la agregación de la
    carga se rompiera, la base tiene que frenar el duplicado igual."""
    from sqlalchemy.exc import IntegrityError

    cargar_precios(
        session,
        [_registro(TIENDAS[0], "Defile", "Defile [Dark Ascension] - NM", 500.0)],
        RUN_ID,
    )

    fila = session.query(HistorialPrecio).one()
    session.add(
        HistorialPrecio(
            ejecucion_id=fila.ejecucion_id, carta_id=fila.carta_id, tienda_id=fila.tienda_id,
            edicion=fila.edicion, idioma=fila.idioma, acabado=fila.acabado,
            estado=fila.estado, variantes=fila.variantes, precio_clp=fila.precio_clp,
        )
    )

    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()


def test_una_corrida_no_registrada_no_puede_cargar_hechos(session):
    """`ejecucion_id` es clave foránea contra `dim_ejecucion` y las FK se
    aplican de verdad: sin corrida abierta no hay hechos que valgan."""
    from sqlalchemy.exc import IntegrityError

    with pytest.raises(IntegrityError):
        cargar_precios(
            session,
            [_registro(TIENDAS[0], "Defile", "Defile [Dark Ascension] - NM", 500.0)],
            "20991231_235959",
        )
    session.rollback()


def test_la_corrida_queda_registrada_de_punta_a_punta(monkeypatch):
    """El pipeline completo sobre una tienda sin extractor: no sale a la red,
    pero deja la corrida abierta, cerrada y con su tasa.

    Que quede como `parcial` es el punto: se pidió una tienda y no trajo una
    sola fila. Hoy eso avanzaba el snapshot vigente sin dejar rastro.
    """
    from datetime import date

    from src.db import ejecuciones
    from src.db.ejecuciones import obtener_ejecucion
    from src.db.tasas import registrar_tasa
    from src.db.tiendas import registrar_tienda
    from src.db.wishlist import agregar_a_wishlist

    pipeline, engine_temp = _pipeline_sobre_base_temporal(monkeypatch)
    with sessionmaker(bind=engine_temp)() as sesion:
        registrar_tienda(sesion, "https://ejemplo.cl")
        agregar_a_wishlist(sesion, "Defile", "Sheoldred, the Apocalypse")
        registrar_tasa(sesion, date(2026, 1, 1), 973.5)

    run_id = pipeline.ejecutar_pipeline(generar_reporte_final=False)

    with sessionmaker(bind=engine_temp)() as sesion:
        corrida = obtener_ejecucion(sesion, run_id)
        assert corrida is not None
        assert corrida.tasa_usd_clp == 973.5
        assert corrida.modo == ejecuciones.COMPLETA
        assert corrida.tiendas_pedidas == 1
        assert corrida.tiendas_con_datos == 0
        assert corrida.filas_cargadas == 0
        assert corrida.estado == ejecuciones.PARCIAL
        assert corrida.fin_utc is not None


def test_una_corrida_acotada_se_registra_como_seleccion(monkeypatch):
    """`--tienda` y el selector del dashboard no recorren todo: la corrida tiene
    que decir que fue acotada, o parecerá una corrida completa a la que le
    faltaron tiendas."""
    from datetime import date

    from src.db import ejecuciones
    from src.db.ejecuciones import obtener_ejecucion
    from src.db.tasas import registrar_tasa
    from src.db.tiendas import registrar_tienda
    from src.db.wishlist import agregar_a_wishlist

    pipeline, engine_temp = _pipeline_sobre_base_temporal(monkeypatch)
    with sessionmaker(bind=engine_temp)() as sesion:
        registrar_tienda(sesion, "https://ejemplo.cl")
        registrar_tienda(sesion, "https://otra.cl")
        agregar_a_wishlist(sesion, "Defile", "Sheoldred, the Apocalypse")
        registrar_tasa(sesion, date(2026, 1, 1), 973.5)

    run_id = pipeline.ejecutar_pipeline(
        tiendas_target=["https://ejemplo.cl"], generar_reporte_final=False
    )

    with sessionmaker(bind=engine_temp)() as sesion:
        corrida = obtener_ejecucion(sesion, run_id)
        assert corrida.modo == ejecuciones.SELECCION
        assert corrida.tiendas_pedidas == 1


def test_una_corrida_que_revienta_queda_marcada_como_fallida(monkeypatch):
    """Sin esto, una corrida que murió a mitad de camino es indistinguible de
    una que anduvo bien pero no encontró nada."""
    from datetime import date

    from src.db import ejecuciones
    from src.db.ejecuciones import obtener_ejecucion
    from src.db.tasas import registrar_tasa
    from src.db.tiendas import registrar_tienda
    from src.db.wishlist import agregar_a_wishlist

    pipeline, engine_temp = _pipeline_sobre_base_temporal(monkeypatch)
    with sessionmaker(bind=engine_temp)() as sesion:
        registrar_tienda(sesion, "https://ejemplo.cl")
        agregar_a_wishlist(sesion, "Defile", "Sheoldred, the Apocalypse")
        registrar_tasa(sesion, date(2026, 1, 1), 973.5)

    def explotar(*args, **kwargs):
        raise RuntimeError("la red se cayó a mitad de corrida")

    monkeypatch.setattr(pipeline, "agrupar_tiendas_por_motor", explotar)

    run_id = pipeline.ejecutar_pipeline(generar_reporte_final=False)

    with sessionmaker(bind=engine_temp)() as sesion:
        assert obtener_ejecucion(sesion, run_id).estado == ejecuciones.FALLIDA


# --- Cobertura por tienda ---------------------------------------------------

def test_la_cobertura_registra_tambien_a_la_tienda_que_no_trajo_nada(session):
    """La tienda que se cayó es justo la que hay que anotar: si solo miráramos
    los resultados extraídos no tendría ninguna fila y su corrida degradada
    seguiría pasando por buena."""
    from src.db.models import CorridaTienda
    from src.pipeline import registrar_cobertura

    datos = [
        _registro(TIENDAS[0], "Defile", "Defile [Dark Ascension] - NM", 500.0),
        _registro(TIENDAS[0], "Defile", "Defile [Dark Ascension] - NM", 750.0),
    ]
    cobertura = registrar_cobertura(session, datos, RUN_ID, TIENDAS, cartas_buscadas=2)

    assert cobertura == {TIENDAS[0]: 1, TIENDAS[1]: 0}

    filas = {c.tienda_id: c for c in session.query(CorridaTienda).all()}
    assert len(filas) == 2

    id_oasis = session.query(Tienda.id).filter_by(url_base=TIENDAS[0]).scalar()
    assert filas[id_oasis].cartas_con_oferta == 1   # dos ofertas, una sola carta
    assert filas[id_oasis].ofertas == 2
    assert filas[id_oasis].cartas_buscadas == 2

    id_nexus = session.query(Tienda.id).filter_by(url_base=TIENDAS[1]).scalar()
    assert filas[id_nexus].cartas_con_oferta == 0
    assert filas[id_nexus].ofertas == 0


def test_la_corrida_completa_deja_su_cobertura(monkeypatch):
    """De punta a punta: la corrida sin extractor no trae nada y tiene que
    quedar registrada con cobertura cero, no sin fila."""
    from datetime import date

    from src.db.models import CorridaTienda
    from src.db.tasas import registrar_tasa
    from src.db.tiendas import registrar_tienda
    from src.db.wishlist import agregar_a_wishlist

    pipeline, engine_temp = _pipeline_sobre_base_temporal(monkeypatch)
    with sessionmaker(bind=engine_temp)() as sesion:
        registrar_tienda(sesion, "https://ejemplo.cl")
        agregar_a_wishlist(sesion, "Defile", "Sheoldred, the Apocalypse")
        registrar_tasa(sesion, date(2026, 1, 1), 973.5)

    run_id = pipeline.ejecutar_pipeline(generar_reporte_final=False)

    with sessionmaker(bind=engine_temp)() as sesion:
        fila = sesion.query(CorridaTienda).filter_by(ejecucion_id=run_id).one()
        assert (fila.cartas_buscadas, fila.cartas_con_oferta, fila.ofertas) == (1, 0, 0)


def test_el_pipeline_no_arranca_si_hay_otra_corrida_viva(monkeypatch):
    """El cerrojo entre procesos: una corrida programada que cae encima de una
    lanzada desde el dashboard tiene que abortar ruidosamente, no escribir un
    segundo snapshot del mismo día. `forzar` lo salta."""
    from datetime import date

    from src.db import ejecuciones
    from src.db.ejecuciones import abrir_ejecucion, obtener_ejecucion
    from src.db.tasas import registrar_tasa
    from src.db.tiendas import registrar_tienda
    from src.db.wishlist import agregar_a_wishlist

    pipeline, engine_temp = _pipeline_sobre_base_temporal(monkeypatch)
    with sessionmaker(bind=engine_temp)() as sesion:
        registrar_tienda(sesion, "https://ejemplo.cl")
        agregar_a_wishlist(sesion, "Defile", "Sheoldred, the Apocalypse")
        registrar_tasa(sesion, date(2026, 1, 1), 973.5)
        abrir_ejecucion(sesion, "20260915_120000", tasa_usd_clp=973.5, tiendas_pedidas=1)

    with pytest.raises(ejecuciones.CorridaEnCurso):
        pipeline.ejecutar_pipeline(generar_reporte_final=False)

    # No se abrió ninguna corrida nueva.
    with sessionmaker(bind=engine_temp)() as sesion:
        assert len(ejecuciones.listar_ejecuciones(sesion)) == 1

    run_id = pipeline.ejecutar_pipeline(generar_reporte_final=False, forzar=True)
    with sessionmaker(bind=engine_temp)() as sesion:
        assert obtener_ejecucion(sesion, run_id) is not None
