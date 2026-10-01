"""Pruebas del texto con que se reportan los errores de red del extractor."""

import httpx

from src.extractors.base import BaseExtractor


def test_una_excepcion_sin_mensaje_igual_dice_que_paso():
    """Los timeouts de httpx traen `str(e)` vacío: el log quedaba como
    "Error consultando <url>: ." y no se distinguía de una conexión caída."""
    assert str(httpx.ReadTimeout("")) == ""
    assert BaseExtractor._describir_error(httpx.ReadTimeout("")) == "ReadTimeout"


def test_una_excepcion_con_mensaje_lo_conserva_y_le_antepone_el_tipo():
    descripcion = BaseExtractor._describir_error(httpx.ConnectError("conexión rechazada"))
    assert descripcion == "ConnectError: conexión rechazada"
