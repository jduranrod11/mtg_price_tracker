"""De cuándo es el benchmark de Card Kingdom que midió cada corrida.

`fact_precios.fecha_extraccion` de las filas de CK dice cuándo corrió el
pipeline, no de cuándo son los precios: con el pase de Cloudflare vencido la
corrida sigue con el caché viejo (Reglas #1). El 2026-09-15 el dashboard
mostraba a cardkingdom.com como recién actualizado con un pricelist del
2026-08-30, tras dos semanas de 403. Estas pruebas fijan que la fecha del
pricelist viaje del archivo a la corrida y de ahí a la analítica.
"""

from datetime import date, datetime, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.db.ejecuciones import abrir_ejecucion, cerrar_ejecucion, obtener_ejecucion
from src.db.models import Base
from src.extractors.cardkingdom import (
    CardKingdomExtractor,
    HORAS_VIDA_PASE,
    PaseCloudflare,
    fecha_pricelist,
    leer_pase,
)
from src.pipeline import _fecha_benchmark
from src.runner import fecha_pricelist_cache

CABECERA_REAL = '{"meta": {"created_at": "2026-08-30 12:08:06", "base_url": "https://www.cardkingdom.com/"}, "data": ['


@pytest.fixture
def session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    sesion = sessionmaker(bind=engine)()
    yield sesion
    sesion.close()


# ---------- Del archivo ----------

def test_la_fecha_sale_del_meta_del_pricelist():
    assert fecha_pricelist({"meta": {"created_at": "2026-08-30 12:08:06"}, "data": []}) == date(2026, 8, 30)


def test_sin_meta_no_hay_fecha():
    assert fecha_pricelist({"data": []}) is None
    assert fecha_pricelist({"meta": {"created_at": "ayer"}, "data": []}) is None


def test_el_extractor_recuerda_la_fecha_al_indexar():
    extractor = CardKingdomExtractor(delay_entre_peticiones=0, tasa_usd_clp=900.0)
    extractor._indexar_datos({"meta": {"created_at": "2026-08-30 12:08:06"}, "data": []})
    assert extractor.pricelist_fecha == date(2026, 8, 30)


def test_el_dashboard_lee_la_fecha_sin_cargar_el_archivo_entero(tmp_path):
    """Son ~70 MB: se lee solo la cabecera, donde va `meta`."""
    cache = tmp_path / "ck_pricelist_cache.json"
    cache.write_text(CABECERA_REAL + "]}", encoding="utf-8")
    assert fecha_pricelist_cache(cache) == date(2026, 8, 30)
    assert fecha_pricelist_cache(tmp_path / "no_existe.json") is None


# ---------- A la corrida ----------

def test_la_corrida_guarda_la_fecha_del_benchmark(session):
    abrir_ejecucion(session, "20260915_120000", tasa_usd_clp=900.0, tiendas_pedidas=2)
    cerrar_ejecucion(
        session, "20260915_120000", tiendas_con_datos=2, filas_cargadas=10,
        benchmark_fecha=date(2026, 8, 30),
    )
    assert obtener_ejecucion(session, "20260915_120000").benchmark_fecha == date(2026, 8, 30)


def test_la_fecha_viene_del_extractor_de_card_kingdom_de_la_corrida():
    ck = CardKingdomExtractor(delay_entre_peticiones=0, tasa_usd_clp=900.0)
    ck._indexar_datos({"meta": {"created_at": "2026-08-30 12:08:06"}, "data": []})
    motores = {"CardKingdomExtractor": {"instancia": ck, "urls": ["https://www.cardkingdom.com"]}}

    assert _fecha_benchmark(motores) == date(2026, 8, 30)
    # Corrida acotada a otras tiendas: no hay benchmark que fechar.
    assert _fecha_benchmark({}) is None


# ---------- El pase ----------

def test_el_pase_sabe_su_edad(tmp_path):
    archivo = tmp_path / "ck_clearance.txt"
    archivo.write_text(
        "cf_clearance=abc\nuser_agent=Mozilla/5.0\nemitido_en=2026-08-30T19:55:25+00:00\n",
        encoding="utf-8",
    )
    pase = leer_pase(archivo)
    assert pase.emitido_en == datetime(2026, 8, 30, 19, 55, 25, tzinfo=timezone.utc)
    assert pase.horas_desde_emision() > HORAS_VIDA_PASE


def test_un_pase_sin_emitido_en_no_tiene_edad(tmp_path):
    """Los pases copiados a mano no traen la marca: no se puede juzgar su edad."""
    archivo = tmp_path / "ck_clearance.txt"
    archivo.write_text("cf_clearance=abc\nuser_agent=Mozilla/5.0\n", encoding="utf-8")
    pase = leer_pase(archivo)
    assert pase.emitido_en is None
    assert pase.horas_desde_emision() is None


def test_un_pase_recien_minteado_esta_dentro_de_su_vida():
    pase = PaseCloudflare("abc", "Mozilla/5.0", datetime.now(timezone.utc))
    assert pase.horas_desde_emision() < 1
