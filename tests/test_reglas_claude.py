"""La configuración de Claude Code del repositorio sigue cargando (ver CLAUDE.md, *Dónde está el detalle*).

Nada de esto da error si se rompe: una regla cuyo patrón `paths:` no calza
simplemente deja de cargarse, una regla de más de 40.000 caracteres se carga cortada,
y un subagente con un campo mal escrito lo ignora sin aviso. Por eso se prueba aquí.
"""

import glob
import re
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
REGLAS = sorted((RAIZ / ".claude" / "rules").glob("*.md"))
AGENTES = sorted((RAIZ / ".claude" / "agents").glob("*.md"))
HOOKIFY = sorted((RAIZ / ".claude").glob("hookify.*.local.md"))

TOPE_CARACTERES_REGLA = 40_000
TOPE_LINEAS_CLAUDE_MD = 200

# Campos de un subagente que Claude Code reconoce (code.claude.com/docs/en/sub-agents, 2026-11-15).
CAMPOS_AGENTE = {
    "name", "description", "tools", "disallowedTools", "model", "permissionMode", "maxTurns",
    "autoCompactWindow", "skills", "mcpServers", "hooks", "memory", "background", "isolation",
    "effort", "omitClaudeMd", "color", "initialPrompt", "experimental",
}


def frontmatter(archivo: Path) -> str:
    texto = archivo.read_text(encoding="utf-8")
    assert texto.startswith("---"), f"{archivo.name} no empieza con frontmatter"
    return texto.split("---", 2)[1]


def patrones(archivo: Path) -> list[str]:
    return re.findall(r'^\s*-\s*"([^"]+)"', frontmatter(archivo), re.MULTILINE)


def calza(patron: str) -> bool:
    return any((RAIZ / x).is_file() for x in glob.glob(patron, root_dir=RAIZ, recursive=True))


def test_hay_reglas() -> None:
    assert len(REGLAS) >= 10


@pytest.mark.parametrize("regla", REGLAS, ids=lambda r: r.name)
def test_cada_patron_de_paths_calza_con_un_archivo(regla: Path) -> None:
    lista = patrones(regla)
    assert lista, f"{regla.name} no declara paths: y se cargaría siempre"
    sin_calce = [p for p in lista if not calza(p)]
    assert not sin_calce, f"{regla.name}: patrones que no calzan con ningún archivo (la regla no cargaría): {sin_calce}"


@pytest.mark.parametrize("regla", REGLAS, ids=lambda r: r.name)
def test_cada_regla_cabe_entera(regla: Path) -> None:
    largo = len(regla.read_text(encoding="utf-8"))
    assert largo < TOPE_CARACTERES_REGLA, f"{regla.name} tiene {largo} caracteres: sobre {TOPE_CARACTERES_REGLA} se carga solo el inicio"


def test_claude_md_bajo_su_tope() -> None:
    lineas = len((RAIZ / "CLAUDE.md").read_text(encoding="utf-8").splitlines())
    assert lineas < TOPE_LINEAS_CLAUDE_MD, f"CLAUDE.md tiene {lineas} líneas: lo nuevo va a la regla del tema"


def test_cada_regla_esta_en_el_indice_de_claude_md() -> None:
    indice = (RAIZ / "CLAUDE.md").read_text(encoding="utf-8")
    faltan = [r.name for r in REGLAS if f"`{r.name}`" not in indice]
    assert not faltan, f"Reglas que no aparecen en la tabla de CLAUDE.md: {faltan}"


@pytest.mark.parametrize("regla", HOOKIFY, ids=lambda r: r.name)
def test_reglas_de_hookify_en_ascii(regla: Path) -> None:
    # El plugin las abre con la codificación por defecto (cp1252 en Windows): un
    # acento en UTF-8 puede hacer que la regla no cargue sin aviso (stack.md).
    regla.read_bytes().decode("ascii")


@pytest.mark.parametrize("agente", AGENTES, ids=lambda a: a.name)
def test_subagentes_con_campos_reconocidos(agente: Path) -> None:
    campos = set(re.findall(r"^([A-Za-z]\w*):", frontmatter(agente), re.MULTILINE))
    assert {"name", "description"} <= campos
    desconocidos = campos - CAMPOS_AGENTE
    assert not desconocidos, f"{agente.name}: Claude Code ignora en silencio {desconocidos}"
    nombre = re.search(r"^name:\s*(\S+)", frontmatter(agente), re.MULTILINE)
    assert nombre and nombre.group(1) == agente.stem, "el name tiene que ser el nombre del archivo"


@pytest.mark.parametrize("agente", AGENTES, ids=lambda a: a.name)
def test_los_hooks_de_un_subagente_usan_modos_de_la_guardia(agente: Path) -> None:
    guardia = (RAIZ / ".claude" / "hooks" / "guardia.py").read_text(encoding="utf-8")
    modos = set(re.findall(r'^    "(\w+)": modo_\w+,$', guardia, re.MULTILINE))
    usados = set(re.findall(r"guardia\.py\\?\"? (\w+)", agente.read_text(encoding="utf-8")))
    assert usados <= modos, f"{agente.name} llama modos que guardia.py no tiene: {usados - modos}"


SKILLS = sorted((RAIZ / ".claude" / "skills").glob("*/SKILL.md"))


@pytest.mark.parametrize("skill", SKILLS + AGENTES, ids=lambda s: s.parent.name if s.name == "SKILL.md" else s.name)
def test_la_descripcion_es_yaml_valido(skill: Path) -> None:
    # Un ": " en un valor sin comillas rompe el YAML del frontmatter y Claude Code se queda
    # sin la descripción, que es lo que decide cuándo usar la skill. Sin error: el
    # 2026-11-15 `fixture-real` cargó con su título en vez de la descripción.
    linea = re.search(r"^description:(.*)$", frontmatter(skill), re.MULTILINE)
    assert linea, f"{skill} no tiene description"
    valor = linea.group(1).strip()
    if not valor.startswith(("'", '"', "|", ">")):
        assert ": " not in valor, f"{skill}: la descripción tiene ': ' sin comillas"
