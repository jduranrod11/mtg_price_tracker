"""Pruebas de la lectura de chats de WhatsApp y de sus listas en venta.

Los mensajes son los del grupo medido el 2026-10-25 (`chats_whatsapp/`, fuera
de git), copiados con el formato exacto de la exportación; los teléfonos y los
ids de las listas están cambiados porque son de terceros.
"""
import io
import json
import zipfile
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.analytics.whatsapp import (
    DIAS_AVISO_EXPORTAR,
    carta_de_wishlist,
    comparar_con_tiendas,
    estado_exportaciones,
    indice_wishlist,
    mazos_en_venta,
    ofertas_de_wishlist,
)
from src.db.models import Base, CartaListaVenta, GrupoWhatsapp, ListaVenta
from src.db.wishlist import agregar_a_wishlist
from src.importar_whatsapp import importar_chat
from src.listas_venta import CartaEnLista, ListaDescargada, ListaNoDisponible, parsear_manabox, parsear_moxfield
from src.whatsapp import (
    BUSCA,
    CAMBIO,
    TIPO_CARTAS,
    TIPO_MAZO,
    VENTA,
    ExportacionInvalida,
    contacto,
    extraer_publicaciones,
    factor_ck,
    leer_exportacion,
    listas_en_venta,
    monto_clp,
    nombre_del_grupo,
    parsear_chat,
)

CHAT = """\
4/18/26, 20:56 - Messages and calls are end-to-end encrypted. Only people in this chat can read, listen to, or share them. *Learn more*
9/12/23, 12:50 - ~ Bruno created group "Compra y Venta Magic: The Gathering cerca de PiedraBruja"
4/18/26, 20:56 - The message timer was updated. New messages will disappear from this chat 7 days after they're sent, except when kept. Tap to learn more.
10/18/26, 14:21 - +56 9 0000 0001: Buenas gente, busco estos cartones https://moxfield.com/decks/BUSCA01

Igualmente tengo para cambio/venta ck750 las siguientes challas

https://manabox.app/decks/VENTA01
10/18/26, 15:10 - +56 9 0000 0009: <Media omitted>
10/18/26, 20:45 - +56 9 0000 0002: Hola, buenas
Vendo los siguientes mazos y bases (Solo Venta):

Arna Voltron (con protectores y cajita) ck650
https://moxfield.com/decks/MAZO01

Base Chulane ck650
https://moxfield.com/decks/MAZO02

Precon Urza 70k
https://moxfield.com/decks/MAZO03

Puedo entregar en metro a convenir
10/19/26, 09:07 - +56 9 0000 0003: https://manabox.app/decks/TRAMOS01

Buenas buenas, vendo estas cartitas en 800 CK, si son más 50$, el CK 750. Si están interesados, preguntar!!!
10/19/26, 11:45 - +56 9 0000 0004: Vendo a 800ck, entrego en metro plaza de armas o santa Lucia.
10/19/26, 11:45 - +56 9 0000 0004: https://manabox.app/decks/VECINO01
10/19/26, 17:08 - +56 9 0000 0005: Vendo o cambio (Reviso carpetas)
https://moxfield.com/decks/SUELTA01

Vendo o cambio base Ool ($75.000)
https://manabox.app/decks/MAZO04
10/20/26, 22:02 - +56 9 0000 0006: Busco estos cartoncitos:
https://manabox.app/decks/BUSCA02

Cambio por alguno de mis cartoncitos:
Cartones 1
https://manabox.app/decks/CAMBIO01
10/21/26, 10:45 - +56 9 0000 0007: Busco para cambio
https://manabox.app/decks/CAMBIO02

Cambio o vendo ck750
Blanco https://manabox.app/decks/COLOR01
Azul https://manabox.app/decks/COLOR02
10/23/26, 14:30 - +56 9 0000 0008: *RARAS/MÍTICAS 1*
https://manabox.app/decks/RARAS01

*COMUNES*
https://manabox.app/decks/COMUNES01

Vendo CK 800 uwu
10/23/26, 23:20 - +56 9 0000 0010: https://moxfield.com/decks/ERRATA01

Vendo ck 750
10/24/26, 20:03 - +56 9 0000 0010: https://moxfield.com/decks/ERRATA01
vengo ck750
10/24/26, 21:00 - ~ Pedro added ~ .
"""


