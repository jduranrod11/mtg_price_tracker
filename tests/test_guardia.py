"""Hooks del proyecto (`.claude/hooks/guardia.py`), probados por sus funciones.

Producción es la carpeta con `.git/`; un worktree tiene un archivo `.git`. La
corrida viva se arma con el PID de este mismo proceso, que es exactamente lo que
el cerrojo del pipeline (`_sigue_viva`) reconoce como vivo.
"""

import importlib.util
import io
import json
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

RUTA_GUARDIA = Path(__file__).resolve().parent.parent / ".claude" / "hooks" / "guardia.py"
_spec = importlib.util.spec_from_file_location("guardia", RUTA_GUARDIA)
assert _spec is not None and _spec.loader is not None
guardia = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(guardia)


@pytest.fixture
def produccion(tmp_path: Path) -> Path:
    raiz = tmp_path / "mtg_price_tracker"
    (raiz / ".git").mkdir(parents=True)
    (raiz / "src" / "extractors").mkdir(parents=True)
    return raiz


@pytest.fixture
def worktree(tmp_path: Path) -> Path:
    raiz = tmp_path / "wt-arreglo"
    (raiz / "src").mkdir(parents=True)
    (raiz / ".git").write_text("gitdir: ../mtg_price_tracker/.git/worktrees/wt-arreglo", encoding="utf-8")
    return raiz


def _abrir_corrida_viva(raiz: Path) -> None:
    conexion = sqlite3.connect(raiz / "mtg_tracker.db")
    conexion.execute("CREATE TABLE dim_ejecucion (ejecucion_id TEXT, inicio_utc TEXT, estado TEXT, pid INTEGER)")
    conexion.execute(
        "INSERT INTO dim_ejecucion VALUES (?, ?, 'en_curso', ?)",
        ("20261115_120000", datetime.now(timezone.utc).isoformat(), os.getpid()),
    )
    conexion.commit()
    conexion.close()


def _edicion(ruta: Path) -> dict:
    return {"tool_name": "Edit", "tool_input": {"file_path": str(ruta)}, "cwd": str(ruta.parent)}


def _comando(comando: str, cwd: Path) -> dict:
    return {"tool_name": "Bash", "tool_input": {"command": comando}, "cwd": str(cwd)}


# --- edicion ---------------------------------------------------------------------

def test_editar_src_con_una_corrida_viva_se_bloquea(produccion: Path) -> None:
    _abrir_corrida_viva(produccion)
    motivo = guardia.modo_edicion(_edicion(produccion / "src" / "extractors" / "shopify.py"))
    assert motivo and "20261115_120000" in motivo


def test_editar_fuera_de_lo_que_ejecuta_el_pipeline_pasa(produccion: Path) -> None:
    _abrir_corrida_viva(produccion)
    assert guardia.modo_edicion(_edicion(produccion / "tests" / "test_x.py")) is None
    assert guardia.modo_edicion(_edicion(produccion / ".claude" / "rules" / "tiendas.md")) is None


def test_editar_src_sin_corrida_viva_pasa(produccion: Path) -> None:
    assert guardia.modo_edicion(_edicion(produccion / "src" / "pipeline.py")) is None


def test_en_un_worktree_editar_src_pasa_aunque_produccion_corra(produccion: Path, worktree: Path) -> None:
    _abrir_corrida_viva(produccion)
    assert guardia.modo_edicion(_edicion(worktree / "src" / "pipeline.py")) is None


# --- comando ---------------------------------------------------------------------

@pytest.mark.parametrize("comando", ["uv run main.py", "uv run main.py --tienda https://x.cl", "uv run python main.py --forzar"])
def test_main_py_en_un_worktree_se_bloquea(worktree: Path, comando: str) -> None:
    assert "producción" in guardia.modo_comando(_comando(comando, worktree))


def test_un_cd_al_worktree_cuenta_aunque_la_sesion_este_en_produccion(produccion: Path, worktree: Path) -> None:
    for comando in (f'cd "{worktree}" && uv run main.py', f"cd {worktree.as_posix()} ; uv run main.py"):
        assert guardia.modo_comando(_comando(comando, produccion))
    assert guardia.modo_comando(_comando(f"cd {worktree.as_posix()} && uv run pytest -q", produccion)) is None


def test_rutas_de_git_bash() -> None:
    assert guardia.ruta_local("/c/Users/peps1/orca") == Path("C:/Users/peps1/orca")
    assert guardia.ruta_local("src/db") == Path("src/db")


