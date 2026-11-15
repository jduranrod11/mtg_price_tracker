"""La base de producción solo se abre desde la carpeta principal (src/db/session.py).

En un worktree (Orca o Claude Code) la URL por defecto, relativa al cwd, habría
creado una base vacía sin avisar. Se arma a mano la forma en que git deja un
worktree en disco: la carpeta principal con `.git/` y el worktree con un archivo
`.git` que apunta a `.git/worktrees/<nombre>`, donde `commondir` lleva al `.git` común.
"""

from pathlib import Path

import pytest

from src.db.session import (
    DB_URL,
    VARIABLE_URL,
    BaseFueraDeProduccion,
    es_worktree,
    raiz_produccion,
    resolver_url,
    verificar_checkout,
)


@pytest.fixture
def repositorio(tmp_path: Path) -> tuple[Path, Path]:
    principal = tmp_path / "mtg_price_tracker"
    metadatos = principal / ".git" / "worktrees" / "arreglo-shopify"
    metadatos.mkdir(parents=True)
    (metadatos / "commondir").write_text("../..\n", encoding="utf-8")

    worktree = tmp_path / "worktrees" / "arreglo-shopify"
    worktree.mkdir(parents=True)
    (worktree / ".git").write_text(f"gitdir: {metadatos.as_posix()}\n", encoding="utf-8")
    return principal, worktree


def test_la_carpeta_principal_no_es_worktree(repositorio: tuple[Path, Path]) -> None:
    principal, worktree = repositorio
    assert not es_worktree(principal)
    assert es_worktree(worktree)


def test_desde_un_worktree_la_produccion_es_la_carpeta_principal(repositorio: tuple[Path, Path]) -> None:
    principal, worktree = repositorio
    assert raiz_produccion(worktree) == principal.resolve()
    assert raiz_produccion(principal) == principal


def test_gitdir_relativo(tmp_path: Path) -> None:
    principal = tmp_path / "repo"
    metadatos = principal / ".git" / "worktrees" / "wt"
    metadatos.mkdir(parents=True)
    (metadatos / "commondir").write_text("../..", encoding="utf-8")
    worktree = principal / ".claude" / "worktrees" / "wt"
    worktree.mkdir(parents=True)
    (worktree / ".git").write_text("gitdir: ../../../.git/worktrees/wt", encoding="utf-8")
    assert raiz_produccion(worktree) == principal.resolve()


def test_worktree_con_la_url_por_defecto_aborta(repositorio: tuple[Path, Path]) -> None:
    _, worktree = repositorio
    with pytest.raises(BaseFueraDeProduccion, match=VARIABLE_URL):
        verificar_checkout(DB_URL, raiz=worktree, entorno={})


def test_worktree_con_una_base_explicita_sigue(repositorio: tuple[Path, Path]) -> None:
    _, worktree = repositorio
    verificar_checkout(DB_URL, raiz=worktree, entorno={VARIABLE_URL: "sqlite:///copia.db"})
    verificar_checkout("sqlite:///copia.db", raiz=worktree, entorno={})


def test_la_carpeta_principal_abre_la_base_por_defecto(repositorio: tuple[Path, Path]) -> None:
    principal, _ = repositorio
    verificar_checkout(DB_URL, raiz=principal, entorno={})


def test_mtg_db_url_manda_sobre_la_url_por_defecto() -> None:
    assert resolver_url({}) == DB_URL
    assert resolver_url({VARIABLE_URL: ""}) == DB_URL
    assert resolver_url({VARIABLE_URL: "sqlite:///otra.db"}) == "sqlite:///otra.db"
