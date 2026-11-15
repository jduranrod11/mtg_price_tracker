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
* Verificado el 2026-11-15 en un worktree de Orca real: el setup creó `.venv`, `web/node_modules`
  quedó enlazado, la base por defecto y `alembic current` abortaron sin crear archivo, las dos
  skills leyeron producción y la suite completa pasó (ninguna prueba toca la base real).

## Guardias deterministas (fase 1)

Lo que una memoria o una regla escrita solo *pide*, un hook lo *impone*: salir con 2 en
`PreToolUse` bloquea la herramienta y el motivo le llega al agente. Todos los modos viven en
`.claude/hooks/guardia.py`, registrado en `.claude/settings.json` (también corre para los
subagentes y los compañeros de un agent team, que heredan la configuración del proyecto).

* **`edicion`** (Edit/Write/NotebookEdit): con una corrida viva no se editan `src/`, `main.py`
  ni `migrations/` **de la carpeta de producción**. Reemplaza la memoria "no editar durante una
  corrida", que había que acordarse de revisar. La liveness es `_sigue_viva` de
  `src/db/ejecuciones.py` sobre la base en solo lectura: la misma función del cerrojo, no una
  copia. En un worktree no aplica.
* **`comando`** (Bash/PowerShell): `main.py` no corre fuera de producción (en un worktree le
  pegaría a las tiendas reales), y en producción Alembic (`upgrade`/`downgrade`/`stamp`) o la
  siembra no corren con una corrida viva. El directorio es el del `cd X &&` inicial si lo hay,
  no solo el cwd de la sesión (un `cd <worktree> && uv run main.py` desde la principal se
  colaba); entiende rutas de Git Bash (`/c/...`).
* Corre con `uv run --no-sync --project "$CLAUDE_PROJECT_DIR"`: ~60 ms por llamada, +0,4 s solo
  cuando tiene que mirar la base. Un error inesperado sale con 1, que no bloquea: una guardia
  rota avisa en la sesión pero no paraliza el trabajo.
* **Permisos compartidos** (`permissions.allow`): solo lo que no escribe ni sale a la red
  (pytest, las dos skills, git de lectura, `npm test`, `npx tsc -b`, `orca ... ps/list/status`).
  Sin esto, las preguntas de permiso de subagentes y compañeros suben todas a la sesión
  principal. `buscar_carta` y `sondear_set` quedan fuera: le pegan a las tiendas.
* **`tests/test_reglas_claude.py`** cuida lo que se rompe sin dar error: cada patrón `paths:`
  calza con un archivo, cada regla bajo 40.000 caracteres y en el índice de `CLAUDE.md`,
  `CLAUDE.md` bajo 200 líneas, hookify en ASCII y los subagentes solo con campos reconocidos.

## Subagentes del proyecto (fase 2)

Están en `.claude/agents/` y salen del flujo de una sesión típica: diagnosticar, arreglar,
verificar contra la tienda, revisar, documentar y hacer commit. Son la opción por defecto para
delegar, también según la propia guía de Orca: los workers de Orca quedan para cuando hace falta
otro agente u otro worktree (fase 4). Cada uno con el mínimo de herramientas y el modelo más
barato que alcanza.

| Agente | Modelo | Puede | Para qué |
|---|---|---|---|
| `diagnosticador` | Sonnet | Leer: skills `diagnosticar-corrida` y `consultar-base` precargadas, sin Edit/Write | Que los MB de `tracker.log` y los volcados no entren al contexto principal |
| `verificador-tiendas` | Sonnet | Solo `buscar_carta`/`sondear_set`, las dos skills y git de lectura (guardia `verificador`) | Verificación a mano contra la tienda real, con cortesía, trayendo títulos reales para `tests/` |
| `revisor-reglas` | Opus, esfuerzo alto | Leer | Antes de cada commit o integración: el diff contra Arquitectura #1-#6, Reglas #1-#10 y la regla de cada tema que toca |
| `escriba-reglas` | Sonnet | Solo `.claude/rules/*.md` y `CLAUDE.md`, y la prueba de reglas (guardia `escriba`) | Dejar la decisión y su medición en la regla del tema, la deuda y los topes |

