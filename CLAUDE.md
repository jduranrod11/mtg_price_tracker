# MTG Price Tracker - Guía de Proyecto y Reglas de Arquitectura

## Contexto del Proyecto
Sistema de extracción y analítica de precios del mercado secundario de cartas de Magic: The Gathering.
Rastrea precios en tiendas locales (Chile, en CLP) y los compara contra un benchmark internacional
(Card Kingdom, en USD) para detectar oportunidades de compra mediante el indicador **"Dólar Efectivo"**:
cuántos pesos se están pagando por cada dólar de valor de mercado de la carta.

Flujo completo: `dim_wishlist` + `dim_tasa_cambio` (configuración en la base) → `src/pipeline.py`
(extracción → carga) → `fact_precios` → `src/analytics/dolar_efectivo.py` (única fuente de la
lógica de negocio) → la **app web** (`src/api/` + `web/`), `reporte_oportunidades.py` y la
**foto para el móvil** (`src/movil.py`, publicada en un Worker de Cloudflare al cerrar cada corrida).
`main.py` solo dispara el pipeline: ya no contiene configuración. **La carpeta principal es
producción y está siempre en `master`**; se desarrolla en worktrees de Orca, sin base (`agentes.md`).

## Comandos
Todo se ejecuta con `uv` (nunca `python` ni `pip` directo):

```bash
uv run main.py                        # Pipeline completo: extracción, carga y reporte del día
uv run main.py --tienda https://x.cl  # Acota la corrida a esa tienda (se puede repetir)
uv run scripts/servidor.py --abrir    # App web en http://127.0.0.1:8000 (--compilar; --instalar: arranca sola con el PC, --reiniciar, --estado)
uv run reporte_oportunidades.py       # Solo el reporte Markdown, sobre los datos ya cargados
uv run pytest -q                      # Suite completa (rápida, sin red)
uv run alembic upgrade head           # Migraciones de esquema
uv run scripts/sembrar_catalogo.py    # Siembra inicial de wishlist y tasa (idempotente); actualizar_catalogo.py: el de Scryfall (--estado)
uv run scripts/renovar_pase.py        # Renueva el pase de Cloudflare de Card Kingdom
uv run scripts/programar_corrida.py   # Corrida diaria en el Programador de tareas (--estado, --quitar)
uv run scripts/enviar_alertas.py      # Alertas por Telegram de la última corrida (--prueba, --ver, --imagen a.png)
uv run main.py --forzar               # Corre aunque haya una corrida `en_curso` (si se sabe que murió)
uv run scripts/buscar_carta.py "Dwight Schrute, Hay King"  # Una carta en todas las tiendas, sin wishlist ni base
uv run scripts/bot_telegram.py --instalar  # Bot que busca la carta que se le escribe (--estado, --quitar)
uv run scripts/publicar_movil.py      # Publica a mano la foto para el móvil (--compilar, --local)
uv run scripts/importar_whatsapp.py   # Importa los chats de chats_whatsapp/ (--estado, --sin-bajar); importar_manabox.py: la colección
uv run scripts/sondear_set.py mbc     # Un set entero en todas las tiendas, sin wishlist ni base (--comparar, --solo-sistema)
uv run scripts/respaldar_base.py      # Respaldo de la base ahora (--listar, --revisar-indices); cada corrida ya respalda sola
uv run scripts/configurar_cuentas.py  # Login de los amigos (auth.env): --proyecto/--api-key/--admin, --persona N=correo, --quitar, --rotar-secreto, --estado
```

El front vive en `web/` y se maneja con Node (`npm`, desde esa carpeta):

```bash
npm run dev        # Front en :5173 con recarga en caliente; pasa /api a scripts/servidor.py (:8000)
npm run build      # Compila a web/dist, que es lo que sirve scripts/servidor.py
npm run build:movil # Compila la app del móvil a web/dist-movil (la sube src/movil.py)
npm test           # Vitest (sin red)
npx tsc -b         # Chequeo de tipos
```

El pipeline también se dispara desde la app web (portada y *Actualizar*), que corre
exactamente el mismo `main.py` como subproceso.

## Mapa del repositorio
Por áreas; la lista archivo por archivo está al final de cada regla (*Archivos de este tema*).

