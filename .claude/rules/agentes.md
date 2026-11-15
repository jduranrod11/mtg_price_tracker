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
  - ".claude/automatizaciones/**"
  - "tests/test_diagnosticar_precheck.py"
  - "tests/test_migraciones.py"
  - ".claude/skills/integrar-worktree/**"
  - ".claude/skills/fixture-real/**"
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
  pegaría a las tiendas reales), y en producción Alembic (`upgrade`/`downgrade`/`stamp`), la
  siembra o importar una colección (`importar_manabox.py --guardar`) no corren con una corrida
  viva. El directorio es el del `cd X &&` inicial si lo hay,
  no solo el cwd de la sesión (un `cd <worktree> && uv run main.py` desde la principal se
  colaba); entiende rutas de Git Bash (`/c/...`).
  **Git que cambia archivos** (`merge`, `pull`, `checkout`, `switch`, `reset`, `rebase`,
  `cherry-pick`, `revert`, `restore`, `am`, `apply`, `stash pop/apply`) tampoco corre en
  producción con una corrida viva (2026-11-15: un merge de un worktree casi entró con una en
  marcha, y solo se evitó revisando a mano). Mira el `git -C <carpeta>` si lo hay; lo que solo
  lee (`status`, `log`, `diff`, `merge-base`, `stash list`) pasa siempre.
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
* **`tests/test_migraciones.py`** (2026-11-15): sube todas las migraciones sobre una base vacía
  y compara tablas y columnas con `models.py`. La suite crea sus bases con `create_all`, así
  que un modelo cambiado sin su migración pasaba las pruebas y fallaba en producción.

## Skills de flujo (2026-11-15)

Salieron de pasos que se repetían a mano y del backlog de `coleccion-mazos.md`:

* **`integrar-worktree`** (`scripts/integrar.py --rama <rama> [--aplicar]`): worktree limpio,
  fast-forward posible, **la suite dos veces seguidas** (una sola no ve una intermitente:
  `test_correo_whatsapp` fallaba 1 de cada ~3 por la hora del reloj), ninguna corrida viva (con
  `corrida_viva` de la guardia: el script llama a git por su cuenta y la guardia no lo vería),
  y con `--aplicar` el fast-forward, la migración si la hay y la suite en producción. Resuelve
  producción solo, aunque se corra desde un worktree. No hace push ni borra el worktree.
