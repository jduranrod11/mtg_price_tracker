"""Filtro estricto local del ShopifyExtractor (CLAUDE.md #4).

Los títulos usados son ejemplos reales de reino-eldrazi.cl, oasisgames.cl y
paytowin.cl, que son las tiendas atendidas por este extractor.
"""
import pytest
from src.extractors.shopify import ShopifyExtractor

coincide = ShopifyExtractor._titulo_coincide


@pytest.mark.parametrize("carta, titulo", [
    # Formato reino-eldrazi: Nombre (SET-###) - Edición [Foil]
    ("Defile", "Defile (DKA-063) - Dark Ascension"),
    ("Defile", "Defile (DKA-063) - Dark Ascension Foil"),
    # Formato oasisgames / paytowin: Nombre [Edición]
    ("Defile", "Defile [Dark Ascension]"),
    ("Sol Ring", "Sol Ring [Commander 2021]"),
    # Tratamientos entre paréntesis antes de la edición
    ("Sol Ring", "Sol Ring (Borderless Alternate Art) [Commander Masters]"),
    ("Ulamog, the Defiler", "Ulamog, the Defiler (Borderless) (MH3-383) - Modern Horizons 3 (Borderless) Foil"),
    # Insensible a mayúsculas (la tienda tiene el typo "Sol RIng")
    ("Sol Ring", "Sol RIng [Foundations]"),
    # Apóstrofes tipográficos y acentos
    ("Inventors' Fair", "Inventors’ Fair [Kaladesh]"),
    ("Lim-Dul's Vault", "Lim-Dûl’s Vault [Alliances]"),
    # Cartas split/dobles: el nombre completo o la primera cara
    ("Defiled Crypt", "Defiled Crypt // Cadaver Lab (DSK-091) - Duskmourn: House of Horror"),
    ("Fire // Ice", "Fire // Ice [Apocalypse]"),
    # Acabado pegado al nombre sin separador
    ("Defile", "Defile Foil"),
    ("Defile", "Defile"),
    # Nombres con puntuación interna
    ("H.E.R.B.I.E., Lovable Robot", "H.E.R.B.I.E., Lovable Robot (Extended Art) [Marvel]"),
])
def test_acepta_la_carta_correcta(carta, titulo):
    assert coincide(carta, titulo) is True


@pytest.mark.parametrize("carta, titulo", [
    # El bug original: subcadenas de nombres cortos
    ("Defile", "Defiler of Flesh (DMU-090) - Dominaria United"),
    ("Defile", "Defiler of Flesh (Promo Pack) [Dominaria United Promos]"),
    ("Defile", "Depth Defiler (MH3-058) - Modern Horizons 3: (devoid) Foil"),
    ("Defile", "Ulamog, the Defiler (Borderless) (MH3-383) - Modern Horizons 3 (Borderless) Foil"),
    ("Defile", "Defiled Crypt // Cadaver Lab (DSK-091) - Duskmourn: House of Horror"),
    ("Defile", "Defiling Daemogoth (Extended Art) (SOC-075) - Commander: Secrets of Strixhaven"),
    ("Defile", "Niko Defies Destiny (KHM-226) - Kaldheim"),
    ("Defile", "Balthor the Defiled [Judgment]"),
    ("Fire", "Battle of Frost and Fire (KHM-204) - Kaldheim"),
    ("Fire", "Fire Giant's Fury (KHM-389) - Kaldheim"),
    ("Ulamog", "Spawnsire of Ulamog (ROE-011) - Rise of the Eldrazi"),
    ("Ulamog", "Ulamog, the Ceaseless Hunger (SLD-1122) - Secret Lair Drop (Borderless)"),
    # La segunda cara no valida: puede llamarse igual que otra carta
    ("Cadaver Lab", "Defiled Crypt // Cadaver Lab (DSK-091) - Duskmourn: House of Horror Foil"),
    # Hay ediciones que se llaman igual que una carta: solo vale el nombre
    # declarado al inicio del título, no los segmentos de edición.
    ("Apocalypse", "Fire // Ice [Apocalypse]"),
    ("Modern Horizons 3", "Depth Defiler (MH3-058) - Modern Horizons 3: (devoid) Foil"),
    # No debe calzar contra la edición ni el código de set
    ("Kaldheim", "Fire Sages (TLA-136) - Avatar: The Last Airbender"),
    # Nombre más largo que el título
    ("Sol Ring of Doom", "Sol Ring [Fallout]"),
    # Bordes
    ("", "Defile [Dark Ascension]"),
    ("Defile", ""),
])
def test_rechaza_homonimos_y_parciales(carta, titulo):
    assert coincide(carta, titulo) is False


