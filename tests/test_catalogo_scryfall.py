"""Catálogo local de Scryfall (F1 de `coleccion-mazos.md`), sin red.

Los fixtures son líneas reales de los archivos masivos de Scryfall del 2026-11-15,
recortadas: `oracle_cards.jsonl` (11 cartas de layouts distintos, entre ellas un
`prepare` de Secrets of Strixhaven y un `front_card` de memorabilia),
`default_cards.jsonl` (las Sol Ring de Warhammer 40,000 Commander, con y sin
estrella, una reversible y una de una carta que no está en el fixture) y
`oracle_tags.jsonl` (`ramp`, `removal` y la cadena de etiquetas de Farewell).
"""
import gzip
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

import pytest
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.orm import Session

from src import catalogo_scryfall as cs
from src.db import catalogo as db_catalogo
from src.db.models import Base
from src.db.modelos_catalogo import (
    VERSION_ESQUEMA,
    BaseCatalogo,
    CartaEtiqueta,
    CartaOracle,
    EtiquetaOracle,
    Impresion,
)

FIXTURES = Path(__file__).parent / "fixtures" / "scryfall"


def _objetos(archivo: str) -> List[dict]:
    return list(cs.leer_jsonl(FIXTURES / archivo))


def _carta(nombre: str, layout: str = "normal") -> dict:
    return next(c for c in _objetos("oracle_cards.jsonl") if c["name"] == nombre and c["layout"] == layout)


@pytest.fixture
def sesion() -> Iterator[Session]:
    engine = create_engine("sqlite://")
    db_catalogo.asegurar_esquema(engine)
    with Session(engine) as s:
        yield s


def _cargar_todo(sesion: Session) -> Dict[str, Dict[str, int]]:
    return {
        tipo: cs.cargar_archivo(sesion, tipo, FIXTURES / f"{tipo}.jsonl", "2026-11-15T10:00:00+00:00")
        for tipo in cs.ARCHIVOS
    }


# --- Filas: lo que se saca de cada objeto de Scryfall ------------------------------------

def test_sol_ring_incoloro_legal_y_no_game_changer() -> None:
    fila = cs.fila_carta(_carta("Sol Ring"))
    assert (fila["identidad_color"], fila["produce_mana"], fila["legal_commander"]) == ("", "C", "legal")
    assert fila["game_changer"] is False and fila["valor_mana"] == 1.0


def test_farewell_es_game_changer() -> None:
    # Entró a la lista el 2026-02-09 (actualización de los brackets).
    assert cs.fila_carta(_carta("Farewell"))["game_changer"] is True


def test_identidad_en_orden_wubrg() -> None:
    assert cs.fila_carta(_carta("Atraxa, Praetors' Voice"))["identidad_color"] == "WUBG"
    assert cs.fila_carta(_carta("Fire // Ice", "split"))["identidad_color"] == "UR"
    assert cs.ordenar_colores(["G", "U", "G"]) == "UG"


@pytest.mark.parametrize("nombre, layout", [
    ("Delver of Secrets // Insectile Aberration", "transform"),
    ("Esika, God of the Tree // The Prismatic Bridge", "modal_dfc"),
    ("Adventurous Eater // Have a Bite", "prepare"),
])
def test_las_cartas_de_dos_caras_juntan_el_texto_de_las_dos(nombre: str, layout: str) -> None:
    carta = _carta(nombre, layout)
    fila = cs.fila_carta(carta)
    caras = [c["oracle_text"] for c in carta["card_faces"]]
    assert fila["texto"] == "\n//\n".join(caras) and all(caras)


def test_prepare_trae_el_texto_vacio_arriba_y_no_se_pierde() -> None:
    # Medido el 2026-11-15: `oracle_text: ""` arriba y el texto real en cada cara.
    carta = _carta("Adventurous Eater // Have a Bite", "prepare")
    assert carta.get("oracle_text", "") == ""
    assert cs.fila_carta(carta)["texto"]


def test_la_impresion_reversible_saca_el_oracle_id_de_su_cara() -> None:
    reversible = next(c for c in _objetos("default_cards.jsonl") if c["layout"] == "reversible_card")
    assert "oracle_id" not in reversible
    assert cs.fila_impresion(reversible)["oracle_id"] == reversible["card_faces"][0]["oracle_id"]


