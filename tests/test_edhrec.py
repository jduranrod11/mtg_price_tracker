"""EDHREC: el nombre de página, el resumen con su respuesta real recortada (K'rrik en el bracket 4,
2026-11-16) y el caché, sin red."""
import json
from pathlib import Path

import pytest
import requests

from src import edhrec

FIXTURE = Path(__file__).parent / "fixtures" / "edhrec" / "krrik_optimized.json"


def _respuesta() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_el_nombre_de_pagina_es_el_de_su_sitio() -> None:
    assert edhrec.slug(["K'rrik, Son of Yawgmoth"]) == "krrik-son-of-yawgmoth"
    assert edhrec.slug(["Atraxa, Praetors' Voice"]) == "atraxa-praetors-voice"
    assert edhrec.slug(["Lim-Dûl the Necromancer"]) == "lim-dul-the-necromancer"
    # Los compañeros van juntos, en orden alfabético.
    assert edhrec.slug(["Thrasios, Triton Hero", "Tymna the Weaver"]) == "thrasios-triton-hero-tymna-the-weaver"
    assert edhrec.slug([]) == ""


def test_resume_inclusion_y_synergy_de_cada_carta() -> None:
    resumen = edhrec.resumir(_respuesta(), 4)
    assert resumen["comandante"] == "K'rrik, Son of Yawgmoth" and resumen["mazos"] == 1913 and resumen["bracket"] == 4
    gary = resumen["cartas"]["Gray Merchant of Asphodel"]
    # 1.764 de 1.913 mazos que podrían llevarla; synergy 0,417.
    assert gary == {"inclusion": round(1764 / 1913, 4), "synergy": 0.417, "mazos": 1764}
    assert edhrec.enlace(resumen) == "https://edhrec.com/commanders/krrik-son-of-yawgmoth/optimized"


def test_dato_por_nombre_o_por_primera_cara_y_las_mas_sinergicas() -> None:
    resumen = edhrec.resumir(_respuesta(), 4)
    resumen["cartas"]["Tarrian's Journal"] = {"inclusion": 0.1, "synergy": 0.2, "mazos": 10}
    assert edhrec.dato_de(resumen, "Tarrian's Journal // The Tomb of Aclazotz")["mazos"] == 10
    assert edhrec.dato_de(resumen, "Carta Que No Está") is None and edhrec.dato_de(None, "Sol Ring") is None
    sinergicas = edhrec.mas_sinergicas(resumen, maximo=3)
    # Medido: Vilis 0,66, Bolas's Citadel 0,554, Peer into the Abyss 0,534 (Sol Ring, 0,116).
    assert sinergicas == ["Vilis, Broker of Blood", "Bolas's Citadel", "Peer into the Abyss"]
    resumen["cartas"]["Carta Genérica"] = {"inclusion": 0.9, "synergy": -0.05, "mazos": 1700}
    assert "Carta Genérica" not in edhrec.mas_sinergicas(resumen)  # synergy negativa: no se asegura


