---
paths:
  - "pyproject.toml"
  - "web/package.json"
---

# Stack: por qué está cada dependencia

## Stack Tecnológico
* **Lenguaje:** Python 3.13+
* **Gestor de Paquetes/Entorno:** `uv` (los comandos se ejecutan con `uv run ...`)
* **Extracción de Datos:** `httpx` (asíncrono) y `asyncio`; `BeautifulSoup` solo para las
  tiendas que no exponen API (Jumpseller); `curl_cffi` **solo** para bajar el pricelist de
  Card Kingdom, que exige huella TLS de navegador (Reglas de Negocio #1), y para bajar un
  mazo de **Moxfield** (`src/mazos.py`), que está detrás del mismo Cloudflare y responde 403
  a httpx con cualquier header (medido el 2026-09-15). Ninguno de los dos es extracción de
  precios ni corre en el pipeline. `requests` (síncrono) para las APIs fuera de la extracción:
  Scryfall (`identidad_tokens.py`, el catálogo, las imágenes), Commander Spellbook
  (`spellbook.py`), Commander Salt (`commander_salt.py`), EDHREC (`edhrec.py`), EDHTop16 (`edhtop16.py`) y Telegram
* **Base de Datos:** SQLite vía `SQLAlchemy`, esquema en estrella (`fact_precios`, `dim_cartas`, `dim_tiendas`)
* **Migraciones:** `Alembic`
* **App web:** `FastAPI` + `uvicorn` (API JSON sobre `src/analytics`) y un front en `web/` con
  **React + TypeScript + Vite**, `@tanstack/react-query` (caché y sondeo), `react-router-dom`,
  **Tailwind CSS v4** (tokens de color en `web/src/index.css`, tema claro y oscuro) y
  `lucide-react` (íconos) y las fuentes empaquetadas (la app no depende de internet):
  `@fontsource/cinzel` (solo el nombre de la barra), `@fontsource/spectral` (títulos) e
  `@fontsource/ibm-plex-sans` (todo lo demás), solo el subconjunto latino (ver *Diseño* en `app-web.md`). Los gráficos son SVG propios (`GraficoLineas.tsx`), sin librería.
  Compilar el front pide Node.js; servirlo no (lo sirve la misma app de Python).
* **Publicación al móvil:** `wrangler` (devDependency de `web/`) **solo** para subir la foto a
  un Worker de Cloudflare desde `src/movil.py`. Pide Node.js en la máquina que corre la corrida.
* **Cuentas:** `google-auth` **solo** para verificar los ID tokens de Firebase
  (`src/api/rutas/sesion.py`); trae `cryptography`, `pyasn1`, `pyasn1-modules` y `rsa`. No hay
  alternativa en el stack: la firma RS256 de Google necesita criptografía. En `web/`, `firebase`
  (solo `firebase/app` y `firebase/auth`), cargado dinámicamente en la pantalla de entrada
  (`cuentas.md`, 2026-12-06).
* **Optimización:** `scipy` solo por `scipy.optimize.milp` (HiGHS), para el optimizador de pedido
* **Imágenes de Telegram:** `Pillow` solo para dibujar las alertas y las respuestas del bot
  (`src/imagenes_telegram.py`), con las fuentes de Windows (Segoe UI) y la Cinzel del front
  (`web/node_modules/@fontsource/cinzel`, leída del `.woff`). Sin ellas cae a la fuente de
  Pillow: fea, pero no se rompe
* **Pruebas:** `pytest`
* **Navegador:** `playwright` **solo** en `scripts/renovar_pase.py`, para mintear el pase de
  Cloudflare. Es su único uso legítimo en el repo y por eso la dependencia se queda; sigue
  prohibido en el backend de extracción (Arquitectura de Extractores #3). Maneja el **Chrome
  instalado en la máquina** (`channel="chrome"`), no el Chromium que Playwright descarga:
  con ese último el desafío de Cloudflare no pasa (Reglas de Negocio #1), así que
  `playwright install` no hace falta pero Google Chrome sí.

## Herramientas de Claude Code (no son dependencias del proyecto)

Declaradas en `.claude/settings.json` con alcance de proyecto (2026-11-14):
* **`pyright-lsp` y `typescript-lsp`**: diagnósticos de tipos al editar. Piden en cada máquina
  `npm install -g pyright typescript-language-server typescript` (comandos `pyright-langserver`
  y `typescript-language-server`). Pyright se configura en `[tool.pyright]` de `pyproject.toml`:
  modo `basic` y sin `reportArgumentType` ni `reportAttributeAccessIssue`, porque el tipado de
  pandas y de las columnas de SQLAlchemy daba 659 errores casi todos falsos; quedan ~120 reales
  por revisar (medido ese día).
* **`hookify`**: las reglas son `.claude/hookify.*.local.md`, una por regla crítica de
  `CLAUDE.md` (HTTP/2 y red síncrona en extractores bloquean; filtro por subcadena, `print` en
  `src/` y SQL directo a la base avisan). **Van en ASCII**: el plugin las abre con la codificación
  por defecto, que en Windows es cp1252, y un acento en UTF-8 puede hacer que la regla no cargue
  sin aviso. Los textos que miran archivos usan el campo `content` (cubre Write, Edit y MultiEdit;
  `new_text` solo ve Edit). Se prueban con el motor del propio plugin antes de dejarlas.
* Skills: las del proyecto (`consultar-base`, `diagnosticar-corrida`) y dos copiadas de
  `obra/superpowers` (MIT; cada una trae su `ORIGEN.md` con el commit y los cambios).
* Los hookify avisan o bloquean por patrón de texto; las guardias que necesitan mirar el estado
  (corrida viva, worktree o producción) son hooks propios en `.claude/hooks/`, junto con los
  subagentes y Orca: `agentes.md`.

Las dependencias declaradas en `pyproject.toml` deben coincidir con lo que realmente se importa:
si agregas un import, decláralo; si eliminas el último uso de un paquete, sácalo.
