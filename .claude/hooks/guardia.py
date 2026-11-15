"""Hooks PreToolUse del proyecto: lo que tiene que cumplirse aunque el agente lo olvide.

Claude Code le pasa el evento por stdin (JSON). Salir con 2 bloquea la acción y el
texto de stderr le llega al agente como motivo; salir con 0 la deja pasar. Un error
inesperado sale con 1, que **no** bloquea: una guardia rota no debe paralizar el
trabajo, y el aviso se ve en la sesión.

Modos (primer argumento), ver `.claude/rules/agentes.md`:

* `edicion`  -- Edit/Write en la carpeta de producción: con una corrida viva no se
  toca `src/`, `main.py` ni `migrations/` (lo que importa el pipeline en marcha).
  En un worktree no aplica: ahí editar no afecta la corrida.
* `comando`  -- Bash/PowerShell: `main.py` solo corre en la carpeta de producción
  (en un worktree le pegaría a las tiendas reales), y Alembic o la siembra no
  escriben en la base con una corrida viva.
* `verificador` -- el subagente verificador-tiendas: Bash solo para las consolas
  de consulta (`buscar_carta`, `sondear_set`) y las skills de solo lectura.
* `escriba` -- el subagente escriba-reglas: solo edita `.claude/rules/*.md` y `CLAUDE.md`,
  y en Bash solo corre la prueba de las reglas y git de lectura.

Dentro de `edicion` y `comando` va además la regla de las **automatizaciones de Orca**: en
un worktree que creó una automatización (su carpeta empieza con `auto-`), el agente solo
informa. Orca lanza a Claude en modo Bypass Permissions, así que nada le pide permiso y
este hook es lo único que lo frena.

La liveness de una corrida sale de `src/db/ejecuciones.py` (Reglas de Negocio #8),
no de una copia: si el cerrojo cambia, la guardia cambia con él.
"""

from __future__ import annotations

import json
import re
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Optional

BLOQUEAR = 2

# Lo que el pipeline en marcha importa o puede importar a mitad de camino.
PROTEGIDOS_EN_CORRIDA = ("src/", "main.py", "migrations/")

RE_MAIN = re.compile(r"(^|[\s/\\\"'])main\.py\b")
# Lo que escribe en la base de producción y no debe competir con una corrida viva:
# Alembic, la siembra e importar una colección (2026-11-15; su vista previa sin
# `--guardar` hace rollback y pasa).
RE_ESCRIBE_BASE = re.compile(
    r"\balembic\b.*\b(upgrade|downgrade|stamp)\b|\bsembrar_catalogo\.py\b"
    r"|\bimportar_manabox\.py\b.*--guardar"
)
# Git que cambia los archivos del checkout: en producción, con una corrida viva, es lo
# mismo que editar `src/` a mano. El 2026-11-15 un `git merge` de un worktree a `master`
# no lo vio la guardia; se evitó solo porque se revisó a mano antes de integrar.
# Admite `git -C <carpeta>` y opciones `-c clave=valor` antes de la orden.
RE_GIT_CAMBIA_ARBOL = re.compile(
    r"\bgit(?:\s+-C\s+(?P<carpeta>\"[^\"]+\"|'[^']+'|\S+)|\s+-c\s+\S+)*"
    r"\s+(?P<orden>merge|pull|checkout|switch|reset|rebase|cherry-pick|revert|restore|am|apply"
    r"|stash\s+(?:pop|apply))(?=\s|$)"  # no `\b`: `merge-base` solo lee y calzaba
)

# verificador-tiendas: comandos completos permitidos (sin encadenar ni redirigir).
PERMITIDOS_VERIFICADOR = (
    re.compile(r"^uv run (python )?scripts[\\/](buscar_carta|sondear_set)\.py(\s|$)"),
    re.compile(r"^uv run python \.claude[\\/]skills[\\/](consultar-base|diagnosticar-corrida)[\\/]scripts[\\/]\w+\.py(\s|$)"),
    re.compile(r"^git (status|log|diff|show)(\s|$)"),
)
RE_METACARACTERES = re.compile(r"[;&|<>`]|\$\(")

