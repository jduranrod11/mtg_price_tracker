"""Pruebas del asistente que renueva el pase de Cloudflare.

No abren el navegador: se prueban las funciones puras (cosecha de la cookie,
escritura del archivo) y el contrato con `leer_pase`, que es el consumidor real.
La renovación de verdad se verifica a mano, como el resto de lo que sale a la red.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.renovar_pase import (
    RenovacionFallida,
    _cookie_clearance,
    _escribir_pase,
    _esperar_pase,
)
from src.extractors.cardkingdom import leer_pase


class ContextoFalso:
    """Lo mínimo del contexto de Playwright que usa el asistente."""

    def __init__(self, cookies):
        self._cookies = cookies

    def cookies(self):
        return self._cookies


class PaginaFalsa:
    def __init__(self, cerrada=False):
        self._cerrada = cerrada

    def is_closed(self):
        return self._cerrada


def test_la_cookie_se_busca_por_nombre_entre_todas_las_del_sitio():
    contexto = ContextoFalso(
        [
            {"name": "_ga", "value": "GA1.2.3", "domain": ".cardkingdom.com"},
            {"name": "cf_clearance", "value": "abc123", "domain": ".cardkingdom.com"},
        ]
    )

    assert _cookie_clearance(contexto) == "abc123"


def test_se_descarta_el_cf_clearance_de_cloudflare_y_se_toma_el_del_sitio():
    """Regresión: la visita deja DOS cookies con este nombre y la de
    `.cloudflare.com` viene primero. Quedarse con esa daba un 403 con un pase
    de 17 segundos de vida, idéntico al de una cookie vencida."""
    contexto = ContextoFalso(
        [
            {"name": "cf_clearance", "value": "de-la-plataforma", "domain": ".cloudflare.com"},
            {"name": "cf_clearance", "value": "el-que-sirve", "domain": ".cardkingdom.com"},
        ]
    )

    assert _cookie_clearance(contexto) == "el-que-sirve"


def test_sin_cookie_de_cloudflare_devuelve_vacio():
    assert _cookie_clearance(ContextoFalso([{"name": "_ga", "value": "x", "domain": ".x.cl"}])) == ""


def test_solo_la_cookie_de_cloudflare_no_alcanza():
    """Si únicamente está la de la plataforma, el pase todavía no se emitió."""
    contexto = ContextoFalso(
        [{"name": "cf_clearance", "value": "de-la-plataforma", "domain": ".cloudflare.com"}]
    )

    assert _cookie_clearance(contexto) == ""


def test_el_pase_escrito_es_el_que_lee_el_extractor(tmp_path):
    """El formato es contrato con `leer_pase`: si no lo lee, el archivo no sirve."""
    ruta = tmp_path / "ck_clearance.txt"
    _escribir_pase(ruta, "abc123", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/152")

    pase = leer_pase(ruta)
    assert pase is not None
    assert pase.cf_clearance == "abc123"
    assert pase.user_agent.endswith("Chrome/152")


def test_se_anota_cuando_se_emitio_el_pase(tmp_path):
    """`emitido_en` es lo que falta para medir cuánto dura el pase de verdad."""
    ruta = tmp_path / "ck_clearance.txt"
    _escribir_pase(ruta, "abc123", "Chrome/152")

    contenido = ruta.read_text(encoding="utf-8")
    assert "emitido_en=" in contenido
    # La clave extra no puede romper al lector, que solo conoce las otras dos.
    assert leer_pase(ruta) is not None


def test_una_ventana_cerrada_a_mano_se_reporta_como_tal():
    """Distinto de agotar el plazo: acá la persona canceló y hay que decirlo."""
    with pytest.raises(RenovacionFallida, match="Cerraste la ventana"):
        _esperar_pase(PaginaFalsa(cerrada=True), ContextoFalso([]), espera_max=5)


def test_si_no_llega_la_cookie_se_devuelve_vacio_y_no_se_toca_el_archivo():
    assert _esperar_pase(PaginaFalsa(), ContextoFalso([]), espera_max=0) == ""


def test_la_cookie_que_aparece_a_mitad_de_la_espera_se_cosecha():
    """Cloudflare puede tardar: el sondeo tiene que verla cuando aparezca."""
    contexto = ContextoFalso([])

    class PaginaQuePublica(PaginaFalsa):
        def is_closed(self):
            contexto._cookies = [{"name": "cf_clearance", "value": "tardio", "domain": ".cardkingdom.com"}]
            return False

    assert _esperar_pase(PaginaQuePublica(), contexto, espera_max=5) == "tardio"