def _por_url(publicaciones):
    return {p.url.rsplit("/", 1)[-1]: p for p in publicaciones}


@pytest.fixture
def mensajes():
    return parsear_chat(CHAT)[0]


# --- El archivo -------------------------------------------------------------

def test_separa_mensajes_de_lineas_del_sistema(mensajes):
    mensajes_, sistema = parsear_chat(CHAT)
    # Cifrado, temporizador, "added" y el grupo creado, que trae ": " en el nombre.
    assert sistema == 4
    assert not any("created group" in m.autor for m in mensajes_)
    assert all(m.texto != "<Media omitted>" for m in mensajes_)
    # Un mensaje de varias líneas queda entero.
    assert "Puedo entregar en metro" in next(m.texto for m in mensajes_ if m.autor.endswith("0002"))


def test_las_horas_son_locales_y_se_guardan_en_utc(mensajes):
    primero = mensajes[0]
    assert primero.momento.tzinfo == timezone.utc
    local = datetime(2026, 10, 18, 14, 21).astimezone()
    assert primero.momento == local.astimezone(timezone.utc)


def test_fecha_con_el_dia_primero_y_reloj_de_12_horas():
    # Un teléfono en español exporta "20/10/26" y, en 12 h, "9:06 p. m." con espacio angosto.
    texto = "20/10/26, 9:06 p. m. - +56 9 0000 0001: Vendo CK750 https://manabox.app/decks/X1\n"
    (m,), _ = parsear_chat(texto)
    esperado = datetime(2026, 10, 20, 21, 6).astimezone().astimezone(timezone.utc)
    assert m.momento == esperado


def test_nombre_del_grupo_por_el_archivo_o_por_el_chat():
    assert nombre_del_grupo("WhatsApp Chat with Magic the Gathering Chile.txt", "") == "Magic the Gathering Chile"
    assert nombre_del_grupo("2026-10-25 WhatsApp Chat with Magic Chile.txt", "") == "Magic Chile"
    assert nombre_del_grupo("Chat de WhatsApp con Magic Chile.txt", "") == "Magic Chile"
    # El _chat.txt del iPhone no dice el grupo: lo dice la línea "created group".
    assert nombre_del_grupo("_chat.txt", CHAT) == "Compra y Venta Magic: The Gathering cerca de PiedraBruja"


def test_lee_el_txt_dentro_de_un_zip():
    contenido = io.BytesIO()
    with zipfile.ZipFile(contenido, "w") as z:
        z.writestr("WhatsApp Chat with Magic Chile.txt", CHAT.encode("utf-8"))
    exportacion = leer_exportacion("WhatsApp Chat with Magic Chile.zip", contenido.getvalue())
    assert exportacion.grupo == "Magic Chile"
    assert len(exportacion.mensajes) > 5


def test_un_archivo_cualquiera_no_es_una_exportacion():
    with pytest.raises(ExportacionInvalida):
        leer_exportacion("notas.txt", "lista del supermercado\nleche\n".encode())


# --- Lo que dice el texto ---------------------------------------------------

@pytest.mark.parametrize("texto, esperado", [
    ("Vendo CK750", 750), ("vendo a 750ck", 750), ("Buenas! Vendo 700CK", 700), ("Vendo CK 800 uwu", 800),
    ("Dispo dólar 750", 750), ("Se vende en D750", 750),
    # Tramos: el factor de una carta suelta, que es el más alto.
    ("vendo estas cartitas en 800 CK, si son más 50$, el CK 750", 800),
    ("Precon Urza 70k", None), ("valor USD 300", None), ("Pack de 10 shock a 100mil", None),
])
def test_factor_sobre_card_kingdom(texto, esperado):
    assert factor_ck(texto) == esperado


