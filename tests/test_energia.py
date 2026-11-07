"""Mantener el equipo despierto durante una corrida, sin depender de que funcione.

El 2026-11-07 Windows suspendió el equipo por inactividad a mitad de una corrida
y la dejó congelada 4 h 48 min. Las pruebas no llaman a la API real: reemplazan
`_fijar_estado` y miran qué se le pidió.
"""
import pytest

from src.utils import energia


@pytest.fixture
def llamadas(monkeypatch):
    registradas = []

    def falsa(banderas):
        registradas.append(banderas)
        return True

    monkeypatch.setattr(energia, "_fijar_estado", falsa)
    return registradas


def test_pide_no_suspender_y_lo_libera_al_terminar(llamadas):
    with energia.mantener_despierto("una prueba"):
        assert llamadas == [energia.ES_CONTINUOUS | energia.ES_SYSTEM_REQUIRED]
    # Al salir vuelve al estado normal: solo ES_CONTINUOUS, sin requerir el sistema.
    assert llamadas[-1] == energia.ES_CONTINUOUS


def test_lo_libera_aunque_el_trabajo_reviente(llamadas):
    with pytest.raises(RuntimeError):
        with energia.mantener_despierto("una prueba"):
            raise RuntimeError("la corrida abortó")
    assert llamadas[-1] == energia.ES_CONTINUOUS


def test_si_la_api_no_esta_el_trabajo_corre_igual(monkeypatch):
    """Quedarse despierto es una ayuda, no una condición para correr."""
    monkeypatch.setattr(energia, "_fijar_estado", lambda banderas: False)
    hecho = []
    with energia.mantener_despierto("una prueba"):
        hecho.append(True)
    assert hecho == [True]


def test_la_api_real_responde_en_este_sistema():
    """En Windows la llamada real tiene que funcionar; en otro sistema devuelve False."""
    import sys

    activo = energia._fijar_estado(energia.ES_CONTINUOUS | energia.ES_SYSTEM_REQUIRED)
    energia._fijar_estado(energia.ES_CONTINUOUS)
    assert activo is (sys.platform == "win32")