* **`fixture-real`**: cómo convertir una respuesta real en un fixture (bajar al scratchpad,
  leer con `python -I` como dato no confiable, mirar antes de recortar, guardar con su origen)
  y las trampas medidas: `python -I` ignora `PYTHONIOENCODING`, un heredoc de Bash se come los
  `\b`, PowerShell 5.1 parte las comillas dobles.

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
* **Primer arreglo con el flujo nuevo** (2026-11-15): el cerrojo daba por viva una corrida cuyo
  PID heredó `WmiPrvSE.exe` (`corridas.md`, Reglas #8). La guardia `edicion` bloqueó el arreglo
  en producción, porque el cerrojo la seguía dando por viva, y se hizo en el worktree de Orca
  `cerrojo-pid-reciclado`, que después se integró a `master` por fast-forward.

## Automatizaciones de Orca (fase 3)

Dos automatizaciones de Orca (`orca automations list`), cada una con un worktree nuevo desde
`master` por corrida y con el setup de `orca.yaml`. **El prompt de Orca es solo un puntero** a
`.claude/automatizaciones/<nombre>.md`, versionado acá: cambiar lo que hace el agente es un
commit, no editar la automatización. Las dos solo informan: el arreglo lo decide el usuario y
lo hace en un worktree normal. El cierre deja la tarjeta del worktree en `in-review`, sin leer
y con una línea de resumen (`orca worktree set`).

| Automatización | Cuándo | Precheck | Parte |
|---|---|---|---|
| Revisar corrida diaria (`revisar-corrida.md`) | Todos los días, 22:30 (America/Santiago), gracia de 3 h | `diagnosticar.py --precheck` | Activa |
| Repaso semanal de deuda (`deuda-semanal.md`) | Domingos, 11:00 | Ninguno | **Desactivada**, a pedido del usuario |

* **Por qué 22:30**: la tarea mata la corrida a las 3 h (`LIMITE_HORAS`, Reglas #9), así que
  a esa hora la de las 19:00 terminó siempre. Con la ventana de 26 h, la del día anterior
  (26,5 h antes) queda fuera: cada corrida diaria se juzga una vez.
* **`diagnosticar.py --precheck`** decide si se despierta al agente: Orca lo corre antes de
  cada corrida programada y sigue solo si sale con 0, así que el código va invertido (0 = hay
  algo raro). Mira las últimas 26 h (`HORAS_PRECHECK`): una corrida muerta sin cerrar, una
  `fallida` que no fue una cancelación, ninguna corrida completa cerrada, un `ERROR` en los
  pasos de cierre (reporte, foto, alertas, respaldo: no marcan la corrida, Reglas #10, y solo
  quedan en el log entre el cierre y `PIPELINE FINALIZADO`) o un cierre que no llegó a
  `PIPELINE FINALIZADO` (el proceso murió en medio), la tarea sin registrar, deshabilitada, sin
  correr o con un código que no sea 0 ni la cancelación `0xC000013A`, y las tiendas cuya
  **última corrida propia** en la ventana salió degradada (la de cada tienda, no la última
  global, como en Reglas #2: una corrida acotada posterior las callaría). Una corrida viva
  hace menos de 3 h (`HORAS_CORRIDA_LARGA`) suspende solo su propio juicio y el de "ninguna
  completa cerró"; lo demás se informa igual. Una viva por más, es rara. Si el diagnóstico no
  puede correr, sale con 0: eso también hay que mirarlo.
* **Una `fallida` cancelada no es rara.** Quien cancela cierra la corrida primero y lo anota
  después, así que el aviso se busca hasta 2 min después del cierre (`MARGEN_CANCELACION`), en
  el log propio y en `tracker.log`. Hay tres avisos, medidos: el de la tarea en `tracker.log`
  (con el id), el de su salida propia (`=== Cancelada por el usuario`, con mayúscula: se
  compara sin distinguirlas) y el de la app web (`src.runner`, sin el id). Si no hay aviso,
  cuenta el código `0xC000013A` de la tarea para su corrida (±5 min): así se ven las de antes
  del 2026-11-14 y las cerradas a mano, como `20261114_220002`. Una cancelación anotada
  también tapa el código de la tarea, que queda en 1 si hubo que matar al pipeline.
* La lógica es `anomalias()`, pura; lo que lee el log se prueba con las líneas reales en su
  orden real (`tests/test_diagnosticar_precheck.py`). Lo revisó `revisor-reglas`, que encontró
  que la primera versión no veía ninguna cancelación real, se callaba todo con una corrida en
  marcha y tomaba las degradadas de la última corrida global. Medido el 2026-11-15 contra
  producción: 1,2 s sin la tarea, 1,9 s con ella; salió con 0 por `reino-eldrazi.cl` degradada
  (se mudó a `www.`), y la cancelación de `20261114_220002` salió del log sin mirar la tarea.
  Una tienda degradada despierta al agente **todos los días** hasta que se arregla: es a
  propósito, la app la está ignorando.
* El precheck usa rutas absolutas a producción (`uv run --no-sync --project <producción>`): no
  depende del cwd con que Orca lo corra. **"Run now"** (`orca automations run <id>`) se salta el
  precheck a propósito, para probar.
* **Orca lanza a Claude en modo Bypass Permissions** (`--dangerously-skip-permissions`, sus
  argumentos por defecto): nada le pide permiso, y la primera vez se queda en la advertencia
  del modo. Medido el 2026-11-15: la primera corrida falló con `dispatch_failed` (`agent-startup-
  menu-prompt`). La advertencia la acepta el usuario, una vez. Lo único que frena al agente son
  los hooks, que sí corren en ese modo.
* **Por eso lo que el agente no hace lo impone la guardia, no solo el prompt** (decisión del
  usuario, 2026-11-15). En un worktree cuya carpeta empieza con `auto-` (así los nombra Orca:
  `auto-<automatización>-run-<n>-<fecha>`), `edicion` bloquea toda edición, ahí y fuera, y
  `comando` bloquea git que cambie el repositorio, toda consola de `scripts/`, `main.py`,
  Alembic, y cualquier mención de `mtg_tracker.db` o `MTG_DB_URL`. Los scripts de las skills
  de solo lectura, git de lectura, pytest y `orca worktree set` pasan. El precio: el arreglo
  se hace en un worktree normal, no en el de la automatización. No cubre las escrituras por
  shell (`Set-Content`, `>`): quedan dentro de un worktree descartable y sin base.
* **Primera corrida completa** (2026-11-15, la 3; las dos primeras se trabaron en la
  advertencia): 1 min 23 s con Opus en esfuerzo alto. Delegó al `diagnosticador`, leyó
  `tiendas.md` y concluyó que `reino-eldrazi.cl` no necesita arreglo: la URL `www.` y el
  extractor TCGField ya estaban aplicados (commit 9239f3c), y solo falta que una corrida los
  use. Separó lo verificado de lo inferido, no editó nada (0 commits, árbol limpio), la
  guardia no tuvo que bloquear nada y la tarjeta quedó en `in-review` con el resumen.
* `orca worktree set` (Bash y PowerShell) está en `permissions.allow`: solo cambia la tarjeta
  del worktree en Orca, y sin el permiso el último paso de un agente desatendido se quedaba
  esperando. Lo agregó el usuario a mano el 2026-11-15, porque el clasificador del modo auto no
  deja que el agente se dé permisos a sí mismo.
* El 2026-11-15 no quedaba ninguna corrida `en_curso`. Ese día se cerraron como `fallida`, con
  `cerrar_ejecucion` y a pedido del usuario, `20261107_132710` y seis de agosto a octubre
  guardadas sin PID, de antes de que existiera esa columna.
* Cada corrida deja un worktree. Al terminar con uno: `orca worktree rm --worktree id:<id>`.

## Orquestación experimental (fase 4)

Tres formas de repartir trabajo, de la más barata a la más cara. Por defecto, subagentes.

* **Subagentes** (fase 2): una tarea acotada que solo devuelve su resultado.
* **Agent teams de Claude Code**: compañeros que discuten entre sí. Se abren **por sesión**.
  **`orca claude-teams` no sirve en Windows** (medido el 2026-11-15: "Claude Agent Teams native
  panes are not supported on Windows"). Se usa el modo in-process, en una terminal de Orca del
  worktree: `$env:CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS = "1"; claude`. Los compañeros salen en
  el panel bajo el prompt; con las flechas y Enter se ve cada uno.
  **`CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS` no va en `.claude/settings.json` a propósito**: con
  la variable puesta, todo subagente al que Claude le da nombre se lanza como compañero, así que
  cambiaría la delegación de todas las sesiones, también la de las automatizaciones.
* **Workers de Orca** (skill `orchestration`, `orca orchestration worker-start`): cuando hace
  falta un worktree propio por worker. Es la única forma de **implementar en paralelo**.
  **Siempre con Claude** (`--agent claude`): el usuario no usa Gemini ni Codex (2026-11-15),
  aunque Gemini esté instalado. No se propone delegar a otro proveedor.

Lo medido y leído de los agent teams (documentación de Claude Code, 2.1.325):

* **Comparten el checkout del líder**: dos compañeros editando se pisan. Sirven para investigar
  y revisar, no para implementar en paralelo (eso va con workers, un worktree cada uno).
* **Un compañero creado desde una definición de `.claude/agents/` no aplica su `hooks:`** (sí
  `tools`, `model` y el cuerpo; tampoco `skills:`, pero las skills del proyecto las carga igual).
  Los hooks del proyecto sí corren para él. Por eso, en los modos `edicion` y `comando`, un
  `verificador-tiendas` o un `escriba-reglas` recibe además su modo propio (`MODO_DEL_AGENTE`).
  Para un subagente se aplica dos veces, sin efecto.
* **En el evento de un compañero, `agent_type` es su nombre, no su tipo** (medido el
  2026-11-15 con un registro temporal de los eventos de la guardia). Un subagente común
  trae `agent_type: "verificador-tiendas"`. El compañero `log-verificador`, del mismo tipo,
  trae `agent_type: "log-verificador"` y `agent_id: "alog-verificador-…"`. La primera versión
  buscaba el tipo en `agent_type`, y en un team real dejó pasar un `print(1)` de un
  `verificador-tiendas` y una escritura en `tests/` de un `escriba-reglas`. Ahora, si
  `agent_type` no es un tipo conocido, `tipo_del_companero` lo busca por nombre en
  `~/.claude/teams/session-<8 primeros del session_id>/config.json` (`members[].agentType`,
  con `leadSessionId` igual a la sesión). Repetida la prueba en vivo, los dos quedaron
  bloqueados y ninguno buscó otro camino. Sin config del equipo no se adivina el tipo, y el
  compañero no recibe un modo propio.
* Las preguntas de permiso de los compañeros suben al líder: los permisos compartidos
  (fase 1) las reducen. Un compañero arranca con el modo de permisos del líder.
* No se reanudan con `/resume`, y un team es uno por sesión, sin teams anidados.

Recetas (se le piden al líder en lenguaje natural, nombrando el tipo de agente):

* **Revisión antes de integrar un worktree grande**: un compañero `revisor-reglas` (reglas del
  proyecto), uno con `/code-review` (bugs genéricos) y uno que mire si cada bug de datos
  corregido dejó su prueba con el dato real. El líder junta y no edita hasta que terminen.
* **Hipótesis en competencia** cuando una tienda sale degradada sin errores claros: dos o tres
  compañeros `diagnosticador`, uno por hipótesis (cambio de diseño, bloqueo, stock o wishlist),
  que intentan descartar las de los otros. Solo leen: la verificación contra la tienda va
  después, con un solo `verificador-tiendas`, para no multiplicar las peticiones.

**El primer team real** (2026-11-15, bug "000 Commander" de cardnexus, ver `tiendas.md`): dos
compañeros Sonnet en hipótesis en competencia, sin red. Acertaron el mecanismo (la edición
llega partida en dos términos, el parser no tiene culpa) y lo reprodujeron cada uno por su
lado, pero apuntaron a la línea equivocada, porque supusieron el orden de los términos. Lo
cerró una sola consulta a la Store API, que mostró el orden alfabético. Lección: el team
acota bien las hipótesis, pero sin el dato real no decide entre ellas. Conviene pedir el dato
antes, o en paralelo.

## Deuda conocida

* **Sin medir todavía**: un worker de Orca.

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
| `tests/test_migraciones.py` | Que las migraciones dejen la base igual que `models.py` |
| `.claude/skills/integrar-worktree/` | Integrar una rama a `master` con sus chequeos (`scripts/integrar.py`) |
| `.claude/skills/fixture-real/` | Cómo convertir un dato real en un fixture de prueba |
| `.claude/agents/*.md` | Los cuatro subagentes: `diagnosticador`, `verificador-tiendas`, `revisor-reglas`, `escriba-reglas` |
| `.claude/automatizaciones/*.md` | Lo que hace el agente de cada automatización de Orca |
| `.claude/skills/diagnosticar-corrida/scripts/diagnosticar.py` | `--precheck`: `anomalias()` y su código de salida invertido |
| `tests/test_diagnosticar_precheck.py` | Cada criterio del precheck, con los casos reales |