# Automatizaciones de Orca: la carpeta del worktree que crean se llama
# `auto-<automatización>-run-<n>-<fecha>` (medido con Orca 1.4.259).
PREFIJO_AUTOMATIZACION = "auto-"
# Lo que un agente desatendido no corre: git que cambia el repositorio, toda consola de
# `scripts/` (le pegan a las tiendas, a Telegram, a Cloudflare o escriben en la base),
# el pipeline, Alembic, y cualquier camino a la base de producción.
RE_PROHIBIDO_AUTOMATIZACION = re.compile(
    r"\bgit\s+(commit|push|merge|rebase|reset|cherry-pick|revert|am|tag|stash|checkout|switch|restore|clean|apply)\b"
    r"|scripts[\\/][\w-]+\.py|(^|[\s/\\\"'])main\.py\b|reporte_oportunidades\.py|\balembic\b"
    r"|mtg_tracker\.db|MTG_DB_URL"
)
# Los scripts de las skills de solo lectura sí corren: son cómo el agente lee la base.
RE_SCRIPTS_DE_SKILL = re.compile(r"\.claude[\\/]skills[\\/][\w-]+[\\/]scripts[\\/]")


def prohibido_en_automatizacion(comando: str) -> bool:
    return bool(RE_PROHIBIDO_AUTOMATIZACION.search(RE_SCRIPTS_DE_SKILL.sub("", comando)))

PERMITIDOS_ESCRIBA = (re.compile(r"^\.claude/rules/[^/]+\.md$"), re.compile(r"^CLAUDE\.md$"))
PERMITIDOS_ESCRIBA_COMANDO = (
    re.compile(r"^uv run pytest( -q)? tests[\\/]test_reglas_claude\.py(\s|$)"),
    re.compile(r"^git (status|log|diff|show)(\s|$)"),
)


# --- Dónde está uno --------------------------------------------------------------

def raiz_checkout(desde: Path) -> Optional[Path]:
    """La carpeta del checkout (principal o worktree) que contiene `desde`."""
    for carpeta in [desde, *desde.parents]:
        if (carpeta / ".git").exists():
            return carpeta
    return None


RE_CD_INICIAL = re.compile(r"""^\s*(?:cd|Set-Location|sl)\s+(?:"([^"]+)"|'([^']+)'|([^\s;&|]+))\s*(?:&&|;|\|\|)""")
RE_RUTA_MSYS = re.compile(r"^/([a-zA-Z])(/|$)")


def ruta_local(texto: str) -> Path:
    """`/c/Users/...` de Git Bash a `C:/Users/...`; el resto tal cual."""
    return Path(RE_RUTA_MSYS.sub(lambda m: f"{m.group(1).upper()}:/", texto))


def directorio_del_comando(comando: str, cwd: str) -> Path:
    """Dónde corre de verdad el comando: un `cd X &&` inicial manda sobre el cwd de la sesión."""
    base = ruta_local(cwd or ".")
    m = RE_CD_INICIAL.match(comando)
    if not m:
        return base
    destino = ruta_local(next(g for g in m.groups() if g))
    return destino if destino.is_absolute() else base / destino


def es_produccion(raiz: Path) -> bool:
    """La carpeta principal tiene `.git/` como carpeta; un worktree, como archivo."""
    return (raiz / ".git").is_dir()


def es_de_automatizacion(raiz: Optional[Path]) -> bool:
    """Si el checkout es un worktree que creó una automatización de Orca."""
    return raiz is not None and not es_produccion(raiz) and raiz.name.startswith(PREFIJO_AUTOMATIZACION)


def relativa(ruta: Path, raiz: Path) -> Optional[str]:
    try:
        return ruta.resolve().relative_to(raiz.resolve()).as_posix()
    except ValueError:
        return None


# --- Corrida viva ----------------------------------------------------------------

def corrida_viva(raiz: Path) -> Optional[str]:
    """La `ejecucion_id` de una corrida viva en la base de producción, o None.

    Abre la base en solo lectura y decide con `_sigue_viva`, la misma función del
    cerrojo del pipeline. Sin base no hay corrida que proteger.
    """
    base = raiz / "mtg_tracker.db"
    if not base.is_file():
        return None
    sys.path.insert(0, str(raiz))
    from src.db.ejecuciones import HORAS_CORRIDA_VIVA, _sigue_viva

    conexion = sqlite3.connect(f"file:{base.as_posix()}?mode=ro", uri=True, timeout=5)
    try:
        filas = conexion.execute(
            "SELECT ejecucion_id, inicio_utc, pid FROM dim_ejecucion WHERE estado = 'en_curso' "
            "ORDER BY ejecucion_id DESC"
        ).fetchall()
    finally:
        conexion.close()
    limite = datetime.now(timezone.utc) - timedelta(hours=HORAS_CORRIDA_VIVA)
    for ejecucion_id, inicio, pid in filas:
        marca = datetime.fromisoformat(str(inicio)) if inicio else None
        if marca is not None and marca.tzinfo is None:
            marca = marca.replace(tzinfo=timezone.utc)
        if _sigue_viva(SimpleNamespace(inicio_utc=marca, pid=pid), limite):
            return ejecucion_id
    return None