def test_las_etiquetas_de_arte_no_entran() -> None:
    # El archivo del 2026-11-15 trae solo etiquetas `oracle` (medido); Tagger tiene
    # también de ilustración, y si algún día llegan no tienen que mezclarse.
    fila, relaciones = cs.filas_etiqueta({"type": "illustration", "id": "x", "slug": "x", "taggings": [{"oracle_id": "y"}]})
    assert fila is None and relaciones == []


# --- Carga en la base -----------------------------------------------------------------

def test_carga_completa_del_fixture(sesion: Session) -> None:
    resumen = _cargar_todo(sesion)
    assert resumen["oracle_cards"] == {"cartas": 11}
    # 8 Sol Ring de 40K y Farewell; la reversible y Lightning Bolt no tienen carta en el fixture.
    assert resumen["default_cards"] == {"impresiones": 9, "impresiones_sin_carta": 2, "digitales": 0}
    assert resumen["oracle_tags"]["etiquetas"] == 5
    assert db_catalogo.version_cargada(sesion, "oracle_cards") == "2026-11-15T10:00:00+00:00"
    # Ninguna relación apunta a una carta fuera del catálogo.
    conocidos = db_catalogo.oracle_ids_conocidos(sesion)
    assert all(r.oracle_id in conocidos for r in sesion.scalars(select(CartaEtiqueta)))


def test_volver_a_cargar_actualiza_sin_duplicar(sesion: Session) -> None:
    _cargar_todo(sesion)
    _cargar_todo(sesion)
    assert sesion.query(CartaOracle).count() == 11
    assert sesion.query(Impresion).count() == 9
    assert sesion.query(EtiquetaOracle).count() == 5


def test_la_carta_jugable_gana_al_token_homonimo(sesion: Session) -> None:
    # El token "Coruscation Mage" se llama como la carta (ver `catalogo.md`).
    _cargar_todo(sesion)
    assert db_catalogo.carta_por_nombre(sesion, "Coruscation Mage").layout == "normal"
    assert db_catalogo.carta_por_nombre(sesion, "No Existe") is None


def test_impresion_por_set_y_numero_distingue_la_estrella(sesion: Session) -> None:
    # 40K 250 es la Sol Ring de `sol-ring-28` en cardnexus; 250★ es su variante foil.
    _cargar_todo(sesion)
    comun = db_catalogo.impresion_por_set_numero(sesion, "40K", "250")
    estrella = db_catalogo.impresion_por_set_numero(sesion, "40k", "250★")
    assert comun and estrella and comun.scryfall_id != estrella.scryfall_id
    carta = sesion.get(CartaOracle, comun.oracle_id)
    assert carta.nombre == "Sol Ring" and comun.set_nombre == "Warhammer 40,000 Commander"
    assert db_catalogo.impresion_por_id(sesion, comun.scryfall_id) is comun


def test_reemplazar_etiquetas_borra_las_que_ya_no_estan(sesion: Session) -> None:
    _cargar_todo(sesion)
    db_catalogo.reemplazar_etiquetas(sesion, [{"scryfall_id": "t1", "slug": "solo-esta", "descripcion": "", "padres": "[]"}], [])
    assert [e.slug for e in sesion.scalars(select(EtiquetaOracle))] == ["solo-esta"]
    assert sesion.query(CartaEtiqueta).count() == 0


# --- Actualizar: bajar solo lo que cambió ----------------------------------------------

