---
name: integrar-worktree
description: Integra a master (producción) la rama de un worktree de Orca del MTG Price Tracker, con los chequeos que antes se hacían a mano — worktree limpio, fast-forward posible, la suite dos veces seguidas (para delatar pruebas intermitentes), que no haya una corrida viva en producción, y después el fast-forward, la migración si la rama trae una y la suite en producción. Úsala siempre que una tarea de un worktree esté terminada y revisada y haya que pasarla a master ("integra", "pásalo a master", "merge del worktree", "ya está listo, súbelo a producción"), en vez de correr git merge a mano. No hace push ni borra el worktree.
---

# Integrar un worktree a master

La carpeta principal es producción y está siempre en `master`; se desarrolla en worktrees
de Orca y se integra por fast-forward (`.claude/rules/agentes.md`). Integrar a mano eran
cinco pasos, y dos se olvidaban: correr la suite más de una vez y mirar si había una
corrida viva antes del merge (el 2026-11-15 un merge casi entra con una corrida en marcha).

## Cómo

Antes: la tarea está commiteada en su rama y pasó por `revisor-reglas`.

```bash
S=.claude/skills/integrar-worktree/scripts/integrar.py
uv run python $S --rama jduranrod11/<tarea>            # solo revisa y dice qué haría
uv run python $S --rama jduranrod11/<tarea> --aplicar  # integra si todo está bien
```

Corre desde la carpeta de producción o desde el worktree: el script resuelve producción
solo. Tarda lo que tres pasadas de la suite (~75 s); `--sin-suite` salta las dos del
worktree si se acaban de correr.

## Qué revisa

1. El worktree no tiene cambios sin commitear.
2. `master` es ancestro de la rama (si no: `git merge master` en el worktree, probar e intentar de nuevo).
3. **La suite pasa dos veces seguidas en el worktree.** Si falla solo en la segunda vuelta,
   es una prueba intermitente: arreglarla (casi siempre depende del reloj o del orden), no
   reintentar hasta que pase.
4. **No hay una corrida viva en producción**, con la misma función que usa la guardia.
   Si la hay, esperar a que cierre: no integrar "rápido" igual.

Con `--aplicar`: `git merge --ff-only`, `alembic upgrade head` si la rama trae migraciones,
y la suite en producción.

## Después

* Quitar el worktree si no se va a usar más: `orca worktree rm --worktree id:<id>` y
  `git branch -D <rama>`.
* Si la tarea cerró una fase o una deuda, que su regla lo diga (`escriba-reglas`).
* Push solo si el usuario lo pide.
