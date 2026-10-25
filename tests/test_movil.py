"""La foto para el móvil (`src/movil.py`): qué lleva, cómo se prepara y cómo se sube.

Se arma contra una base temporal cargada por el propio pipeline, como las
pruebas de la API, y nunca sale a la red: ni a Scryfall (imágenes) ni a
Cloudflare (wrangler se reemplaza).
"""

import json
import subprocess
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import src.movil as movil
from src.db import agregar_a_wishlist, registrar_tienda
from src.db.models import Base, TasaCambio

TIENDAS = ["https://www.catlotus.cl", "https://www.paytowin.cl", "https://www.cardkingdom.com"]


def _oferta(url: str, carta: str, precio: float, titulo: str, url_oferta=None) -> dict:
    return {
        "tienda_url": url, "carta_nombre": carta, "precio_clp": precio,
        "titulo_tienda": titulo, "stock": 1, "url_oferta": url_oferta,
    }


@pytest.fixture
def engine(tmp_path):
    from src.db.ejecuciones import abrir_ejecucion, cerrar_ejecucion
    from src.pipeline import cargar_precios, sincronizar_dimensiones

    engine = create_engine(f"sqlite:///{tmp_path / 'movil.db'}")
    Base.metadata.create_all(engine)
    Sesion = sessionmaker(bind=engine)
    # Dos mazos: la vista de cada uno trae solo sus cartas y sus pedidos.
    cartas = {"Defile": "Sheoldred, the Apocalypse", "Sol Ring": "Vivi Ornitier"}
    with Sesion() as sesion:
        for url in TIENDAS:
            registrar_tienda(sesion, url)
        for carta, mazo in cartas.items():
            agregar_a_wishlist(sesion, carta, mazo)
        sesion.add(TasaCambio(fecha_vigencia=date(2026, 1, 1), valor_clp=1000.0))
        sesion.commit()
        sincronizar_dimensiones(sesion, TIENDAS, cartas)
        run_id = "20260915_120000"
        abrir_ejecucion(sesion, run_id, tasa_usd_clp=1000.0, tiendas_pedidas=3)
        cargar_precios(sesion, [
            _oferta(TIENDAS[0], "Defile", 700.0, "Defile [Dominaria United] - Inglés NM No Foil",
                    "https://www.catlotus.cl/defile-dmu"),
            _oferta(TIENDAS[2], "Defile", 1000.0, "Defile [Dominaria United] - Inglés NM No Foil"),
            _oferta(TIENDAS[1], "Sol Ring", 1500.0, "Sol Ring (CMM-379) - Commander Masters",
                    "https://www.paytowin.cl/products/sol-ring"),
            _oferta(TIENDAS[2], "Sol Ring", 1000.0, "Sol Ring [Commander Masters] - Inglés NM No Foil"),
        ], run_id)
        cerrar_ejecucion(sesion, run_id, tiendas_con_datos=3, filas_cargadas=4)
    yield engine
    engine.dispose()


# --- Qué lleva la foto -------------------------------------------------------

def test_la_foto_trae_una_vista_por_mazo_con_sus_propios_pedidos(engine):
    foto = movil.armar_foto(engine, resolver_imagenes=False)

    assert foto["version"] == movil.VERSION_FOTO
    vistas = {v["id"]: v for v in foto["vistas"]}
    assert list(vistas) == ["todo", "mazo:Sheoldred, the Apocalypse", "mazo:Vivi Ornitier"]

    todo = vistas["todo"]["carrito"]
    assert [c["carta"] for c in todo["cartas"]] == ["Defile", "Sol Ring"]
    assert {p["pedido"] for p in todo["pedidos"]} == {"catlotus.cl", "paytowin.cl"}

    # Los pedidos de un mazo son los de sus cartas, no un filtro del total:
    # por eso se precalculan en vez de filtrarse en el teléfono.
    sheoldred = vistas["mazo:Sheoldred, the Apocalypse"]
    assert [c["carta"] for c in sheoldred["carrito"]["cartas"]] == ["Defile"]
    assert [p["pedido"] for p in sheoldred["carrito"]["pedidos"]] == ["catlotus.cl"]
    assert sheoldred["optimizador"]["factible"] is True
    assert [a["carta"] for a in sheoldred["optimizador"]["asignacion"]] == ["Defile"]