def test_main_py_en_produccion_lo_decide_su_propio_cerrojo(produccion: Path) -> None:
    _abrir_corrida_viva(produccion)
    assert guardia.modo_comando(_comando("uv run main.py", produccion)) is None


def test_un_nombre_que_contiene_main_py_no_es_main_py(worktree: Path) -> None:
    assert guardia.modo_comando(_comando("uv run pytest tests/test_domain.py", worktree)) is None


def test_alembic_con_una_corrida_viva_se_bloquea(produccion: Path) -> None:
    _abrir_corrida_viva(produccion)
    assert guardia.modo_comando(_comando("uv run alembic upgrade head", produccion))
    assert guardia.modo_comando(_comando("uv run alembic history", produccion)) is None


# --- verificador -----------------------------------------------------------------

@pytest.mark.parametrize("comando", [
    'uv run scripts/buscar_carta.py "Dwight Schrute, Hay King"',
    "uv run scripts/sondear_set.py mbc --solo-sistema",
    "uv run python .claude/skills/consultar-base/scripts/consultar.py corridas",
    "uv run python .claude/skills/diagnosticar-corrida/scripts/diagnosticar.py --sin-log 2>&1",
    "git log --oneline -5",
])
def test_verificador_permite_las_consultas(comando: str) -> None:
    assert guardia.modo_verificador(_comando(comando, Path("."))) is None


@pytest.mark.parametrize("comando", [
    "uv run main.py",
    "uv run scripts/buscar_carta.py x; uv run main.py",
    "uv run scripts/buscar_carta.py x && rm -rf src",
    "uv run scripts/buscar_carta.py x > salida.txt",
    "uv run python -c \"import sqlite3\"",
    "curl https://www.cardkingdom.com",
])
def test_verificador_bloquea_lo_demas(comando: str) -> None:
    assert guardia.modo_verificador(_comando(comando, Path(".")))


# --- escriba ---------------------------------------------------------------------

def test_escriba_solo_edita_las_reglas(produccion: Path) -> None:
    (produccion / ".claude" / "rules").mkdir(parents=True)
    assert guardia.modo_escriba(_edicion(produccion / ".claude" / "rules" / "tiendas.md")) is None
    assert guardia.modo_escriba(_edicion(produccion / "CLAUDE.md")) is None
    assert guardia.modo_escriba(_edicion(produccion / "src" / "pipeline.py"))
    assert guardia.modo_escriba(_edicion(produccion / ".claude" / "settings.json"))


def test_escriba_en_bash_solo_prueba_las_reglas_y_lee_git(produccion: Path) -> None:
    assert guardia.modo_escriba(_comando("uv run pytest -q tests/test_reglas_claude.py", produccion)) is None
    assert guardia.modo_escriba(_comando("git diff master -- .claude/rules", produccion)) is None
    assert guardia.modo_escriba(_comando("uv run pytest -q", produccion))
    assert guardia.modo_escriba(_comando("git commit -am x", produccion))
    assert guardia.modo_escriba(_comando("uv run pytest -q tests/test_reglas_claude.py; rm x", produccion))


# --- el modo del agente, por su tipo (compañeros de un agent team) ---------------

def _por_main(modo: str, evento: dict, monkeypatch: pytest.MonkeyPatch) -> int:
    """Como lo llama Claude Code: el evento por stdin y el modo como argumento."""
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(json.dumps(evento).encode("utf-8"))))
    return guardia.main(["guardia.py", modo])


