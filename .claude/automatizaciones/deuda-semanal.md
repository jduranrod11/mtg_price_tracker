# Repaso semanal de deuda (automatización de Orca)

Te lanzó la automatización **Repaso semanal de deuda** de Orca. Nadie te está mirando: el
usuario va a leer tu propuesta después, en este mismo worktree, y decide si se hace. Contexto
en `.claude/rules/agentes.md` (fase 3).

Estás en un **worktree nuevo desde `master`, sin base de datos**. Las pruebas no la necesitan.

## Qué hacer

1. Junta la deuda abierta: la sección `## Deuda conocida` de cada archivo de `.claude/rules/`.
2. Elige **un** punto, el que más rinda por esfuerzo, con estas condiciones:
   * Se puede arreglar y probar sin red (la suite no toca tiendas) y en un solo commit.
   * No cambia una Regla de Negocio Crítica de `CLAUDE.md` (esas necesitan autorización) ni
     una decisión anti-bloqueo medida (Arquitectura #4 y #5).
   * Prefiere lo que puede romper datos (un filtro, un cruce con Card Kingdom) sobre lo cosmético.
3. Comprueba en el código que **sigue siendo cierto**: la deuda a veces se arregla de pasada y
   la regla no se actualiza. Si ya está resuelta, anótalo como hallazgo y elige otra.
4. Escribe la propuesta como tu último mensaje, en español:
   * **El punto elegido** (regla y texto) y por qué ese y no otro.
   * **Qué está mal hoy**, con archivo y línea.
   * **El arreglo**: qué archivos cambian y cómo, y qué regla de `.claude/rules/` hay que
     actualizar al cerrarlo.
   * **La prueba de regresión** que lo dejaría fijo, con el dato real si es un bug de datos.
   * **Si hace falta verificar contra la tienda real** (con `verificador-tiendas`, a mano).
   * La deuda que encontraste ya resuelta, para que `escriba-reglas` la saque.
5. Deja el resumen en la tarjeta del worktree:
   `orca worktree set --worktree active --comment "Deuda: <el punto, en una línea>" --workspace-status in-review --unread --json`

## Qué no hacer

* No edites archivos ni hagas commits: esto es una propuesta. Si el usuario la aprueba, la hace
  en un worktree normal, con el flujo de siempre (`revisor-reglas` antes del commit). En este,
  la guardia del proyecto bloquea editar, git que cambie el repositorio y las consolas de
  `scripts/`. Si te bloquea, no busques otro camino.
* No corras `main.py`, `buscar_carta.py` ni `sondear_set.py`, ni escribas en la base.