| Ruta | Rol |
|---|---|
| `main.py`, `src/pipeline.py` | Punto de entrada y orquestación de la corrida |
| `src/extractors/` | `base.py`, `factory.py` y un extractor por tecnología de tienda |
| `src/analytics/` | Lógica de negocio: `dolar_efectivo.py` (fuente única), `historico`, `salud`, `optimizador`, `whatsapp`, `compras` |
| `src/db/` | `models.py`, `session.py` y un helper por tabla: toda escritura de configuración pasa por aquí |
| `src/api/`, `web/` | App web: FastAPI (`rutas/` por área) y front React (`src/paginas/`, `src/componentes/`) |
| `src/movil.py`, `web/movil/`, `web/src/movil/` | Foto y PWA de solo lectura para el móvil |
| `src/alertas.py`, `src/imagenes_telegram.py`, `src/bot_telegram.py` | Telegram: alertas, imágenes y bot |
| `src/busqueda.py`, `src/sondeo_set.py`, `src/mazos.py`, `src/identidad_tokens.py`, `src/catalogo_scryfall.py`, `src/spellbook.py`, `src/commander_salt.py`, `src/edhrec.py`, `src/edhtop16.py` | Búsqueda puntual y sondeo de un set (sin escribir precios), mazos, tokens, el catálogo de Scryfall y las fuentes del bracket, de EDHREC y de EDHTop16 (`coleccion-mazos.md`, `analisis-mazos.md`, `constructor.md`) |
| `src/whatsapp.py`, `src/listas_venta.py`, `src/importar_whatsapp.py`, `src/correo_whatsapp.py` | Ofertas de WhatsApp |
| `src/runner.py`, `src/progreso.py`, `src/programacion.py`, `src/consola_corrida.py` | Subprocesos, avance del tablero, tarea diaria y su ventana |
| `src/utils/` | `parsers.py` (atributos del título), `tokens.py`, `logger.py`, `energia.py` (no suspender en corrida) |
| `scripts/`, `migrations/`, `tests/` | Las consolas de *Comandos*, Alembic (dueño del esquema) y pruebas |
| `.claude/` | Reglas (`rules/`: el detalle de cada tema, índice abajo). Skills: `consultar-base`, `diagnosticar-corrida` (con script, solo lectura), `integrar-worktree`, `fixture-real`, `systematic-debugging`, `verification-before-completion`. Subagentes (`agents/`: `diagnosticador`, `verificador-tiendas`, `revisor-reglas`, `escriba-reglas`), guardias (`hooks/`) y automatizaciones de Orca (`automatizaciones/`): `agentes.md`. Plugins y hookify: `stack.md` |
| Fuera de git, por máquina | `ck_clearance.txt`, `telegram.env`, `gmail.env`, `cloudflare.env`, `respaldo.env`, `auth.env`, `chats_whatsapp/`, `respaldos/`, `catalogo_scryfall.db` (caché) |

## Dónde está el detalle

Este archivo guarda solo lo que aplica siempre. Las decisiones, las mediciones y la deuda de cada
tema viven en `.claude/rules/`, y cada archivo se carga solo al tocar el código de su tema. **Antes
de cambiar el comportamiento de un tema, o de opinar sobre él sin tocar su código, hay que leer su
regla**: ahí está por qué las cosas son como son, y casi todo está medido.

| Regla | Temas (como los citan el código y las otras reglas) |
|---|---|
| `extractores.md` | Arquitectura #1-#6, *Regla crítica del filtro local*, *Tokens y emblemas* |
| `tiendas.md` | *Tiendas y plataformas*: lo medido de cada plataforma y tienda |
| `card-kingdom.md` | Reglas #1: pricelist, pase de Cloudflare, `HORAS_CACHE_FRESCA` |
| `dolar-efectivo.md` | Reglas #2 cobertura y snapshot, #3 tasa, #4 umbrales, preferencia, benchmark, serie histórica |
| `costos-compra.md` | Reglas #7: comisión, descuento, entrega, carrito, optimizador, marketplace |
| `corridas.md` | Reglas #8 `dim_ejecucion` y cerrojo, #9 tarea diaria |
| `alertas.md` | Reglas #10: mensaje de Telegram e imagen |
| `app-web.md` | Reglas #5 imágenes, #6 escrituras y líneas de avance, *App web* |
| `movil.md`, `whatsapp.md` | *Foto para el móvil*; *Ofertas de WhatsApp* |
| `cuentas.md` | Login de amigos (Firebase + Tailscale Funnel), sesión, qué ve cada uno, `auth.env` |
| `catalogo.md`, `coleccion-mazos.md`, `analisis-mazos.md`, `constructor.md` | *Catálogo de cartas*, *Identidad de un token*, *Importar un mazo entero*; el **plan** de colección, mazos y constructor de Commander (F1-F6); el análisis y bracket de un mazo (F4); el constructor: mejorar y armar (F5) |
| `busqueda.md`, `sondeo.md` | *Buscar una sola carta*; *Sondear un set entero* |
| `compras.md` | «La compré»: compras registradas, personas, destino en la colección y estadísticas |
| `bot-telegram.md` | *Bot de Telegram* |
| `base-de-datos.md` | *Base de datos y migraciones*, respaldo y revisión de índices |
| `stack.md` | *Stack Tecnológico* completo: por qué está cada dependencia |
| `agentes.md` | Claude Code en Orca: producción y worktrees, guardias (hooks), subagentes, automatizaciones |

