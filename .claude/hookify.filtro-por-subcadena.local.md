---
name: avisar-filtro-por-subcadena
enabled: true
event: file
action: warn
conditions:
  - field: file_path
    operator: regex_match
    pattern: src[\\/]extractors[\\/].*\.py$
  - field: content
    operator: regex_match
    pattern: \bif\s+[\w.]+\s+in\s+[\w.]*(nombre|titulo|title|name)\w*\s*:
---

**Ojo: parece un filtro por subcadena** (CLAUDE.md, Regla critica del filtro local).

`if carta in nombre_tienda` hace que "Defile" calce con `Dread Defiler` y contamina el
Dolar Efectivo. El filtro es **igualdad exacta**: `_nombre_coincide` o `_titulo_coincide`
(o `token_coincide` para tokens). Si esto no es el filtro de nombres, ignora el aviso.
