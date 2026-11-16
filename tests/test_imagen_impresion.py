"""La imagen de una carta de un mazo pide su impresión exacta (2026-11-16): el comandante de
"k'rrik irl" es la SLD #1204 en phyrexiano, y por nombre y set Scryfall devolvía la #2732."""
from src.api.rutas import imagenes


def test_con_id_y_numero_la_impresion_exacta_va_primero() -> None:
    consultas = imagenes._consultas("K'rrik, Son of Yawgmoth", "sld", "068d2a94-e4f5-4789-9228-30d72684e3b9", "1204", "ph")
    assert consultas[0] == "https://api.scryfall.com/cards/068d2a94-e4f5-4789-9228-30d72684e3b9"
    assert consultas[1] == "https://api.scryfall.com/cards/sld/1204/ph"
    assert "set%3A%22sld%22" in consultas[2]          # después, lo de siempre


def test_sin_impresion_las_consultas_no_cambian() -> None:
    assert imagenes._consultas("Sol Ring", "cmm") == [
        "https://api.scryfall.com/cards/search?q=%21%22Sol+Ring%22+set%3A%22cmm%22",
        "https://api.scryfall.com/cards/named?exact=Sol+Ring",
    ]


def test_la_clave_del_cache_separa_la_impresion() -> None:
    assert imagenes._clave("K'rrik, Son of Yawgmoth", "sld", "normal") == "K'rrik, Son of Yawgmoth|sld|normal"
    assert imagenes._clave("K'rrik, Son of Yawgmoth", "sld", "normal", "x|1204|ph").endswith("|x|1204|ph")


def test_no_se_puede_meter_una_ruta_en_la_url_de_scryfall() -> None:
    # Lo encontró revisor-reglas: quote() dejaba pasar "/" y esto pedía /bulk-data.
    consultas = imagenes._consultas("Sol Ring", "sld/../../sets/neo#", None, "../../../bulk-data", "ph")
    assert all("bulk-data" not in c and "/sets/" not in c for c in consultas)


def test_lo_invalido_se_ignora_y_cae_al_nombre() -> None:
    assert imagenes.impresion_valida("no-es-un-id", "SLD", "1204", "PH") == (None, "sld", "1204", "ph")
    assert imagenes._consultas("Sol Ring", None, "no-es-un-id")[0].startswith("https://api.scryfall.com/cards/named")


def test_si_el_id_no_existe_sigue_con_la_siguiente(monkeypatch) -> None:
    pedidos = []

    def pedir(url: str):
        pedidos.append(url)
        return None if "/cards/068d2a94" in url else {"image_uris": {"normal": "https://cards.scryfall.io/x.jpg"}}

    monkeypatch.setattr(imagenes, "_pedir", pedir)
    url, definitiva = imagenes.resolver_imagen("K'rrik, Son of Yawgmoth", "sld", "normal",
                                               "068d2a94-e4f5-4789-9228-30d72684e3b9", "1204", "ph")
    assert url == "https://cards.scryfall.io/x.jpg" and definitiva and pedidos[1].endswith("/cards/sld/1204/ph")