@pytest.mark.parametrize("texto, esperado", [
    ("Precon Urza 70k", 70_000), ("Vendo o cambio base Ool ($75.000)", 75_000),
    ("mazo de Zimone a $130.000 (valor USD 300)", 130_000), ("Se van en 45 k", 45_000),
    ("si son más 50$, el CK 750", None), ("Los yermos se van los 12 en 8.000", None),
])
def test_monto_de_un_lote(texto, esperado):
    assert monto_clp(texto) == esperado


def test_rol_por_la_palabra_mas_cercana_antes_del_enlace(mensajes):
    p = _por_url(extraer_publicaciones(mensajes))
    assert p["BUSCA01"].rol == BUSCA
    assert p["VENTA01"].rol == VENTA and p["VENTA01"].factor_ck == 750
    assert p["BUSCA02"].rol == BUSCA
    assert p["CAMBIO01"].rol == CAMBIO
    # "Busco para cambio": no es venta.
    assert p["CAMBIO02"].rol != VENTA
    # "Cambio o vendo ck750" y después un enlace por color: todos en venta a 750.
    assert p["COLOR01"].rol == VENTA and p["COLOR01"].factor_ck == 750
    assert p["COLOR02"].rol == VENTA and p["COLOR02"].factor_ck == 750


def test_sin_rol_antes_mira_lo_que_viene_despues(mensajes):
    p = _por_url(extraer_publicaciones(mensajes))
    assert (p["TRAMOS01"].rol, p["TRAMOS01"].factor_ck) == (VENTA, 800)
    # Encabezados sin rol ni precio: vale el "Vendo CK 800" del final del mensaje.
    assert (p["RARAS01"].rol, p["RARAS01"].factor_ck) == (VENTA, 800)
    assert (p["COMUNES01"].rol, p["COMUNES01"].factor_ck) == (VENTA, 800)


def test_el_precio_en_un_mensaje_aparte_del_mismo_autor(mensajes):
    p = _por_url(extraer_publicaciones(mensajes))
    assert (p["VECINO01"].rol, p["VECINO01"].factor_ck) == (VENTA, 800)


def test_mazos_y_lotes_completos(mensajes):
    p = _por_url(extraer_publicaciones(mensajes))
    assert (p["MAZO01"].tipo, p["MAZO01"].factor_ck) == (TIPO_MAZO, 650)
    assert (p["MAZO02"].tipo, p["MAZO02"].factor_ck) == (TIPO_MAZO, 650)
    # El precon tiene monto propio: no hereda el ck650 de los otros dos.
    assert (p["MAZO03"].tipo, p["MAZO03"].precio_clp, p["MAZO03"].factor_ck) == (TIPO_MAZO, 70_000, None)
    assert (p["MAZO04"].tipo, p["MAZO04"].precio_clp) == (TIPO_MAZO, 75_000)
    # "Reviso carpetas" no es un lote, y el "base Ool" que viene después es del otro enlace.
    assert p["SUELTA01"].tipo == TIPO_CARTAS and p["SUELTA01"].rol == VENTA


def test_una_por_url_y_la_republicacion_no_borra_lo_conocido(mensajes):
    venta = {p.url.rsplit("/", 1)[-1]: p for p in listas_en_venta(type("E", (), {"mensajes": mensajes})())}
    errata = venta["ERRATA01"]
    # La última dice "vengo ck750" (sin rol), pero ya se sabía que era venta.
    assert errata.rol == VENTA and errata.factor_ck == 750 and errata.veces == 2
    assert errata.primera_vez < errata.momento
    assert not {"BUSCA01", "BUSCA02", "CAMBIO01"} & set(venta)


def test_contacto_solo_para_telefonos():
    assert contacto("+56 9 1234 5678") == "https://wa.me/56912345678"
    assert contacto("~ Bruno") is None


# --- Las listas -------------------------------------------------------------

def _astro(valor):
    """Serializa como los props de Astro: cada valor es [tipo, valor]."""
    if isinstance(valor, dict):
        return [0, {k: _astro(v) for k, v in valor.items()}]
    if isinstance(valor, list):
        return [1, [_astro(v) for v in valor]]
    return [0, valor]


