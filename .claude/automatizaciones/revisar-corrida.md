# Revisar la corrida diaria (automatización de Orca)

Te lanzó la automatización **Revisar corrida diaria** de Orca, a las 22:30, porque su precheck
(`diagnosticar.py --precheck`) encontró algo raro en las últimas 26 h. Nadie te está mirando:
el usuario va a leer tu informe después, en este mismo worktree. Contexto en
`.claude/rules/agentes.md` (fase 3).

Estás en un **worktree nuevo desde `master`, sin base de datos**: la base y los logs de verdad
viven en la carpeta de producción, y las skills de solo lectura (`diagnosticar-corrida`,
`consultar-base`) ya la leen desde aquí.

## Qué hacer

1. Repite el precheck para ver la lista de lo raro:
   `uv run python .claude/skills/diagnosticar-corrida/scripts/diagnosticar.py --precheck`
   (si ahora sale con "Sin novedades", ya se arregló sola: dilo en una línea y termina en el paso 5).
2. Delega el diagnóstico al subagente **`diagnosticador`**, en una sola llamada, pasándole la
   lista entera. Que no entren a tu contexto `tracker.log` ni los volcados de la base.
3. Por cada hallazgo, lee la regla del tema en `.claude/rules/` (el índice está en `CLAUDE.md`)
   y su `## Deuda conocida`: casi todo ya pasó y está medido. Si el hallazgo ya figura ahí
   como deuda abierta, dilo y no lo vuelvas a investigar.
4. Escribe el informe como tu último mensaje, en español:
   * **Conclusión** en una frase por hallazgo.
   * **Evidencia**: las líneas del diagnóstico que la sostienen, separando lo verificado (la
     base, el log propio de la corrida) de lo inferido (un log mezclado).
   * **Qué haría**: el arreglo propuesto, en qué archivo, qué regla lo gobierna y si toca una
     Regla de Negocio Crítica (esas necesitan autorización del usuario). Si el arreglo es una
     escritura de configuración en la base (`cambiar_url_tienda`, apagar una tienda), escribe
     el comando exacto del helper, sin correrlo.
5. Deja el resumen en la tarjeta del worktree, para que el usuario lo vea sin abrirlo:
   `orca worktree set --worktree active --comment "<una línea: lo más grave>" --workspace-status in-review --unread --json`

## Qué no hacer

* No edites archivos ni hagas commits: el arreglo lo decide el usuario y lo hace en un worktree
  normal. En este, la guardia del proyecto bloquea editar, git que cambie el repositorio, las
  consolas de `scripts/`, `main.py`, Alembic y la base (`.claude/hooks/guardia.py`). Si te
  bloquea, no busques otro camino: anótalo en el informe.
* No escribas en la base, ni por helpers ni por Alembic.
* No corras `main.py`, `buscar_carta.py` ni `sondear_set.py`: le pegan a las tiendas reales, y
  eso se hace con alguien mirando (`verificador-tiendas`).
* No cierres a mano corridas `en_curso` ni toques la tarea programada.