**Lo nuevo va a la regla del tema, no aquí**, y la deuda al final de su regla (`## Deuda conocida`;
se actualiza al resolverla). Este archivo se mantiene bajo 200 líneas y cada regla bajo 40.000
caracteres: sobre ese tope Claude recibe solo el inicio. Si se renombra un archivo, hay que actualizar
los `paths:`: un patrón que no calza no da error, la regla simplemente deja de cargarse.

## Stack Tecnológico

Python 3.13+ con `uv`; SQLite con `SQLAlchemy` y `Alembic`; extracción con `httpx` y `asyncio`
(`BeautifulSoup` solo donde no hay API); app web con `FastAPI` + `uvicorn` y React + TypeScript +
Vite, Tailwind v4, gráficos SVG propios; `pytest` y Vitest. Excepciones acotadas: `curl_cffi` solo
para el pricelist de Card Kingdom y Moxfield, `playwright` solo en `scripts/renovar_pase.py`, `scipy`
solo para el optimizador, `Pillow` solo para las imágenes de Telegram, `wrangler` solo para publicar
la foto del móvil, `google-auth` solo para el login y `firebase` solo en la entrada del front.

Las dependencias declaradas en `pyproject.toml` deben coincidir con lo que realmente se importa:
si agregas un import, decláralo; si eliminas el último uso de un paquete, sácalo.

## Arquitectura de Extractores (`src/extractors/`)

Detalle en `extractores.md`. Una tienda nueva se agrega al dominio de su plataforma, sin ramas nuevas.

1. **Patrón Factory:** todo extractor sale de `ExtractorFactory`, según el dominio. Qué tiendas se
   recorren lo dice `dim_tiendas.activa`; con `False` la tienda tampoco compite.
2. **Herencia de `BaseExtractor`:** cada extractor implementa solo `_fetch_single_card()`.
3. **Asincronía pura:** `async` con `httpx.AsyncClient`. Nada de Selenium, Playwright ni `requests`
   en la extracción. Única excepción: el pricelist de Card Kingdom con `curl_cffi`.
4. **Red anti-Cloudflare (no modificar sin medir):** `HTTP2 = False` y headers de Chrome 124
   coherentes entre sí. No reactivar HTTP/2 "para ir más rápido".
5. **Bloqueos (429/403):** *Exponential Backoff* (`_get_with_retry`) y pausas de cortesía; se ajusta
   con constantes de clase, sin reescribir el algoritmo. Una tienda se abandona tras 8 fallos
   seguidos. Para acelerar se pide menos, no más rápido: subir la tasa está medido y sale mal.
6. **Búsqueda Amplia + filtro estricto local:** la consulta trae de más y el descarte se hace en
   Python con **igualdad exacta, jamás subcadena** (`_nombre_coincide`, `_titulo_coincide`). Todo
   filtro nuevo llega con títulos reales en `tests/`.

## Reglas de Negocio Críticas (¡NO MODIFICAR SIN AUTORIZACIÓN!)

Esta es la numeración que cita el código. Son resúmenes: el detalle está en la regla indicada.

1. **Card Kingdom** (`card-kingdom.md`): `CardKingdomExtractor` no hace scraping ni abre navegadores.
   Resuelve contra un índice en RAM de `ck_pricelist_cache.json`, que baja de la API oficial solo si
   pasó 12 h, con el pase de `ck_clearance.txt`. Sin benchmark el pipeline aborta. Excluye las "Not Tournament Legal".
2. **Asincronía entre tiendas** (`dolar-efectivo.md`): se busca la última `ejecucion_id` **de cada
   tienda** (`GROUP BY tienda_id`), nunca una global, descartando las corridas degradadas: las que
   caen bajo la mitad de la mediana de las 10 anteriores de esa tienda.
3. **Tasa de cambio** (`dolar-efectivo.md`): solo con `obtener_tasa_vigente()`. Una tasa nueva es una
   fila nueva, jamás editar la anterior. Sin tasa aplicable el pipeline aborta.
4. **Dólar Efectivo** (`dolar-efectivo.md`): umbrales y cálculo viven en
   `src/analytics/dolar_efectivo.py`, y ninguna vista lo recalcula. La ganadora sale de
   `ORDEN_PREFERENCIA` con 15% de tolerancia. El benchmark es del mismo acabado y estado. La oferta
   que no puede ganar se marca con su motivo, no se borra.
