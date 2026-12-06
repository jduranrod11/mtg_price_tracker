"""Lo que vale para toda la suite."""
import pytest


@pytest.fixture(autouse=True)
def sin_login(monkeypatch, tmp_path):
    """Aunque exista `auth.env` en la máquina, la app de las pruebas no pide login: las de cuentas
    pasan su `ConfigAuth` a `crear_app` (`tests/test_cuentas.py`)."""
    import src.api.acceso as acceso

    monkeypatch.setattr(acceso, "ARCHIVO_CONFIG", tmp_path / "auth.env.no-existe")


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


@pytest.fixture(autouse=True)
def sin_respaldo_real(monkeypatch, tmp_path):
    """Las pruebas no dejan respaldos ni revisiones de índices en la carpeta real,
    aunque exista `respaldo.env` en la máquina."""
    import src.db.indices as indices
    import src.db.respaldo as respaldo

    monkeypatch.setattr(respaldo, "ARCHIVO_CONFIG", tmp_path / "respaldo.env.no-existe")
    monkeypatch.setattr(respaldo, "CARPETA_POR_DEFECTO", tmp_path / "respaldos")
    monkeypatch.setattr(indices, "CARPETA_REVISIONES", tmp_path / "indices")


@pytest.fixture(autouse=True)
def sin_catalogo_real(monkeypatch):
    """La suite no lee el `catalogo_scryfall.db` de la máquina: con él, las imágenes salen del
    catálogo (sin red) y una prueba daría distinto en producción que en un worktree. Las que
    necesitan un catálogo arman uno temporal y reemplazan esto. Tampoco hereda una pausa de
    Scryfall de otra prueba."""
    import src.api.rutas.imagenes as imagenes
    import src.db.catalogo as db_catalogo

    monkeypatch.setattr(db_catalogo, "sesion_si_hay_catalogo", lambda: None)
    monkeypatch.setattr(imagenes, "_pausa_hasta", [0.0])


@pytest.fixture(autouse=True)
def sin_edhtop16_real(monkeypatch, tmp_path):
    """EDHTop16 nunca sale a la red ni toca el caché de la máquina: su sitio apunta a un puerto
    cerrado (las pruebas que lo necesitan reemplazan `requests.get`)."""
    from src import edhtop16

    monkeypatch.setattr(edhtop16, "ARCHIVO_CACHE", tmp_path / "cache_edhtop16.json")
    monkeypatch.setattr(edhtop16, "SITIO", "http://127.0.0.1:9")
    monkeypatch.setattr(edhtop16, "PAUSA_ENTRE_PEDIDOS", 0)
    monkeypatch.setattr(edhtop16, "_ultimo_fallo", [float("-inf")])


@pytest.fixture(autouse=True)
def sin_edhrec_real(monkeypatch, tmp_path):
    """Las páginas de EDHREC no tocan el caché de la máquina ni heredan el bloqueo de otra prueba
    (las que piden una página reemplazan `consultar` o `requests.get`; sin arquetipos, armar no
    pide las páginas de arquetipo ni el mazo promedio)."""
    from src import edhrec

    monkeypatch.setattr(edhrec, "ARCHIVO_CACHE", tmp_path / "cache_edhrec.json")
    monkeypatch.setattr(edhrec, "_ultimo_fallo", [float("-inf")])


@pytest.fixture(autouse=True)
def sin_spellbook_real(monkeypatch, tmp_path):
    """Commander Spellbook no sale a la red ni toca el caché de la máquina: su URL apunta a un puerto
    cerrado (armar le consulta los combos de las candidatas; las pruebas que lo necesitan reemplazan
    `consultar`)."""
    from src import spellbook

    monkeypatch.setattr(spellbook, "ARCHIVO_CACHE", tmp_path / "cache_spellbook.json")
    monkeypatch.setattr(spellbook, "URL", "http://127.0.0.1:9/estimate-bracket")
    monkeypatch.setattr(spellbook, "_ultimo_fallo", [float("-inf")])
    # Más rápido que la conexión rechazada al puerto 9 (~2 s en Windows) para la ruta de armar.
    import src.api.rutas.mazos as rutas_mazos
    monkeypatch.setattr(rutas_mazos, "_combos_de", lambda comandantes, nombres: None)
