---
name: bloquear-http2-en-extractores
enabled: true
event: file
action: block
conditions:
  - field: file_path
    operator: regex_match
    pattern: src[\\/]extractors[\\/].*\.py$
  - field: content
    operator: regex_match
    pattern: (HTTP2\s*=\s*True|http2\s*=\s*True)
---

**Bloqueado: HTTP/2 en un extractor** (CLAUDE.md, Arquitectura de Extractores #4).

El handshake HTTP/2 de httpx delata la huella TLS de Python y las tiendas detras de
Cloudflare responden 403. `HTTP2 = False` esta medido y no se reactiva "para ir mas rapido".
Si hay una razon medida para cambiarlo, hay que discutirlo con el usuario antes.
