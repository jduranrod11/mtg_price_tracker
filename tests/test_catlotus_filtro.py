"""Filtro estricto local del CatLotusExtractor (CLAUDE.md #4).

Los nombres usados son ejemplos reales devueltos por https://catlotus.cl/api/cards,
cuyo buscador interno responde por subcadena (buscar 'Defile' trae 'Dread Defiler').
"""
import pytest
from src.extractors.catlotus import CatLotusExtractor

coincide = CatLotusExtractor._nombre_coincide


@pytest.mark.parametrize("carta, nombre_db", [
    ("Defile", "Defile"),
    ("Sol Ring", "Sol Ring"),
    # Insensible a mayúsculas y a espacios sobrantes
    ("sol ring", "Sol Ring"),
    ("Sol Ring", "  Sol  Ring  "),
    # Apóstrofes tipográficos y acentos
    ("Inventors' Fair", "Inventors’ Fair"),
    ("Lim-Dul's Vault", "Lim-Dûl’s Vault"),
    ("Lim-Dûl's Vault", "Lim-Dul's Vault"),
    # Cartas split / doble cara: el nombre completo o la primera cara
    ("Delver of Secrets", "Delver of Secrets // Insectile Aberration"),
    ("Wear // Tear", "Wear // Tear"),
    ("Wear", "Wear // Tear"),
    ("Bilbo, Luckwearer", "Bilbo, Luckwearer // Burglar’s Plot"),
])
def test_acepta_la_carta_correcta(carta, nombre_db):
    assert coincide(carta, nombre_db) is True


@pytest.mark.parametrize("carta, nombre_db", [
    # El bug reportado: 'Defile' a $500 que en realidad era 'Dread Defiler'
    ("Defile", "Dread Defiler"),
    ("Defile", "Defiler of Flesh"),
    ("Defile", "Defiler of Dreams"),
    ("Defile", "Defiler of Vigor"),
    ("Defile", "Balthor the Defiled"),
    ("Defile", "Chaos Defiler"),
    ("Defile", "Ulamog, the Defiler"),
    # Otros homónimos por subcadena que devuelve la API
    ("Fire", "Balefire Dragon"),
    ("Fire", "Braid of Fire"),
    ("Wear", "Lazav, Wearer of Faces"),
    ("Wear", "Pre-War Formalwear"),
    ("Assault", "Aggravated Assault"),
    ("Cadaver Lab", "Cadaverous Knight"),
    # La segunda cara no valida: puede llamarse igual que otra carta
    ("Insectile Aberration", "Delver of Secrets // Insectile Aberration"),
    ("Burglar's Plot", "Bilbo, Luckwearer // Burglar’s Plot"),
    ("Tear", "Wear // Tear"),
    # No basta con ser una subcadena de una cara del split
    ("Delver", "Delver of Secrets // Insectile Aberration"),
    # Nombre más largo que el de la tienda
    ("Sol Ring of Doom", "Sol Ring"),
    # Bordes
    ("", "Defile"),
    ("Defile", ""),
])
def test_rechaza_homonimos_y_parciales(carta, nombre_db):
    assert coincide(carta, nombre_db) is False


# ---------- Idioma ----------

@pytest.mark.parametrize("idioma_api, palabra, codigo", [
    ("eng", "Inglés", "EN"),
    ("esp", "Español", "ES"),
    ("spa", "Español", "ES"),
    ("jpn", "Japonés", "JP"),
    ("zho", "Chino", "CN"),
    ("", "Inglés", "EN"),
])
def test_idioma_se_emite_como_palabra_y_el_parser_lo_reconoce(idioma_api, palabra, codigo):
    """El parser detecta el idioma por la palabra completa, no por el código.

    Emitir "ES" hacía que todas las cartas en español de Cat Lotus se guardaran
    como inglesas (457 filas EN y 0 ES en la última corrida antes del arreglo).
    """
    from src.utils.parsers import parsear_atributos_carta

    assert CatLotusExtractor._traducir_idioma(idioma_api) == palabra

    titulo = f"Sol Ring [3rd Edition] - {palabra} NM No Foil #269"
    assert parsear_atributos_carta(titulo)["idioma"] == codigo


# --- Estado de la copia ------------------------------------------------------
# Los códigos son los del front de Cat Lotus (0 NM, 1 SP, 2 MP, 3 HP, 4 DMG,
# 5 ALT). Caso real del 2026-10-25: `Master of the Feast` de Journey into Nyx
# viene con `state: 2` y la página la muestra MP; se cargaba como LP.

from src.utils.parsers import parsear_atributos_carta  # noqa: E402


@pytest.mark.parametrize("codigo, estado", [
    (0, "NM"), (1, "LP"), (2, "MP"), (3, "HP"), (4, "DM"), ("2", "MP"),
])
def test_estado_con_la_tabla_del_sitio(codigo, estado):
    assert CatLotusExtractor._estado(codigo) == estado


@pytest.mark.parametrize("codigo", [5, 9, None, "x"])
def test_estado_desconocido_o_alterada_se_descarta(codigo):
    assert CatLotusExtractor._estado(codigo) is None


@pytest.mark.parametrize("codigo, estado", [(0, "NM"), (1, "LP"), (2, "MP"), (3, "HP"), (4, "DM")])
def test_el_titulo_armado_se_lee_con_el_mismo_estado(codigo, estado):
    # El estado viaja dentro del título que arma el extractor y lo vuelve a leer el parser:
    # "DMG" no lo reconocería y caería a NM.
    titulo = f"Master of the Feast [Journey into Nyx] - Inglés {CatLotusExtractor._estado(codigo)} No Foil"
    assert parsear_atributos_carta(titulo)["estado"] == estado


def test_master_of_the_feast_mp_no_entra_como_lp():
    import asyncio

    import httpx

    respuesta = {"totalPages": 1, "data": [{
        "name": "Master of the Feast", "set_name": "Journey into Nyx", "collector_number": "",
        "items": [
            {"language": "eng", "quantity": 1, "state": 2, "foil": 0, "price_int": 4150},
            {"language": "chi", "quantity": 3, "state": 0, "foil": 0, "price_int": 5500},
        ],
    }]}
    transporte = httpx.MockTransport(lambda pedido: httpx.Response(200, json=respuesta))
    extractor = CatLotusExtractor(delay_entre_peticiones=0)

    async def buscar():
        async with httpx.AsyncClient(transport=transporte) as cliente:
            return await extractor._fetch_single_card(cliente, "https://www.catlotus.cl", "Master of the Feast")

    titulos = [r["titulo_tienda"] for r in asyncio.run(buscar())]
    assert "Master of the Feast [Journey into Nyx] - Inglés MP No Foil" in titulos
    assert not any(" LP " in t for t in titulos)
