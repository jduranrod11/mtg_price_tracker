"""Lo que vale para toda la suite."""
import pytest


@pytest.fixture(autouse=True)
def sin_gmail(monkeypatch, tmp_path):
    """La suite no sale a la red: aunque exista `gmail.env` en la máquina, el bot
    de las pruebas no revisa los borradores de verdad (`src/correo_whatsapp.py`)."""
    import src.correo_whatsapp as correo

    monkeypatch.setattr(correo, "ARCHIVO_CONFIG", tmp_path / "gmail.env.no-existe")


@pytest.fixture(autouse=True)
def sin_sondeo_real(monkeypatch, tmp_path):
    """Un sondeo real corriendo en la máquina no hace esperar al pipeline de las
    pruebas, y las pruebas no dejan su cerrojo en la raíz del proyecto."""
    import src.cerrojo_sondeo as cerrojo

    monkeypatch.setattr(cerrojo, "ARCHIVO_SONDEO", tmp_path / "sondeo_en_curso.json")
