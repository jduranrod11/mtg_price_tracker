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
  precios ni corre en el pipeline
* **Base de Datos:** SQLite vía `SQLAlchemy`, esquema en estrella (`fact_precios`, `dim_cartas`, `dim_tiendas`)
* **Migraciones:** `Alembic`
* **App web:** `FastAPI` + `uvicorn` (API JSON sobre `src/analytics`) y un front en `web/` con
  **React + TypeScript + Vite**, `@tanstack/react-query` (caché y sondeo), `react-router-dom`,
  **Tailwind CSS v4** (tokens de color en `web/src/index.css`, tema claro y oscuro) y
  `lucide-react` (íconos) y `@fontsource/cinzel` (solo el nombre de la barra, empaquetada: la app no
  depende de internet). Los gráficos son SVG propios (`GraficoLineas.tsx`), sin librería.
  Compilar el front pide Node.js; servirlo no (lo sirve la misma app de Python).
* **Publicación al móvil:** `wrangler` (devDependency de `web/`) **solo** para subir la foto a
  un Worker de Cloudflare desde `src/movil.py`. Pide Node.js en la máquina que corre la corrida.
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

Las dependencias declaradas en `pyproject.toml` deben coincidir con lo que realmente se importa:
si agregas un import, decláralo; si eliminas el último uso de un paquete, sácalo.