def _pagina_manabox(cartas):
    props = json.dumps({"deck": _astro({"id": "x", "name": "Stock tienda el Vato", "cards": cartas})})
    escapado = props.replace("&", "&amp;").replace('"', "&quot;")
    return f'<html><astro-island uid="a" component-export="Main" props="{escapado}"></astro-island></html>'


def test_parsea_una_lista_de_manabox():
    pagina = _pagina_manabox([
        {"name": "Ajani Resolute", "quantity": 1, "variant": "Normal", "setId": "fra",
         "collectorNumber": "291", "pricing": {"cardKingdom": {"value": 15.989999771118164}}},
        {"name": "Sign in Blood", "quantity": 2, "variant": "Foil", "setId": "mm2",
         "collectorNumber": "97", "pricing": {"cardKingdom": {"value": 3.99}}},
    ])
    lista = parsear_manabox(pagina)
    assert lista.nombre == "Stock tienda el Vato"
    assert lista.cartas == [
        CartaEnLista("Ajani Resolute", "fra", "291", False, 1, 15.99),
        CartaEnLista("Sign in Blood", "mm2", "97", True, 2, 3.99),
    ]


def test_manabox_sin_la_lista_es_un_cambio_de_formato():
    with pytest.raises(ListaNoDisponible):
        parsear_manabox("<html><body>Nada</body></html>")


def test_moxfield_vende_el_mazo_principal_y_no_el_sideboard():
    datos = {"name": "Venta - Octubre 2026", "boards": {
        "mainboard": {"cards": {"a": {"quantity": 1, "finish": "nonFoil", "card": {
            "name": "Aetherflux Reservoir", "set": "brr", "cn": "2", "prices": {"ck": 9.99, "ck_foil": 14.99}}}}},
        "sideboard": {"cards": {"b": {"quantity": 1, "finish": "nonFoil", "card": {
            "name": "Sol Ring", "set": "cmm", "cn": "1", "prices": {"ck": 1.49}}}}},
        "commanders": {"cards": {"c": {"quantity": 1, "finish": "foil", "isFoil": True, "card": {
            "name": "Animar, Soul of Elements", "set": "a25", "cn": "196", "prices": {"ck": 5.0, "ck_foil": 12.5}}}}},
    }}
    lista = parsear_moxfield(datos)
    assert lista.nombre == "Venta - Octubre 2026"
    assert {c.nombre: c.ck_usd for c in lista.cartas} == {"Animar, Soul of Elements": 12.5, "Aetherflux Reservoir": 9.99}


# --- Contra la wishlist -----------------------------------------------------

def test_cruce_exacto_y_por_primera_cara():
    indice = indice_wishlist({"Defile": "Sheoldred", "Agadeem's Awakening": "Zul", "Demonic Tutor": "X"})
    assert carta_de_wishlist("Defile", indice) == "Defile"
    assert carta_de_wishlist("Dread Defiler", indice) is None
    assert carta_de_wishlist("Agadeem’s Awakening // Agadeem, the Undercrypt", indice) == "Agadeem's Awakening"
    # La segunda cara no: puede llamarse igual que otra carta.
    assert carta_de_wishlist("Emeritus of Woe // Demonic Tutor", indice) is None


def _cartas_df(filas):
    base = {"Lista_ID": 1, "Set_Code": "x", "Numero": "1", "Foil": False, "Cantidad": 1, "Tipo": TIPO_CARTAS,
            "Factor_CK": 750.0, "Precio_Lote_CLP": None, "URL": "u", "Ultima_Vez": pd.Timestamp.now(tz="UTC")}
    return pd.DataFrame([{**base, **f} for f in filas])