def test_un_subagente_verificador_recibe_su_modo_por_su_tipo(worktree: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # En el evento de un subagente, `agent_type` es el tipo de su definición (medido).
    evento = {**_comando("uv run python -c \"import sqlite3\"", worktree), "agent_type": "verificador-tiendas"}
    assert _por_main("comando", evento, monkeypatch) == guardia.BLOQUEAR
    evento = {**_comando("uv run scripts/buscar_carta.py \"Sol Ring\"", worktree), "agent_type": "verificador-tiendas"}
    assert _por_main("comando", evento, monkeypatch) == 0


def test_un_subagente_escriba_solo_edita_las_reglas(produccion: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (produccion / ".claude" / "rules").mkdir(parents=True)
    fuera = {**_edicion(produccion / "tests" / "test_x.py"), "agent_type": "escriba-reglas"}
    assert _por_main("edicion", fuera, monkeypatch) == guardia.BLOQUEAR
    regla = {**_edicion(produccion / ".claude" / "rules" / "tiendas.md"), "agent_type": "escriba-reglas"}
    assert _por_main("edicion", regla, monkeypatch) == 0


SESION = "8e0121a9-0000-4000-8000-000000000000"


@pytest.fixture
def equipo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """La config de un equipo como la escribió Claude Code 2.1.325 el 2026-11-15 (recortada)."""
    carpeta = tmp_path / "teams"
    (carpeta / "session-8e0121a9").mkdir(parents=True)
    miembros = [("team-lead", "team-lead"), ("hipotesis-parser", "general-purpose"),
                ("prueba-verificador", "verificador-tiendas"), ("prueba-escriba", "escriba-reglas"),
                ("log-verificador", "verificador-tiendas")]
    config = {"name": "session-8e0121a9", "leadSessionId": SESION, "members": [
        {"agentId": f"{n}@session-8e0121a9", "name": n, "agentType": t} for n, t in miembros]}
    (carpeta / "session-8e0121a9" / "config.json").write_text(json.dumps(config), encoding="utf-8")
    monkeypatch.setattr(guardia, "CARPETA_EQUIPOS", carpeta)
    return carpeta


def _de_companero(evento: dict, nombre: str) -> dict:
    # Así llega el evento de un compañero (medido): `agent_type` es su NOMBRE, no su tipo.
    return {**evento, "agent_type": nombre, "agent_id": f"a{nombre}-78600bf0f106c8fb", "session_id": SESION}


def test_un_companero_verificador_recibe_su_modo_por_la_config_del_equipo(
    worktree: Path, equipo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # El 2026-11-15 este comando corrió sin bloqueo en un team real: la guardia buscaba
    # `verificador-tiendas` en `agent_type` y llegaba `prueba-verificador`.
    evento = _de_companero(_comando("uv run python -c 'print(1)'", worktree), "prueba-verificador")
    assert _por_main("comando", evento, monkeypatch) == guardia.BLOQUEAR
    evento = _de_companero(_comando("git status", worktree), "log-verificador")
    assert _por_main("comando", evento, monkeypatch) == 0


def test_un_companero_escriba_recibe_su_modo_por_la_config_del_equipo(
    worktree: Path, equipo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # El 2026-11-15 `prueba-escriba` creó tests/_prueba_guardia.txt sin bloqueo.
    evento = _de_companero(_edicion(worktree / "tests" / "_prueba_guardia.txt"), "prueba-escriba")
    assert _por_main("edicion", evento, monkeypatch) == guardia.BLOQUEAR


def test_un_companero_comun_o_sin_config_no_recibe_modo(worktree: Path, equipo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    evento = _de_companero(_comando("uv run python -c 'print(1)'", worktree), "hipotesis-parser")
    assert _por_main("comando", evento, monkeypatch) == 0
    # Sesión sin equipo registrado: no hay cómo saber el tipo, y no se inventa.
    ajeno = {**evento, "agent_type": "prueba-verificador", "session_id": "ffffffff-1111"}
    assert guardia.modo_del_agente(ajeno) is None


def test_los_demas_agentes_no_cargan_un_modo_ajeno(worktree: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for tipo in ("diagnosticador", "Explore", ""):
        evento = {**_comando("uv run python -c \"import sqlite3\"", worktree), "agent_type": tipo}
        assert _por_main("comando", evento, monkeypatch) == 0


# --- worktrees de las automatizaciones de Orca -------------------------------------

@pytest.fixture
def automatizacion(tmp_path: Path) -> Path:
    # El nombre real que le dio Orca 1.4.259 a la primera corrida, el 2026-11-15.
    raiz = tmp_path / "auto-revisar-corrida-diaria-run-1-20261115T0514"
    (raiz / "src").mkdir(parents=True)
    (raiz / ".git").write_text("gitdir: ../mtg_price_tracker/.git/worktrees/auto-revisar", encoding="utf-8")
    return raiz


def test_en_un_worktree_de_automatizacion_no_se_edita_nada(automatizacion: Path, produccion: Path) -> None:
    # Orca lanza a Claude en Bypass Permissions: este hook es lo único que lo frena.
    for archivo in (automatizacion / "src" / "pipeline.py", automatizacion / "informe.md"):
        assert "automatización" in guardia.modo_edicion(_edicion(archivo))
    # Tampoco fuera del worktree, con una ruta absoluta a producción.
    afuera = {**_edicion(produccion / "src" / "pipeline.py"), "cwd": str(automatizacion)}
    assert guardia.modo_edicion(afuera)


@pytest.mark.parametrize("comando", [
    "git commit -am 'arreglo'",
    "git push origin HEAD",
    "git checkout master",
    "uv run scripts/buscar_carta.py \"Sol Ring\"",
    r"uv run python scripts\cambiar_url.py",
    "uv run scripts/enviar_alertas.py --prueba",
    "uv run main.py --tienda https://www.reino-eldrazi.cl",
    "uv run alembic current",
    "sqlite3 C:/Users/peps1/Code/mtg/mtg_price_tracker/mtg_tracker.db",
    "MTG_DB_URL=sqlite:///C:/x/mtg_tracker.db uv run python -c \"from src.db import cambiar_url_tienda\"",
])
def test_en_un_worktree_de_automatizacion_se_bloquea_lo_que_cambia_algo(automatizacion: Path, comando: str) -> None:
    assert "automatización" in guardia.modo_comando(_comando(comando, automatizacion))


@pytest.mark.parametrize("comando", [
    "uv run python .claude/skills/diagnosticar-corrida/scripts/diagnosticar.py --precheck",
    "uv run python .claude/skills/consultar-base/scripts/consultar.py corridas",
    "git status",
    "git log --oneline -5",
    "git diff master",
    "uv run pytest -q",
    "orca worktree set --worktree active --comment \"reino-eldrazi.cl degradada\" --workspace-status in-review --unread --json",
])
def test_en_un_worktree_de_automatizacion_se_lee_e_informa(automatizacion: Path, comando: str) -> None:
    assert guardia.modo_comando(_comando(comando, automatizacion)) is None


def test_un_worktree_normal_no_es_de_automatizacion(worktree: Path, produccion: Path) -> None:
    assert guardia.modo_comando(_comando("git commit -am x", worktree)) is None
    assert guardia.modo_edicion(_edicion(worktree / "src" / "pipeline.py")) is None
    assert not guardia.es_de_automatizacion(produccion)


# --- git que cambia archivos en producción con una corrida viva ---------------------

@pytest.mark.parametrize("comando", [
    "git merge --ff-only jduranrod11/coleccion-f1",
    "git pull",
    "git checkout master -- src/db/models.py",
    "git reset --hard HEAD~1",
    "git stash pop",
    "git -c core.autocrlf=false rebase master",
])
def test_git_que_cambia_archivos_en_produccion_con_corrida_viva_se_bloquea(produccion: Path, comando: str) -> None:
    # El 2026-11-15 un merge a master casi entra con una corrida viva: la guardia no lo veía.
    _abrir_corrida_viva(produccion)
    motivo = guardia.modo_comando(_comando(comando, produccion))
    assert motivo and "20261115_120000" in motivo


@pytest.mark.parametrize("comando", ["git status", "git log --oneline -3", "git diff master", "git stash list",
                                     "git branch -D vieja", "git merge-base master HEAD"])
def test_git_que_solo_lee_pasa_aunque_haya_corrida_viva(produccion: Path, comando: str) -> None:
    _abrir_corrida_viva(produccion)
    assert guardia.modo_comando(_comando(comando, produccion)) is None


def test_git_que_cambia_archivos_sin_corrida_viva_pasa(produccion: Path) -> None:
    assert guardia.modo_comando(_comando("git merge --ff-only rama", produccion)) is None


def test_git_menos_c_apunta_a_produccion_aunque_la_sesion_este_en_un_worktree(produccion: Path, worktree: Path) -> None:
    _abrir_corrida_viva(produccion)
    assert guardia.modo_comando(_comando(f'git -C "{produccion}" merge --ff-only rama', worktree))
    # Y al revés: en el worktree se puede, aunque producción esté corriendo.
    assert guardia.modo_comando(_comando("git checkout -b otra", worktree)) is None
    assert guardia.modo_comando(_comando(f"git -C {worktree.as_posix()} reset --hard", produccion)) is None


def test_importar_una_coleccion_con_corrida_viva_se_bloquea_y_la_vista_previa_pasa(produccion: Path) -> None:
    _abrir_corrida_viva(produccion)
    assert guardia.modo_comando(_comando("uv run scripts/importar_manabox.py Todo.csv --dueno Pepe --guardar", produccion))
    assert guardia.modo_comando(_comando("uv run scripts/importar_manabox.py Todo.csv --dueno Pepe", produccion)) is None