class _RespuestaFalsa:
    def __init__(self, datos: Optional[dict] = None, contenido: bytes = b"", cortar: bool = False) -> None:
        self._datos, self._contenido, self._cortar = datos or {}, contenido, cortar

    def raise_for_status(self) -> None:
        pass

    def json(self) -> dict:
        return self._datos

    def iter_content(self, chunk_size: int) -> Iterator[bytes]:
        yield self._contenido[: len(self._contenido) // 2]
        if self._cortar:
            raise ConnectionError("se cortó la descarga")
        yield self._contenido[len(self._contenido) // 2:]

    def __enter__(self) -> "_RespuestaFalsa":
        return self

    def __exit__(self, *args: Any) -> None:
        pass


class _HttpFalso:
    """Responde `bulk-data/<tipo>` y la descarga con los fixtures comprimidos."""

    def __init__(self, actualizado: str, cortar: bool = False) -> None:
        self.actualizado, self.descargas, self.cortar = actualizado, [], cortar
        self.por_archivo: Dict[str, str] = {}

    def get(self, url: str, **kwargs: Any) -> _RespuestaFalsa:
        if "/bulk-data/" in url:
            tipo = url.rsplit("/", 1)[1]
            actualizado = self.por_archivo.get(tipo, self.actualizado)
            return _RespuestaFalsa({"jsonl_download_uri": f"https://data/{tipo}.jsonl.gz", "updated_at": actualizado})
        tipo = url.rsplit("/", 1)[1].split(".")[0]
        self.descargas.append(tipo)
        contenido = gzip.compress((FIXTURES / f"{tipo}.jsonl").read_bytes())
        return _RespuestaFalsa(contenido=contenido, cortar=self.cortar)


def test_actualizar_baja_lo_que_cambio_y_salta_lo_que_no(sesion: Session, tmp_path: Path) -> None:
    http = _HttpFalso("2026-11-15T10:00:00+00:00")
    resultado = cs.actualizar_catalogo(sesion, sesion_http=http, carpeta=tmp_path)
    assert http.descargas == ["oracle_cards", "default_cards", "oracle_tags"]
    assert resultado["oracle_cards"] == {"cartas": 11}
    # Lo bajado se borra al cargarlo, y nada queda a medio escribir.
    assert not list(tmp_path.iterdir())

    http.descargas.clear()
    assert cs.actualizar_catalogo(sesion, sesion_http=http, carpeta=tmp_path) == {t: {} for t in cs.ARCHIVOS}
    assert http.descargas == []

    http.actualizado = "2026-11-16T10:00:00+00:00"
    cs.actualizar_catalogo(sesion, archivos=("oracle_tags",), sesion_http=http, carpeta=tmp_path)
    assert http.descargas == ["oracle_tags"]


# --- El archivo propio y su esquema ---------------------------------------------------

def test_el_catalogo_no_esta_en_la_base_principal() -> None:
    # Decisión del usuario (2026-11-15): un caché re-descargable no va al respaldo.
    assert not set(BaseCatalogo.metadata.tables) & set(Base.metadata.tables)


def test_un_esquema_viejo_se_reconstruye_vacio(tmp_path: Path) -> None:
    motor = create_engine(f"sqlite:///{(tmp_path / 'catalogo.db').as_posix()}")
    assert db_catalogo.asegurar_esquema(motor) is False  # archivo nuevo: se crea, no se "reconstruye"
    with Session(motor) as s:
        cs.cargar_archivo(s, "oracle_cards", FIXTURES / "oracle_cards.jsonl", "v1")
    assert db_catalogo.asegurar_esquema(motor) is False  # misma versión: no se toca
    with motor.begin() as c:
        c.execute(text(f"PRAGMA user_version = {VERSION_ESQUEMA - 1}"))
    assert db_catalogo.asegurar_esquema(motor) is True
    with Session(motor) as s:
        assert s.query(CartaOracle).count() == 0
        assert db_catalogo.version_cargada(s, "oracle_cards") is None  # la próxima actualización carga todo
    assert "rel_carta_etiqueta" in inspect(motor).get_table_names()


def test_una_descarga_cortada_no_deja_el_parcial(sesion: Session, tmp_path: Path) -> None:
    http = _HttpFalso("v1", cortar=True)
    with pytest.raises(ConnectionError):
        cs.actualizar_catalogo(sesion, archivos=("oracle_cards",), sesion_http=http, carpeta=tmp_path)
    assert not list(tmp_path.iterdir())
    assert db_catalogo.version_cargada(sesion, "oracle_cards") is None


def test_sin_cartas_lo_que_depende_de_ellas_no_registra_su_version(sesion: Session) -> None:
    # Con `--solo default_cards` sobre un catálogo vacío se guardarían cero impresiones y la
    # versión quedaría registrada: la próxima pasada las saltaría por "sin cambios".
    assert cs.cargar_archivo(sesion, "default_cards", FIXTURES / "default_cards.jsonl", "v1") == {}
    assert db_catalogo.version_cargada(sesion, "default_cards") is None


def test_si_las_cartas_cambian_se_recarga_lo_que_depende_aunque_no_cambie(sesion: Session, tmp_path: Path) -> None:
    http = _HttpFalso("v1")
    cs.actualizar_catalogo(sesion, sesion_http=http, carpeta=tmp_path)
    http.descargas.clear()
    http.por_archivo["oracle_cards"] = "v2"  # solo cambian las cartas
    cs.actualizar_catalogo(sesion, sesion_http=http, carpeta=tmp_path)
    assert http.descargas == ["oracle_cards", "default_cards", "oracle_tags"]


# --- Más casos de la carga ---------------------------------------------------------------

def test_el_upsert_actualiza_un_valor_que_cambio(sesion: Session) -> None:
    _cargar_todo(sesion)
    lutri = cs.fila_carta(_carta("Lutri, the Spellchaser"))
    assert lutri["game_changer"] is False  # excluido a propósito el 2026-02-09
    db_catalogo.guardar_cartas(sesion, [{**lutri, "game_changer": True, "tipo": "cambiado"}])
    guardada = sesion.get(CartaOracle, lutri["oracle_id"])
    sesion.refresh(guardada)
    assert (guardada.game_changer, guardada.tipo) == (True, "cambiado")
    assert sesion.query(CartaOracle).count() == 11


def test_mas_filas_que_un_lote(sesion: Session) -> None:
    base = cs.fila_carta(_carta("Sol Ring"))
    filas = [{**base, "oracle_id": f"00000000-0000-0000-0000-{i:012d}", "nombre": f"Sol Ring {i}"}
             for i in range(db_catalogo.LOTE * 2 + 500)]
    assert db_catalogo.guardar_cartas(sesion, filas) == len(filas)
    assert sesion.query(CartaOracle).count() == len(filas)


def test_una_relacion_repetida_se_cuenta_una_vez(sesion: Session) -> None:
    _cargar_todo(sesion)
    sol = cs.fila_carta(_carta("Sol Ring"))["oracle_id"]
    relacion = {"oracle_id": sol, "etiqueta_scryfall_id": "t1", "peso": None}
    resultado = db_catalogo.reemplazar_etiquetas(
        sesion, [{"scryfall_id": "t1", "slug": "x", "descripcion": "", "padres": "[]"}], [relacion, dict(relacion)]
    )
    assert resultado == (1, 1)
    assert sesion.query(CartaEtiqueta).count() == 1


def test_un_esquema_viejo_con_una_tabla_que_ya_no_existe_tambien_se_reconstruye(tmp_path: Path) -> None:
    # Una tabla que una versión vieja tenía, con clave foránea a las cartas: con las FK
    # encendidas, borrar solo las tablas de los modelos de hoy fallaba al borrar las cartas.
    motor = create_engine(f"sqlite:///{(tmp_path / 'catalogo.db').as_posix()}")
    db_catalogo.asegurar_esquema(motor)
    with Session(motor) as s:
        cs.cargar_archivo(s, "oracle_cards", FIXTURES / "oracle_cards.jsonl", "v1")
        sol = cs.fila_carta(_carta("Sol Ring"))["oracle_id"]
    with motor.begin() as c:
        c.execute(text("CREATE TABLE vieja (oracle_id TEXT REFERENCES dim_carta_oracle(oracle_id))"))
        c.execute(text("INSERT INTO vieja VALUES (:o)"), {"o": sol})
        c.execute(text(f"PRAGMA user_version = {VERSION_ESQUEMA - 1}"))
    assert db_catalogo.esquema_vigente(motor) is False
    assert db_catalogo.asegurar_esquema(motor) is True
    assert "vieja" not in inspect(motor).get_table_names()
    assert db_catalogo.esquema_vigente(motor) is True


def test_las_impresiones_solo_digitales_no_entran_y_las_viejas_se_borran(sesion: Session) -> None:
    # Damn de Arena Anthology 2 (línea real de Scryfall, `digital: true`): la carta suelta
    # de la F3 la ofrecía, y no existe en papel.
    cs.cargar_archivo(sesion, "oracle_cards", FIXTURES.parent / "manabox" / "oracle_cards.jsonl", "v1")
    [digital] = _objetos("default_cards_digital.jsonl")
    db_catalogo.guardar_impresiones(sesion, [cs.fila_impresion(digital)])  # lo que dejó una carga de antes
    assert db_catalogo.impresion_por_id(sesion, digital["id"]) is not None

    resumen = cs.cargar_archivo(sesion, "default_cards", FIXTURES / "default_cards_digital.jsonl", "v2")

    assert resumen == {"impresiones": 0, "impresiones_sin_carta": 0, "digitales": 1}
    assert db_catalogo.impresion_por_id(sesion, digital["id"]) is None


def test_las_etiquetas_de_una_carta_traen_sus_ancestros(sesion: Session) -> None:
    # Farewell lleva `sweeper` en el archivo; `removal` (su padre) no etiqueta cartas directamente.
    _cargar_todo(sesion)
    farewell = db_catalogo.carta_por_nombre(sesion, "Farewell")
    etiquetas = db_catalogo.etiquetas_con_ancestros(sesion, [farewell.oracle_id])[farewell.oracle_id]
    assert {"sweeper", "removal"} <= etiquetas