def aviso_corrida(ejecucion_id: str, que: str) -> str:
    return (
        f"Bloqueado: la corrida {ejecucion_id} sigue viva y {que} (regla 'no editar durante "
        f"una corrida', .claude/rules/agentes.md). Trabaja en un worktree de Orca, o espera a "
        f"que cierre: uv run python .claude/skills/diagnosticar-corrida/scripts/diagnosticar.py --sin-log"
    )


# --- Modos -----------------------------------------------------------------------

def modo_edicion(evento: dict) -> Optional[str]:
    entrada = evento.get("tool_input") or {}
    ruta = entrada.get("file_path") or entrada.get("notebook_path")
    if not ruta:
        return None
    archivo = Path(ruta)
    if not archivo.is_absolute():
        archivo = Path(evento.get("cwd") or ".") / archivo
    raiz = raiz_checkout(archivo.parent)
    # Desde un worktree de automatización no se edita nada, ni ahí ni fuera (producción).
    if es_de_automatizacion(raiz_checkout(Path(evento.get("cwd") or "."))) or es_de_automatizacion(raiz):
        return (
            "Bloqueado: este es un worktree de una automatización de Orca, que solo informa "
            "(.claude/automatizaciones/). El arreglo lo hace el usuario en un worktree normal. "
            f"Ruta rechazada: {ruta}"
        )
    if raiz is None or not es_produccion(raiz):
        return None
    rel = relativa(archivo, raiz)
    if rel is None or not rel.startswith(PROTEGIDOS_EN_CORRIDA):
        return None
    viva = corrida_viva(raiz)
    return aviso_corrida(viva, f"{rel} es parte de lo que ejecuta") if viva else None


def modo_comando(evento: dict) -> Optional[str]:
    comando = (evento.get("tool_input") or {}).get("command") or ""
    raiz = raiz_checkout(directorio_del_comando(comando, evento.get("cwd") or "."))
    sesion = raiz_checkout(ruta_local(evento.get("cwd") or "."))
    if (es_de_automatizacion(sesion) or es_de_automatizacion(raiz)) and prohibido_en_automatizacion(comando):
        return (
            "Bloqueado: este es un worktree de una automatización de Orca, que solo informa: "
            "sin commits ni git que cambie el repositorio, sin consolas de scripts/ (tiendas, "
            "Telegram, Cloudflare, la base), sin main.py, Alembic ni la base de producción. "
            f"Para leer la base están las skills. Comando rechazado: {comando[:200]}"
        )
    if raiz is None:
        return None
    if RE_MAIN.search(comando) and not es_produccion(raiz):
        return (
            "Bloqueado: main.py solo corre en la carpeta de producción (master). En un "
            "worktree saldría a las tiendas reales sin la base de verdad. Para probar, "
            "uv run pytest -q; para mirar una carta, scripts/buscar_carta.py."
        )
    if RE_ESCRIBE_BASE.search(comando) and es_produccion(raiz):
        viva = corrida_viva(raiz)
        if viva:
            return aviso_corrida(viva, "este comando escribe en la base")
    git = RE_GIT_CAMBIA_ARBOL.search(comando)
    if git:
        # `git -C <carpeta>` manda sobre el cwd, igual que un `cd X &&` inicial.
        destino = raiz_checkout(ruta_local(git.group("carpeta").strip("\"'"))) if git.group("carpeta") else raiz
        if destino is not None and es_produccion(destino):
            viva = corrida_viva(destino)
            if viva:
                return aviso_corrida(viva, f"`git {git.group('orden')}` cambia los archivos que ejecuta")
    return None


def modo_verificador(evento: dict) -> Optional[str]:
    comando = ((evento.get("tool_input") or {}).get("command") or "").strip()
    limpio = comando.replace("2>&1", "")
    if RE_METACARACTERES.search(limpio) or not any(p.match(limpio) for p in PERMITIDOS_VERIFICADOR):
        return (
            "Bloqueado: verificador-tiendas solo corre, uno por vez y sin encadenar, "
            "`uv run scripts/buscar_carta.py`, `uv run scripts/sondear_set.py`, las skills "
            "consultar-base y diagnosticar-corrida, y git status/log/diff/show. "
            f"Comando rechazado: {comando[:200]}"
        )
    return None


