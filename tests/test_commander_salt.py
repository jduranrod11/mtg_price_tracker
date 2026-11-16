"""Commander Salt (F4.1): los resúmenes de sus respuestas reales para "atraxa irl" y para
Atraxa en bracket 3 (2.535 mazos, 2026-11-15), y el caché, sin red."""
import json
from pathlib import Path

import pytest

from src import commander_salt as cs
from src.analytics.analisis_mazo import contra_su_comandante

FIXTURES = Path(__file__).parent / "fixtures" / "commander_salt"
MAZO = json.loads((FIXTURES / "mazo_atraxa_irl.json").read_text(encoding="utf-8"))
ESTADISTICAS = json.loads((FIXTURES / "estadisticas_atraxa_b3.json").read_text(encoding="utf-8"))


def test_resume_su_lectura_del_mazo() -> None:
    r = cs.resumir_mazo(MAZO)
    assert (r["bracket"], round(r["bracket_continuo"], 2), round(r["poder"], 1)) == (3, 3.44, 6.2)
    assert r["comandante"] == "atraxa_praetors_voice" and r["arquetipo"] == "Control / Combo"
    assert r["criterios"]["twoCardCombos"] is False and r["criterios"]["gameChangers"] is True
    assert {x["id"] for x in r["subirlo"]} >= {"addTutors", "addFastMana"}
    assert r["enlace"] == "https://commandersalt.com/details/deck/734026566fb06967a8db122ec53039a7"
    assert len(r["categorias"]["cantrip"]) == 17 and len(r["categorias"]["tutor"]) == 1


def test_los_promedios_se_corrigen_por_los_mazos_sin_categorias() -> None:
    r = cs.resumir_estadisticas(ESTADISTICAS)
    assert (r["bracket"], r["mazos"], r["con_categorias"]) == (3, 2535, 1860)
    # 8,97 de ramp en los 2.535, pero solo 1.860 traen categorías: 12,23 en los que sí.
    assert r["promedios"]["ramp"] == 12.23 and r["promedios"]["draw"] == 13.82 and r["tierras"] == 34.82


def test_pocos_mazos_es_una_respuesta_y_no_un_fallo() -> None:
    assert cs.resumir_estadisticas({**ESTADISTICAS, "eligible": False}) == {"elegible": False, "bracket": 3, "mazos": 2535}


def test_una_respuesta_sin_el_mazo_es_un_fallo_y_no_se_guarda() -> None:
    # Si su API cambia de forma pero responde 200, no se guarda una semana un resumen vacío.
    with pytest.raises(ValueError):
        cs.resumir_mazo({"name": "atraxa irl"})


def test_atraxa_irl_contra_los_atraxa_de_bracket_3() -> None:
    mazo, est = cs.resumir_mazo(MAZO), cs.resumir_estadisticas(ESTADISTICAS)
    filas = {f["clave"]: f for f in contra_su_comandante(mazo["categorias"], est["promedios"], 38, est["tierras"],
                                                            cs.CATEGORIAS)}
    assert (filas["ramp"]["cuenta"], filas["ramp"]["estado"]) == (13, "ok")
    assert (filas["spotRemoval"]["cuenta"], filas["spotRemoval"]["estado"]) == (12, "alto")   # 8,2 ± 2,1
    assert (filas["tierras"]["cuenta"], filas["tierras"]["estado"]) == (38, "alto")           # 34,8 ± 3
    assert filas["tutors"]["rango"] == "0–3"


class _Respuesta:
    def __init__(self, datos: dict) -> None:
        self._datos = datos

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return self._datos


def test_el_mazo_se_importa_una_vez_por_contenido(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cs, "ARCHIVO_CACHE", tmp_path / "cache.json")
    monkeypatch.setattr(cs, "_ultimo_fallo", [float("-inf")])
    pedidos = []
    monkeypatch.setattr(cs.requests, "post", lambda url, **k: pedidos.append(k["params"]) or _Respuesta(MAZO))
    url = "https://moxfield.com/decks/nqahAZ-ED3KYHIZEf_azhQ"
    primera = cs.consultar_mazo(url, "contenido-1", ahora=100.0)
    segunda = cs.consultar_mazo(url, "contenido-1", ahora=200.0)
    otra = cs.consultar_mazo(url, "contenido-2", ahora=300.0)   # cambió una carta: se vuelve a importar
    assert primera == segunda == otra and pedidos == [{"url": url}, {"url": url}]


def test_sin_red_no_tumba_el_analisis(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cs, "ARCHIVO_CACHE", tmp_path / "cache.json")
    monkeypatch.setattr(cs, "_ultimo_fallo", [float("-inf")])

    def sin_red(*a: object, **k: object) -> None:
        raise cs.requests.ConnectionError("sin red")

    monkeypatch.setattr(cs.requests, "get", sin_red)
    assert cs.consultar_estadisticas("atraxa_praetors_voice", 3, ahora=1.0) is None
