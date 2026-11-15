---
paths:
  - ".claude/agents/**"
  - ".claude/hooks/**"
  - ".claude/settings.json"
  - "orca.yaml"
  - ".worktreeinclude"
  - "src/db/session.py"
  - "tests/test_guardia.py"
  - "tests/test_session_worktree.py"
  - "tests/test_reglas_claude.py"
---

# Arquitectura agéntica: producción, worktrees, guardias y subagentes

El proyecto se trabaja con Claude Code dentro de **Orca** (el ADE: un worktree de git por
tarea, con sus terminales, revisión de diff y orquestación). Plan aprobado por el usuario el
2026-11-15, por fases: 0 producción y worktrees, 1 guardias, 2 subagentes, 3 automatizaciones
de Orca, 4 orquestación experimental. Medido ese día con Orca 1.4.259 y Claude Code 2.1.325.

## Producción y desarrollo (fase 0)

* **La carpeta principal es producción y está siempre en `master`.** Desde ahí corren la tarea
  diaria (Reglas #9, `-WorkingDirectory` fijo), el bot, la app web y la foto del móvil. Hasta el
  2026-11-15 estaba en `front-web`, 54 commits por delante de `master`: cambiar de rama en esa
  carpeta cambiaba lo que corría a las 19:00. Ese día `master` avanzó por fast-forward hasta
  `front-web` (sin cambiar una línea de lo que corre) y la carpeta quedó en `master`.
* **Se desarrolla en worktrees de Orca**, uno por tarea (`orca worktree create --name <tarea>`,
  o el botón de Orca), con su propia rama desde `master`. Se integra a `master` cuando la tarea
  está terminada y probada, un commit por funcionalidad. En un worktree editar `src/` no afecta
  una corrida en marcha, así que la regla "no editar durante una corrida" deja de estorbar.
* **Un worktree no tiene base.** `src/db/session.py` usa `sqlite:///mtg_tracker.db`, relativa
  al cwd: en un worktree SQLite habría creado una base vacía sin avisar. Ahora, antes de
  conectar (`do_connect`, no al importar: las pruebas importan el módulo en cualquier checkout),
  `verificar_checkout` aborta con `BaseFueraDeProduccion` si la URL es la por defecto y el
  checkout es un worktree (`.git` es un archivo y no una carpeta). `migrations/env.py` aplica la
  misma regla. Para una copia propia: `MTG_DB_URL=sqlite:///ruta/copia.db` (un respaldo de
  `respaldos/` sirve), que también manda sobre la URL por defecto en producción.
* **Las skills de solo lectura leen producción desde cualquier checkout**: `consultar.py` y
  `diagnosticar.py` resuelven la carpeta principal siguiendo el `.git` del worktree hasta el
  `.git` común (`raiz_produccion`; `consultar.py` la repite porque es solo biblioteca estándar).
* **`orca.yaml`**: el setup de cada worktree es `uv sync --frozen` (con el caché de uv, segundos),
  y `web/node_modules` se enlaza desde la carpeta principal (`sharedDirectories`) en vez de
  instalarse. Un worktree que cambia dependencias del front corre `npm ci` en la principal
  después de integrar.
* **`.worktreeinclude` va vacío a propósito**: ni la base, ni `ck_clearance.txt`, ni los `.env`,
  ni `chats_whatsapp/` se copian a un worktree. Las pruebas no usan red ni base real.

## Archivos de este tema

| Ruta | Rol |
|---|---|
| `src/db/session.py` | Qué base se abre: `MTG_DB_URL`, guardia de worktree, `raiz_produccion` |
| `orca.yaml` | Setup de los worktrees de Orca y directorios compartidos |
| `.worktreeinclude` | Qué archivos ignorados se copian a un worktree (ninguno) |
| `tests/test_session_worktree.py` | La guardia de la base con worktrees armados a mano |