def test_la_foto_trae_las_ofertas_de_cada_carta_con_la_referencia(engine):
    foto = movil.armar_foto(engine, resolver_imagenes=False)

    assert set(foto["ofertas"]) == {"Defile", "Sol Ring"}
    tiendas = [(o["tienda"], o["es_benchmark"]) for o in foto["ofertas"]["Defile"]["ofertas"]]
    assert tiendas == [("catlotus.cl", False), ("cardkingdom.com", True)]
    assert foto["tasa"] == pytest.approx(1000.0)
    assert {t["tienda"] for t in foto["frescura"]["tiendas"]} == {"catlotus.cl", "paytowin.cl", "cardkingdom.com"}
    # Es JSON de verdad: sin NaN ni tipos de numpy.
    json.dumps(foto, allow_nan=False)


def test_la_foto_resuelve_una_imagen_por_carta_y_edicion(engine, monkeypatch):
    import src.api.rutas.imagenes as imagenes

    pedidas = []

    def _falsa(carta, edicion=None, version="normal"):
        pedidas.append((carta, edicion, version))
        return f"https://cards.scryfall.io/normal/front/{carta}.jpg"

    monkeypatch.setattr(imagenes, "url_imagen", _falsa)
    foto = movil.armar_foto(engine)

    assert len(pedidas) == 2
    assert all(version == "normal" for _, _, version in pedidas)
    defile = next(c for c in foto["vistas"][0]["carrito"]["cartas"] if c["carta"] == "Defile")
    assert foto["imagenes"][f"Defile|{defile['edicion'] or ''}"].endswith("Defile.jpg")


def test_los_tokens_tienen_vista_propia_porque_no_tienen_mazo():
    vistas = movil._vistas(["Vivi Ornitier"], hay_tokens=True)
    assert [v["id"] for v in vistas] == ["todo", "mazo:Vivi Ornitier", "tokens"]
    assert vistas[-1]["tipo"] == "token"
    assert [v["id"] for v in movil._vistas([], hay_tokens=False)] == ["todo"]


# --- Configuración -----------------------------------------------------------

def test_sin_archivo_de_configuracion_no_se_publica(tmp_path):
    assert movil.leer_config(tmp_path / "no-existe.env") is None


def test_la_configuracion_exige_el_worker(tmp_path):
    ruta = tmp_path / "cloudflare.env"
    ruta.write_text("api_token=abc\n", encoding="utf-8")
    assert movil.leer_config(ruta) is None


def test_la_configuracion_lee_el_worker_y_el_token_opcional(tmp_path):
    ruta = tmp_path / "cloudflare.env"
    ruta.write_text("# comentario\nworker='palta'\nclave=una clave larga\napi_token=secreto\n", encoding="utf-8")
    config = movil.leer_config(ruta)
    assert config == movil.ConfigCloudflare(worker="palta", clave="una clave larga", api_token="secreto")


def test_publicar_sin_configuracion_no_arma_nada(monkeypatch, engine):
    monkeypatch.setattr(movil, "leer_config", lambda: None)
    monkeypatch.setattr(movil, "armar_foto", lambda *a, **k: pytest.fail("no debía armar la foto"))
    assert movil.publicar_foto(engine) is None


# --- Preparar y subir --------------------------------------------------------

def test_preparar_la_carpeta_copia_el_front_y_agrega_los_datos(tmp_path):
    dist = tmp_path / "dist-movil"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html>", encoding="utf-8")
    (dist / "assets" / "app.js").write_text("//", encoding="utf-8")
    destino = tmp_path / "publicacion"
    (destino).mkdir()
    (destino / "viejo.txt").write_text("de la foto anterior", encoding="utf-8")

    movil.preparar_carpeta({"version": 1, "nombre": "Kĩli"}, destino=destino, dist=dist)

    assert (destino / "assets" / "app.js").exists()
    assert not (destino / "viejo.txt").exists()
    assert json.loads((destino / "datos.json").read_text(encoding="utf-8"))["nombre"] == "Kĩli"


def test_sin_front_compilado_preparar_lo_dice(tmp_path):
    with pytest.raises(FileNotFoundError, match="build:movil"):
        movil.preparar_carpeta({}, destino=tmp_path / "pub", dist=tmp_path / "no-compilado")