def test_precio_es_factor_por_ck_y_se_compara_con_la_tienda():
    cartas = _cartas_df([
        {"Nombre_Lista": "Noble Hierarch", "CK_USD": 15.99},
        {"Nombre_Lista": "Squirrel Mob", "CK_USD": 5.49, "Factor_CK": 800.0},
        {"Nombre_Lista": "Llanowar Elves", "CK_USD": 0.5},
        {"Nombre_Lista": "Demonic Tutor", "CK_USD": 99.0, "Factor_CK": None},
    ])
    ofertas = ofertas_de_wishlist(cartas, {"Noble Hierarch": "A", "Squirrel Mob": "B", "Demonic Tutor": "C"})
    mejores = pd.DataFrame([
        {"Carta": "Noble Hierarch", "Tienda": "paytowin.cl", "Precio_Total_CLP": 14_000, "Dolar_Efectivo": 1078, "URL_Oferta": "t"},
        {"Carta": "Squirrel Mob", "Tienda": "paytowin.cl", "Precio_Total_CLP": 2_600, "Dolar_Efectivo": 3768, "URL_Oferta": "t"},
    ])
    df = comparar_con_tiendas(ofertas, mejores).set_index("Carta")
    assert df.loc["Noble Hierarch", "Precio_CLP"] == 11_992
    assert df.loc["Noble Hierarch", "Ahorro_CLP"] == 2_008
    assert df.loc["Squirrel Mob", "Ahorro_CLP"] < 0
    # Sin factor, en venta igual, pero sin precio.
    assert pd.isna(df.loc["Demonic Tutor", "Precio_CLP"])
    assert "Llanowar Elves" not in df.index


def test_un_mazo_completo_no_compite_carta_por_carta_y_tiene_su_precio():
    ahora = pd.Timestamp.now(tz="UTC")
    listas = pd.DataFrame([
        {"Lista_ID": 7, "Tipo": TIPO_MAZO, "Factor_CK": 650.0, "Precio_Lote_CLP": None, "Ultima_Vez": ahora},
        {"Lista_ID": 8, "Tipo": TIPO_MAZO, "Factor_CK": None, "Precio_Lote_CLP": 70_000.0, "Ultima_Vez": ahora},
    ])
    cartas = _cartas_df([
        {"Lista_ID": 7, "Nombre_Lista": "Noble Hierarch", "CK_USD": 10.0, "Cantidad": 2, "Tipo": TIPO_MAZO},
        {"Lista_ID": 7, "Nombre_Lista": "Sol Ring", "CK_USD": 2.0, "Tipo": TIPO_MAZO},
        {"Lista_ID": 8, "Nombre_Lista": "Urza", "CK_USD": 1.0, "Tipo": TIPO_MAZO},
    ])
    assert ofertas_de_wishlist(cartas, {"Noble Hierarch": "A"}).empty
    mazos = mazos_en_venta(listas, cartas).set_index("Lista_ID")
    assert (mazos.loc[7, "Cartas"], mazos.loc[7, "Valor_CK_USD"], mazos.loc[7, "Precio_CLP"]) == (3, 22.0, 14_300)
    assert mazos.loc[8, "Precio_CLP"] == 70_000


def test_recordatorio_de_exportar():
    ahora = datetime(2026, 10, 25, 12, tzinfo=timezone.utc)
    grupos = pd.DataFrame([
        {"Grupo": "al día", "Importado": pd.Timestamp(ahora - timedelta(days=1))},
        {"Grupo": "pronto", "Importado": pd.Timestamp(ahora - timedelta(days=DIAS_AVISO_EXPORTAR, hours=1))},
        {"Grupo": "perdiendo", "Importado": pd.Timestamp(ahora - timedelta(days=8))},
    ])
    estados = {e["grupo"]: e for e in estado_exportaciones(grupos, ahora)}
    assert not estados["al día"]["exportar"]
    assert estados["pronto"]["exportar"] and not estados["pronto"]["perdiendo"]
    assert estados["perdiendo"]["perdiendo"]
    assert estados["al día"]["vence"] == ahora + timedelta(days=6)


# --- La importación completa ------------------------------------------------