5. **Imágenes** (`app-web.md`): de Scryfall, resueltas por el servidor (`/api/imagen`): del catálogo local primero, la API con caché y respetando sus 429.
6. **Escrituras desde la app web** (`app-web.md`): solo por los helpers de `src/db/`. El formato de
   las líneas de avance es contrato con el tablero, y la corrida es un subproceso exclusivo.
7. **Costo real de compra** (`costos-compra.md`): se compara por `Precio_Total_CLP` (descuento,
   comisión, entrega). La unidad de costo es el pedido: en el marketplace, cada vendedor. A Card
   Kingdom no se le aplican costos. Son configuración: editarlas re-evalúa las corridas ya cargadas.
8. **Registro de corridas** (`corridas.md`): `fact_precios` no escribe sin su fila en `dim_ejecucion`,
   que además es el cerrojo entre procesos: bloquea mientras viva el proceso (`pid`) de la corrida.
9. **Corrida diaria** (`corridas.md`): es una tarea del Programador de tareas de Windows, y no renueva
   el pase de Card Kingdom.
10. **Alertas** (`alertas.md`): al cerrar, la corrida avisa por Telegram con la foto del mercado y lo
    que cambió. Un fallo del envío no marca la corrida como fallida.

## Base de datos

Detalle en `base-de-datos.md`. **Alembic es el dueño del esquema**: todo cambio va en una migración.
`ejecucion_id` (`YYYYMMDD_HHMMSS`) no cambia de formato: su orden lexicográfico es el cronológico.
Fechas en UTC con zona explícita; precios en CLP reales, según la unidad que declara cada API. Una
carta comprada va a la colección de su dueño (marca o copia) y la compra se anula, no se borra (`compras.md`).

## Pruebas
* `uv run pytest -q` no toca la red: los extractores se prueban por sus funciones puras
  (filtros de nombre, parseo de atributos) y la analítica con DataFrames construidos a mano.
* La API se prueba con `fastapi.testclient.TestClient` sobre una base temporal sembrada por el
  propio pipeline (`tests/test_api*.py`), con `crear_app(engine=..., vigilar=False, web_dist=None)`
  y los subprocesos (un `python -c` que duerme), el pase y el Programador de tareas
  reemplazados. El front, con Vitest + Testing Library (`npm test` en `web/`, sin red: `fetch`
  se reemplaza). La lógica que hay que probar vive en `src/` (por ejemplo el mapeo posición →
  fila de `aplicar_cambios_activa`), no en las rutas ni en los componentes.
* Las pruebas que cargan hechos **tienen que abrir antes la corrida** (`abrir_ejecucion`): la
  clave foránea contra `dim_ejecucion` se aplica también sobre las bases temporales. Una
  prueba que pasara porque las FK no se aplican no probaría nada.
* Cada bug de datos corregido deja un caso de regresión con el dato real que lo destapó.
* Las verificaciones contra las tiendas reales se hacen a mano, con delays de cortesía, y
  nunca dentro de la suite.

## Estilo de Código y Convenciones
* **Logging:** usar siempre `src.utils.logger`. Nada de `print()` en producción.
  `INFO` para el avance del pipeline, `WARNING` para bloqueos reintentables, `ERROR` para
  fallos definitivos, `DEBUG` para descartes del filtro.
* **Tipado:** Type Hinting en todas las firmas de funciones y métodos.
* **Idioma:** código, variables y comentarios en español, salvo nombres de APIs externas o
  estándares técnicos. Los comentarios explican *por qué*, no *qué*: las decisiones
  anti-bloqueo y las reglas de negocio se documentan en el punto donde viven.
* **Higiene del repositorio:** no versionar artefactos que se regeneran en cada corrida
  (`ck_pricelist_cache.json` de ~65 MB, `mtg_tracker.db`, `respaldos/`, `tracker.log`, `ultima_corrida_programada.log`,
  `ultima_renovacion.log`, `servidor.log`, `ultimo_sondeo.log`, `sondeo_en_curso.json`, `cache_imagenes.json`, `cache_spellbook.json`, `cache_commandersalt.json`, `cache_edhrec.json`, `cache_edhtop16.json`, `catalogo_scryfall.db`, `cache_scryfall/`, HTML de depuración,
  `publicacion_movil/`, y en `web/` `dist/`, `dist-movil/` y `node_modules/`). Van en `.gitignore`.
  Tampoco `chats_whatsapp/`, que no se regenera pero trae nombres y teléfonos de terceros.