def modo_escriba(evento: dict) -> Optional[str]:
    entrada = evento.get("tool_input") or {}
    if evento.get("tool_name") in ("Bash", "PowerShell"):
        comando = (entrada.get("command") or "").strip().replace("2>&1", "")
        if RE_METACARACTERES.search(comando) or not any(p.match(comando) for p in PERMITIDOS_ESCRIBA_COMANDO):
            return (
                "Bloqueado: escriba-reglas solo corre `uv run pytest -q tests/test_reglas_claude.py` "
                f"y git status/log/diff/show. Comando rechazado: {comando[:200]}"
            )
        return None
    ruta = entrada.get("file_path") or entrada.get("notebook_path") or ""
    archivo = Path(ruta)
    if not archivo.is_absolute():
        archivo = Path(evento.get("cwd") or ".") / archivo
    raiz = raiz_checkout(archivo.parent)
    rel = relativa(archivo, raiz) if raiz else None
    if rel is None or not any(p.match(rel) for p in PERMITIDOS_ESCRIBA):
        return (
            "Bloqueado: escriba-reglas solo edita .claude/rules/*.md y CLAUDE.md. "
            f"Lo demás se le pide al agente principal. Ruta rechazada: {ruta}"
        )
    return None


MODOS = {
    "edicion": modo_edicion,
    "comando": modo_comando,
    "verificador": modo_verificador,
    "escriba": modo_escriba,
}


# El modo de cada subagente restringido y las herramientas que vigila. Su `hooks:` del
# frontmatter ya lo aplica cuando corre como subagente, pero un compañero de un agent team
# creado desde esa definición no lo aplica (medido el 2026-11-15). Los hooks del proyecto sí
# corren para él: por eso los modos `edicion` y `comando` miran también de qué tipo es.
MODO_DEL_AGENTE = {
    "verificador-tiendas": ("verificador", ("Bash", "PowerShell")),
    "escriba-reglas": ("escriba", ("Edit", "Write", "NotebookEdit", "Bash", "PowerShell")),
}
# Dónde guarda Claude Code el equipo de una sesión: `session-<8 primeros del session_id>`.
CARPETA_EQUIPOS = Path.home() / ".claude" / "teams"


def tipo_del_companero(evento: dict, carpeta: Optional[Path] = None) -> Optional[str]:
    """El tipo de definición de un compañero, buscado por su nombre en la config del equipo.

    Medido el 2026-11-15 con Claude Code 2.1.325: en el evento de un subagente `agent_type`
    es el tipo de su definición, pero en el de un compañero es **su nombre** (el que le puso
    el líder, como `log-verificador`). El tipo solo está en `members[].agentType` de
    `config.json`, que Claude Code reescribe mientras el equipo vive.
    """
    nombre, sesion = evento.get("agent_type"), evento.get("session_id") or ""
    if not nombre or not evento.get("agent_id") or len(sesion) < 8:
        return None
    try:
        config = json.loads(((carpeta or CARPETA_EQUIPOS) / f"session-{sesion[:8]}" / "config.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if config.get("leadSessionId") not in (None, sesion):
        return None
    return next((m.get("agentType") for m in config.get("members", []) if m.get("name") == nombre), None)


def modo_del_agente(evento: dict, carpeta: Optional[Path] = None) -> Optional[str]:
    """El modo restringido del agente que dispara el evento, si es uno de los de `MODO_DEL_AGENTE`."""
    tipo = (evento.get("agent_type") or "").split(":")[-1]
    if tipo not in MODO_DEL_AGENTE:
        tipo = (tipo_del_companero(evento, carpeta) or "").split(":")[-1]
    modo, herramientas = MODO_DEL_AGENTE.get(tipo, (None, ()))
    return modo if evento.get("tool_name") in herramientas else None


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[1] not in MODOS:
        print(f"uso: guardia.py {{{'|'.join(MODOS)}}}", file=sys.stderr)
        return 1
    evento = json.loads(sys.stdin.buffer.read().decode("utf-8") or "{}")
    motivo = MODOS[argv[1]](evento)
    if not motivo and argv[1] in ("edicion", "comando"):
        propio = modo_del_agente(evento)
        motivo = MODOS[propio](evento) if propio else None
    if motivo:
        sys.stderr.write(motivo + "\n")
        return BLOQUEAR
    return 0


if __name__ == "__main__":
    # stderr en UTF-8: en Windows la consola por defecto es cp1252 y el motivo lleva acentos.
    sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv))