@pytest.fixture
def base(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'whatsapp.db'}")
    Base.metadata.create_all(engine)
    sesiones = sessionmaker(bind=engine)
    with sesiones() as s:
        agregar_a_wishlist(s, "Noble Hierarch", "Ezuri")
    yield engine, sesiones
    engine.dispose()


def _descargar_falso(pedidas):
    def descargar(url, fuente):
        pedidas.append(url)
        if url.endswith("SUELTA01"):
            raise ListaNoDisponible("Moxfield respondió 404")
        return ListaDescargada("Lista", [CartaEnLista("Noble Hierarch", "mm2", "151", False, 1, 15.99)])
    return descargar


def test_importar_guarda_las_listas_en_venta_y_las_baja(base):
    engine, sesiones = base
    pedidas = []
    ahora = datetime(2026, 10, 25, 12, tzinfo=timezone.utc)
    resumen = importar_chat(
        "WhatsApp Chat with Magic Chile.txt", CHAT.encode(), engine, sesiones,
        descargar=_descargar_falso(pedidas), dormir=lambda s: None, ahora=ahora,
    )
    assert resumen.grupo == "Magic Chile"
    assert resumen.en_venta == len(pedidas) == 13
    assert resumen.mazos == 4
    assert resumen.fallidas == [("https://moxfield.com/decks/SUELTA01", "Moxfield respondió 404")]
    # Noble Hierarch está en la wishlist y en las listas: a 750 y a 800 por CK, gana la más barata.
    assert resumen.cartas["Carta"].tolist() == ["Noble Hierarch"]
    assert resumen.cartas.iloc[0]["Precio_CLP"] == 11_992

    with sesiones() as s:
        assert s.query(GrupoWhatsapp).one().importado_utc is not None
        assert s.query(ListaVenta).count() == 13
        # Los mazos se bajan pero no son cartas sueltas de la wishlist.
        assert s.query(CartaListaVenta).count() == 12

    # Reimportar el mismo chat en seguida no vuelve a bajar nada (descarga fresca).
    pedidas.clear()
    otra = importar_chat("WhatsApp Chat with Magic Chile.txt", CHAT.encode(), engine, sesiones,
                         descargar=_descargar_falso(pedidas), dormir=lambda s: None, ahora=ahora)
    assert otra.nuevas == 0
    # Solo la que falló se reintenta.
    assert pedidas == ["https://moxfield.com/decks/SUELTA01"]


# --- Un grupo, escrito de varias formas ----------------------------------------
# Caso real del 2026-10-26: por correo el adjunto llegó como
# "WhatsApp_Chat_with_Compra_y_Venta_Magic_The_Gathering_cerca_de_PiedraBruja.txt";
# sin reconocer los guiones bajos se tomó el nombre de "created group", con los
# dos puntos que el archivo no admite, y el grupo quedó duplicado.

def test_el_nombre_por_correo_trae_guiones_bajos():
    nombre = nombre_del_grupo(
        "2026-10-26 WhatsApp_Chat_with_Compra_y_Venta_Magic_The_Gathering_cerca_de_PiedraBruja.txt", CHAT,
    )
    assert nombre == "Compra y Venta Magic The Gathering cerca de PiedraBruja"


def test_el_mismo_grupo_escrito_distinto_no_se_duplica(tmp_path):
    from src.db.whatsapp import listar_grupos, registrar_grupo

    engine = create_engine(f"sqlite:///{tmp_path / 'grupos.db'}")
    Base.metadata.create_all(engine)
    ahora = datetime(2026, 10, 26, 22, tzinfo=timezone.utc)
    with sessionmaker(bind=engine)() as s:
        registrar_grupo(s, "Compra y Venta Magic The Gathering cerca de PiedraBruja", ahora - timedelta(days=1), 281,
                        ahora - timedelta(days=1))
        registrar_grupo(s, "Compra y Venta Magic: The Gathering cerca de PiedraBruja", ahora, 309, ahora)
        (grupo,) = listar_grupos(s)
        assert grupo.nombre == "Compra y Venta Magic The Gathering cerca de PiedraBruja"
        assert grupo.mensajes == 309
    engine.dispose()