def test_subir_pone_la_contrasena_delante_de_los_archivos(monkeypatch, tmp_path):
    vistos = {}
    # Salida real de wrangler 4.151 (2026-10-19).
    salida = (
        "Uploaded palta (5.94 sec)\n"
        "Deployed palta triggers (0.74 sec)\n"
        "  https://palta.mtg-price-tracker.workers.dev\n"
    )

    def _run(comando, **kwargs):
        # La configuración y el secret viven en una carpeta temporal que se borra
        # al terminar: se leen mientras wrangler "corre".
        config = Path(comando[comando.index("--config") + 1])
        secretos = Path(comando[comando.index("--secrets-file") + 1])
        vistos.update(
            comando=comando, env=kwargs["env"], temporal=config.parent,
            config=json.loads(config.read_text(encoding="utf-8")),
            secretos=json.loads(secretos.read_text(encoding="utf-8")),
        )
        return subprocess.CompletedProcess(comando, 0, stdout=salida, stderr="")

    monkeypatch.setattr(movil.shutil, "which", lambda nombre: f"C:/node/{nombre}.cmd")
    monkeypatch.setattr(movil.subprocess, "run", _run)
    url = movil.subir(tmp_path, movil.ConfigCloudflare(worker="palta", clave="ñandú", api_token="t0k"))

    assert url == "https://palta.mtg-price-tracker.workers.dev"
    assert vistos["comando"][:4] == ["C:/node/npx.cmd", "--no-install", "wrangler", "deploy"]
    config = vistos["config"]
    assert config["name"] == "palta"
    assert config["main"] == str(movil.SCRIPT_WORKER)
    # Sin run_worker_first los archivos se sirven directo y la contraseña no protege nada.
    assert config["assets"] == {"directory": str(tmp_path), "binding": "ASSETS", "run_worker_first": True}
    assert config["preview_urls"] is False
    assert vistos["secretos"] == {"CLAVE": "ñandú"}
    assert vistos["env"]["CLOUDFLARE_API_TOKEN"] == "t0k"
    # Ni la configuración ni la contraseña quedan en disco.
    assert not vistos["temporal"].exists()


def test_sin_clave_local_no_se_toca_el_secret_del_worker(monkeypatch, tmp_path):
    comandos = []
    monkeypatch.setattr(movil.shutil, "which", lambda nombre: "npx")
    monkeypatch.setattr(
        movil.subprocess, "run",
        lambda comando, **k: comandos.append(comando) or subprocess.CompletedProcess(comando, 0, stdout="", stderr=""),
    )
    movil.subir(tmp_path, movil.ConfigCloudflare(worker="palta"))
    assert "--secrets-file" not in comandos[0]


def test_el_script_del_worker_esta_donde_lo_busca_la_configuracion():
    assert movil.SCRIPT_WORKER.exists()


def test_si_wrangler_no_informa_la_url_igual_se_publica(monkeypatch, tmp_path):
    monkeypatch.setattr(movil.shutil, "which", lambda nombre: "npx")
    monkeypatch.setattr(
        movil.subprocess, "run",
        lambda comando, **k: subprocess.CompletedProcess(comando, 0, stdout="Uploaded palta", stderr=""),
    )
    assert movil.subir(tmp_path, movil.ConfigCloudflare(worker="palta")) is None


def test_si_wrangler_falla_se_levanta_con_su_salida(monkeypatch, tmp_path):
    monkeypatch.setattr(movil.shutil, "which", lambda nombre: "npx")
    monkeypatch.setattr(
        movil.subprocess, "run",
        lambda comando, **k: subprocess.CompletedProcess(comando, 1, stdout="", stderr="Project not found"),
    )
    with pytest.raises(RuntimeError, match="Project not found"):
        movil.subir(tmp_path, movil.ConfigCloudflare(worker="palta"))


def test_la_foto_lleva_whatsapp_sin_datos_de_terceros(engine):
    from datetime import datetime, timedelta, timezone

    from src.db.whatsapp import guardar_descarga, guardar_publicaciones, registrar_grupo
    from src.listas_venta import CartaEnLista
    from src.whatsapp import MANABOX, TIPO_CARTAS, Publicacion

    ahora = datetime.now(timezone.utc)
    with sessionmaker(bind=engine)() as s:
        grupo = registrar_grupo(s, "Magic Chile", ahora, 10, ahora)
        guardar_publicaciones(s, grupo, [Publicacion(
            "https://manabox.app/decks/A", MANABOX, "+56 9 1234 5678", ahora - timedelta(days=1), "venta",
            TIPO_CARTAS, 750.0, texto="Vendo CK750, escríbeme al +56 9 1234 5678")])
        guardar_descarga(s, 1, "Stock", [CartaEnLista("Defile", "dmu", "83", False, 1, 0.4)])

    foto = movil.armar_foto(engine, resolver_imagenes=False)
    (defile,) = foto["whatsapp"]["cartas"]
    assert defile["carta"] == "Defile" and defile["mejor"]["precio"] == 300
    # El teléfono del vendedor no viaja a Cloudflare: ni como autor, ni como contacto, ni en el texto.
    assert "1234 5678" not in json.dumps(foto)
    assert "56912345678" not in json.dumps(foto)