* **Las restricciones van en hooks, no solo en el texto**: el `hooks:` del frontmatter de un
  subagente corre solo mientras él está activo (los de plugins no se aplican; por eso van en
  `.claude/agents/`). `tools` limita qué herramientas tiene, no qué comandos corre.
* **Sin `memory:` a propósito**: el conocimiento del proyecto va a la regla del tema (lo
  escribe `escriba-reglas`), no a una memoria por agente que nadie más lee.
* **Se cargan al iniciar la sesión.** Un agente nuevo o editado no aparece en una sesión ya
  abierta; para probarlo sin reiniciar: `claude -p --agent <nombre> --permission-mode dontAsk`.
  Con `--allowedTools` el prompt va por stdin, porque la opción se lo come como un argumento más.
* Verificado el 2026-11-15 sin interfaz: `diagnosticador` cargó sus skills, leyó el log por
  tramos y separó hechos de hipótesis, y cuando le negaron PowerShell no buscó otro camino.
  `verificador-tiendas` quedó bloqueado por la guardia en `uv run main.py` y en un comando
  encadenado con `;`, y corrió la única búsqueda permitida. De paso encontró un bug real (ver
  *Deuda conocida*).

## Deuda conocida

* **El cerrojo da por viva una corrida muerta cuyo PID heredó un proceso del sistema**
  (2026-11-15). `creacion_proceso` devuelve `datetime.min` cuando Windows niega leer la hora de
  creación (`ERROR_ACCESS_DENIED`), y `_sigue_viva` lo cuenta como vivo. El pid 24944 de la
  corrida `20261114_132932` (muerta desde el 14-11) lo tenía `WmiPrvSE.exe`, creado el 15-11 a
  la 01:09, así que el cerrojo, el diagnóstico y la guardia `edicion` la dan por viva. Mientras
  ese proceso viva, la corrida programada aborta con `CorridaEnCurso`. Toca la Regla #8: se
  corrige solo con autorización (por ejemplo, comparar el nombre del ejecutable con
  `CreateToolhelp32Snapshot`, que no pide abrir el proceso).
* **cardnexus.cl: "Warhammer 40.000 Commander" sale como edición "000 Commander"** en
  `sol-ring-28` (la misma edición sale bien en `sol-ring-16`). Lo vio `verificador-tiendas` el
  2026-11-15, y puede romper el cruce con Card Kingdom. Sin investigar.
* Fases 3 (automatizaciones de Orca) y 4 (orquestación experimental: agent teams y workers de
  Orca) aprobadas el 2026-11-15, pendientes.

## Archivos de este tema

| Ruta | Rol |
|---|---|
| `src/db/session.py` | Qué base se abre: `MTG_DB_URL`, guardia de worktree, `raiz_produccion` |
| `orca.yaml` | Setup de los worktrees de Orca y directorios compartidos |
| `.worktreeinclude` | Qué archivos ignorados se copian a un worktree (ninguno) |
| `tests/test_session_worktree.py` | La guardia de la base con worktrees armados a mano |
| `.claude/hooks/guardia.py` | Hooks PreToolUse: corrida viva, `main.py` fuera de producción, modos de los subagentes |
| `.claude/settings.json` | Plugins, permisos compartidos y registro de los hooks |
| `tests/test_guardia.py` | Cada modo de la guardia, con una corrida viva armada con el PID de pytest |
| `tests/test_reglas_claude.py` | Que reglas, `CLAUDE.md`, hookify y subagentes sigan cargando |
| `.claude/agents/*.md` | Los cuatro subagentes: `diagnosticador`, `verificador-tiendas`, `revisor-reglas`, `escriba-reglas` |
