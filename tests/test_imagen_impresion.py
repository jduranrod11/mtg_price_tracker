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



# --- Desde el catálogo y con los 429 respetados (2026-11-16) ---------------------------------
# Armar un mazo pedía 99 imágenes en fila; Scryfall respondió 429 y el servidor lo tomaba por
# "no encontrada": guardaba 30 días un respaldo que apunta a su API (y Buscar carta fallaba).

class _Impresion:
    def __init__(self, scryfall_id: str, set_code: str, numero: str, idioma: str = "en") -> None:
        self.scryfall_id, self.set_code, self.numero, self.idioma = scryfall_id, set_code, numero, idioma


class _Sesion:
    def close(self) -> None:
        return None


def test_con_catalogo_la_url_sale_del_id_sin_ir_a_la_api(monkeypatch, tmp_path) -> None:
    from src.db import catalogo as db_catalogo

    # Chrome Mox: la más reciente (id real, SLZ #219) y otra de un set dado (id de ejemplo).
    impresiones = [_Impresion("5825a879-750a-4b1e-8066-20605a468eb0", "slz", "219"),
                   _Impresion("e0f4ae1e-0f0a-4c3c-9a0c-26a2d5d0a4a1", "mrd", "152")]
    monkeypatch.setattr(db_catalogo, "sesion_si_hay_catalogo", lambda: _Sesion())
    monkeypatch.setattr(db_catalogo, "impresiones_de", lambda s, nombre: impresiones if nombre == "Chrome Mox" else [])
    monkeypatch.setattr(imagenes, "_pedir", lambda url: (_ for _ in ()).throw(AssertionError("no debe ir a la API")))
    monkeypatch.setattr(imagenes, "ARCHIVO_CACHE", tmp_path / "cache_imagenes.json")
    monkeypatch.setattr(imagenes, "_resueltas", None)
    assert imagenes.url_imagen("Chrome Mox") == \
        "https://cards.scryfall.io/normal/front/5/8/5825a879-750a-4b1e-8066-20605a468eb0.jpg"
    assert "/e/0/e0f4ae1e" in imagenes.url_imagen("Chrome Mox", "mrd", "art_crop")
    assert imagenes.url_imagen("Chrome Mox", None, "small", numero="152").startswith("https://cards.scryfall.io/small/")
    # Con el id de la impresión exacta no hace falta ni el catálogo (la K'rrik Phyrexian).
    assert imagenes.url_imagen("K'rrik, Son of Yawgmoth", "sld", "normal", "068d2a94-e4f5-4789-9228-30d72684e3b9") == \
        "https://cards.scryfall.io/normal/front/0/6/068d2a94-e4f5-4789-9228-30d72684e3b9.jpg"


def test_un_429_no_se_guarda_y_pone_la_api_en_pausa(monkeypatch, tmp_path) -> None:
    class _Respuesta:
        status_code = 429
        headers = {"Retry-After": "30"}

    pedidos = []
    monkeypatch.setattr(imagenes._sesion, "get", lambda url, timeout: pedidos.append(url) or _Respuesta())
    monkeypatch.setattr(imagenes, "PAUSA_ENTRE_PEDIDOS", 0)
    monkeypatch.setattr(imagenes, "ARCHIVO_CACHE", tmp_path / "cache_imagenes.json")
    monkeypatch.setattr(imagenes, "_resueltas", None)
    url, definitiva = imagenes.resolver_imagen("Bird Token", None)
    assert url.startswith(imagenes.RESPALDO) and not definitiva
    assert imagenes.en_pausa() and len(pedidos) == 1
    # En pausa no se vuelve a pedir, y nada quedó en el caché.
    imagenes.url_imagen("Bird Token")
    assert len(pedidos) == 1 and not (tmp_path / "cache_imagenes.json").exists()


def test_un_respaldo_guardado_de_antes_no_cuenta_como_resuelto(monkeypatch, tmp_path) -> None:
    import json

    archivo = tmp_path / "cache_imagenes.json"
    antes = imagenes.CORTE_RESPALDOS - 3600   # pudo ser un 429 disfrazado
    archivo.write_text(json.dumps({"Bird Token||normal": [antes, imagenes.RESPALDO + "?exact=Bird+Token"]}), encoding="utf-8")
    monkeypatch.setattr(imagenes, "SEGUNDOS_CACHE", 10 ** 12)

    class _Respuesta:
        status_code = 200

        def json(self):
            return {"data": [{"image_uris": {"normal": "https://cards.scryfall.io/bird.jpg"}}]}

    monkeypatch.setattr(imagenes._sesion, "get", lambda url, timeout: _Respuesta())
    monkeypatch.setattr(imagenes, "PAUSA_ENTRE_PEDIDOS", 0)
    monkeypatch.setattr(imagenes, "ARCHIVO_CACHE", archivo)
    monkeypatch.setattr(imagenes, "_resueltas", None)
    assert imagenes.url_imagen("Bird Token") == "https://cards.scryfall.io/bird.jpg"



def test_un_no_existe_de_ahora_no_se_vuelve_a_pedir(monkeypatch, tmp_path) -> None:
    """Scryfall respondió y no la tiene: el respaldo guardado después del corte sí cuenta."""
    pedidos = []

    class _Respuesta:
        status_code = 404

    monkeypatch.setattr(imagenes._sesion, "get", lambda url, timeout: pedidos.append(url) or _Respuesta())
    monkeypatch.setattr(imagenes, "PAUSA_ENTRE_PEDIDOS", 0)
    monkeypatch.setattr(imagenes, "ARCHIVO_CACHE", tmp_path / "cache_imagenes.json")
    monkeypatch.setattr(imagenes, "_resueltas", None)
    primera = imagenes.url_imagen("Carta Que No Existe Token")
    pedidos_primera = len(pedidos)
    assert primera.startswith(imagenes.RESPALDO) and pedidos_primera >= 1
    assert imagenes.url_imagen("Carta Que No Existe Token") == primera and len(pedidos) == pedidos_primera


def test_sin_idioma_la_inglesa_y_con_uno_que_no_hay_sigue_a_la_api(monkeypatch) -> None:
    """Force of Will: la más reciente del catálogo es SOA #149 en japonés (medido en producción)."""
    from src.db import catalogo as db_catalogo

    impresiones = [_Impresion("aaaaaaaa-0000-4000-8000-000000000001", "soa", "149", "ja"),
                   _Impresion("bbbbbbbb-0000-4000-8000-000000000002", "soa", "149", "en"),
                   _Impresion("cccccccc-0000-4000-8000-000000000003", "all", "28a", "en")]
    monkeypatch.setattr(db_catalogo, "sesion_si_hay_catalogo", lambda: _Sesion())
    monkeypatch.setattr(db_catalogo, "impresiones_de", lambda s, nombre: impresiones)
    assert imagenes._id_del_catalogo("Force of Will", None, None, None, None).startswith("bbbbbbbb")
    assert imagenes._id_del_catalogo("Force of Will", "SOA", None, "149", "ja").startswith("aaaaaaaa")   # mayúsculas
    assert imagenes._id_del_catalogo("Force of Will", "soa", None, "149", "de") is None                 # a la API
    # El número sin set no elige: sería otra carta con ese número en otro set.
    assert imagenes._id_del_catalogo("Force of Will", None, None, "28a", None).startswith("bbbbbbbb")
