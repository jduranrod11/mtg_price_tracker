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
