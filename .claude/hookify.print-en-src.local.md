---
name: avisar-print-en-src
enabled: true
event: file
action: warn
conditions:
  - field: file_path
    operator: regex_match
    pattern: src[\\/].*\.py$
  - field: content
    operator: regex_match
    pattern: (^|\n)\s*print\(
---

**Ojo: `print()` en `src/`** (CLAUDE.md, Estilo: Logging).

En produccion se usa `src.utils.logger`: INFO para el avance, WARNING para bloqueos
reintentables, ERROR para fallos definitivos, DEBUG para descartes del filtro. Ademas, las
lineas de avance del pipeline son contrato con el tablero (`src/progreso.py`).
`print` solo tiene sentido en `scripts/` (las consolas).
