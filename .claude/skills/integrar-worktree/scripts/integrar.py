"""Integra la rama de un worktree a `master` (producción), con los chequeos de siempre.

Uso, desde la carpeta de producción:
    uv run python .claude/skills/integrar-worktree/scripts/integrar.py --rama jduranrod11/coleccion-f2
    uv run python .claude/skills/integrar-worktree/scripts/integrar.py --rama jduranrod11/coleccion-f2 --aplicar

Sin `--aplicar` solo revisa y dice qué haría. Con `--aplicar`, si todo está bien:
fast-forward de `master`, `alembic upgrade head` si la rama trae migraciones, y la
suite en producción. Nunca hace push ni borra el worktree (eso es `orca worktree rm`).

Los chequeos (`.claude/rules/agentes.md`):
1. El worktree de la rama no tiene cambios sin commitear.
2. `master` es ancestro de la rama: se integra por fast-forward, sin merge.
3. **La suite pasa dos veces seguidas en el worktree.** Una sola pasada no ve una prueba
   intermitente: `test_correo_whatsapp` fallaba 1 de cada ~3 veces por la hora del
   reloj y pasó inadvertida hasta el 2026-11-15.
4. **No hay una corrida viva en producción.** Un merge cambia `src/` igual que un Edit,
   y la guardia lo bloquea solo si pasa por la herramienta de comandos; este script
   llama a git por su cuenta, así que revisa él mismo, con la función de la guardia.
"""
import argparse
import importlib.util
import re
import subprocess
import sys
from pathlib import Path
from typing import List, Optional, Tuple

RAIZ = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(RAIZ))

from src.db.session import raiz_produccion  # noqa: E402

# Corrido desde la copia de un worktree, integra igual a la carpeta de producción.
PRODUCCION = raiz_produccion(RAIZ)
GUARDIA = PRODUCCION / ".claude" / "hooks" / "guardia.py"


def _git(*args: str, carpeta: Path = PRODUCCION) -> str:
    return subprocess.run(["git", "-C", str(carpeta), *args], capture_output=True, text=True,
                          encoding="utf-8", check=True).stdout.strip()


def _carpeta_de_la_rama(rama: str) -> Optional[Path]:
    """El worktree que tiene la rama abierta, según `git worktree list --porcelain`."""
    carpeta = None
    for linea in _git("worktree", "list", "--porcelain").splitlines():
        if linea.startswith("worktree "):
            carpeta = Path(linea.split(" ", 1)[1])
        elif linea == f"branch refs/heads/{rama}":
            return carpeta
    return None


def _suite(carpeta: Path) -> Tuple[bool, str]:
    proceso = subprocess.run(["uv", "run", "--no-sync", "pytest", "-q", "-p", "no:cacheprovider"],
                             cwd=carpeta, capture_output=True, text=True, encoding="utf-8", errors="replace")
    resumen = next((l for l in reversed(proceso.stdout.splitlines()) if re.search(r"passed|failed|error", l)), "")
    return proceso.returncode == 0, resumen.strip()


def _corrida_viva() -> Optional[str]:
    spec = importlib.util.spec_from_file_location("guardia", GUARDIA)
    assert spec is not None and spec.loader is not None
    guardia = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guardia)
    return guardia.corrida_viva(PRODUCCION)


def revisar(rama: str, sin_suite: bool) -> Tuple[List[str], Optional[Path], List[str]]:
    """(problemas, worktree, migraciones nuevas)."""
    problemas: List[str] = []
    carpeta = _carpeta_de_la_rama(rama)
    if carpeta is None:
        problemas.append(f"No hay un worktree con la rama {rama}.")
    elif _git("status", "--porcelain", carpeta=carpeta):
        problemas.append(f"El worktree {carpeta} tiene cambios sin commitear.")
    if subprocess.run(["git", "-C", str(PRODUCCION), "merge-base", "--is-ancestor", "master", rama]).returncode != 0:
        problemas.append("master no es ancestro de la rama: no se puede integrar por fast-forward "
                         "(actualizar la rama con `git merge master` en el worktree).")
    pendientes = _git("log", "--oneline", f"master..{rama}")
    if not pendientes:
        problemas.append("La rama no tiene commits nuevos respecto de master.")
    migraciones = [m for m in _git("diff", "--name-only", f"master...{rama}", "--", "migrations/versions").splitlines() if m]
    if carpeta is not None and not sin_suite and not problemas:
        for vuelta in (1, 2):
            bien, resumen = _suite(carpeta)
            print(f"  Suite en el worktree, vuelta {vuelta}: {resumen}")
            if not bien:
                problemas.append(f"La suite falló en la vuelta {vuelta}" +
                                 (" (pasó en la primera: es una prueba intermitente)" if vuelta == 2 else "") + ".")
                break
    viva = _corrida_viva()
    if viva:
        problemas.append(f"Hay una corrida viva en producción ({viva}): integrar cuando cierre.")
    return problemas, carpeta, migraciones


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Integra la rama de un worktree a master, con chequeos.")
    parser.add_argument("--rama", required=True, help="La rama del worktree (p. ej. jduranrod11/coleccion-f2)")
    parser.add_argument("--aplicar", action="store_true", help="Integra si todo está bien (sin esto, solo revisa)")
    parser.add_argument("--sin-suite", action="store_true", help="No corre la suite en el worktree (ya se corrió)")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")

    if _git("rev-parse", "--abbrev-ref", "HEAD") != "master":
        print("La carpeta de producción no está en master: no se integra nada.")
        return 1
    print(f"Integrar {args.rama} a master:")
    print("  Commits: " + "; ".join(_git("log", "--format=%h %s", f"master..{args.rama}").splitlines()[:8]))
    problemas, carpeta, migraciones = revisar(args.rama, args.sin_suite)
    if migraciones:
        print(f"  Migraciones nuevas: {', '.join(Path(m).name for m in migraciones)}")
    if problemas:
        print("No se integra:")
        for p in problemas:
            print(f"  - {p}")
        return 1
    if not args.aplicar:
        print("Todo bien. Para integrar, repetir con --aplicar.")
        return 0

    _git("merge", "--ff-only", args.rama)
    print(f"  master → {_git('log', '--oneline', '-1')}")
    if migraciones:
        subprocess.run(["uv", "run", "alembic", "upgrade", "head"], cwd=PRODUCCION, check=True)
    bien, resumen = _suite(PRODUCCION)
    print(f"  Suite en producción: {resumen}")
    print(f"Listo. El worktree ({carpeta}) sigue abierto: si no se usa más, `orca worktree rm`.")
    return 0 if bien else 1


if __name__ == "__main__":
    sys.exit(main())
