"""Pase de Cloudflare y refresco del pricelist de Card Kingdom (Regla #1).

El endpoint de Card Kingdom responde con un Managed Challenge a todo cliente
cuya huella TLS no sea la de un navegador real: está medido que devuelve 403
con httpx (HTTP/2 y HTTP/1.1, con y sin headers de Chrome coherentes), con curl
del sistema y desde una IP de EE.UU. Por eso la descarga va con `curl_cffi` y
un `cf_clearance` minteado a mano en el navegador.

Nada de esto sale a la red: se prueban el parseo del pase y las caídas al caché.
"""
import asyncio
import json

import pytest

from src.extractors import cardkingdom as ck
from src.extractors.cardkingdom import CardKingdomExtractor, PaseVencido, leer_pase


PRICELIST = {
    "meta": {"created_at": "2026-08-29 19:07:43"},
    "data": [{
        "name": "Sol Ring", "edition": "Commander 2021", "is_foil": "false",
        "url": "mtg/commander-2021/sol-ring", "price_retail": "2.99",
        "condition_values": {"nm_price": "2.99", "nm_qty": 4,
                             "ex_price": "2.39", "ex_qty": 7},
    }],
}


def _escribir(tmp_path, texto):
    ruta = tmp_path / "ck_clearance.txt"
    ruta.write_text(texto, encoding="utf-8")
    return ruta


def test_lee_cookie_y_user_agent(tmp_path):
    ruta = _escribir(tmp_path, "cf_clearance=abc123\nuser_agent=Mozilla/5.0 Chrome/152\n")
    pase = leer_pase(ruta)
    assert pase.cf_clearance == "abc123"
    assert pase.user_agent == "Mozilla/5.0 Chrome/152"


def test_saca_las_comillas_que_agrega_la_consola_de_chrome(tmp_path):
    """`navigator.userAgent` en la consola imprime el string entrecomillado.

    Copiado tal cual, las comillas viajan dentro del valor y Cloudflare —que ata
    el pase al User-Agent exacto— devuelve un 403 idéntico al de una cookie
    vencida. Pasó de verdad y costó un diagnóstico equivocado.
    """
    ruta = _escribir(
        tmp_path,
        "cf_clearance='abc123'\n"
        "user_agent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/152.0.0.0 Safari/537.36'\n",
    )
    pase = leer_pase(ruta)
    assert pase.cf_clearance == "abc123"
    assert pase.user_agent.startswith("Mozilla/5.0")
    assert "'" not in pase.user_agent


def test_ignora_comentarios_y_lineas_vacias(tmp_path):
    ruta = _escribir(tmp_path, "# pase de Cloudflare\n\ncf_clearance=x\nuser_agent=y\n")
    assert leer_pase(ruta).cf_clearance == "x"


def test_sin_archivo_no_hay_pase(tmp_path):
    assert leer_pase(tmp_path / "no_existe.txt") is None


@pytest.mark.parametrize("contenido", [
    "cf_clearance=solo_cookie\n",
    "user_agent=solo_ua\n",
    "cf_clearance=\nuser_agent=\n",
])
def test_un_pase_incompleto_no_sirve(tmp_path, contenido):
    assert leer_pase(_escribir(tmp_path, contenido)) is None


def _extractor(tmp_path):
    ex = CardKingdomExtractor(delay_entre_peticiones=0, tasa_usd_clp=1000.0)
    ex.cache_file = str(tmp_path / "ck_pricelist_cache.json")
    return ex


def test_el_cache_se_escribe_de_forma_atomica(tmp_path):
    """65 MB escritos sobre el archivo definitivo dejan un JSON truncado si la
    corrida se corta, y ahí se pierde también el caché viejo, que servía."""
    ex = _extractor(tmp_path)
    ex._guardar_cache(PRICELIST)

    assert json.loads(open(ex.cache_file, encoding="utf-8").read())["data"]
    assert not list(tmp_path.glob("*.parcial"))


def test_sin_pase_se_cae_al_cache_viejo(tmp_path, monkeypatch):
    """Regla #1: un caché viejo es mejor que ninguno. Sin benchmark el día
    entero queda en "⚪ Sin Ref." con la corrida marcada como exitosa."""
    ex = _extractor(tmp_path)
    ex._guardar_cache(PRICELIST)
    import os
    viejo = os.path.getmtime(ex.cache_file) - 48 * 3600
    os.utime(ex.cache_file, (viejo, viejo))

    monkeypatch.setattr(ck, "leer_pase", lambda *a, **k: None)
    asyncio.run(ex._descargar_base_datos())

    assert "sol ring" in ex.ck_data_index


def test_un_pase_vencido_no_borra_el_cache(tmp_path, monkeypatch):
    """El 403 por cookie vencida se distingue de un error de red porque el
    remedio es otro: renovar el pase, no reintentar."""
    ex = _extractor(tmp_path)
    ex._guardar_cache(PRICELIST)
    import os
    viejo = os.path.getmtime(ex.cache_file) - 48 * 3600
    os.utime(ex.cache_file, (viejo, viejo))

    monkeypatch.setattr(ck, "leer_pase", lambda *a, **k: ck.PaseCloudflare("x", "y"))

    def _vencido(self, pase):
        raise PaseVencido("403")

    monkeypatch.setattr(CardKingdomExtractor, "_descargar_pricelist", _vencido)
    asyncio.run(ex._descargar_base_datos())

    assert "sol ring" in ex.ck_data_index
    assert json.loads(open(ex.cache_file, encoding="utf-8").read())["data"]


def test_un_cache_fresco_no_dispara_descarga(tmp_path, monkeypatch):
    ex = _extractor(tmp_path)
    ex._guardar_cache(PRICELIST)

    def _no_deberia(*a, **k):
        raise AssertionError("no debe salir a la red con el caché fresco")

    monkeypatch.setattr(ck, "leer_pase", _no_deberia)
    asyncio.run(ex._descargar_base_datos())

    assert "sol ring" in ex.ck_data_index
