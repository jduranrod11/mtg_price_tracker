---
name: bloquear-red-sincrona-en-extractores
enabled: true
event: file
action: block
conditions:
  - field: file_path
    operator: regex_match
    pattern: src[\\/]extractors[\\/].*\.py$
  - field: content
    operator: regex_match
    pattern: (^|\n)\s*(import|from)\s+(requests|selenium|playwright)\b
---

**Bloqueado: red sincrona o navegador en un extractor** (CLAUDE.md, Arquitectura #3).

La extraccion es `async` con `httpx.AsyncClient`. Nada de `requests`, Selenium ni Playwright
en `src/extractors/`. La unica excepcion es `curl_cffi` para el pricelist de Card Kingdom,
envuelta en `asyncio.to_thread` (ver `.claude/rules/extractores.md`).
