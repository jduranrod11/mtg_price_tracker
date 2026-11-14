---
name: avisar-sql-directo-a-la-base
enabled: true
event: bash
action: warn
conditions:
  - field: command
    operator: regex_match
    pattern: (UPDATE\s+\w+\s+SET|INSERT\s+INTO|DELETE\s+FROM|DROP\s+TABLE|ALTER\s+TABLE)
  - field: command
    operator: regex_match
    pattern: (mtg_tracker\.db|SessionLocal|sqlite3)
---

**Ojo: escritura directa a mtg_tracker.db** (CLAUDE.md, Reglas #6; el esquema es de Alembic).

- La configuracion se escribe por los helpers de `src/db/` (`cambiar_url_tienda`,
  `aplicar_cambios_*`, `agregar_a_wishlist`, `registrar_tasa`...), no con SQL suelto.
- El esquema solo cambia con una migracion de Alembic.
- **Nunca con una corrida viva**: la carga cruza lo que leyo al empezar. Revisalo justo antes:
  `uv run python .claude/skills/diagnosticar-corrida/scripts/diagnosticar.py --sin-log`
- Para mirar datos esta la skill `consultar-base`, que abre la base en solo lectura.