# Respuesta real de oasisgames.cl/search/suggest.json?q=Chatter of the Squirrel
# (2026-09-29): 2 fichas útiles, 2 de la carta agotadas y 6 de otras cartas.
SUGERENCIA_CHATTER = [
    ("chatter-of-the-squirrel-secret-lair-drop-series", "Chatter of the Squirrel [Secret Lair Drop Series]", True),
    ("mtg-chatter-of-the-squirrelodyssey", "Chatter of the Squirrel [Odyssey]", True),
    ("scurrid-colony-strixhaven-school-of-mages", "Scurrid Colony [Strixhaven: School of Mages]", True),
    ("prairie-dog-outlaws-of-thunder-junction", "Prairie Dog [Outlaws of Thunder Junction]", True),
    ("chatter-of-the-squirrel-double-masters", "Chatter of the Squirrel [Double Masters]", False),
    ("chatter-of-the-squirrel-the-list", "Chatter of the Squirrel [The List]", False),
    ("chatterfang-squirrel-general-borderless-raised-foil-bloomburrow-commander",
     "Chatterfang, Squirrel General (Borderless) (Raised Foil) [Bloomburrow Commander]", False),
    ("chatterfang-squirrel-general-borderless-bloomburrow-commander",
     "Chatterfang, Squirrel General (Borderless) [Bloomburrow Commander]", False),
    ("chatterfang-squirrel-general-extended-modern-horizons-2",
     "Chatterfang, Squirrel General (Borderless Alternate Art) [Modern Horizons 2]", False),
    ("mtg-guardian-projectravnica-allegiance-1", "JAPANESE Guardian Project [Ravnica Allegiance]", True),
]


def test_solo_pide_la_ficha_de_lo_que_calza_y_tiene_stock(monkeypatch):
    """La sugerencia ya trae título y `available`: antes se pedían las 10 fichas
    para quedarse con 2, y cada una costaba su pausa de 1,5 s."""
    import asyncio

    pedidas = []

    class Respuesta:
        def __init__(self, datos):
            self._datos = datos

        def json(self):
            return self._datos

    async def _get_falso(self, client, url, max_retries=None):
        if "suggest.json" in url:
            productos = [{"handle": h, "title": t, "available": a} for h, t, a in SUGERENCIA_CHATTER]
            return Respuesta({"resources": {"results": {"products": productos}}})
        handle = url.rsplit("/", 1)[-1].removesuffix(".js")
        pedidas.append(handle)
        titulo = next(t for h, t, _ in SUGERENCIA_CHATTER if h == handle)
        return Respuesta({"title": titulo, "variants": [
            {"id": 1, "title": "NM / Inglés", "price": 150000, "available": True},
        ]})

    async def _sin_pausa(*args, **kwargs):
        return None

    monkeypatch.setattr(ShopifyExtractor, "_get_with_retry", _get_falso)
    monkeypatch.setattr(asyncio, "sleep", _sin_pausa)

    filas = asyncio.run(ShopifyExtractor(0)._fetch_single_card(
        None, "https://www.oasisgames.cl", "Chatter of the Squirrel"))

    assert pedidas == ["chatter-of-the-squirrel-secret-lair-drop-series", "mtg-chatter-of-the-squirrelodyssey"]
    assert [f["precio_clp"] for f in filas] == [1500.0, 1500.0]


def test_sin_titulo_o_sin_available_en_la_sugerencia_pide_la_ficha_igual():
    """Un tema que no publique esos campos no puede hacer desaparecer la carta."""
    vale = ShopifyExtractor._vale_la_ficha
    assert vale("Sol Ring", {"handle": "sol-ring-c21"})
    assert vale("Sol Ring", {"handle": "sol-ring-c21", "title": "Sol Ring [Commander 2021]"})
    assert not vale("Sol Ring", {"handle": "x", "title": "Sol Ring [Commander 2021]", "available": False})
    assert not vale("Sol Ring", {"handle": "x", "title": "Solemn Simulacrum [Commander 2021]", "available": True})
