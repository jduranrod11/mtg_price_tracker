"""EDHTop16 y la señal de juego (`src/edhtop16.py`, `src/analytics/senal_juego.py`), sin red: con
recortes de sus páginas reales del 2026-11-16 (`tests/fixtures/edhtop16/`)."""
from pathlib import Path

from src import edhtop16
from src.analytics import senal_juego

FIXTURES = Path(__file__).parent / "fixtures" / "edhtop16"


def test_lee_los_staples_y_las_entradas_de_magda() -> None:
    cartas, entradas = edhtop16.leer_staples((FIXTURES / "magda_staples.html").read_text(encoding="utf-8"))
    assert entradas == 553
    assert cartas["Sol Ring"] > 0.99 and cartas["Clock of Omens"] > 0.99
    assert all(0 < t <= 1 for t in cartas.values()) and len(cartas) == 8


def test_lee_los_comandantes_de_cedh_con_su_identidad() -> None:
    comandantes = edhtop16.leer_comandantes((FIXTURES / "portada.html").read_text(encoding="utf-8"))
    assert comandantes[0] == ("Kraum, Ludevic's Opus / Tymna the Weaver", "WUBR")
    assert ("Magda, Brazen Outlaw", "R") in comandantes
    # Una de dos caras se nombra con "//", como en el catálogo.
    assert ("Ral, Monsoon Mage // Ral, Leyline Prodigy", "UR") in comandantes


def test_los_companeros_van_en_orden_alfabetico() -> None:
    assert edhtop16.nombre_de(["Tymna the Weaver", "Kraum, Ludevic's Opus"]) == "Kraum, Ludevic's Opus / Tymna the Weaver"


def test_referencias_de_colores_para_un_comandante_sin_cedh() -> None:
    comandantes = edhtop16.leer_comandantes((FIXTURES / "portada.html").read_text(encoding="utf-8"))
    # Chandler (monorrojo): solo Magda cabe en sus colores.
    assert senal_juego.referencias_de_colores(comandantes, "R", "Chandler") == ["Magda, Brazen Outlaw"]
    assert "Kinnan, Bonder Prodigy" in senal_juego.referencias_de_colores(comandantes, "WUBRG", "Otro")


def test_sin_red_devuelve_none_y_no_insiste(monkeypatch) -> None:
    llamadas = []

    def falla(*a, **k):
        llamadas.append(1)
        raise edhtop16.requests.ConnectionError("sin red")
    monkeypatch.setattr(edhtop16.requests, "get", falla)
    monkeypatch.setattr(edhtop16, "_ultimo_fallo", [float("-inf")])
    assert edhtop16.staples(["Magda, Brazen Outlaw"], ahora=1000.0) is None
    assert edhtop16.staples(["Magda, Brazen Outlaw"], ahora=1001.0) is None and len(llamadas) == 1


def test_un_comandante_sin_pagina_se_guarda_vacio(monkeypatch) -> None:
    class _Respuesta:
        text = "<html>sin staples</html>"

        def raise_for_status(self) -> None:
            pass
    llamadas = []
    monkeypatch.setattr(edhtop16.requests, "get", lambda url, headers, timeout: llamadas.append(url) or _Respuesta())
    monkeypatch.setattr(edhtop16, "_ultimo_fallo", [float("-inf")])
    dato = edhtop16.staples(["Chandler"], ahora=1000.0)
    assert dato["cartas"] == {} and "Chandler" in llamadas[0]
    assert edhtop16.staples(["Chandler"], ahora=2000.0) == dato and len(llamadas) == 1


def test_la_senal_por_bracket() -> None:
    edhrec = {"mazos": 8, "bracket": 4, "cartas": {"Liquimetal Coating": {"inclusion": 0.9}, "Rara": {"inclusion": 0.02}}}
    assert senal_juego.senal(2, "Chandler", edhrec, None) is None
    b4 = senal_juego.senal(4, "Chandler", edhrec, None)
    # 8 mazos: la tasa vale 8/18 de lo que dice; lo de 2 % no es señal.
    assert abs(b4["tasas"]["Liquimetal Coating"] - 0.9 * 8 / 18) < 1e-3 and "Rara" not in b4["tasas"]
    assert b4["valores"]["Liquimetal Coating"] == round(6.0 * b4["tasas"]["Liquimetal Coating"], 3)
    assert b4["aviso"] is None


def test_en_el_bracket_5_sin_cedh_usa_los_de_sus_colores_y_avisa() -> None:
    magda = {"comandante": "Magda, Brazen Outlaw", "entradas": 553, "cartas": {"Sol Ring": 0.99, "Deflecting Swat": 0.96}}
    b5 = senal_juego.senal(5, "Chandler", None, {"comandante": "Chandler", "entradas": 0, "cartas": {}}, [magda])
    assert b5["valores"]["Sol Ring"] > 7.5 and "Magda" in b5["fuente"]
    assert "no se juega en torneos de cEDH" in b5["aviso"]
    propio = senal_juego.senal(5, "Magda, Brazen Outlaw", None, magda)
    assert propio["aviso"] is None and "553 entradas" in propio["fuente"]


def test_sin_cedh_las_tierras_salen_de_la_pagina_cedh_de_sus_referencias() -> None:
    """EDHTop16 no lista tierras: Chandler toma las de Magda en EDHREC, y solo las tierras."""
    magda = {"comandante": "Magda, Brazen Outlaw", "entradas": 553, "cartas": {"Sol Ring": 0.99}}
    pagina = {"mazos": 2260, "cartas": {"Urza's Saga": {"inclusion": 0.83}, "Universal Automaton": {"inclusion": 0.9}}}
    b5 = senal_juego.senal(5, "Chandler", None, {"cartas": {}}, [magda], [pagina], {"Urza's Saga"})
    assert b5["tasas"]["Urza's Saga"] > 0.8 and "Universal Automaton" not in b5["tasas"]


def test_si_edhtop16_no_responde_no_dice_que_no_se_juega_en_cedh() -> None:
    edhrec = {"mazos": 2260, "bracket": 5, "cartas": {"Sol Ring": {"inclusion": 0.98}}}
    b5 = senal_juego.senal(5, "Magda, Brazen Outlaw", edhrec, None)
    assert "no respondió" in b5["aviso"] and "no se juega" not in b5["aviso"] and b5["valores"]["Sol Ring"] > 7