def test_sin_su_nombre_de_pagina_el_enlace_usa_el_calculado(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    respuesta = _respuesta()
    del respuesta["container"]["json_dict"]["card"]["sanitized"]
    monkeypatch.setattr(edhrec, "ARCHIVO_CACHE", tmp_path / "cache_edhrec.json")
    monkeypatch.setattr(edhrec, "_ultimo_fallo", [float("-inf")])
    monkeypatch.setattr(edhrec.requests, "get", lambda url, headers, timeout: _Respuesta(respuesta))
    resumen = edhrec.consultar(["K'rrik, Son of Yawgmoth"], 4, ahora=1.0)
    assert edhrec.enlace(resumen) == "https://edhrec.com/commanders/krrik-son-of-yawgmoth/optimized"


def test_una_respuesta_sin_cartas_no_es_un_resumen() -> None:
    with pytest.raises(KeyError):
        edhrec.resumir({"container": {"json_dict": {"cardlists": []}}}, None)


class _Respuesta:
    def __init__(self, datos: dict) -> None:
        self._datos = datos

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return self._datos


def test_consulta_con_cache_y_sin_red_devuelve_lo_guardado(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(edhrec, "ARCHIVO_CACHE", tmp_path / "cache_edhrec.json")
    monkeypatch.setattr(edhrec, "_ultimo_fallo", [float("-inf")])
    pedidas = []

    def get(url: str, headers: dict, timeout: int) -> _Respuesta:
        pedidas.append(url)
        return _Respuesta(_respuesta())

    monkeypatch.setattr(edhrec.requests, "get", get)
    primero = edhrec.consultar(["K'rrik, Son of Yawgmoth"], 4, ahora=1000.0)
    assert pedidas == ["https://json.edhrec.com/pages/commanders/krrik-son-of-yawgmoth/optimized.json"]
    # Dentro de la semana, del caché.
    assert edhrec.consultar(["K'rrik, Son of Yawgmoth"], 4, ahora=2000.0) == primero and len(pedidas) == 1

    # Vencido y sin red: lo último que se tenía, y no se reintenta enseguida.
    def falla(url: str, headers: dict, timeout: int) -> _Respuesta:
        pedidas.append(url)
        raise requests.ConnectionError("sin red")

    monkeypatch.setattr(edhrec.requests, "get", falla)
    vencido = 1000.0 + edhrec.SEGUNDOS_CACHE + 1
    assert edhrec.consultar(["K'rrik, Son of Yawgmoth"], 4, ahora=vencido)["mazos"] == 1913
    assert edhrec.consultar(["K'rrik, Son of Yawgmoth"], 4, ahora=vencido + 1)["mazos"] == 1913
    assert len(pedidas) == 2
    # Lo que nunca respondió: nada.
    assert edhrec.consultar(["Atraxa, Praetors' Voice"], 3, ahora=vencido + 2) is None



def test_una_pagina_sin_mazos_en_ese_bracket_es_un_dato_y_no_un_fallo(monkeypatch, tmp_path) -> None:
    """Chandler en cEDH: EDHREC responde 200 con la página (header, card) y sin `cardlists`. Se
    guarda como 0 mazos y no bloquea a los demás comandantes (antes contaba como fallo de red)."""
    import json as _json
    from pathlib import Path as _Path

    respuesta = _json.loads((_Path(__file__).parent / "fixtures" / "edhrec" / "chandler_cedh_vacia.json").read_text(encoding="utf-8"))
    monkeypatch.setattr(edhrec, "ARCHIVO_CACHE", tmp_path / "cache_edhrec.json")
    monkeypatch.setattr(edhrec, "_ultimo_fallo", [float("-inf")])
    monkeypatch.setattr(edhrec.requests, "get", lambda url, headers, timeout: _Respuesta(respuesta))
    resumen = edhrec.consultar(["Chandler"], 5, ahora=1000.0)
    assert resumen["mazos"] == 0 and resumen["cartas"] == {} and edhrec._ultimo_fallo[0] == float("-inf")
    # Un cambio de esquema (sin "card") sí es un fallo.
    monkeypatch.setattr(edhrec.requests, "get", lambda url, headers, timeout: _Respuesta({"header": "x", "container": {}}))
    assert edhrec.consultar(["Otro"], 5, ahora=1000.0) is None and edhrec._ultimo_fallo[0] == 1000.0


def test_una_pagina_de_arquetipo_que_no_existe_no_bloquea(monkeypatch, tmp_path) -> None:
    """Un tema sin mazo promedio o sin página (404) no es una caída: no bloquea EDHREC 10 minutos."""
    class _R404:
        status_code = 404

        def raise_for_status(self) -> None:
            raise edhrec.requests.HTTPError("404")
    monkeypatch.setattr(edhrec, "ARCHIVO_CACHE", tmp_path / "cache_edhrec.json")
    monkeypatch.setattr(edhrec, "_ultimo_fallo", [float("-inf")])
    monkeypatch.setattr(edhrec.requests, "get", lambda url, headers, timeout: _R404())
    assert edhrec.mazo_promedio(["Ekthi, Contaminator Priest"], tema="no-existe", ahora=1000.0) is None
    assert edhrec.consultar(["Ekthi, Contaminator Priest"], None, ahora=1000.0, tema="no-existe") is None
    assert edhrec.consultar_tag("no-existe", ahora=1000.0) is None
    assert edhrec._ultimo_fallo[0] == float("-inf")
