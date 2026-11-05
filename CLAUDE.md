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
`main.py` solo dispara el pipeline: ya no contiene configuración.

## Comandos
Todo se ejecuta con `uv` (nunca `python` ni `pip` directo):

```bash
uv run main.py                        # Pipeline completo: extracción, carga y reporte del día
uv run main.py --tienda https://x.cl  # Acota la corrida a esa tienda (se puede repetir)
uv run scripts/servidor.py --abrir    # App web: API + front compilado en http://127.0.0.1:8000
uv run scripts/servidor.py --compilar # Compila el front (npm ci + build) y arranca
uv run reporte_oportunidades.py       # Solo el reporte Markdown, sobre los datos ya cargados
uv run pytest -q                      # Suite completa (rápida, sin red)
uv run alembic upgrade head           # Migraciones de esquema
uv run scripts/sembrar_catalogo.py    # Siembra inicial de wishlist y tasa (idempotente)
uv run scripts/renovar_pase.py        # Renueva el pase de Cloudflare de Card Kingdom
uv run scripts/programar_corrida.py   # Corrida diaria en el Programador de tareas (--estado, --quitar)
uv run scripts/enviar_alertas.py      # Alertas por Telegram de la última corrida (--prueba, --ver, --imagen a.png)
uv run main.py --forzar               # Corre aunque haya una corrida `en_curso` (si se sabe que murió)
uv run scripts/buscar_carta.py "Dwight Schrute, Hay King"  # Una carta en todas las tiendas, sin wishlist ni base
uv run scripts/bot_telegram.py --instalar  # Bot que busca la carta que se le escribe (--estado, --quitar)
uv run scripts/publicar_movil.py      # Publica a mano la foto para el móvil (--compilar, --local)
uv run scripts/importar_whatsapp.py   # Importa los chats de chats_whatsapp/ (--estado, --sin-bajar)
uv run scripts/sondear_set.py mbc     # Un set entero en todas las tiendas, sin wishlist ni base (--comparar, --solo-sistema)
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
| Ruta | Rol |
|---|---|
| `main.py` | Punto de entrada: dispara el pipeline, sin configuración propia |
| `src/pipeline.py` | Orquestación: motores por tienda, `asyncio.gather`, dimensiones y carga |
| `src/config.py` | Solo la semilla de arranque de la tasa; nadie la lee en runtime |
| `src/extractors/base.py` | Clase base: red, reintentos, normalización y filtro de nombres |
| `src/extractors/*.py` | Un extractor por tecnología de tienda + `factory.py` |
| `src/extractors/scry_marketplace.py` | Marketplace scry.cl: tabla server-side, decenas de vendedores |
| `ck_clearance.txt` | Pase de Cloudflare para bajar el pricelist de CK (fuera de git, por máquina) |
| `src/db/models.py` | Modelos SQLAlchemy: estrella + tablas de configuración |
| `src/api/app.py` | App web (FastAPI): arma la API y sirve el front compilado (`web/dist`) |
| `src/api/cache.py` | Caché de lo que la API lee, invalidado por `PRAGMA data_version` y precalentado |
| `src/api/rutas/*.py` | Una ruta por área: `operacion` (estado, corrida, pase), `mercado` (carrito, ofertas, optimizador), `evolucion`, `busqueda`, `sondeos`, `ajustes`, `imagenes`, `whatsapp` |
| `src/api/serializar.py` | De DataFrame a JSON (NaN, numpy, marcas de tiempo) |
| `scripts/servidor.py` | Levanta la app web en 127.0.0.1 (`--abrir`, `--compilar`, `--puerto`) |
| `web/` | Front: React + TypeScript + Vite. `src/paginas/` (Comprar, Actualizar, Buscar, Sondeos, Evolución, WhatsApp, Ajustes), `src/componentes/`, `src/api/` (tipos y hooks) |
| `marca/` | Logo: el medallón (`medallon.svg`, y `medallon-1024.png` para la foto del bot). El sello chico es `web/public/sello.svg` |
| `cache_imagenes.json` | URLs de imágenes resueltas en Scryfall por la app web (fuera de git, se regenera) |
| `src/runner.py` | Dispara y vigila el pipeline, el asistente del pase y el sondeo de un set como subprocesos (para la app web) |
| `src/progreso.py` | Traduce el log de una corrida al avance por tienda del tablero |
| `src/db/wishlist.py` | Catálogo objetivo: lectura y administración de `dim_wishlist` y del interruptor por mazo (`dim_mazo`) |
| `src/db/tiendas.py` | Qué tiendas se recorren (`dim_tiendas.activa`), su selección por corrida y sus condiciones comerciales |
| `src/db/tasas.py` | Tasa CLP/USD vigente por fecha (`dim_tasa_cambio`) |
| `src/db/ejecuciones.py` | Ciclo de vida de una corrida: abrirla, cerrarla y su estado (`dim_ejecucion`) |
| `src/db/entregas.py` | Modalidades de entrega por tienda y su costo (`dim_tienda_entrega`) |
| `src/db/vendedores.py` | Cómo entrega cada vendedor del marketplace, cuando se sabe (`dim_vendedor_entrega`) |
| `src/db/session.py` | Motor, sesiones y los PRAGMA de SQLite (WAL, claves foráneas) |
| `scripts/sembrar_catalogo.py` | Siembra inicial de wishlist, tiendas y tasa (idempotente) |
| `scripts/renovar_pase.py` | Asistente semiasistido que mintea `ck_clearance.txt` en el navegador; también lo lanza el botón de la app web |
| `scripts/programar_corrida.py` | Consola de la corrida diaria; la lógica está en `src/programacion.py` |
| `src/programacion.py` | Tarea diaria del Programador de tareas (PowerShell) y su ejecutor con log propio |
| `src/alertas.py` | Alertas por Telegram al cerrar la corrida: qué cambió contra el snapshot anterior |
| `src/imagenes_telegram.py` | Las alertas y las respuestas del bot dibujadas como imagen (Pillow) |
| `src/busqueda.py` | Búsqueda puntual de una carta en todas las tiendas, sin wishlist y sin escribir en la base |
| `scripts/buscar_carta.py` | Consola de la búsqueda puntual (`--tienda`, `--todas`, `--canasta`) |
| `src/sondeo_set.py` | Sondeo de un set entero en las tiendas del sistema, tiendas externas y WhatsApp, sin escribir en la base |
| `scripts/sondear_set.py` | Consola del sondeo (`--comparar`, `--solo-sistema`, `--carta`); deja CSV en `reportes/sondeo_<set>/`. También lo lanza la pestaña *Sondear set* |
| `src/bot_telegram.py` | Bot de Telegram: recibe el nombre de una carta y responde con la búsqueda puntual |
| `scripts/bot_telegram.py` | Consola del bot: instalarlo como tarea, su estado, o escuchar en primer plano |
| `src/db/busquedas.py` | Historial de búsquedas puntuales (`fact_busqueda`): guardar, listar y reabrir |
| `src/db/veredictos.py` | Si una publicación es o no una impresión concreta, según el usuario (`dim_oferta_impresion`) |
| `src/mazos.py` | Importar un mazo entero (Moxfield, Archidekt o lista pegada) a la wishlist por secciones |
| `src/identidad_tokens.py` | Quién es cada token según Scryfall y en qué impresiones existe |
| `src/db/impresiones.py` | Impresiones que **sí** son el token buscado (`dim_token_impresion`) |
| `src/db/exclusiones.py` | Ofertas rechazadas a mano (`dim_oferta_excluida`) |
| `scripts/enviar_alertas.py` | Prueba el bot, o repite a mano el envío de una corrida |
| `telegram.env` | `bot_token=` y `chat_id=` del bot (fuera de git, por máquina) |
| `src/correo_whatsapp.py` | Toma los chats de WhatsApp de los borradores de Gmail por IMAP (lo corre el bot) |
| `gmail.env` | `usuario=` y `clave_app=` (contraseña de aplicación de Google) para leer los borradores (fuera de git, por máquina) |
| `src/movil.py` | La foto para el móvil: arma `datos.json` con las rutas de la API y la publica en un Worker de Cloudflare |
| `src/whatsapp.py` | Lee un chat exportado de WhatsApp y reconoce las listas en venta (rol, factor CK, mazo completo) |
| `src/listas_venta.py` | Baja una lista de ManaBox o Moxfield con impresión, cantidad y precio de CK por carta |
| `src/importar_whatsapp.py` | Importación completa de un chat: leer, guardar, bajar las listas y resumir |
| `src/db/whatsapp.py` | Grupos, listas en venta y sus cartas (`dim_grupo_whatsapp`, `dim_lista_venta`, `fact_carta_lista_venta`) |
| `src/analytics/whatsapp.py` | Las listas contra la wishlist y la mejor tienda, mazos completos y el recordatorio de exportar |
| `scripts/importar_whatsapp.py` | Consola de la importación (`--estado`, `--sin-bajar`) |
| `chats_whatsapp/` | Los chats exportados (fuera de git: nombres y teléfonos de terceros) |
| `scripts/publicar_movil.py` | Consola de la foto: publicarla a mano, compilando antes (`--compilar`) o sin subir (`--local`) |
| `web/movil/` + `web/src/movil/` | La app del móvil (PWA de solo lectura): `index.html`, manifest, service worker e íconos; el código en `src/movil/` |
| `cloudflare.env` | `worker=` donde se publica la foto, `clave=` (la contraseña del sitio) y, opcional, `api_token=` / `account_id=` y `url=` (para el botón del carrito de una alerta mandada a mano) (fuera de git, por máquina) |
| `src/analytics/dolar_efectivo.py` | Lógica de negocio del Dólar Efectivo (fuente única) |
| `src/analytics/historico.py` | Series históricas: snapshots as-of por día, resumen del período y movimientos |
| `src/analytics/salud.py` | Salud de los extractores: cobertura por corrida, tendencia y diagnóstico por tienda |
| `src/analytics/optimizador.py` | Optimizador de pedido: asignación carta→pedido que minimiza precios + entregas (MILP exacto) |
| `src/utils/parsers.py` | Extracción de edición/idioma/acabado/estado desde el título de tienda |
| `src/utils/tokens.py` | Tokens y emblemas: convención de nombres de la wishlist y su filtro de coincidencia |
| `migrations/` | Alembic: dueño del esquema |
| `tests/` | Pruebas de los filtros y del cálculo de negocio |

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

## Arquitectura de Extractores (`src/extractors/`)

1. **Patrón Factory:** todos los extractores se instancian a través de `ExtractorFactory`
   (`factory.py`) según el dominio de la tienda. Agregar una tienda es agregarla a la lista
   del dominio correspondiente, no crear una rama nueva en el pipeline.
   *Qué* tiendas se recorren ya no se decide en el código: sale de `dim_tiendas.activa`
   (`obtener_tiendas_activas()`), administrable desde la app web (*Ajustes → Tiendas*). `TIENDAS_SEMILLA` en
   `src/pipeline.py` quedó solo como punto de partida para sembrar una base nueva. Dar de
   alta la fila no alcanza: la tienda necesita además su extractor y su dominio en el
   factory. Hay dos niveles de exclusión y conviene no confundirlos: `activa=False` es
   permanente (una tienda caída, como huntercardtcg, que bajó el stock hasta nuevo aviso),
   mientras que la selección de tiendas de *Actualizar* —y `--tienda` en la consola—
   acota una corrida puntual sin tocar el flag.
   **Una tienda con `activa=False` tampoco compite**: las consultas de precios (vigente e
   histórica) y la de cobertura la filtran, así que sale del carrito, del optimizador, de la
   Evolución, del reporte y de las alertas. Antes solo dejaba de recorrerse, y su último snapshot
   sano seguía siendo "el vigente" para siempre: el 2026-10-04 huntercardtcg, desactivada por no
   tener singles, ganaba cartas con precios de 45 días. Es configuración y no historial, como la
   comisión: reactivarla recupera también su historia.

2. **Herencia obligatoria de `BaseExtractor`:** cada extractor implementa únicamente
   `_fetch_single_card()`. Los reintentos, headers, concurrencia ("tiendas en paralelo /
   cartas en serie") y la construcción del resultado ya están resueltos en la base y no se
   reimplementan por tienda.

3. **Asincronía pura:** toda extracción de red es `async` con `httpx.AsyncClient`.
   **NO** usar Selenium, Playwright ni peticiones síncronas (`requests`) en el backend de
   extracción. (`requests` sí está permitido fuera de él para consultar Scryfall: imágenes de la
   app web, búsqueda puntual e identidad de tokens.)
   La **única** excepción es la descarga del pricelist de Card Kingdom, que usa `curl_cffi`
   —síncrona— porque es la única forma de reproducir la huella TLS de Chrome (Reglas de
   Negocio #1). Va envuelta en `asyncio.to_thread` para no bloquear el bucle de eventos, es
   una sola petición por corrida y **no** es la búsqueda de cartas, que sigue resolviéndose
   contra el índice en RAM.

4. **Configuración de red anti-Cloudflare (no modificar sin medir):**
   * `BaseExtractor.HTTP2 = False`. El handshake HTTP/2 de httpx delata el TLS fingerprint
     del cliente Python y las tiendas Shopify responden **403**. Forzar HTTP/1.1 los elimina.
     No reactivar `http2=True` "para ir más rápido".
   * `BaseExtractor.DEFAULT_HEADERS` simula un Chrome 124 completo (`User-Agent` con
     `KHTML, like Gecko`, `sec-ch-ua*`, `sec-fetch-*`). Los headers deben ser coherentes
     entre sí: un `User-Agent` de Chrome sin sus `sec-ch-ua` es una firma de bot.

5. **Manejo de bloqueos (429/403):** siempre *Exponential Backoff* (`_get_with_retry`) y
   pausas de cortesía (`asyncio.sleep(self.delay)`) entre cartas y entre páginas.
   Delays vigentes: Shopify 1.5 s, WooCommerce 2.0 s, Cat Lotus 2.0 s, Jumpseller 2.0 s,
   cartasmagicsur 2.0 s, scry marketplace 2.0 s.

   La política de reintentos se ajusta por extractor con tres constantes de clase
   (`MAX_REINTENTOS`, `BACKOFF_BASE`, `BACKOFF_MAX`), nunca reescribiendo el algoritmo:
   la espera del intento N es `BACKOFF_BASE * 2**N`, **con piso en `self.delay`** y techo
   en `BACKOFF_MAX`, más un jitter de `BACKOFF_JITTER`. El piso no es decorativo: el
   backoff original (`2 ** intento` = 1 s, 2 s, 4 s) reintentaba *más rápido* que la propia
   pausa de cortesía de la tienda, o sea que ante un bloqueo se golpeaba más fuerte que en
   régimen normal. El jitter existe porque dos tiendas de la misma plataforma que se
   bloquean juntas reintentaban en lockstep, al ser la espera una constante.

   Reglas que el ciclo respeta y conviene no deshacer:
   * **Agotar los intentos se registra con `ERROR`.** Antes devolvía `None` en silencio y
     la carta desaparecía de esa tienda sin dejar rastro en el log.
   * **No se duerme después del último intento** (dormía y recién entonces se rendía).
   * **Un 4xx que no es bloqueo no se reintenta.** Un 404 no mejora insistiendo, y contra
     una tienda que limita por tasa cada reintento inútil le come cupo a la carta
     siguiente. Los 5xx y los errores de red sí se reintentan, ahora con pausa: antes
     salían disparados sin esperar, tres golpes seguidos a un servidor que ya sufría.

   Para imponer un ritmo propio sin tocar el algoritmo hay dos ganchos vacíos en la base,
   `_antes_de_pedir()` y `_al_bloquearse()`. Los usa Jumpseller (ver abajo).

   **Cortacircuitos por tienda (`FALLOS_PARA_ABANDONAR`, por defecto 8).** Tras esa cantidad
   de fallos definitivos **seguidos**, `_procesar_tienda` abandona esa tienda y sigue con las
   demás. Existe porque una tienda caída se llevaba la corrida entera de rehén: el
   2026-08-30 cardnexus devolvió `ReadTimeout` en todas las cartas —44 fallos seguidos, cero
   ofertas— gastando la escalera de reintentos completa a 1m25s por carta, con las otras diez
   tiendas ya terminadas y la carga bloqueada esperándola. La carga ocurre al final de todo
   (`asyncio.gather` y recién después `cargar_precios`), así que el costo de una tienda
   muerta lo paga la corrida entera.
   * El contador va **por host, no por instancia**: un mismo extractor atiende varias tiendas
     (Shopify tres, Jumpseller dos) y que una se caiga no dice nada de las otras.
   * **Una respuesta buena reinicia la racha.** Solo cuentan los fallos consecutivos: una
     tienda que responde de a ratos no se abandona.
   * **Un 4xx que no es bloqueo no cuenta.** Un 404 es una respuesta legítima de una tienda
     viva, no un síntoma de que esté caída.
   * El 8 está **medido** sobre `tracker.log`, no elegido a ojo: la racha más larga de fallos
     seguidos en una tienda que igual terminó aportando ofertas fue de **2**, contra 44 de
     cardnexus caída y 7 de huntercardtcg. Deja 4x de margen sobre lo peor visto en una
     tienda sana.
   * La tienda abandonada **igual emite su línea de cierre** para el tablero, y lo que
     alcanzó a traer se carga: abandonar no es descartar. Su cobertura baja queda en
     `fact_corrida_tienda` y la analítica decide con eso (Reglas de Negocio #2).

6. **Búsqueda Amplia + filtro estricto local:** los buscadores internos de las tiendas fallan
   con apóstrofes y comas, así que la consulta a la API se hace con la **raíz** del nombre
   (`re.split(r"[',\/]", carta_nombre)[0]` o equivalente) para traer de más, y **el descarte
   se hace en Python**. Dos tiendas consultan distinto porque está medido: el marketplace
   (apóstrofe cambiado por espacio) y cartasmagicsur (nombre completo). El filtro
   estricto local no cambia en ninguna.

### Tiendas y plataformas

| Plataforma | Tiendas | Fuente de datos |
|---|---|---|
| Shopify | oasisgames, paytowin, reino-eldrazi, gameofmagicsingles, tiendalacomarca | `/search/suggest.json` + `/products/{handle}.js` |
| WooCommerce | cardnexus, huntercardtcg, rhysticbazaar, lacripta | `/wp-json/wc/store/products` |
| Cat Lotus | catlotus | API nativa `/api/cards` (paginada) |
| Jumpseller | magic4ever, gamequest, cartaslafortaleza | HTML de `/search?q=`; magic4ever además la ficha (`product-json`) por sus variantes |
| A medida (Next.js) | cartasmagicsur | Datos RSC de `/catalogo?q=` (subcadena sobre el nombre), una oferta por variante con stock |
| Marketplace | marketplace.scry.cl | HTML de `/filtros?nombre_carta=&pagina=N` (tarjetas `article.scry-search-listing`) |
| Card Kingdom | cardkingdom | `ck_pricelist_cache.json` (ver Reglas de Negocio #1) |

Tokens: los venden las tres Shopify, Cat Lotus, magic4ever, el marketplace y Card Kingdom;
WooCommerce, gamequest y cartasmagicsur no (medido el 2026-09-15, ver *Tokens y emblemas*).

**Shopify se acelera pidiendo menos, no pidiendo más rápido.** `suggest.json` ya trae el
`title` y el `available` de cada producto, así que el filtro estricto y el stock se aplican
**antes** de pedir la ficha `.js` (`_vale_la_ficha`). Antes se pedían las 10 fichas de cada
sugerencia —mayoría homónimos o agotadas— con su pausa de 1,5 s cada una: medido el
2026-09-29 sobre la wishlist completa, oasisgames pedía 1.318 fichas para usar 63 y paytowin
1.346 para usar 341, sin perder ninguna oferta de la corrida anterior. Corriendo contra las
tiendas, una muestra de 32 cartas trajo exactamente las mismas ofertas que la corrida en vivo,
a 7,2 s por carta en vez de ~17,6. Subir la tasa es el camino equivocado y está medido: el
2026-08-15, con 5 cartas concurrentes por tienda (~2,8 req/s), hubo 3.579 respuestas 429; al ritmo actual
(~0,55 req/s) no hay un solo bloqueo desde el 2026-08-20.
Límite conocido: la sugerencia devuelve **10 productos como máximo** y su ranking es difuso
(`Verdant Command` trae los "Starter Commander Decks" antes que la carta, y un día cambia
respecto del anterior). La consulta **entre comillas** recupera esas cartas, pero pierde
tokens (`"Spirit Token"` no calza con `Spirit // Elemental Double-Sided Token`) y acentos
(`"Kíli"` ≠ `Kili`); combinada con la actual (solo para cartas, no tokens) no pierde nada y
sumó +2 fichas en oasisgames y +9 en paytowin, a cambio de una sugerencia más por carta
(~+5 min por tienda). No está aplicada.

**marketplace.scry.cl** no es una tienda sino un marketplace: agrega el stock de decenas de
vendedores chilenos bajo un mismo dominio, y cada fila del resultado es la oferta de uno
distinto. Todas se cargan contra la misma fila de `dim_tiendas` porque `fact_precios` no
tiene dónde guardar el vendedor; para el Dólar Efectivo eso es lo correcto (el mejor precio
del marketplace es el mejor precio al que se consigue ahí la carta), pero **para totalizar
un pedido es falso**: comprarle a dos vendedores del mismo sitio son dos transacciones.

El vendedor **sí se puede recuperar**, aunque no esté en la tabla: va en la URL de la oferta
(`marketplace.scry.cl/<vendedor>/<carta>`), en el 100% de las filas del snapshot medido.
`vendedor_de_url()` y `unidad_de_pedido()`, en la analítica, lo sacan de ahí en vez de migrar
el esquema — es un dato de presentación del marketplace, no un hecho nuevo. Si el sitio
cambia el formato de sus enlaces, la función devuelve `None` y cada oferta vuelve a contarse
por separado: sobreestimar los pedidos es el lado seguro del error.

**El 2026-09-18 el sitio cambió de formato y el extractor devolvió cero ofertas una semana
sin un solo WARNING**: la tabla `#edhTable` pasó a ser tarjetas `article.scry-search-listing`,
el parser no encontraba la tabla y lo anotaba como DEBUG. Lo delató la frescura del dashboard
(174 h), porque la analítica seguía mostrando la última corrida sana. Ahora una página sin
tarjetas y sin el contador "publicaciones en esta página" se registra como **cambio de
formato** (WARNING); una búsqueda vacía responde **404** con la página completa, y eso no es
un error. Formato medido el 2026-09-25:
* Todo server-side: nombre, impresión ("PIP · 239" o "Dominaria United · #9": unos
  vendedores declaran el código y otros el nombre del set), detalle ("NM · Normal ·
  Inglés"), vendedor, precio en CLP reales y "N unidad(es) publicada(s)" como stock.
* **Pagina de a 30** con `&pagina=N`. El viejo tope de 200 filas sin paginación ya no existe.
* La edición prefiere el **código** (el declarado, o el del slug de la ficha) sobre el nombre
  del set, porque el nombre completo también lo lee `parsear_atributos_carta` como parte del
  título.

Dos límites del buscador condicionan la consulta y conviene no redescubrirlos:
**el apóstrofe devuelve cero resultados** (`Akroma's Memorial` → 0), pero **cambiado por
espacio sí funciona y calza con las dos escrituras** de los vendedores: `Akroma s Memorial`
trae `Akroma's Memorial` y `Akroma S Memorial`. Es la consulta más específica: sobre 10 cartas
con apóstrofe encontró todo lo que encontraba el segmento más largo sin apóstrofe (la
estrategia anterior), en una página cada una, mientras que el segmento "Champion" (de
`Champion's Helm`) pasaba 10 páginas sin llegar a la carta. La coma y la doble barra
funcionan tal cual. Y **la palabra "Token" devuelve cero** (ver *Tokens y emblemas*).

Su `robots.txt` declara `Disallow: /*?`, con el comentario "evitar indexación de variantes
con parámetros (paginación/filtros/orden)". La regla apunta a los indexadores, y la consulta
del pipeline es una por carta con delay de cortesía, no un rastreo; queda anotado acá para
que la decisión sea explícita y revisable.

**cardnexus publica cada impresión dos veces** en la Store API: una *ficha* no comprable
(`/product/demonic-tutor-5/`, SKU `STA 27`, con la edición) y un *hijo* comprable por
idioma/estado/acabado (`/product/cn-child-<hash>/`, SKU `STA 27 Inglés NM`) con el precio
pero **sin edición y con un permalink que responde 404**. El extractor toma la oferta del
hijo y el enlace y la edición de su ficha, que es la de SKU prefijo más largo en la misma
respuesta (`_ficha_de`). Sin ficha, queda el permalink propio, que en las otras WooCommerce
es el correcto.

**Cat Lotus declara el estado como un código** (`state`), y la tabla es la de su propio front
(`ESTADOS` en el extractor, leída del chunk `5527-*.js` el 2026-10-25): 0 NM, 1 SP, 2 MP, 3 HP,
4 DMG, 5 ALT. El mapeo anterior estaba corrido en uno (1 = NM, 2 = LP), así que toda copia SP
entraba como NM y toda MP como LP: `Master of the Feast` de Journey into Nyx, MP en la página,
competía en el ranking como EN/LP. SP es el LP de la escala del proyecto; DMG se escribe "DM"
porque es lo que lee `parsear_atributos_carta`, y ALT o un código desconocido se descartan en vez
de caer a NM. Si el sitio cambia la tabla, se vuelve a leer de ahí, no se adivina.

**cartasmagicsur** tiene dos caminos muertos que conviene no volver a explorar. Su backend
es Supabase, pero el cliente nunca consulta las cartas desde ahí (solo `customers`, `sets`
y `events_public_view`) y su `robots.txt` declara `Disallow: /api/`: llegar a los precios
por esa vía exigiría enumerar su esquema, y queda descartado. La ficha
`/carta/{set}-{n}-{slug}` tampoco sirve, porque renderiza en el servidor solo las
recomendaciones del pie — el precio del producto principal lo pide el navegador después.
Y recorrer `/catalogo?page=N` sin `q` **parece** traer el catálogo completo (termina cerca
de la página 101), pero está truncado y omite cartas con stock: `Solemn Simulacrum (TSR)`,
`Skullclamp (FIC)` y `Feign Death (AFR)` aparecen en el buscador y no en ese recorrido.
Lo que sí funciona es `/catalogo?q=`, que filtra por **subcadena sobre el nombre**: se
consulta carta por carta y se filtra localmente, como el resto de las tiendas.

**Es la excepción a la Búsqueda Amplia (Arquitectura #6): se consulta el nombre completo**
(la primera cara, si es doble), sin cortar por apóstrofe ni coma, porque este buscador los
tolera. Medido el 2026-09-25 sobre 20 cartas en stock (`Gaea's Cradle`, `Akroma's Will`,
`Teferi, Hero of Dominaria`, cartas dobles...): el nombre completo trajo todas, y la raíz
no encontró ninguna que él no trajera. La raíz solo agregaba ruido: "Wizard" (de
`Wizard's Staff`) llenaba el tope de 10 páginas sin traer la carta, y "Druid" pedía 8.
Lo que **no** hay que copiar del marketplace es cambiar el apóstrofe por espacio: acá
`Gaea s Cradle` devuelve cero. Verificado contra la wishlist completa: ninguna oferta
perdida respecto de la consulta por raíz.

**De esa página se leen los datos, no las tarjetas.** El listado trae serializado (flujo RSC
de Next.js, `self.__next_f.push`) cada impresión con sus **variantes** idioma × condición,
cada una con `price_clp` y `stock`, y el extractor carga una oferta por variante con stock.
La tarjeta dibujada mentía de dos formas (destapado el 2026-09-25):
* Su "desde $X" es el mínimo de **todas** las variantes, agotadas incluidas, y el badge de
  al lado es el de otra variante, la que se agregaría al carrito. `Mystic Remora (ICE)` se
  cargaba como EN/LP a $6.900 cuando ese precio era el de la española MP con stock 0; la
  inglesa LP disponible costaba $10.490. `price_from` no se usa nunca.
* Cada página trae **30** impresiones pero dibuja 12: las otras 18 van en `deferredCards`.
  Leyendo tarjetas se perdían las posiciones 13-30 de cada página. Por eso se pagina de a 30.

En los datos el español es `SP`, no `ES`. Un código de idioma o condición desconocido se
descarta en vez de caer a EN/NM. Una búsqueda vacía no trae el payload sino el marcador
`emptyState`; sin ninguno de los dos, la página cambió de formato y se registra un WARNING.

Jumpseller no tiene API pública de storefront: `/api/products` exige credenciales de
administrador y no existe `/products.json`, así que se parsea el HTML del listado con
BeautifulSoup. Su buscador hace **OR** entre las palabras ("Sol Ring" devuelve 120 páginas
de cualquier cosa con "sol" o "ring"), pero ordena por relevancia y agrupa las coincidencias
exactas al principio: por eso solo se pide la página siguiente si hubo una coincidencia en
los últimos `COLA_PARA_SEGUIR` (10) bloques de la actual. Los precios vienen ya formateados
en pesos (`$2.000`), nunca en centésimas.

**magic4ever publica cada carta como UN producto con variantes** (Lenguaje / Acabado /
Condición), cada una con su precio y su stock, y el listado solo muestra el mínimo
("desde $60.000") con un título que no dice de qué variante es. Leer el listado cargaba
`Rhystic Study` como Inglés NM a $60.000 cuando esa era la copia **en español MP** —que
el pipeline ni acepta— y la inglesa LP valía $67.500 (destapado el 2026-09-15). Por eso,
cuando el título no declara atributos (`atributos_declarados`), el extractor baja la
**ficha** del producto —una petición más por producto que calza, con su pausa— y lee el
JSON de `<script class="product-json">`: una oferta por variante con stock, con idioma,
estado y acabado reconocidos por el texto de sus valores (vienen sin orden fijo). Dos
detalles medidos que conviene no deshacer: **todos** los productos tienen variantes, aun
sin "desde" (`Bird` a $300 son dos, EN y ES), y una variante con `stock: 0` sigue
diciendo `status: available` — la etiqueta "Agotado" del listado es del producto entero, el
stock se mira por variante. gamequest no usa variantes (`product-json` vacío) y sus
títulos ya traen los atributos con pipes, así que sigue por el listado sin petición extra.

**El límite de tasa de Jumpseller es de la plataforma, no del sitio, y va por ventanas de
alrededor de un minuto.** Las dos evidencias están en el log: los 429 de gamequest y
magic4ever caen juntos (13 de 23 a menos de 10 s uno del otro, y los racimos grandes son
mitad y mitad, cosa que dos servidores independientes no harían por casualidad), y los
racimos se repiten cada ~60 s (10:57:38, 10:58:41, 10:59:37, 11:00:42, 11:01:47...).
De ahí salen las dos decisiones del extractor:

* `MAX_REINTENTOS = 5` con `BACKOFF_BASE = 4.0` da esperas de 4, 8, 16 y 32 s, o sea 60 s
  acumulados: recién eso cubre la ventana. Con el backoff por defecto (hasta 4 s) los tres
  intentos se gastaban dentro del mismo bloqueo y **la búsqueda se perdía**: 10 y 11
  búsquedas caídas en las dos últimas corridas completas, sobre 126 cartas por tienda.
* Un 429 en una tienda frena también a la otra, con una pausa compartida en la instancia
  del extractor (`_al_bloquearse` / `_antes_de_pedir`). El pipeline crea **una sola**
  instancia por motor y le pasa todas sus URLs, así que el estado se comparte solo. No es un
  cerrojo permanente: fuera de un bloqueo siguen en paralelo, al ritmo de abajo.
* **La plataforma tiene un solo ritmo, no uno por tienda** (`INTERVALO_PLATAFORMA` = 2,5 s
  entre dos peticiones cualesquiera, por orden de llegada). El `delay` es por tienda, así que
  cada tienda nueva sumaba su ritmo al total contra un límite que es de Jumpseller. Se agregó
  al sumar cartaslafortaleza (2026-10-06), con la medición antes de tocar nada, sobre las
  mismas 40 cartas:

  | | 2 tiendas, sin ritmo | 3 tiendas, con ritmo |
  |---|---|---|
  | Peticiones/s a la plataforma | 0,39 | 0,37 |
  | Respuestas 429 | 16 | 7 |
  | Búsquedas perdidas | 0 | 0 |
  | Duración | 5,0 min | 6,7 min |

  Las dos de antes ya estaban en el borde (24-29 peticiones por minuto y ~25 respuestas 429
  por tienda en cada corrida completa). Con el ritmo la plataforma recibe **lo mismo o menos
  aunque se agreguen tiendas**, y se bloquea menos porque la carga llega pareja en vez de a
  ráfagas; magic4ever y gamequest trajeron exactamente las mismas ofertas. Lo que crece es lo
  que tarda el motor (~19 → ~25 min proyectado sobre la wishlist): **sumar otra tienda
  Jumpseller cuesta tiempo de corrida, no carga**. Bajar el intervalo es subir la carga, y
  no se hace sin medir.

Ojo al medir: el buscador cachea la consulta repetida, así que golpear mil veces el mismo
`q=Sol+Ring` no reproduce nada. Con consultas distintas el `x-runtime` del servidor llega a
15-18 s en magic4ever. No manda `Retry-After` (es OpenResty con `limit_req`).

**Jumpseller se aceleró igual que Shopify: pidiendo menos.** magic4ever tardaba el doble que
cualquier otra tienda (31,7 min el 2026-10-01, contra 15,6 de gamequest), y no por las
fichas (~1 s cada una) sino por el **buscador**, que tarda en proporción a cuántos productos
calzan con cada palabra de la consulta. Medido el 2026-10-02 (`x-runtime`): `in` 33 s
(33.016 productos), `of` 11 s, `the` 10 s, contra 0,7 s de `Opal`; `Sign in Blood` tardaba
32 s y `Sign Blood` 0,7 s. Las comillas no ayudan (`"Sign in Blood"`: 32 s). De ahí dos
cambios en `JumpsellerExtractor`:
* **La consulta va sin palabras vacías** (`_PALABRAS_VACIAS`, en `_consulta_busqueda`), una
  vez cortada la raíz. Como la búsqueda hace OR, quitar una palabra que está en todo el
  catálogo no pierde nada: sobre las 157 cartas de la wishlist, en las dos tiendas, la
  consulta nueva encontró **exactamente** los mismos productos que la vieja.
* **La página siguiente se pide solo si el grupo de coincidencias llega a la cola**
  (`COLA_PARA_SEGUIR` = 10 bloques). Antes bastaba con una coincidencia en cualquier lugar, y
  en esa misma medición eso pidió 76 páginas extra en magic4ever y 15 en gamequest sin que
  ninguna trajera una coincidencia. No se mira solo el último bloque porque las coincidencias
  no son contiguas: `Spirit Token` las tiene salteadas hasta la posición 24 de 40.
Con los dos cambios, el extractor real recorrió la wishlist completa de magic4ever en
**14,7 min** (31,7 el 2026-10-01; 43,8 en la corrida del 2026-10-02, con 21 `ReadTimeout`
de búsquedas que el servidor no alcanzaba a responder en 25 s). Comparado contra esa corrida:
ninguna oferta perdida, y 5 de más (dos cartas que ahí se habían caído por timeout).

### Regla crítica del filtro local: igualdad exacta, jamás subcadena

El filtro **nunca** puede ser `if carta in nombre_tienda`. Esa comparación hace que "Defile"
calce con `Dread Defiler`, `Defiler of Flesh`, `Depth Defiler` y `Ulamog, the Defiler`, y
contamina el Dólar Efectivo con precios de cartas que no son la buscada (un `Dread Defiler`
a $500 aparece como un "Defile a $500" que no existe).

Usar siempre uno de los dos helpers, según lo que exponga la API de la tienda:

| Helper | Cuándo | Qué hace |
|---|---|---|
| `BaseExtractor._nombre_coincide()` | La API expone el nombre de carta limpio (Cat Lotus, WooCommerce) | Igualdad exacta del nombre normalizado |
| `ShopifyExtractor._titulo_coincide()` | El título trae la edición anexada (`Defile (DKA-063) - Dark Ascension`) | Compara contra el primer segmento, antes del paréntesis/corchete de edición |

`ScryMarketplaceExtractor` no agrega un tercer helper: sobreescribe solo `_normalizar_nombre`
para convertir el apóstrofe en espacio y hereda `_nombre_coincide` intacto. Es que ahí
conviven las dos escrituras del mismo nombre —la mayoría de los vendedores publica
`Akroma's Memorial` y alguno `Akroma S Memorial`—, y sin ese paso la segunda no calzaba
nunca. Sigue siendo igualdad exacta: el apóstrofe se normaliza en **ambos** lados.

Ambos normalizan igual antes de comparar: minúsculas, sin acentos (NFKD), apóstrofes
tipográficos unificados (`’` → `'`) y espacios colapsados.

Cuando la tienda anexa los atributos al nombre con un separador propio, el extractor los
descompone primero en campos y recién entonces compara el nombre con `_nombre_coincide`:
Jumpseller usa pipes (`Sol Ring (Borderless foil) | Inglés | NM | PIP`) y rhysticbazaar
raya y punto medio (`Sol Ring — Near Mint · Spanish`). Nunca se compara contra el título
completo.

Detalles que el filtro debe respetar:
* **Cartas dobles y split:** las tiendas las guardan como `Cara A // Cara B`. Las valida el
  nombre completo o **solo la primera cara** (la forma corta: `Agadeem's Awakening`). La
  segunda cara **no**, porque puede llamarse igual que otra carta: Secrets of Strixhaven
  trae `Emeritus of Woe // Demonic Tutor` y `Studious First-Year // Rampant Growth`, y
  buscando `Demonic Tutor` cardnexus cargaba el Emeritus a $13.990 (2026-09-22). Medido
  contra Scryfall ese día: ninguna entrada de la wishlist usa una segunda cara.
* **Solo el primer segmento en Shopify:** hay ediciones que se llaman igual que una carta
  (`Fire // Ice [Apocalypse]` no debe validar la carta `Apocalypse`).
* **Entidades HTML:** WooCommerce devuelve `Inventors&#8217; Fair` y `R&amp;D's Secret Lair`.
  Desescapar con `html.unescape()` **antes** de comparar.
* **Descartes al log:** cada rechazo se registra con `logger.debug`, para poder auditar por
  qué una carta no apareció.

Todo filtro nuevo o modificado llega con casos de prueba en `tests/`, usando **títulos reales**
copiados de la API de la tienda (aciertos y homónimos).

### Tokens y emblemas: la marca en el nombre activa su propio filtro

Un token no tiene un nombre único con el que todas las tiendas lo publiquen, así que la
igualdad exacta no le sirve tal cual. Medido el 2026-09-15: Card Kingdom y Cat Lotus
escriben `Bird Token`, `Copy Token // Otter Token`, `Human Token - Wolf Token`,
`Zombie Token (03)`, `Ral, Crackling Wit Emblem`; las Shopify `Bird Token (002) [Iconic
Masters Tokens]`, `Wolf // Bird Double-sided Token [...]`, `Emblem - Ral, Izzet Viceroy`;
magic4ever y el marketplace lo publican **pelado** (`Bird`, `Angel // Bird`), sin ninguna
palabra que diga que es un token. WooCommerce, gamequest y cartasmagicsur no venden tokens.

* **La wishlist los guarda con la marca puesta**, como los nombra Card Kingdom: `Bird Token`,
  `Elephant Token // Zombie Token`, `Ral, Crackling Wit Emblem`. `agregar_a_wishlist` la
  pone sola (`nombre_canonico_token`): se tipea `Bird` o `Elephant // Zombie`. Un emblema se
  escribe con su nombre completo, que ya la lleva.
* **Esa marca es lo que enciende el filtro de tokens** (`es_token`), y viaja en el mismo
  string que los extractores ya reciben: no hubo que cambiarles la firma. Es una convención
  segura porque **ninguna carta termina en " Token"** (medido contra Scryfall) y la única que
  termina en " Emblem" es `Leering Emblem`, que el filtro igual resuelve bien.
* `token_coincide` sigue siendo **igualdad exacta cara por cara**, jamás subcadena: `Bird
  Token` no calza con `Bird Soldier Token` ni con `Bird Maiden`. Lo que se relaja es solo la
  decoración que las tiendas ponen alrededor del nombre: la palabra "token", el
  "Double-Sided", el paréntesis (número de coleccionista, color, ilustrador) y el acabado.
  Un objetivo de una cara calza con cualquier producto que la contenga (como una cara de una
  carta doble valida la carta); uno de dos caras exige las dos, en cualquier orden, porque
  Card Kingdom escribe el mismo producto como `Elephant Token // Zombie Token`, `Zombie Token
  // Elephant Token` y `Zombie Token - Elephant Token`.
* **Un emblema exige que la tienda lo llame emblema.** Si no, `Ral, Crackling Wit Emblem`
  (US$4) calzaría con el planeswalker `Ral, Crackling Wit` (US$14). Un token, en cambio,
  acepta la publicación pelada, porque magic4ever y el marketplace no ponen la palabra nunca.
* Entra por `BaseExtractor._nombre_coincide` (delega cuando `es_token`), así que cada
  extractor hereda su propio normalizador —el marketplace, con el apóstrofe en espacio—.
  Shopify corta el título con `_CORTE_TITULO_TOKEN`, más suave que el de cartas, porque con
  los separadores de siempre `Emblem - Ral, Izzet Viceroy` quedaba en "Emblem" y `Bird (003)
  // Serra the Benevolent Emblem Double-Sided Token` perdía la segunda cara.
* **Se consulta pelado donde hace falta** (`consulta_token`): el buscador del marketplace
  devuelve **cero filas** si la consulta lleva la palabra "Token" (`Bird Token` → 0, `Bird` →
  162 con el token adentro), y en Jumpseller, que hace OR entre palabras, "token" solo agrega
  ruido. Shopify y Cat Lotus buscan con la marca, que es más específico.
* Card Kingdom mantiene un **segundo índice por cara** (`ck_token_index`, con la puerta laxa
  `menciona_token` porque ahí la marca no siempre va al final: `Zombie Token (03)`), y el
  filtro exacto lo pone `_nombre_coincide` sobre los candidatos.

## Reglas de Negocio Críticas (¡NO MODIFICAR SIN AUTORIZACIÓN!)

1. **Card Kingdom (HITL acotado al pase de Cloudflare):** Card Kingdom tiene protección
   Cloudflare extrema. `CardKingdomExtractor` **NO** hace web scraping, ni abre navegadores,
   ni consulta la web de la tienda: resuelve todas las búsquedas contra un índice en RAM
   construido desde `ck_pricelist_cache.json`. La única salida a la red permitida es la API
   pública oficial de pricelist, y solo cuando el caché supera las 12 horas
   (`HORAS_CACHE_FRESCA`).

   **El pricelist ya se descarga solo**; lo que queda manual es el *pase*. El endpoint
   responde con un **Managed Challenge** (`cf-mitigated: challenge`) a todo cliente cuya
   huella TLS no sea la de un navegador real. Está medido, y no hace falta volver a
   probarlo: 403 con httpx en HTTP/2 y en HTTP/1.1, con headers de Chrome 124 coherentes y
   sin ellos, con el `curl` del sistema, con `curl_cffi` imitando Chrome 124/120/110,
   Safari 17 y Edge, y también desde una IP de EE.UU. (o sea que **no es geografía**).
   Tampoco hay host alterno: `www`, `sealed_pricelist` y la v1 dan 403 igual.

   Lo que sí funciona es un **`cf_clearance` minteado a mano en el navegador**, guardado en
   `ck_clearance.txt` (fuera de git, es por máquina) junto al User-Agent que lo emitió:

   ```
   cf_clearance=<valor de la cookie, DevTools → Application → Cookies>
   user_agent=<navigator.userAgent exacto de ese Chrome>
   ```

   Copiarlo a mano ya no hace falta: `uv run scripts/renovar_pase.py` abre el navegador,
   cosecha el pase y escribe el archivo con la cookie, el User-Agent que la minteó y un
   `emitido_en`. Es **semiasistido** a propósito y no automático: no hay forma de saltarse
   el Managed Challenge, que es lo que esta misma regla documenta. El script es la única
   parte del repo que abre un navegador y **no** es backend de extracción, así que no lo
   alcanza la prohibición de Playwright del stack; el pipeline sigue sin navegadores.
   Tampoco está encadenado a la corrida **programada**: esa corre sola, y abrir una ventana
   ahí sería intrusivo y se colgaría si nadie mira.

   **Lo que sí hay en la app web es un botón que lo lanza** (portada y *Actualizar*), y no
   contradice lo anterior: un clic es justamente la garantía de
   que hay alguien mirando la pantalla, que era el motivo de no encadenarlo. El flujo no
   cambia —sigue abriendo Chrome y sigue siendo semiasistido—, cambia quién escribe el
   comando. Detalles que conviene no deshacer:
   * Se lanza como **subproceso** (`obtener_ejecutor_pase`, el mismo ejecutor del pipeline
     con otro comando y otro log), nunca dentro del servidor: el asistente espera hasta tres
     minutos a que Cloudflare emita la cookie, y la API **síncrona** de Playwright ni siquiera
     arranca en un hilo con un bucle de asyncio.
   * Va por un ejecutor **aparte** del de la corrida: son dos procesos que pueden convivir,
     y compartir el singleton haría que lanzar uno cancelara el seguimiento del otro.
   * Mientras renueva, lanzar una corrida responde 409: leería el pase viejo, porque el
     extractor lo lee al arrancar. El botón **"Renovar pase y actualizar todo"** encadena las
     dos cosas del lado del servidor y lanza la corrida recién cuando el pase quedó bien (ver
     *App web*).
   * Al terminar bien, aparece un atajo que corre el pipeline **acotado a Card Kingdom**
     (`--tienda`), que es el paso que sigue: bajar el pricelist y recargar el benchmark sin
     recorrer las once tiendas. Solo se muestra si el pase sirve y el caché pasó las 12 h,
     o sea cuando la corrida de verdad va a traer algo nuevo. El tablero de avance se dibuja
     con las tiendas que pidió la corrida (la API las recuerda), así que muestra solo CK.
   * Cerrar la ventana de Chrome es la salida limpia —el asistente lo detecta y se rinde sin
     tocar el archivo—; el botón de cancelar mata el proceso y puede dejar el Chrome abierto.

   **Las tres condiciones de abajo son todas necesarias, y las tres están medidas.** Se
   descubrieron una por una haciendo fallar el asistente, así que conviene no "simplificar"
   ninguna:

   * **Mintear en `api.cardkingdom.com`, no en `www`.** La cookie dice `.cardkingdom.com`,
     lo que invita a pensar que cubre toda la zona, pero no: un pase minteado en `www`
     recibe 403 en `api` **incluso desde el mismo navegador que lo emitió**. El clearance
     va por host. Se abre la raíz del host y no la URL del pricelist solo para no volcar
     65 MB en la ventana.
   * **Quedarse con la cookie de `.cardkingdom.com`.** La visita deja **dos** cookies
     llamadas `cf_clearance`, y la de `.cloudflare.com` —la plataforma del desafío— viene
     primero en la lista del navegador. Tomar la primera daba un 403 idéntico al de una
     cookie vencida, con un pase de 17 segundos de vida.
   * **Chrome de verdad (`channel="chrome"`) y sin las flags de automatización.** Con el
     Chromium que trae Playwright el desafío de `api` **no pasa nunca**: queda en 403 por
     más que se espere. Con el Chrome instalado, `--disable-blink-features=
     AutomationControlled` e `ignore_default_args=["--enable-automation"]`
     (o sea `navigator.webdriver = false`), se resuelve solo en segundos.

   Lo que **no** era problema, contra lo que se sospechó: la huella TLS. Un pase minteado
   en Chrome 151 lo acepta `curl_cffi` con su perfil `chrome` sin ajustes, lo que confirma
   la nota de más arriba sobre que las versiones no necesitan coincidir.
   Antes de escribir el archivo, el asistente **recarga el host y exige un 200**: una cookie
   que existe no es un pase que funcione, y cambiar un pase vencido por otro que nunca
   sirvió es peor que no tocar nada.

   Cloudflare ata el pase a la terna **IP + User-Agent + huella TLS**, y por eso la descarga
   va con `curl_cffi` (`PERFIL_TLS`) y no con httpx. La huella **no** necesita coincidir
   exactamente con la versión del navegador: un pase de Chrome 152 se aceptó con la huella de
   Chrome 150. Ojo con las **comillas**: `navigator.userAgent` en la consola imprime el string
   entrecomillado, y copiado tal cual el pase da un 403 idéntico al de una cookie vencida
   (`leer_pase` las saca, y hay una prueba que lo fija). Si cambia tu IP, el pase muere aunque
   no haya expirado.

   Las 12 horas **no son un vencimiento**: si la descarga falla —sin pase, con el pase vencido
   o por un error de red— se sigue usando el caché viejo con un WARNING que dice su antigüedad.
   Descartar un pricelist perfectamente utilizable por haber pasado las 12 h dejaba el día
   entero sin benchmark, que es justo lo que la regla quiere evitar. Los precios de referencia
   no se mueven en horas. El caché se escribe de forma **atómica** (`.parcial` + `os.replace`):
   son ~65 MB y escribir sobre el archivo definitivo dejaba un JSON truncado si la corrida se
   cortaba, perdiendo además el caché anterior, que servía.

   **Cada corrida guarda de cuándo es el pricelist con el que midió** (`dim_ejecucion.
   benchmark_fecha`, el `meta.created_at` del archivo, solo el día porque la hora viene sin
   zona). Hacía falta porque `fecha_extraccion` de las filas de CK dice cuándo corrió el
   pipeline, no de cuándo son los precios: el 2026-09-15 el dashboard mostraba a
   cardkingdom.com como recién actualizado con un pricelist del 2026-08-30, tras dos
   semanas de 403 silenciosos (cada corrida lo anotaba como WARNING en el log y nada más).
   La analítica lo expone como `Benchmark_Fecha`; en la frescura de la app web la fila de
   Card Kingdom usa esa fecha y no la de la corrida, con aviso si pasa de
   `DIAS_BENCHMARK_VIEJO` (3). *Actualizar* muestra además la fecha del pricelist en
   caché (`fecha_pricelist_cache`, que lee solo la cabecera del archivo) y la edad del pase:
   `leer_pase` ahora devuelve `emitido_en`, y un pase de más de `HORAS_VIDA_PASE` (14 h,
   medidas) se anuncia como vencido antes de lanzar la corrida, en vez de prometer que "el
   extractor lo bajará solo". El backfill de la migración salió de `tracker.log`: descargas
   el 2026-08-29 22:50 y el 2026-08-30 15:55, y 403 en todo lo posterior.

   Si aun así el índice queda vacío, `extraer_precios_batch` levanta `BenchmarkNoDisponible`
   y el pipeline **aborta con código de salida distinto de cero**, igual que ante una
   configuración incompleta: nunca se escribe un día entero sin benchmark (todas las cartas
   quedarían en "⚪ Sin Ref." con el run marcado como exitoso).

   **MTGJSON no sirve como reemplazo, y está medido.** Su `AllPricesToday.json` trae precios de
   Card Kingdom para ~97.500 impresiones, a diario, sin Cloudflare, pero **solo un precio por
   acabado**: no tiene `nm_price`/`ex_price`, ni stock, ni URL. El LP tampoco se puede
   reconstruir: el ratio EX/NM es 0,80 en el 95% de los casos, pero el 5% restante **no son
   cartas baratas sino caras** (mediana US$30, p99 US$950, hasta US$8.100). Estimar
   `EX = 0,8 × NM` subestimaría el benchmark hasta en US$810 justo en las cartas más valiosas,
   reintroduciendo el sesgo "parece oportunidad por estar gastada" que la Regla #4 eliminó.

   El pricelist trae, por impresión, `is_foil` y `condition_values` con precio y cantidad de
   cada condición. Se cargan **dos filas por impresión**: NM (`nm_price`, con `price_retail`
   de respaldo) y LP (`ex_price`), porque EX es el equivalente de LP en la escala del proyecto.
   VG y G no se cargan: el pipeline no acepta MP ni peor y serían filas muertas.

2. **Asincronía de datos entre tiendas:** las tiendas no se actualizan al mismo tiempo.
   Las consultas analíticas deben buscar la última `ejecucion_id` **de cada tienda por
   separado** (`GROUP BY tienda_id`), nunca una ejecución global.
   Un run **degradado** ya no se convierte en "lo vigente": `fact_corrida_tienda` guarda la
   cobertura de cada tienda en cada corrida (`cartas_buscadas` / `cartas_con_oferta`) y la
   consulta descarta la corrida cuya cobertura cayó por debajo de `UMBRAL_COBERTURA` (la mitad)
   de la **mediana de las `VENTANA_COBERTURA` (10) corridas anteriores** de esa misma tienda,
   quedándose con el último snapshot sano. Se compara contra su propia historia y no contra las
   demás porque una tienda chica tiene cobertura baja de forma legítima; lo que delata un
   bloqueo es que se derrumbe respecto de sí misma. Las corridas sin cobertura registrada (las
   anteriores a esa tabla) no se pueden juzgar y entran, y también la primera de cada tienda.

   **La vara era el récord histórico de la tienda, y se cambió el 2026-11-02** (autorizado por
   el usuario). Usar la razón y no la cantidad cubría que la wishlist creciera, pero no que
   cambiara de **contenido**: el 2026-10-31 una corrida con tres mazos de staples encendidos
   (Urtet, Too Fast Too Scaly, Lightning: Sol Ring, shocklands, fetchlands, que toda tienda
   tiene) dejó récords de 50/87 en cartaslafortaleza y 56/87 en gamequest. Apagados esos mazos,
   su cobertura de siempre (10/73, 20/73) quedó bajo la mitad del récord para siempre: el
   carrito siguió con sus precios del 31-10 (1 carta activa cada una en vez de 10 y 20) y la
   alerta las daba por caídas con las páginas funcionando. Sobre el historial completo, la
   mediana marca las mismas caídas reales (cardnexus 2026-08-30, marketplace 2026-09-18 a 25,
   lacripta 2026-10-22) y ninguna de las falsas (5 en cartaslafortaleza, 6 en gamequest, 6 en
   oasisgames con el récord). Dos detalles:
   * **Cero cartas en una tienda que alguna vez trajo algo es degradada siempre.** Sin eso, una
     caída de más de media ventana (el marketplace estuvo una semana en cero) deja la mediana
     en cero y pasa por normal.
   * **La regla vive dos veces y tiene que coincidir**: en SQL (`CorridasDegradadas`, que decide
     el snapshot) y en pandas (`marcar_degradadas` en `salud.py`, que decide el diagnóstico de
     *Evolución* y de las alertas). Medido sobre la base real: las dos marcan las mismas 14
     corridas. La referencia se calcula sobre la historia completa antes de recortar el
     período, como en la consulta.

   **La misma tabla sirve para ver venir el problema**, no solo para descartarlo después:
   `src/analytics/salud.py` diagnostica cada tienda por su cobertura en el tiempo (`caída` si
   la última corrida quedó bajo el corte, `en baja` si cayó más de `UMBRAL_EN_BAJA` = 15% de
   punta a punta del período, `sana`), y *Evolución* lo muestra con `Margen`
   (cobertura actual / referencia: la distancia al corte). Dos decisiones medidas:
   * **La tendencia se mide por día y contra el inicio del período**, no corrida contra
     corrida: las corridas se apiñan (tres el 2026-09-15) y una baja de semanas es gradual.
     Medido sobre 30 días: oasisgames -28%, gamequest -27%, magic4ever -25%, y ninguna
     pasaba del -10% contra la ventana contigua.
   * **El corte ya no castiga una baja lenta**: la mediana de las últimas corridas la sigue,
     así que una baja gradual y legítima (menos stock) no termina cruzándolo, como pasaba
     contra el récord. Verla es trabajo de `en baja`. El costado opuesto: una tienda que se
     degrada de a poco, sin derrumbarse, nunca se descarta. Mover `UMBRAL_COBERTURA` o
     `VENTANA_COBERTURA` sigue siendo decisión del usuario.
   * **`en baja` también se confunde con un cambio de wishlist**: compara el inicio del período
     con el final, y si en medio se apagaron mazos de cartas comunes la cobertura cae sin
     que la tienda haya cambiado (reino-eldrazi el 2026-11-02). Es un aviso chico al pie de la
     alerta y no descarta nada, así que no se tocó.

3. **Tasa de cambio (SCD por fecha de vigencia):** la tasa CLP/USD vive en la tabla
   `dim_tasa_cambio` y se consulta **únicamente** con `src.db.obtener_tasa_vigente()`, que
   devuelve la fila más reciente con `fecha_vigencia <= fecha` (por defecto, hoy en UTC).
   No hay constante de tasa en el código: `src/config.py` solo conserva
   `TASA_USD_CLP_SEMILLA` para sembrar una base nueva, y nadie la importa en runtime.
   Registrar una tasa nueva es **insertar una fila**, jamás editar la anterior: el histórico
   de `fact_precios` guarda el precio de Card Kingdom **ya convertido a CLP** con la tasa que
   regía al extraer, así que corregir una fila vieja no recalcula nada — solo destruye la
   trazabilidad de con qué tasa se convirtió cada corrida.
   Si no hay tasa aplicable, `obtener_tasa_vigente` levanta `TasaCambioNoDisponible` y el
   pipeline aborta: nunca se cae a un valor por defecto (mismo criterio que la Regla #1).
   Desde `dim_ejecucion`, **cada corrida guarda la tasa con la que convirtió** (`tasa_usd_clp`),
   así que una corrida vieja ya se puede volver a interpretar con su propia vara.
   *Pendiente conocido:* la app web y el reporte siguen comparando el snapshot actual contra
   la tasa de **hoy**; el dato ya está en la base, falta que las vistas lo usen.

4. **Umbrales del Dólar Efectivo:** viven en `src/analytics/dolar_efectivo.py`
   (`UMBRAL_CONVENIENTE`, `UMBRAL_MERCADO`) y son la fuente única para la app web y los reportes.
   Ninguna vista recalcula el indicador por su cuenta.

   **La oferta ganadora de cada carta no es solo la más barata: hay una preferencia de
   compra.** `ORDEN_PREFERENCIA` la declara —EN/NM, EN/LP, ES/NM, ES/LP— y sale de cómo
   compra el usuario, no de una regla de mercado: el idioma pesa **más** que el estado, así
   que una inglesa LP se prefiere a una española NM. `elegir_mejor_oferta()` toma, entre las
   ofertas que caben en un `TOLERANCIA_PREFERENCIA` (15%) sobre el precio mínimo de esa
   carta, la mejor del orden; a igual posición vuelve a mandar el precio.
   * **El 15% está medido**, no elegido a ojo. Sobre el snapshot del 2026-08-30, aplicar la
     preferencia sin tope cambiaba 11 de 76 cartas por $12.125 CLP, pero el reparto es muy
     desparejo: cinco de esas once costaban menos de $200 (`Nature's Lore`: +$20, o sea
     regalado) y tres costaban entre $1.840 y $5.092 (`Tribute to the World Tree`: +32% por
     pasar de ES/NM a EN/NM). Con 15% quedan 7 cambios por $2.615: se compran los baratos y
     se descartan los tres caros.
   * **El acabado no entra al ranking a propósito.** Foil y Normal compiten solo por precio.
     Hay foils poco comunes que sí valdrían una preferencia, pero son un puñado de casos y
     distinguirlos pediría separar "foil normal" de "foil especial", dato que ninguna tienda
     publica de forma parseable.
   * La columna **`Preferencia`** declara cuál criterio ganó: `preferida` o `más barata`.
     Sin eso, ver una copia en español arriba del ranking parece un error del filtro.
   * Es **configuración y no historial**, como la tasa y las comisiones: el slider de la
     barra lateral la mueve en vivo y re-evalúa también las corridas ya cargadas. Por eso la
     preferencia vive en la analítica y **no** se aplica como filtro en la carga: descartar
     ofertas al escribirlas impediría cambiar de opinión sin volver a extraer.
   * Con `tolerancia = 0` se recupera el comportamiento anterior, salvo que un empate exacto
     ahora lo rompe la preferencia en vez del orden de las filas.

   **No toda oferta puede ganar.** Dos cosas dejan una fuera del ranking sin sacarla
   del detalle, y las dos son configuración (re-evalúan también las corridas ya cargadas):

   * **No es esa impresión.** El nombre de un token no lo identifica: `Plant Token` son el
     0/1 de Zendikar, el 0/2 de Ixalan y el 1/1 de Karlov Manor, y el filtro de nombres —que
     es correcto— acepta a los tres. Como gana el más barato, el tablero recomendaba comprar
     el que no era: medido el 2026-09-17, ganaba un `TBFZ` a $300 cuando el que servía (el
     0/2 de `Dowsing Dagger`) estaba a $500 en oasisgames. `dim_token_impresion` declara
     cuáles sirven (ver *Identidad de un token*).
   * **La rechazaste a mano** (`dim_oferta_excluida`), que es la salida para lo que ninguna
     regla cubre: un título mal parseado, un vendedor que publica cualquier cosa. Se rechaza
     desde *Análisis de Mercado* → *Ofertas de…*, y se deshace en *Administración*.

   `marcar_elegibilidad()` las marca con `Elegible` y `Motivo_Descarte`; `elegir_mejor_oferta`
   y el benchmark solo miran las elegibles. Decisiones que conviene no deshacer:
   * **Se marcan, no se borran.** La oferta sigue en el detalle con su motivo al lado: una
     que desaparece sin explicación parece un filtro roto.
   * **La no elegible tampoco entra al presupuesto** de la tolerancia de preferencia. Si
     entrara, el mínimo de la carta sería el precio de otra carta y la tolerancia se
     calcularía sobre él.
   * **El benchmark se filtra igual.** El Plant más barato de Card Kingdom también puede ser
     otro Plant, y comparar contra él inventa un Dólar Efectivo de una carta que no se compra
     (medido: `Otter Token` pasó de DE $5.046 a $1.865 al emparejar la impresión).
   * **Una carta sin ninguna oferta elegible desaparece del ranking**, no se queda con "la
     más barata de lo que hay". El optimizador también lo contempla: sin candidatas devuelve
     la asignación vacía en vez de reventar con un vector de costos vacío.
   * Un token **sin impresiones declaradas** compite por precio, como siempre: la tabla es
     una restricción que se agrega token por token, no un requisito.

   **El benchmark es de la misma impresión que la carta local**: se compara contra el precio
   más barato de Card Kingdom con el mismo `Acabado` y el mismo `Estado`. Tomar la impresión
   más barata de la carta, cualquiera fuera, metía un sesgo con dirección conocida: una copia
   LP vale menos que el NM contra el que se la medía, así que aparecía como oportunidad **por
   estar gastada** (medido: +25% de Dólar Efectivo al corregirlo, en 13 de 125 cartas),
   mientras que una foil comparada contra un no-foil barato quedaba castigada (un caso llegó
   a marcar 27.609).

   Lo que **no** se puede emparejar es el idioma: el pricelist de Card Kingdom es solo en
   inglés. Ahí se conserva la comparación cruzada —perder la referencia deja la carta en
   "⚪ Sin Ref." y fuera del ranking, que es peor— y la columna **`Comparabilidad`** lo
   declara: `exacta`, `idioma distinto`, `sin impresión equivalente` o las dos salvedades
   juntas. La edición tampoco se empareja todavía (deuda conocida).

   **La serie histórica no agrega un criterio de decisión: los umbrales son estáticos por
   definición.** `src/analytics/historico.py` responde "¿y comparado con lo que ha costado?",
   que es contexto y no otro semáforo: una carta bajo el umbral **y** en el mínimo del mes es
   una compra distinta de una que está bajo el umbral porque siempre lo estuvo. Decisiones
   que conviene no deshacer:
   * **Cada punto es un snapshot "as-of" por día** (`snapshots_por_dia`): para cada día con
     corridas, cada tienda aporta su última corrida sana hasta ese día, exactamente como lo
     veía el ranking. No es "una corrida = un punto" porque una corrida acotada (`--tienda`,
     selector) trae una sola tienda, y tomarla como snapshot haría que el "mejor local" de ese
     día fuera el de la única tienda consultada.
   * **El día sale del `ejecucion_id`** (UTC por construcción), convertido a día local, y no
     de `inicio_utc`: en las corridas `historica` esa marca se backfilleó desde los hechos y
     no coincide con el id.
   * **La consulta es la misma que la del snapshot vigente** (`_construir_query_precios`, con
     `solo_vigentes=False`): comparten qué corrida es usable —estado y cobertura— porque una
     corrida que no representa a la tienda hoy tampoco la representaba ese día.
   * **Sobre cada snapshot corre `calcular_benchmark_dolar_efectivo` con los mismos supuestos
     de la portada** (canasta, tolerancia): la curva termina exactamente en el número que
     muestra el carrito, y mover un supuesto mueve también la historia, como toda
     configuración. Por eso *Evolución* manda a la API los mismos parámetros que *Comprar*.
   * `resumen_historico` marca `Vigente` (tiene oferta en el último snapshot): una carta
     retirada de la wishlist conserva su historia, pero su "precio actual" es el de la última
     vez que se vio y las vistas la separan. El carrito toma de ahí la columna
     `Vs_Minimo_Pct` ("vs. mín. 30d").
   * `movimientos` compara los **dos últimos snapshots** por carta (baja / alza / nueva / sin
     oferta, con `UMBRAL_MOVIMIENTO` = 10%) y ordena las bajas primero: son las que hay que
     mirar antes de que se agoten. Es la base de las alertas.
   * Costo medido sobre la base real (35 corridas, 66.700 filas en 30 días): ~1,7 s la
     consulta y ~0,3 s la serie; la API cachea ambas hasta que la base cambie
     (`src/api/cache.py`, ver *App web*).

5. **Imágenes:** las imágenes de las cartas se obtienen desde la API pública de Scryfall. En la
   app web las resuelve el **servidor** (`/api/imagen`, que redirige al CDN `cards.scryfall.io`):
   los tokens y la impresión exacta necesitan una búsqueda, y la API de Scryfall pide no pasar de
   ~10 pedidos/s, que una tabla de 150 cartas pidiendo desde el navegador superaría. Van en fila
   con `PAUSA_ENTRE_PEDIDOS` (0,1 s) y quedan en `cache_imagenes.json` 30 días; una respuesta de
   respaldo por falla de red no se guarda.

6. **Escrituras desde la app web:** *Ajustes* (y el «No es esta» del detalle de una carta, los
   veredictos de *Buscar carta*) escriben **solo** a través de los helpers de `src/db/`
   (`agregar_a_wishlist`, `aplicar_cambios_*`, `registrar_tasa`...), nunca con SQL suelto ni
   tocando el ORM directo. Cada operación abre y cierra su propia sesión: es una escritura
   puntual disparada por un clic, no una unidad de trabajo larga. Después de escribir, la API
   invalida su caché (`cache.invalidar()`); la vigía de `data_version` también lo notaría.
   El **formato de las líneas de avance es contrato**: son la única fuente del tablero,
   porque el pipeline corre en otro proceso y lo único compartido es su salida de texto.
   `src/progreso.py` parsea `[tienda] Buscando (i/N)`, `[tienda] Encontradas N ofertas` y
   `[tienda] Tienda terminada: ...`. Cambiar esos textos no rompe nada de forma visible: el
   tablero simplemente muestra ceros. Hay pruebas que fijan el formato con líneas copiadas
   del log real.
   Las emiten tres helpers de `BaseExtractor` (`_log_buscando`, `_log_encontradas`,
   `_log_tienda_terminada`), y el nombre de la tienda sale de `_nombre_tablero()`, que tiene
   que coincidir con `dim_tiendas.nombre`: el tablero dibuja las tarjetas desde ahí, así
   que un nombre distinto crea una segunda tarjeta y deja la original en cero.
   **Un extractor que no pase por `_procesar_tienda` igual tiene que emitirlas.** Es el caso
   de Card Kingdom, que resuelve contra el índice en RAM: como no las emitía, su tarjeta se
   quedaba en "Conectando…" toda la corrida aunque la extracción terminara en un segundo.
   El formato estaba bien; lo que faltaba era el productor, y por eso las pruebas de
   regresión van del helper al tablero y no solo sobre el texto.
   La corrida del pipeline se lanza como **subproceso** (`src/runner.py`), nunca como hilo
   dentro del servidor: tarda minutos y choca con el `asyncio.run()` propio del pipeline. El
   disparo es exclusivo —`PipelineEnCurso` si ya hay una corrida— porque dos pipelines
   simultáneos escribirían dos snapshots del mismo día y se pelearían el lock de escritura de
   SQLite. El ejecutor es un singleton de módulo, que las pruebas reinician con
   `reiniciar_ejecutor()`. Al terminar no hace falta avisarle a nadie: los precios los escribió
   otro proceso y la vigía de `data_version` lo nota sola.
   El **asistente del pase de Card Kingdom** es el segundo subproceso que la interfaz lanza,
   por el mismo camino y con su propio ejecutor y su propio log (Reglas #1). Lo único que
   escribe es `ck_clearance.txt`, que la API lee del disco en cada consulta del estado.
   El campo *Mazo* del alta sugiere los mazos que ya están en la tabla y deja crear uno nuevo
   (un `datalist`), no es texto libre a ciegas: escribirlo a mano hacía convivir "Zhulodok, Void
   Gorger" y "Zhulodok Void Gorger" como dos grupos.

7. **Costo real de compra (comisión + entrega):** el precio publicado no es lo que sale la
   carta. `dim_tiendas.comision_pct` guarda lo que la tienda cobra **sobre el precio**, y
   `dim_tienda_entrega` guarda **cómo llega la carta**: una fila por modalidad
   (`envio_domicilio`, `retiro_tienda`, `punto_despacho`) con su `costo`, `gratis_desde`,
   `plazo_dias` y `comuna`. `calcular_precio_total()` arma con eso el **`Precio_Total_CLP`**,
   que es la base del Dólar Efectivo y del ranking. Comparar por el precio de la etiqueta hacía
   ganar sistemáticamente a la tienda con el despacho más caro.

   * **La entrega es una tabla y no un par de columnas** porque una tienda ofrece varias formas
     a la vez ("retiro gratis en Providencia" *y* "despacho $3.500, gratis sobre $50.000"), y
     eso con dos booleanos no se puede escribir.
   * **`preferida` decide con cuál se compara la tienda**; a falta de una marcada, gana la más
     barata. Es la respuesta a "para esta tienda, ¿retiro o envío?". Solo puede haber una por
     tienda, y esa invariante la sostienen los helpers de `src/db/entregas.py`, no la base:
     SQLite no tiene índices únicos parciales portables.
   * El viejo `retiro_en_tienda` era **informativo** —no descontaba nada—, así que una tienda
     con retiro gratis a la vuelta perdía contra una que despacha por $4.000. Ahora el retiro
     preferido entra al ranking con su costo real, que suele ser cero.
   * Una tienda **sin ninguna modalidad declarada** se compara como si la entrega fuera gratis
     y queda favorecida sin que nadie lo haya decidido: `tiendas_sin_entrega()` las lista y la
     app web lo avisa en *Ajustes → Tiendas y entregas*.

   * **El descuento es el espejo de la comisión.** `dim_tiendas.descuento_pct` guarda una
     promoción puntual de la tienda (oasisgames al 15% por código, desde el 2026-09-15) y
     `descuento_nota` cómo se obtiene (el código). Se resta **primero** y la comisión va
     sobre lo rebajado, que es lo que cobra la tienda; el envío gratis se mide con el precio
     ya rebajado. Se edita en la grilla de tiendas de Administración, con el mismo rango
     0–100 que la comisión, y el análisis avisa mientras esté vigente porque el precio de la
     etiqueta no lo muestra y el código hay que ingresarlo al comprar. **Hay que volver a
     ponerlo en cero cuando la promoción termina**: como toda condición, re-evalúa también
     las corridas ya cargadas.
   * **La entrega se prorratea; la comisión no.** La entrega se cobra una vez por *pedido*,
     así que su peso por carta depende de cuántas se compren juntas: se divide por
     `CANASTA_CARTAS` (6 por defecto, ajustable en los *Supuestos* de la portada). La
     comisión es un porcentaje sobre el precio y se aplica derecho. Con `canasta=1` se ve
     el peor caso, comprar la carta sola.
   * **A Card Kingdom no se le aplican costos.** Es el benchmark del valor de mercado de la
     carta, no una compra que se vaya a hacer: sumarle despacho subiría el denominador y
     bajaría el Dólar Efectivo de todas las cartas a la vez, moviendo el indicador entero.
   * **El carrito no usa el prorrateo.** `resumen_carrito()` totaliza pedidos reales, donde
     la entrega se paga una sola vez por pedido y su umbral de gratis se mide contra el
     subtotal efectivo. Son dos preguntas distintas: comparar cartas sueltas entre tiendas
     (prorrateo) y saber cuánto se va a pagar (pedido).
   * **El optimizador de pedido responde una tercera pregunta**: dado el conjunto de cartas,
     *en qué pedidos compro qué* para pagar lo menos posible. El ranking elige carta por carta
     y deja plata en la mesa: a veces conviene pagar un poco más por una carta en otro pedido
     si con eso ese pedido alcanza su envío gratis o se evita abrir uno nuevo.
     `src/analytics/optimizador.py` lo resuelve **exacto** con `scipy.optimize.milp` (HiGHS):
     una binaria por (carta, pedido) candidato, una por pedido abierto y una por pedido que
     alcanza su umbral. Medido el 2026-09-15 sobre 82 cartas y 17 pedidos: 0,26 s, ahorra
     $32.889 (2,8%) contra el carrito carta por carta moviendo 29 cartas, casi todas cartas
     sueltas que se juntan en un mismo vendedor del marketplace para pagar su despacho una vez.
     Decisiones: entra el **precio efectivo** (descuento y comisión) y la entrega una vez por
     pedido, como en `resumen_carrito`; la **preferencia de compra decide dentro de cada
     pedido** (el candidato de una carta en un pedido es su mejor oferta ahí, con la tolerancia
     de siempre) y el total decide entre pedidos; `max_pedidos` acota cuántos se abren, que es
     el precio de la comodidad (con tope 12: +$6.269; con 8: +$66.132), y un tope infactible
     devuelve la asignación vacía en vez de inventar una. No reemplaza al ranking: el Dólar
     Efectivo sigue midiendo cartas sueltas; el optimizador arma la compra.
   * **La unidad de costo es el PEDIDO, no la tienda, y en el marketplace no son lo mismo.**
     Cada vendedor de marketplace.scry.cl es un pedido suyo: su despacho, su umbral de envío
     gratis y su coordinación. Agrupar por dominio le regalaba una ventaja que ninguna tienda
     real tiene — medido el 2026-08-30, 54 de las 76 cartas ganadoras salían de ahí,
     repartidas entre **27 vendedores** (16 de ellos vendían una sola carta), y el carrito
     las mostraba como un pedido con un despacho. Es el mismo sesgo que el viejo
     `retiro_en_tienda`, multiplicado por 27. Ahora `resumen_carrito()` agrupa por
     `unidad_de_pedido()` y el carrito pasó de 10 filas a 36, que es la verdad.
   * **`CANASTA_MARKETPLACE` (1) es distinta de `CANASTA_CARTAS` (6).** Al comparar cartas
     sueltas, a un vendedor del marketplace no se le puede repartir el despacho entre seis
     cartas: no tiene catálogo, tiene las que tiene. La mediana medida de cartas por vendedor
     es 1 y el promedio 2, así que el 1 es a la vez el peor caso y el más común.
   * El dato ya está cargado: el marketplace declara $4.000 de despacho, aplicado **por
     vendedor**. Es el peor caso a propósito y no el costo esperado, y se afina **vendedor por
     vendedor** en `dim_vendedor_entrega` (`src/db/vendedores.py`, grilla *Vendedores del
     marketplace* en Administración): un vendedor con fila reemplaza la condición de la tienda
     (`aplicar_entrega_vendedores`, aplicado en el snapshot vigente y en el histórico, porque
     es configuración y no historial); uno sin fila sigue con el peor caso. El vendedor es el
     slug de la URL, como lo recupera `vendedor_de_url`; no hay columna nueva en `fact_precios`.
   * **El snapshot vigente conserva una fila por vendedor en el marketplace.** `OfertaMasBarata`
     se queda con la oferta más barata por impresión y tienda, y en el marketplace eso dejaba
     un solo vendedor por impresión: los demás quedaban invisibles para el optimizador y para
     sus condiciones propias. Por eso la partición agrega la URL solo para el marketplace
     (2.511 → 2.702 filas, 75 vendedores el 2026-09-15). El ranking no cambia: sigue tomando el
     mínimo. Lo que sí sigue colapsado es el grano de `fact_precios`: dos vendedores al **mismo
     precio** de la misma impresión son una fila (el precio está en la clave, la URL no), así
     que sobrevive la URL de uno solo.
   * Igual que la tasa de cambio, son **configuración y no historial**: editarlas re-evalúa
     también las corridas ya cargadas. Por eso la API invalida su caché al guardarlas.
   * Los rangos se validan antes de persistir —`CONDICIONES_EDITABLES` en `src/db/tiendas.py`
     para la comisión y el descuento, `ENTREGA_EDITABLE` en `src/db/entregas.py` para la entrega—: una
     comisión de 500 o un costo negativo no fallan solos, se propagan callados al ranking de
     toda la tienda.
   * Las columnas del snapshot se llaman `Costo_Entrega` / `Entrega_Gratis_Desde` /
     `Modalidad_Entrega`, no `Costo_Envio`: con el retiro como modalidad de primera clase,
     "envío" era falso la mitad de las veces.

8. **Toda corrida se registra en `dim_ejecucion`, y `fact_precios` no puede escribir sin ella.**
   `ejecucion_id` dejó de ser un string suelto: es clave foránea contra `dim_ejecucion`, y las
   claves foráneas ahora **se aplican de verdad** (ver más abajo). El pipeline abre la corrida
   después de resolver la configuración —sin tasa no hay corrida que registrar— y antes de
   salir a la red, porque la fila tiene que existir y estar comprometida antes de la carga.

   * Estados: `en_curso` (abierta; una corrida que muere de un corte se queda así, que es
     exactamente lo que pasó), `ok`, `parcial`, `fallida` y `historica` (las anteriores a la
     tabla, backfilleadas con la tasa en NULL porque **no se sabe** con cuál corrieron).
   * `parcial` es una señal gruesa a propósito: se marca cuando alguna tienda pedida no
     devolvió una sola fila, sin distinguir un bloqueo de un stock real en cero. Sirve como
     etiqueta de la corrida completa; **quien decide qué se muestra es la cobertura por
     tienda** de `fact_corrida_tienda` (Reglas #2), porque el daño es por tienda: una corrida
     parcial igual trae datos buenos de las tiendas que sí respondieron.
   * Las corridas `fallida` y `en_curso` nunca son el snapshot vigente de nadie: lo que
     alcanzó a escribir una corrida que reventó no representa a la tienda.
   * `modo` distingue una corrida completa de una acotada (`--tienda`, selección de *Actualizar*),
     porque si no una selección de dos tiendas parece una corrida a la que le faltaron diez.
   * **El disparo es exclusivo entre procesos, y el cerrojo es esta tabla.** `PipelineEnCurso`
     del runner solo ve las corridas lanzadas desde ese servidor; la corrida programada o una
     segunda consola no lo conocen. Por eso `ejecutar_pipeline` consulta `corrida_en_curso()`
     antes de abrir la suya: si hay una `en_curso` de menos de `HORAS_CORRIDA_VIVA` (2 h; una
     corrida completa tarda ~32 min, medido sobre las ocho últimas) aborta con `CorridaEnCurso`
     y código de salida distinto de cero. Una `en_curso` más vieja es el rastro de una corrida
     muerta y no bloquea. `--forzar` lo salta para cuando se sabe que murió hace poco.

9. **La corrida diaria es una tarea del Programador de tareas de Windows, no un proceso
   residente.** `scripts/programar_corrida.py` la registra por PowerShell
   (`src/programacion.py`) con `-StartWhenAvailable` (si el equipo dormía a esa hora, corre al
   despertar en vez de perderse hasta mañana), `-WakeToRun`, `-MultipleInstances IgnoreNew` y
   un tope de `LIMITE_HORAS` (3). La tarea llama `programar_corrida.py --ejecutar`, que fija la
   raíz como directorio de trabajo, manda la salida a `ultima_corrida_programada.log` (se
   sobrescribe; el histórico es `tracker.log`) y devuelve el código del pipeline tal cual, así
   que un abort (sin tasa, otra corrida viva, sin benchmark) queda como fallo en la tarea.
   Usa `sys.executable` y no `uv run`, como el runner: la tarea corre sin el PATH de la consola.
   El estado de la tarea se muestra en *Actualizar* (`estado_tarea`, cacheado 5 min).
   **La tarea no renueva el pase de Card Kingdom**: eso abre un navegador y es semiasistido
   (Reglas #1); la corrida programada sigue con el caché y lo anota como WARNING. El botón
   de la app web sí lo renueva, porque ahí hay alguien mirando la pantalla.
   Detalle de PowerShell que costó encontrar: el script de estado termina con `exit 0` porque,
   si la tarea no existe, el último comando es el `Get-ScheduledTask` fallido y PowerShell
   devuelve 1 aunque `-ErrorAction SilentlyContinue` se haya tragado el error.

10. **Al cerrar, la corrida avisa por Telegram** (`src/alertas.py`), y el mensaje tiene dos
    mitades: **cómo está el mercado hoy** y **qué cambió** contra el snapshot anterior.
    * **La foto de hoy (`EstadoMercado`) va siempre**, y no es decorativa: sin ella el mensaje
      era *solo* el diff contra ayer, así que un día quieto —o la segunda y la tercera corrida
      del mismo día, que vuelven a comparar contra el mismo ayer— llegaba como una cabecera y
      dos líneas de tiendas. Trae cuántas de las cartas **activas de la wishlist** tienen
      oferta (el total sale de `dim_wishlist`, no de la serie: las que no aparecieron en
      ninguna tienda no dejan fila y son justo las que hay que contar), el semáforo, el
      **lote completo** con su diferencia contra ayer y el **Top `MAXIMO_MEJORES`** por Dólar
      Efectivo.
    * **El top se ordena por Dólar Efectivo, no por precio**, y cada fila dice dónde está
      respecto de su propia historia (`resumen_historico`): `sin cambios en N días` cuando el
      precio nunca se movió, `mínimo en N días` cuando hoy es su piso, o `+X% sobre su
      mínimo`. La distinción importa: "mínimo de 16 días" en un precio que jamás cambió no
      informa nada.
    * **Lo que cambió**: cartas que **cruzaron** a 🟢 hoy y ayer no lo eran (con el Dólar
      Efectivo anterior), **bajas** de costo real sobre `UMBRAL_MOVIMIENTO` que siguen caras,
      cartas que **vuelven a tener oferta** y cartas que **se quedaron sin ella** (se agotaron:
      si estaban en la lista de compra hay que buscarlas en otra parte), tiendas
      **caídas / en baja** (`salud.py`) y el **benchmark viejo** de Card Kingdom
      (`DIAS_BENCHMARK_VIEJO`, en `dolar_efectivo.py` como fuente única para la app web y
      alertas) con la orden de renovar el pase.
    * Compara los **dos últimos snapshots diarios** de `serie_mejor_oferta` con los parámetros
      por defecto (canasta, tolerancia): es el ranking sin sliders movidos. Una segunda corrida
      el mismo día compara contra **ayer**, no contra la corrida de la mañana, así que puede
      repetir avisos; es el precio de que la serie sea diaria. **El mensaje lo dice** en vez de
      dejar que parezca un aviso nuevo: `ejecucion_anterior()` da la corrida previa y, si es
      del mismo día local, se anuncia. Lo mismo con una corrida **acotada** (`modo`), donde las
      tiendas que no se consultaron conservan su snapshot y por definición no aportan cambios.
    * La cabecera dice además con qué **tasa** midió la corrida y de cuándo es el **benchmark**:
      sin eso, dos mensajes de días distintos no se pueden comparar entre sí.
    * Una baja que además cruzó a 🟢 va solo en oportunidades; no se lista dos veces.
    * Las **etiquetas del semáforo** (`EVAL_CONVENIENTE` y compañía, `EVALUACIONES` para el
      orden) viven en `dolar_efectivo.py`. Estaban escritas a mano ahí y copiadas en las
      alertas, que comparan contra "🟢 Conveniente" para saber qué cruzó: dos textos que tenían
      que coincidir sin que nada lo garantizara.
    * El envío es **una petición síncrona con `httpx.Client`** al final de la corrida: no es
      extracción y no aplica la regla de asincronía. Se prueba con `httpx.MockTransport`.
    * Sin `telegram.env` no manda nada y lo anota como INFO: correr sin Telegram es normal. Un
      fallo del envío se registra como ERROR y **no** marca la corrida como fallida, igual que
      el reporte. El pipeline solo lo intenta cuando `generar_reporte_final` es True, así que
      las pruebas del pipeline no llegan ahí.
    * El mensaje es HTML de Telegram (`html.escape` en nombres y URLs), con tope de
      `MAXIMO_POR_SECCION` (8) filas por sección y `LARGO_MAXIMO` (3.900) caracteres, porque
      Telegram corta en 4.096. **El recorte es por líneas enteras**: cortar por caracteres
      partía una etiqueta `<a>` al medio y Telegram rechazaba el mensaje completo con 400, o
      sea que el aviso se perdía entero justo los días con más para contar.
    * **El aviso va como imagen** (2026-10-22, `src/imagenes_telegram.py`) y el texto de arriba
      quedó de respaldo. El usuario lo pidió porque el texto "no se entendía": todas las líneas
      pesaban lo mismo, lo accionable (qué comprar) iba al final y la jerga ("DE $419", "lote",
      "snapshot") no se explicaba. La imagen ordena por importancia: cuántas convienen con la
      barra del semáforo, las mejores con su carta, qué cambió y al pie lo que no pide nada.
      Decisiones que conviene no deshacer:
      - **Una imagen no tiene enlaces**, así que va con una **leyenda corta** (lo que se lee en
        la notificación, `leyenda_corrida`, tope de 1.024) y **botones con URL**
        (`botones_corrida`): comprar las nuevas oportunidades y las mejores (hasta
        `MAXIMO_BOTONES`, 3) y abrir el carrito del móvil.
      - **El Dólar Efectivo se dice en palabras** ("pagas $419 por US$1") y la imagen explica
        el umbral; la sigla no se entendía.
      - **Lo crónico va al pie, chico.** Las tiendas *en baja* aparecían casi todos los días
        (siete el 2026-10-22) y gastaban la atención; destacadas solo quedan la tienda caída y
        el benchmark viejo, que piden hacer algo. Decisión del usuario.
      - **Si la imagen no sale, sale el texto** (`mandar_alerta`): dibujar o mandar la foto que
        falla deja un ERROR y manda `formatear_mensaje`. La alerta no se pierde por la imagen.
      - **Pillow y no una captura de HTML con Chrome**: el bot corre sin consola y abrir un
        navegador por búsqueda sería frágil; además Playwright solo vale en `renovar_pase.py`.
        Tema oscuro fijo con los tokens del front, sin emojis (el semáforo son círculos), y a
        escala 2 sobre 540 puntos (1.080 px de ancho), que Telegram muestra sin recomprimir.
      - **La foto del móvil se publica antes que la alerta**, y su URL (la que informa wrangler)
        es la del botón del carrito: así el botón abre los precios de esta corrida.
      - Las imágenes de las cartas salen de `url_imagen` (mismo caché en disco que la app web)
        y se bajan del CDN de Scryfall; una que no baja se dibuja como un hueco. Bajar las cinco
        tarda ~5 s la primera vez.

## App web (`src/api/` + `web/`)

Reemplazó al dashboard de Streamlit (migración del 2026-10-04, rama `front-web`). No fue por
estética solamente: medido sobre la base real, Streamlit tardaba **16 s** en frío y lo volvía a
pagar cada 60 s (TTL de `st.cache_data`) o tras cualquier guardado en Administración, porque
`st.tabs` ejecuta las cinco pestañas en cada clic y el historial de 30 días tardaba 13 s solo en
`marcar_elegibilidad` (asignación fila por fila con `.loc`; vectorizada, 5,5 s → 0,4 s con el
mismo resultado sobre 162.893 filas). El modelo de datos **no** era el problema: la consulta del
historial tarda ~2 s.

* **La API no tiene lógica de negocio.** Compone `src/analytics` con los parámetros del front
  (canasta, tolerancia, filtros), igual que hacía la vista. El semáforo viaja como código
  (`conveniente`, `mercado`, `sobreprecio`, `sin_referencia`, mapeado desde `EVAL_*`) y no como la
  etiqueta con emoji: la presentación la decide el front.
* **Caché sin TTL, invalidado por la base** (`src/api/cache.py`). `PRAGMA data_version` cambia cada
  vez que **otra** conexión confirma una escritura; una conexión vigía dedicada lo consulta en cada
  pedido (microsegundos) y, si cambió, se descarta todo. Cubre al pipeline, a la tarea programada,
  y a las escrituras de la propia API (van por otras conexiones del pool). Un
  hilo vigía mira el número cada 5 s y **precalienta** el snapshot y el resumen de 30 días con los
  parámetros por defecto: la primera visita tras una corrida encuentra todo listo (el carrito
  responde en ~0,04 s; en frío, ~4 s). Los resultados parametrizados (serie por canasta y
  tolerancia, optimizador) se guardan con tope (`MAXIMO_ENTRADAS`).
* **La portada es el flujo diario**: el carrito ordenado por Dólar Efectivo y, arriba, si los
  datos están viejos, el paso que toca. `/api/estado` lo decide en `flujo`: el pase hace falta
  solo si el pricelist en caché pasó las 12 h y el pase no sirve; correr se propone si los precios
  locales pasan `HORAS_DATOS_VIEJOS` (20 h), si el benchmark pasa `DIAS_BENCHMARK_VIEJO` o si el
  caché de CK está vencido.
* **"Renovar pase y actualizar todo" se encadena en el servidor.** `POST /api/pase/renovacion`
  con `luego_correr` deja un hilo esperando al asistente y lanza la corrida de todas las tiendas
  activas apenas termina **bien**; si falla o se cancela, no corre. No depende de que el navegador
  siga abierto, y el sondeo de `/api/estado` repite el chequeo por si el servidor se reinició.
* **Los subprocesos son los de `src/runner.py`** (un ejecutor por proceso, disparo exclusivo, Reglas
  #6 y #8). Una corrida viva que esta API no lanzó (la programada, otra consola, o una suya de antes
  de reiniciarse) se detecta por `corrida_en_curso()` y su avance se lee del log modificado más
  recientemente entre `ultima_corrida_programada.log` y `ultima_ejecucion.log`: el formato de las
  líneas es el mismo contrato de `src/progreso.py`.
* **Buscar carta** guarda la extracción bajo un id (`/api/busquedas/{id}`, en memoria y en
  `fact_busqueda`) y rehace la medición en cada consulta: un veredicto o mover la canasta no
  vuelve a las tiendas. Una extracción a la vez, como el bot. El id va en la URL del front, y la
  comparación con una búsqueda anterior también (`?id=...&con=...`). `/api/busquedas/historial`
  y `/api/busquedas/{antes}/comparar/{despues}` se declaran antes que `/{id}` para que FastAPI
  no tome "historial" por un id.
* **Ajustes escribe solo por los helpers de `src/db/`** (Reglas #6). Los `aplicar_cambios_*`
  nacieron para la grilla de Streamlit (`{posición: cambios}` + filas dibujadas); la API los llama
  con una sola fila (posición 0), así la validación de rangos sigue en un único lugar. Cada
  escritura invalida el caché.
* **Escucha solo en 127.0.0.1**: lanza corridas y abre Chrome en este equipo y no tiene usuarios.
* **Los parámetros de la vista** (canasta, tolerancia, filtros) se recuerdan en `localStorage`
  del navegador, no en la base: no son configuración del sistema.
* **Rutas del front con comodín (`ajustes/*`) usan enlaces absolutos.** En React Router 7 un enlace
  relativo dentro de una ruta comodín se resuelve contra la URL completa: `tokens` desde
  `/ajustes/wishlist` llevaba a `/ajustes/wishlist/tokens`. Hay una prueba que lo fija.
* **Logo (2026-10-05):** Urza con la Mightstone y la Weakstone por ojos, recortado del arte de
  *Urza, Planeswalker* (Ryan Pancoast, BRO) — uso de fan, no comercial, con crédito al artista; si
  el sistema se publica, el retrato se reemplaza por arte propio. Dos piezas: el **medallón**
  (`marca/medallon.svg`, con "MTG PRICE TRACKER" grabado) para donde hay espacio, y el **sello**
  (`web/public/sello.svg`, solo el retrato encuadrado en los ojos) para el favicon y la barra, porque
  a 16-32 px el texto sería ruido. Los SVG son autocontenidos: el arte va en base64 (ya limpio de la
  trama de impresión del escaneo) y **el texto va convertido a trazos**, porque un SVG cargado como
  `<img>` o favicon no carga fuentes web y caía a Georgia. No hay script que los regenere: se hicieron
  con Playwright, que en el repo solo puede usar `renovar_pase.py` (Stack).
* **Gráficos:** un solo eje Y siempre (dos medidas, dos gráficos), cruz guía con tooltip de todas
  las series, leyenda y rótulos directos hasta 4 series, y paleta categórica de **orden fijo**
  (`--serie-1..8`) validada para daltonismo en claro y oscuro. Tres colores del modo claro quedan
  bajo 3:1 de contraste, por eso los gráficos nunca van sin leyenda ni tabla.

## Foto para el móvil (`src/movil.py` + `web/src/movil/`)

El teléfono (un Samsung S23) ve **la portada *Comprar* de solo lectura**, con el filtro por
mazo, sin depender de que el PC esté despierto. Se evaluó y se descartó (2026-10-19): la app
nativa, llevar la extracción al teléfono (pase de Cloudflare, `curl_cffi`, corridas de 30 min)
o a un servidor (el pase va atado a la IP, Reglas #1), exponer la API por Tailscale (con el
PC suspendido no hay nada que ver), y llevar al móvil *Buscar*, *Evolución* y *Ajustes*. La
búsqueda puntual desde el teléfono ya la cubre el bot.

* **Es una foto, no una conexión.** Al cerrar cada corrida (junto a las alertas, solo si
  `generar_reporte_final`) `publicar_foto` arma `datos.json` y lo sube con el front compilado
  (`web/dist-movil`) como assets estáticos de un **Worker de Cloudflare** (`palta`, en
  `palta.mtg-price-tracker.workers.dev`), protegido con **contraseña**. La app es una PWA
  instalable que solo lee ese archivo y dice siempre de cuándo es.
* **La foto se arma con las mismas funciones de las rutas** (`carrito`, `optimizador`,
  `ofertas_de_carta`, llamadas como funciones con un `CacheDatos` propio): es el mismo
  contrato JSON que consume el front, y la analítica sigue siendo la fuente única (Reglas #4).
* **Una vista precalculada por mazo**, más "Todo" y "Tokens". Filtrar la tabla en el teléfono
  sería gratis, pero los pedidos (envío gratis por subtotal) y el optimizador dependen del
  conjunto de cartas, y recalcularlos allá duplicaría la analítica. Por eso no hay selección
  de varios mazos ni filtro por tienda (filtrar por tienda cambia la oferta ganadora).
* **Supuestos por defecto** (canasta y tolerancia), como las alertas. Los ajustes del sistema
  —comisión, entrega, rechazos, mazos apagados— viajan dentro de la foto, así que el móvil los
  ve **con el retraso de una corrida**; para verlos antes, `scripts/publicar_movil.py`.
* **Las imágenes van resueltas** en la foto (`url_imagen`, la misma de `/api/imagen` con su
  caché en disco), porque allá no hay servidor. Solo la versión `normal`; la `small` la deriva
  el front cambiando el segmento de la URL (`usarResolverImagen` en `web/src/api/cliente.ts`).
* Medida el 2026-10-19 con la base real: 11 vistas, 89 cartas, **1,2 MB (95 KB comprimida)**,
  ~25 s de armado.
* **Las ofertas de WhatsApp van en la foto** (`whatsapp`, la misma `ofertas_whatsapp` de la API con
  `privado=True`), **sin datos de terceros**: ni autor, ni teléfono, ni texto del mensaje (decisión
  del usuario, 2026-10-25: desde el teléfono basta con saber que la carta está en venta). Hay una
  prueba que busca el teléfono en el JSON entero. El móvil marca la carta en el carrito, muestra la
  sección *En venta en WhatsApp* filtrada por el mazo de la vista (los mazos completos solo en
  *Todo*) y el recordatorio de exportar, **recalculado contra la hora del teléfono**: la foto puede
  tener un día y el plazo de los mensajes sigue corriendo. Las imágenes de esas cartas se resuelven
  por la impresión que se vende. El campo es opcional: una foto anterior no rompe la app, así que
  no hizo falta subir `VERSION_FOTO`.
* **La contraseña la pide el propio Worker** (`web/movil/worker.js`, HTTP Basic Auth: el cuadro
  nativo del navegador), no Cloudflare Access: Access pidió registrar una tarjeta aunque el plan
  sea gratis, y el usuario prefirió no hacerlo (2026-10-19). Decisiones:
  - El script corre **antes** que los archivos (`assets.run_worker_first`); sin eso los archivos
    se sirven directo y la contraseña no protege nada.
  - Es el secret `CLAVE` del Worker. Va en `cloudflare.env` (`clave=`) y se sube en cada
    publicación con `--secrets-file`, desde una carpeta temporal que se borra al terminar. Sin
    `clave=` local no se toca el secret (sirve si se cargó en el panel). **Sin secret el Worker
    responde 503 a todo**: mejor cerrado que abierto por olvido.
  - Compara resúmenes SHA-256 byte a byte, en tiempo constante. El usuario del cuadro da igual.
  - Es más débil que Access (una contraseña fija, sin límite de intentos): tiene que ser larga.
* **Service worker con red primero** (`web/movil/publico/sw.js`): sin señal muestra la última
  foto guardada y la app lo avisa (`X-Foto-Guardada`). **Con conexión no toca las
  navegaciones**: es el navegador el que muestra el cuadro de la contraseña ante un 401, y una
  respuesta que pasa por el service worker podría llegar como página de error sin cuadro. La
  página para abrir sin señal se guarda al instalarlo y con cada foto nueva. Un `datos.json`
  con 401 es que el navegador olvidó la contraseña, y la app pide recargar. El manifest va con
  `crossorigin="use-credentials"`: sin credenciales da 401 y Chrome no ofrece instalar la app.
* **Workers, no Pages, y sin `wrangler.jsonc`.** Se diseñó para Cloudflare Pages, pero el
  2026-10-19 Pages ya era parte de Workers: `wrangler pages project create` no solo creó el
  proyecto, sino que generó un `wrangler.jsonc`, registró el subdominio `workers.dev` de la
  cuenta y **publicó la carpeta `publicacion_movil` sin protección y sin preguntar**. Por eso
  `subir` genera la configuración (`configuracion_wrangler`) en una carpeta temporal y la pasa
  con `--config`: un archivo de configuración en el repo wrangler lo encuentra subiendo
  carpetas y lo usaría en cualquier comando. No volver a usar los comandos `wrangler pages`.
* **Las *Preview URLs* van apagadas** (`preview_urls: false`): cada versión tendría una
  dirección propia, y no hay motivo para tenerlas.
* **Se publica antes que la alerta de Telegram**, y su URL es la del botón *Abrir el
  carrito* de la alerta. Para una alerta mandada a mano (`enviar_alertas.py`) el botón sale
  de `url=` en `cloudflare.env`, si está.
* Se despliega con la sesión de `npm --prefix web exec -- wrangler login` o, si
  `cloudflare.env` lo trae, con un `api_token`. Sin
  `cloudflare.env` no publica nada (INFO); un fallo es ERROR y **no** marca la corrida como
  fallida. Si cambia el front del móvil hay que recompilarlo (`npm run build:movil` o
  `publicar_movil.py --compilar`): la corrida sube lo que haya en `web/dist-movil`.
* Tailwind compila la app del móvil con otra raíz (`movil/`), así que `index.css` declara
  `@source "."`: sin eso el móvil salía sin la mayoría de las clases.
* `VERSION_FOTO` (Python) y su copia en `web/src/movil/foto.ts` tienen que coincidir; si el
  formato cambia, se suben las dos y la app pide recargar en vez de dibujar algo roto.

## Ofertas de WhatsApp (`src/whatsapp.py` y compañía)

Las cartas más baratas suelen estar en grupos de WhatsApp de compra y venta, no en las tiendas.
Medido el 2026-10-25 sobre una semana de un grupo: 24 listas de venta con precio, 3.035 cartas, y
17 de las 93 cartas activas de la wishlist aparecían, 16 de ellas por debajo de la mejor tienda.
**Es una funcionalidad aparte del flujo normal** (decisión del usuario): no escribe en
`fact_precios`, no compite en el carrito ni en el optimizador, y tiene sus propias tablas.

* **Los chats se exportan a mano** ("Exportar chat", sin archivos, desde el teléfono). WhatsApp no
  tiene API para leer grupos con una cuenta personal y las librerías no oficiales arriesgan que
  baneen el número. Un tercer grupo bloquea la exportación (*privacidad avanzada del chat*) y queda
  fuera. Los archivos van a `chats_whatsapp/`, fuera de git.
* **Lo normal es dejar el chat en un borrador de Gmail** (`src/correo_whatsapp.py`, 2026-10-26).
  El menú de compartir del teléfono no ofrece guardar el archivo, y el flujo anterior tenía ocho
  pasos manuales (borrador de Gmail → abrirlo en el PC → descomprimir → arrastrarlo al bot). Se
  descartaron OneDrive (es la cuenta del trabajo del usuario) y Quick Share (no logró conectar con
  el PC en dos días). El bot lee los **borradores** por IMAP (biblioteca estándar) cada
  `SEGUNDOS_ENTRE_REVISIONES` (5 min), importa los que traen un chat y los manda a la papelera
  (Gmail los guarda 30 días), y responde por Telegram como si el archivo le hubiera llegado.
  Decisiones: **solo borradores** (es donde queda el chat; la bandeja de entrada es correo ajeno a
  esto); un borrador es un chat si su asunto o su adjunto dicen "WhatsApp" y el adjunto es
  `.txt`/`.zip`, y cualquier otro no se toca; las carpetas se buscan por su atributo RFC 6154
  (`\Drafts`, `\Trash`) porque Gmail las nombra en el idioma de la cuenta ("[Gmail]/Borradores");
  la credencial es una **contraseña de aplicación** de Google en `gmail.env`, fuera de git, que da
  acceso al correo completo y no sale de la máquina; si Gmail rechaza la entrada se avisa por
  Telegram **una vez por proceso**, no en cada revisión; un adjunto ilegible no va a la papelera
  (puede ser otra cosa con "WhatsApp" en el asunto) pero no se reintenta. `tests/conftest.py`
  apunta `ARCHIVO_CONFIG` a un archivo inexistente: la suite no puede salir a Gmail aunque la
  máquina tenga `gmail.env`.
* **También se importan mandándole el archivo al bot de Telegram** (`atender_chat`), que lo guarda en
  `chats_whatsapp/` con la fecha delante, lo importa y responde con las cartas de la wishlist en venta
  y su ahorro contra la mejor tienda. Tiene que llegar **como archivo** (📎 → Archivo): si al
  compartir desde WhatsApp Telegram ofrece *Importar chat*, copia los mensajes a un chat de Telegram
  y al bot no le llega nada (le pasó al usuario el 2026-10-25). `scripts/importar_whatsapp.py` hace
  lo mismo desde la consola sobre la carpeta.
* **Los grupos tienen mensajes temporales de 7 días**: lo que no se exporta en ese plazo se pierde.
  Por eso existe el recordatorio, como el del pase de Card Kingdom: `estado_exportaciones` marca un
  grupo desde `DIAS_AVISO_EXPORTAR` (4) días después de su última importación, y pasados los 7 dice
  que ya se están borrando mensajes. Lo muestran la alerta de cada corrida (aviso destacado en la
  imagen, línea en la leyenda), la respuesta del bot al importar otro grupo y la app web. La base es
  `dim_grupo_whatsapp.importado_utc`, que solo avanza si el archivo es al menos tan reciente como lo
  ya importado: reimportar uno viejo no hace creer que el grupo está al día. Un grupo que nunca se
  importó no se recuerda: no se sabe que existe.
* **Un grupo se reconoce por `clave_grupo`** (sin mayúsculas, tildes, puntuación ni espacios), no
  por cómo vino escrito: el nombre del archivo no admite ":" pero la línea "created group" sí, y
  por correo los espacios llegan como guiones bajos (`WhatsApp_Chat_with_…`). El 2026-10-26 eso
  duplicó el grupo de PiedraBruja, y el recordatorio habría pedido exportar para siempre la copia
  que quedó atrás.
* **Lo que se lee son enlaces a listas de ManaBox y Moxfield** (66 de 70 enlaces medidos; las
  imágenes —256 de 549 mensajes— no). ManaBox es la más usada y no tiene API: su página es Astro y
  trae la lista en los `props` de un `<astro-island>` (`[tipo, valor]`). Moxfield va por la misma
  API y el mismo `curl_cffi` que `src/mazos.py`; de ahí se toman mazo principal, comandante y
  compañeros, **no** el sideboard ni el maybeboard ("lo de sideboard está reservado").
* **El precio casi nunca es por carta: es un factor sobre Card Kingdom** ("Vendo CK750" = $750 por
  cada dólar de CK). Las dos fuentes traen el precio de CK de cada impresión y acabado, que es el que
  mira el vendedor, así que el precio estimado es factor × ese CK, sin pasar por el pricelist propio
  ni por la tasa. Un factor **es** un Dólar Efectivo medido contra el CK del vendedor.
* **Reglas del parser** (fijadas con mensajes reales en `tests/test_whatsapp.py`):
  - El rol (venta / cambio / busca) lo da la palabra clave más cercana **antes** del enlace; sin
    ninguna, la primera después. "Vendo o cambio" es venta. Solo se guardan las de venta.
  - El texto propio de un enlace es el que va desde el enlace anterior; si ahí no dice nada, el de
    después. Si el mensaje entero no lo dice, los mensajes vecinos **del mismo autor** dentro de
    `MINUTOS_ADYACENCIA` (15): es común mandar "Vendo a 800ck" y el enlace aparte.
  - Con tramos ("800 CK, y sobre US$50 a CK 750") se toma el factor **más alto**, el de la carta suelta.
  - **Mazos y lotes completos** (mazo, base, precon, lote, pack, o un monto en pesos sin factor) se
    separan: se venden enteros. Un lote con monto propio ("Precon Urza 70k") no hereda el factor de
    los otros enlaces del mensaje.
  - Una lista se identifica por su URL; los vendedores la republican casi a diario. La publicación
    más reciente manda (el factor puede cambiar), pero una republicación sin rol ni precio ("vengo
    ck750", con la errata) no borra lo que ya se sabía.
  - Las líneas del sistema se reconocen porque no tienen ": " tras el autor, **o** porque el "autor"
    trae comillas: `created group "Compra y Venta Magic: The Gathering"` tiene un ": " en el nombre.
  - La fecha se exporta en el formato del teléfono (`10/20/26, 09:06` medido): se detecta día o mes
    primero por los números, y se acepta el reloj de 12 h con su espacio angosto (U+202F).
* **Una lista no republicada en `DIAS_VIGENCIA` (7) deja de considerarse en venta.** Sus cartas se
  reemplazan enteras en cada descarga: una carta que el vendedor sacó de la lista casi siempre está
  vendida. Si la descarga falla, se conservan las de la vez anterior.
* **Se baja solo lo del chat importado**, y no lo bajado hace menos de `HORAS_DESCARGA_FRESCA` (6),
  con `PAUSA_ENTRE_LISTAS` (2 s) entre una y otra: importar dos grupos con vendedores en común no
  baja dos veces la misma lista.
* **El autor es un dato personal de un tercero** (teléfono o nombre de contacto). Se guarda para
  poder escribirle desde la app del PC (`contacto`, enlace `wa.me`) y no viaja a la foto del móvil.
* El cruce con la wishlist es el del filtro estricto (igualdad exacta, nombre completo o primera
  cara). Los tokens de la wishlist no calzan: las listas los nombran sin la marca " Token".
* **En la app web es la pestaña *WhatsApp*** (`/api/whatsapp`, `src/api/rutas/whatsapp.py`): tus
  cartas en venta (la oferta más barata de cada una, con las demás desplegables), cuánto se ahorra
  contra la mejor tienda del carrito (supuestos por defecto, contra el **costo real** con entrega,
  porque en WhatsApp se entrega en el metro), la impresión, **hace cuánto se publicó** y los botones
  para ver la lista y escribirle al vendedor; al lado, los **mazos y lotes completos** con su precio
  (monto del lote o factor × valor CK) y su valor en Card Kingdom. En el carrito, una carta que está
  en venta en un grupo lleva la marca "WhatsApp $X" (verde si sale más barata), sin cambiar el
  ranking. El recordatorio de exportar va en la portada y como un punto en la pestaña
  (`/api/estado` → `whatsapp`). `privado=true` saca autor, contacto y texto del mensaje: es lo que
  usa la foto del móvil.
* **Se pueden ver todas las cartas en venta, no solo las de la wishlist** (2026-10-26, selector
  *Mi wishlist / Todas*, `alcance=todas`): son miles (3.389 distintas medidas), así que van de las
  más caras a las más baratas, con búsqueda y de a 50. Solo las de la wishlist se comparan con las
  tiendas, porque son las únicas que el pipeline busca ahí: a una carta ajena no se le dice
  "ninguna tienda la tiene". `ofertas_en_venta` es la base y `ofertas_de_wishlist` su filtro. El
  móvil sigue mostrando solo las de la wishlist (la vista completa pesa ~3 MB).
* Límites conocidos: las copias no declaran **idioma ni estado**; los binders de Moxfield
  (`/binders/`, uno medido: "a $200 cada una") no se leen; ManaBox no dice qué es su
  `boardCategory`, así que se toman todas sus cartas.

## Catálogo de cartas y convenciones de nombres
El catálogo objetivo vive en la tabla **`dim_wishlist`** (`carta_nombre`, `mazo`, `activa`), no
en el código: el pipeline la lee al arrancar con `obtener_wishlist_activa()` y aborta con
`WishlistVacia` si no hay ninguna carta activa. Se administra con `src.db.agregar_a_wishlist()`
y `src.db.desactivar_carta()`; `scripts/sembrar_catalogo.py` deja el catálogo inicial de 117
cartas y es idempotente.

`dim_wishlist` es configuración, no dimensión de hechos: `fact_precios` sigue apuntando a
`dim_cartas`, que conserva cartas ya retiradas de la wishlist pero con historial de precios
(por eso `dim_cartas` tiene más filas que la wishlist). Desactivar una carta la saca de las
próximas corridas sin tocar su historial.

**Desactivar es también "ya la compré": la carta deja de ofrecerse para comprar al instante.**
Sacarla de las próximas corridas no alcanzaba, porque el snapshot vigente de cada tienda es
su última corrida sana y puede ser de antes de desactivarla. La consulta de precios expone
`Activa` (`COALESCE(w.activa, 0)`: una carta sin fila en la wishlist tampoco se busca) y
`solo_activas()` filtra con eso. Es configuración y no historial, como la tasa o la entrega.
* **Filtran:** el Análisis de Mercado entero, **Top 5 incluido** (interruptor *Incluir cartas
  inactivas* en la barra lateral, apagado por defecto), el carrito, el optimizador, el reporte
  y las alertas.
* **En las alertas el filtro va sobre los dos snapshots**, no solo el de hoy: una carta
  desactivada al comprarla llegaba al día siguiente como "se quedó sin oferta", como si se
  hubiera agotado, y contaba en "N de M con oferta" contra un M que ya no la incluía.
* **No filtra *Evolución***: la historia de la carta sigue siendo cierta.
* Activar o desactivar desde *Ajustes* invalida el caché de la API, porque cambia lo que
  muestra el carrito.

**Un mazo entero se apaga con un interruptor propio (`dim_mazo`, 2026-10-09)**, en *Ajustes →
Wishlist → Mazos*. Una carta se busca y se ofrece si **su fila y su mazo** están encendidos:
`obtener_wishlist_activa`, `listar_wishlist(solo_activas=True)` y la columna `Activa` de la
consulta de precios cruzan con `dim_mazo`, así que lo respetan el pipeline, el carrito, el
optimizador, el reporte, las alertas y el conteo de cartas activas. Decisiones:
* **Es un flag aparte y no un "desactivar todas sus cartas"**, porque dicen cosas distintas:
  `dim_wishlist.activa` es "ya la compré" y el mazo es "este mazo no me importa por ahora".
  Escribirlo sobre las cartas borraba lo primero, y al encender el mazo las ya compradas
  volvían a ofrecerse. Encendido de nuevo, cada carta queda como estaba.
* **Un mazo sin fila está encendido**: la fila nace al apagarlo por primera vez
  (`cambiar_mazo_activo`), así que dar de alta una carta con un mazo nuevo no pide nada más.
  Apagar un nombre que no tiene cartas es un error, no una fila huérfana.
* El mazo se reconoce por el texto de `dim_wishlist.mazo`, como ya se agrupaba. Los tokens
  no tienen mazo y no los alcanza.
* Una carta dada de alta en un mazo apagado queda activa pero no se busca, y la app lo avisa.
* No hay selección de mazos por corrida (como `--tienda`). Si hiciera falta, la cobertura ya
  se mide como razón sobre las cartas buscadas: acotar la lista no haría ver degradada a una
  tienda.

La lista de tiendas sigue en `src/pipeline.py` (`TIENDAS_TARGET`), porque el motor de cada una
lo decide `ExtractorFactory` por dominio.

* Los nombres se escriben **exactamente como en Scryfall**, que es también como los guardan
  las tiendas.
* Las cartas dobles, transformables y split usan ` // ` (doble barra con espacios), nunca
  ` / `. Un nombre con una sola barra no calza con ninguna tienda y la carta desaparece del
  seguimiento en silencio.
* Para dejar una carta fuera temporalmente (o porque ya se compró), bajar su `activa` a False
  (`desactivar_carta()`), nunca borrar la fila: el historial de precios sigue colgando de
  `dim_cartas` y la carta se puede reactivar sin volver a tipear el nombre.
* **Los tokens y emblemas entran por la misma tabla con `tipo = "token"`.** Para el pipeline
  son una cosa más que buscar; lo que los distingue es que **no pertenecen a un mazo** —los
  genera cualquier carta con el efecto— y por eso llevan `generado_por` (texto libre e
  informativo: "Swan Song"; "Spawnbed Protector, Warping Wail") en vez de `mazo`. Se
  escriben pelados en el alta (`Bird`, `Elephant // Zombie` para uno de doble cara) y quedan
  guardados con la marca (`Bird Token`, `Elephant Token // Zombie Token`), que es lo que
  activa su filtro (ver *Tokens y emblemas*). `dim_cartas.tipo` hereda el tipo al
  sincronizar, y la analítica lo expone como `Tipo` y `Generado_Por` para que la app web
  los separe (Todo / Cartas / Tokens) y el reporte muestre el origen donde iría el mazo.
  `scripts/sembrar_catalogo.py` siembra seis de ejemplo (`TOKENS_INICIALES`).

### Identidad de un token: qué impresión es la que buscas

El nombre identifica a una **familia**, no a un token. Lo que lo identifica es su impresión,
y eso las tiendas sí lo publican. `dim_token_impresion` guarda una fila por impresión
aceptada, con los cuatro nombres con los que la escriben —ninguno alcanza solo—:

| Alias | Quién lo escribe así |
|---|---|
| `set_code` (`TXLN`) | marketplace.scry.cl, catlotus, magic4ever |
| `set_nombre` ("Ixalan Tokens") | oasisgames (Shopify) |
| `padre_code` (`XLN`) / `padre_nombre` ("Ixalan") | Card Kingdom, que publica el token bajo el set principal |

* **Se siembran desde Scryfall** (`src/identidad_tokens.py`), y el camino ya estaba en la
  wishlist: `generado_por` → `all_parts` de la carta generadora → el token exacto → su
  `oracle_id` → todas sus impresiones. El `oracle_id` es lo que agrupa al MISMO token entre
  sets, así que la lista sale completa y no hay que escribirla a mano. La equivalencia
  set de tokens ↔ set padre sale de `parent_set_code`, tampoco de una tabla propia.
* **Un emblema se pide por su `type_line`, no por su componente.** Scryfall lista el emblema
  de un planeswalker como `combo_piece`, igual que al propio planeswalker, y los dos se
  llaman casi igual: sin mirar el tipo, `Ral, Crackling Wit Emblem` (US$4) terminaba
  identificado como el planeswalker `Ral, Crackling Wit` (US$14). Es el mismo error que el
  filtro de nombres ya evita del lado de las tiendas.
* **`generado_por` es texto libre y la coma es ambigua**: "Ral, Crackling Wit" es una carta y
  "Spawnbed Protector, Warping Wail" son dos. Se prueba el texto entero primero y sus partes
  después; decide Scryfall, no un parser.
* **`dim_wishlist.ficha`** guarda quién es ("Plant 0/2 · Token Creature — Plant") y el
  tablero la muestra al lado del nombre: sin eso no hay forma de revisar si la oferta que
  ganó es la buscada.
* **Volver a identificar conserva lo que apagaste.** Scryfall vuelve a listar todas las
  impresiones, pero un "esta no la quiero" es una decisión del usuario y no puede deshacerse
  sola. Apagarlas **todas** no significa "ninguna oferta sirve": un token sin ninguna
  aceptada vuelve a competir por precio.
* **Una oferta que no declara edición no se descarta, pero no gana**
  (`impresión sin declarar`): no hay cómo saber si es la correcta —tres vendedores del
  marketplace publican así— y comprar el token equivocado es justo lo que se está evitando.
  Se muestra en el detalle con el motivo.
* La identificación **no corre en el pipeline**: se dispara desde *Administración → Tokens*,
  contra la API pública de Scryfall, con su pausa de cortesía y un mapa de sets pedido una
  sola vez por tanda. Por eso usa `requests` síncrono y no le aplica la regla de asincronía.
* **Una fila por set, no por ilustración.** El Hero de Final Fantasy son 16 impresiones,
  todas en `TFIN`; guardarlas por separado violaba `uq_token_impresion` y la tanda de
  "Identificar los que faltan" se caía entera con `IntegrityError` (2026-09-26). Las tiendas
  publican el set y casi nunca el número, así que se juntan y los números van en `numero`.
* **Un token que se llama igual que una carta** (`dim_wishlist.token_homonimo`): el
  Offspring de `Coruscation Mage` es un token "Coruscation Mage" de `TBLB`, y su set padre
  (`BLB`) es justo el de la carta. Como varias tiendas publican los tokens pelados, la carta
  a $1.800 ganaba como token (2026-09-26). La identificación le pregunta a Scryfall si hay
  una carta homónima (`!"<nombre>" -t:token -t:emblem`) y, si la hay, fuera de Card Kingdom
  solo vale el set de tokens (`alias_locales_por_token`), comparado **sin** sacarle la
  palabra "tokens" ("Bloomburrow Tokens" ≠ "Bloomburrow"). Card Kingdom sigue con el padre
  porque su índice de tokens exige la palabra "Token". Lo que calzaba solo por el padre
  queda como `puede ser la carta homónima`. Un token identificado antes de la columna
  arranca en falso: hay que volver a identificarlo.
* Límite conocido: un token de **doble cara** se identifica por su primera cara, porque
  Scryfall no modela como una sola carta el producto que las tiendas sí venden.

### Importar un mazo entero

`src/mazos.py` baja un mazo público de **Archidekt** (`/api/decks/{id}/`, httpx) o de
**Moxfield** (`api2.moxfield.com/v3/decks/all/{id}`, curl_cffi por Cloudflare) o parsea una
lista pegada (`1 Sol Ring (CMM) 379`, con encabezados `Commander` / `Sideboard` /
`Maybeboard` opcionales; sin encabezados todo es mazo principal), y lo separa en cuatro
secciones: comandante, mazo principal, sideboard y considerando (maybeboard). Por defecto
se importan las dos primeras (`SECCIONES_POR_DEFECTO`); la sección *Importar un mazo
completo* de Administración deja elegir. Reglas que conviene no deshacer:
* **Una carta que ya estaba no se toca**: conserva su mazo y su `activa`. Importar un segundo
  mazo que comparte cartas con el primero no se las roba.
* **Las tierras básicas se omiten** (`TIERRAS_BASICAS`): no se rastrean.
* La wishlist es por nombre: una carta repetida dentro del mazo entra una vez.
* En Archidekt una carta sin categoría es del mazo principal; `Commander`, `Sideboard` y
  `Maybeboard` tienen significado propio y cualquier otra categoría con `includedInDeck=False`
  (Archidekt deja crear categorías fuera del mazo con nombre libre) es "considerando".
* Los parseos se prueban con fragmentos reales de las dos APIs (`tests/test_mazos.py`); la
  descarga se verificó a mano el 2026-09-15 (`Fun With Fungus`, `Frodo and Sam`).

### Buscar una sola carta sin agregarla a la wishlist

`scripts/buscar_carta.py` (lógica en `src/busqueda.py`) responde "¿cuánto sale esta carta
hoy?" con los mismos extractores, el mismo filtro estricto y la misma analítica que el
pipeline, pero **no escribe precios**: no abre corrida, no toca `dim_cartas` ni `fact_precios`,
y por eso tampoco toma el cerrojo de `dim_ejecucion`. Lo único que deja es su propio registro
en el historial (ver más abajo). Sí lee configuración (tiendas activas,
tasa, comisión, entrega, rechazos a mano) porque el número que importa es el total.

* **El nombre se resuelve en Scryfall** (`/cards/named?fuzzy=`), que acepta errores de
  tipeo y también el **nombre alternativo** de una impresión (`flavor_name`): "Dwight
  Schrute, Hay King" es la Secret Lair #2165 de `Heliod, Sun-Crowned`, no una carta propia.
* **Se consulta con todos los nombres de la carta** —el de Oracle y los alternos de sus
  impresiones—, y hace falta: medido el 2026-09-30, casi todas las tiendas la publican como
  `Heliod, Sun-Crowned [Secret Lair] ... #2165`, pero paytowin la titula `Dwight Schrute,
  Hay King - Heliod, Sun-Crowned [Secret Lair Drop Series]`, y el filtro de Shopify se queda
  con el primer segmento: buscando solo "Heliod" no aparece nunca. Card Kingdom lo pone en
  `variation`, que el extractor no lleva al título; sobrevive en la URL.
* **Pedir el nombre alterno es pedir esa impresión.** Cada oferta se clasifica con lo que
  publica la tienda (`clasificar_impresion`): el nombre alterno en título o URL, o código de
  set + número (`SLD-2165`, `#2165` con la edición correcta) la confirman; otro número de la
  carta en el mismo set (`sld-214`) u otro set la descartan; la edición correcta **sin
  número** queda como `impresión sin confirmar` y se muestra aparte, sin competir (mismo
  criterio que un token sin edición declarada). El benchmark se filtra igual, así que el
  Dólar Efectivo se mide contra la #2165 de Card Kingdom y no contra la #214, más barata.
* Pedir el nombre de Oracle es "cualquier impresión": compiten todas, como en el ranking.
* El Dólar Efectivo de **cada** oferta sale de `calcular_benchmark_dolar_efectivo` llamado
  oferta por oferta, no de una copia de la fórmula (Reglas #4).
* Un motor que revienta (Card Kingdom sin pricelist) deja la búsqueda sin benchmark, no sin
  precios: a diferencia del pipeline, acá no se aborta.
* **Tus veredictos mandan sobre la clasificación** (`dim_oferta_impresion`, `src/db/veredictos.py`).
  La edición sin número no se resuelve leyendo: hay que abrir el enlace. Lo que respondes
  ("es esta" / "no es esta") se guarda por **carta + impresión + tienda + publicación** y
  manda en las dos direcciones. No va en `dim_oferta_excluida` porque esa es por carta:
  rechazar el SLD #214 de paytowin ahí lo sacaría también buscando "cualquier Heliod", donde
  sí vale. La publicación se identifica por la URL **sin query** (en Shopify NM y foil son
  `?variant=` del mismo producto, una sola impresión) y, sin URL, por el título (catlotus),
  porque la edición sola no distingue la #214 de la #2165. Volver a "automático" borra la
  fila. Primer caso real (2026-09-30): paytowin `heliod-sun-crowned-secret-lair-drop-series`
  es la #214 y cardnexus `heliod-sun-crowned-5` es la #2165.
* **Cada búsqueda queda en el historial** (`fact_busqueda`, `registrar_busqueda`), con su
  fecha y hora, desde la app web y desde el bot (`origen`), para comparar una búsqueda vieja con
  una reciente. Decisiones que conviene no deshacer:
  - Se guarda la **extracción cruda** (`registros_json`), no solo el resultado: comparar mide las
    dos búsquedas **con la configuración de hoy** (veredictos, comisión, entrega, canasta), así
    que la diferencia es del mercado y no de la vara. El resumen `mejor_*` es el de ese momento y
    sirve solo para listar sin volver a medir.
  - Se compara solo **la misma carta y la misma impresión pedida** (`carta_nombre` + `set_code` +
    `numero`): "Dwight Schrute" y "cualquier Heliod" son preguntas distintas.
  - La oferta se reconoce entre búsquedas por tienda + publicación (`Clave`) + idioma, estado y
    acabado; solo entran las que compiten (elegibles, sin Card Kingdom).
  - En la app web, la búsqueda queda en el historial **antes** de marcarse como lista, y una
    búsqueda vieja se reabre desde la base aunque el servidor se haya reiniciado.
  - Si guardarla falla, la búsqueda igual responde (ERROR al log): el historial es un extra.
* **Por Telegram, escribiéndole el nombre al bot** (`src/bot_telegram.py`, ver *Bot de
  Telegram* más abajo): la misma `buscar_carta`, respondida en un mensaje.
* **En la app web es *Buscar carta*** (`src/api/rutas/busqueda.py`). La búsqueda se separa en
  `extraer` (red, ~10-60 s, en un hilo propio porque abre su `asyncio.run`) y `medir` (local),
  que se rehace en cada consulta: un veredicto o los supuestos de la portada (canasta,
  tolerancia) se ven al instante sin volver a las tiendas. No es un subproceso como el
  pipeline porque no escribe precios y tarda segundos, no minutos. La API importa el módulo
  como `busqueda_puntual` y lo llama por atributo, que es lo que permite a las pruebas
  reemplazar Scryfall y las tiendas.

### Sondear un set entero sin agregarlo a la wishlist

`scripts/sondear_set.py <set>` (lógica en `src/sondeo_set.py`) responde "¿ya hay copias de este
set en venta en Chile?" para un set recién salido. Nació con Mystery Booster Commander (`mbc`,
2026-11-01), y no se metió en la wishlist porque Card Kingdom todavía no lo listaba (sin
benchmark no hay Dólar Efectivo), el pipeline no empareja la edición y 80 cartas más alargaban
la corrida diaria y llenaban el carrito de cartas que no se compran. Decisiones:
* **No escribe en la base**, como la búsqueda puntual: ni precios, ni corrida, ni historial.
  Cada sondeo deja `referencia.csv`, `ofertas.csv` y `resumen.txt` en
  `reportes/sondeo_<set>/<fecha_hora>/` y se compara con el sondeo **completo** anterior; uno
  acotado con `--carta` se guarda con sufijo `_parcial` y no sirve de base.
* **Una carta nueva se reconoce por el nombre; una reimpresión exige set y número**
  (`clasificar_impresion`). Lo decide el `reprint` de Scryfall, no la unicidad del nombre:
  `Oracle of the Alpha` es la #64 de `mbc` y también de Mystery Booster 2, y en el primer sondeo
  las tres copias de MB2 (~$190.000) salían como del set. paytowin rotula el Mystery Booster de
  2019 como "[Mystery Booster]", prefijo del nombre del set: queda como dudosa, no como del set.
* **Recorre también tiendas fuera del sistema** (mapeo del 2026-10-06): metagame, inekosingles y
  gamehub (WooCommerce), afkstore (Shopify) y chronomagic (Jumpseller) con los extractores del
  proyecto; piedrabruja por su `/products.json` completo (su buscador no sirve); zendicard por
  su búsqueda HTML (la Store API da 403); y las listas de WhatsApp vigentes. chronomagic corre
  **después** de las tiendas del sistema, porque el límite de Jumpseller es de la plataforma
  (Arquitectura #5). Quedan fuera untap (no tenía la edición cargada), cardindex y tcgcard (solo
  por `/api/`, prohibido en su robots) y gamingplace (Cloudflare).
  **piedrabruja dejó de responder `/products.json` el 2026-11-05**: 429 con `Retry-After: 60` desde
  la primera petición, y seguía igual tras esperar tres veces lo que pedía, así que un reintento
  no lo arregla y no se agregó. Queda como aviso del sondeo: esa fuente no se revisó.
* **tcgmatch da la referencia en pesos y avisa cuando aparecen publicaciones.** La página del
  set (`/cartas/magic/<slug>`) trae en `__NEXT_DATA__` solo las primeras 24 fichas; el resto lo
  pide el navegador a `/api/`, prohibido en su robots. Las fichas (`/producto/catalogo/<id>`)
  sí están permitidas y sus ids son correlativos, así que `ids_por_sondear` completa los grupos
  de ids vistos (medido en `mbc`: 80 de 80). El `price` del ld+json existe aun sin stock: es la
  referencia de mercado (TCGplayer a ~$881 por dólar); lo que dice si hay copias es
  `availability`.
* Tarda ~20 min con 80 cartas, casi todo en las tiendas del sistema; los extractores van
  callados salvo con `-v`.
* **En la app web es la pestaña *Sondear set*** (`src/api/rutas/sondeos.py`, `web/src/paginas/Sondeos.tsx`,
  2026-11-05): un botón, el avance por fuente y lo guardado, con su comparación contra el sondeo
  anterior. La consola y la app leen lo mismo (`resultados`). Decisiones:
  - **Es `scripts/sondear_set.py -v` como subproceso**, con un ejecutor propio y su log
    (`obtener_ejecutor_sondeo`, `ultimo_sondeo.log`), por las mismas razones que la corrida (Reglas
    #6). El `-v` no es para leerlo: las líneas de avance de los extractores son el contrato que
    dibuja el tablero (`src/progreso.py`). Las fuentes que no son extractores (tcgmatch,
    piedrabruja, zendicard) emiten esas mismas líneas con los helpers de `BaseExtractor`.
  - **Es exclusivo con la corrida en las dos direcciones**, y no por los datos, que no se tocan:
    recorren las mismas tiendas, y juntas serían el doble de carga (Arquitectura #5). La corrida
    **programada** no pasa por la API, así que no lo sabe: lanzar un sondeo a las 18:45 se cruza
    con la de las 19:00.
  - **El ejecutor vive en el proceso del servidor**: si se reinicia con un sondeo andando, el
    sondeo termina y guarda, pero la app deja de verlo y dejaría lanzar otro.
  - **El código del set llega escrito a mano** y va a un argumento del subproceso y al nombre de una
    carpeta: se valida contra `CODIGO_SET`. Un `sondeo` viejo se elige de la lista de lo guardado;
    nunca se arma la ruta con lo que llega en la consulta.
  - **Se guarda recién al terminar**: cancelar no deja nada a medias. `meta.json` guarda el nombre
    del set y los avisos; los sondeos anteriores no lo tienen y se leen igual.

### Bot de Telegram: buscar una carta desde el teléfono

`src/bot_telegram.py` escucha al mismo bot de las alertas: se le escribe el nombre de una
carta ("Sol Ring", o el alterno "Dwight Schrute, Hay King") y responde con la mejor compra,
las ofertas por costo real, las de impresión dudosa y la referencia de Card Kingdom. Es
la búsqueda puntual tal cual (Scryfall, extractores, Dólar Efectivo), así que **no escribe
precios** y convive con una corrida en curso; solo deja la búsqueda en el historial
(`fact_busqueda`, `origen = telegram`), para compararla después desde la app web. **Al
cambiar este código hay que reinstalar el bot** (`--instalar`): la tarea sigue corriendo el
proceso viejo. Decisiones que conviene no deshacer:
* **Long polling (`getUpdates`), no webhook.** El webhook pide una URL pública con HTTPS
  apuntando a este equipo; el long polling solo sale hacia Telegram, como las alertas.
* **Responde solo mientras el equipo está despierto.** Suspendido, el proceso está
  congelado; Telegram retiene los mensajes (hasta 24 h) y el bot los responde al
  despertar, avisando hace cuánto se pidió. No se despierta el equipo para escuchar.
* **Solo atiende al `chat_id` de `telegram.env`.** Cualquiera puede encontrar un bot, y
  cada búsqueda sale a once tiendas: un desconocido no puede usar este equipo contra
  ellas. Los mensajes ajenos se ignoran sin respuesta y quedan como WARNING.
* **Una búsqueda a la vez.** Dos en paralelo duplican la carga sobre las mismas tiendas
  (Arquitectura #5); lo que llega mientras tanto espera en la cola de Telegram.
* **El mensaje se confirma después de responderlo** (el `offset` va en el pedido
  siguiente): si el proceso muere a mitad de una búsqueda, al volver la repite.
* Una búsqueda que revienta se contesta con el tipo del error y el bot sigue; un 401
  (token inválido) sí lo detiene, porque reintentar no lo arregla. Un 409 es otra
  instancia escuchando con el mismo token (la tarea y una consola a la vez).
* **Lo mantiene vivo una tarea del Programador** (`MTG Price Tracker - Bot`,
  `script_registrar_bot` en `src/programacion.py`), separada de la corrida diaria:
  - Disparo **cada 5 minutos** con `-MultipleInstances IgnoreNew` como guardián: si el
    bot corre, el disparo no hace nada; si murió, vuelve. Un disparo `-AtLogOn` no
    relanzaría tras una caída y además exige administrador.
  - **Sin `-WakeToRun`** (sería tener el equipo siempre despierto), sin tope de duración
    y con `-AllowStartIfOnBatteries -DontStopIfGoingOnBatteries`: por defecto el
    Programador no lanza tareas con batería y mata las que corren al desenchufar.
  - Corre con **`pythonw.exe`**, sin consola, y la salida va a `bot_telegram.log` (se
    acumula entre reinicios, con tope de 5 MB). La redirección se hace **antes** de
    importar `src`, porque el logger toma `sys.stdout` al crearse y con `pythonw` es None.
  - Reinstalar (`--instalar`) detiene la instancia vieja y lanza la nueva: después de
    cambiar el código hay que hacerlo, o sigue corriendo el código anterior.
* **También importa chats de WhatsApp**: un mensaje con documento `.txt`/`.zip` va a
  `atender_chat` en vez de a la búsqueda (ver *Ofertas de WhatsApp*). Baja el archivo con
  `getFile`, rechaza lo que no es `.txt`/`.zip` o pesa más de `MAXIMO_BYTES_CHAT` (10 MB) sin
  bajarlo, y una `ExportacionInvalida` se contesta explicada.
* `escuchar()` baja a WARNING los loggers de los extractores (el avance por carta es ruido
  acá), y eso vale para todo el proceso: las pruebas lo neutralizan para no romper las que
  leen el avance del log.
* **Responde con una imagen** (2026-10-22, `dibujar_busqueda`): la carta de Scryfall (la
  impresión pedida, o la de la mejor compra), la mejor compra en grande con su semáforo y la
  referencia de Card Kingdom, y las ofertas en tabla. Igual que la alerta: leyenda corta
  (`leyenda_busqueda`), botones para ir a comprar (`botones_busqueda`, la mejor primero) y, si
  la imagen falla, el texto de siempre (`formatear_resultado`). La imagen de la carta se baja
  con `portada`, que las pruebas reemplazan para no salir a Scryfall.

## Base de datos y migraciones
* Esquema en estrella: `fact_precios` (hechos) + `dim_cartas` / `dim_tiendas` (dimensiones).
* **El grano de `fact_precios` está declarado y la base lo hace cumplir**: una fila es *una
  oferta por corrida, tienda, impresión y precio*, con un índice único
  (`uq_fact_precios_grano`) sobre esas columnas. El precio va **dentro** de la clave a
  propósito: agregar por impresión y quedarse con el mínimo borraría la dispersión real
  (catlotus lista 10 copias de la misma impresión entre $750 y $4.150, y en el marketplace
  cada vendedor pone su precio). La carga colapsa antes de insertar lo que es literalmente
  indistinguible (`_agregar_al_grano`), sumando las copias en `stock`: un duplicado suelto
  haría fallar el INSERT masivo y se perdería la corrida entera.
* `stock` y `url_oferta` son opcionales y **NULL significa "la tienda no lo publica"**, nunca
  cero ni "sin enlace". No se derivan de un booleano de disponibilidad: una tienda que dice
  "disponible" no está diciendo que haya una copia. Publican la cantidad exacta Cat Lotus, el
  marketplace, cartasmagicsur y Card Kingdom; el resto solo trae el enlace.
* **PRAGMA de SQLite, en `src/db/session.py`** (se aplican por conexión, con un listener sobre
  `Engine` para que las pruebas corran igual que producción):
  `foreign_keys=ON` —estaban declaradas desde el esquema inicial y no se aplicaban, así que
  borrar una tienda dejaba hechos huérfanos sin un solo error—, `journal_mode=WAL` —el
  la app web lee mientras el pipeline escribe desde otro proceso, que es el patrón exacto para
  el que existe WAL— y un `busy_timeout` de 30 s, porque el default de 5 s es corto para el
  INSERT masivo del final de la corrida.
* Tablas de **configuración**, fuera de la estrella: `dim_wishlist` (qué cartas se buscan),
  `dim_mazo` (qué mazos de la wishlist están encendidos),
  `dim_tasa_cambio` (historial de la tasa CLP/USD por fecha de vigencia),
  `dim_tienda_entrega` (cómo llega la carta y cuánto cuesta, una fila por modalidad),
  `dim_token_impresion` (qué impresiones son el token buscado), `dim_oferta_excluida`
  (ofertas rechazadas a mano) y `dim_oferta_impresion` (si una publicación es la impresión
  pedida en la búsqueda puntual). Las dos últimas deciden **qué oferta puede ganar**, no qué se
  busca: el pipeline sigue trayendo todo y el descarte es de la analítica, así que cambiar de
  opinión no obliga a volver a extraer. Las dos
  primeras sacaron del código al diccionario `CARTAS_TARGET` y a la constante
  `TASA_USD_CLP_REFERENCIA`; la tercera sacó de `dim_tiendas` cuatro columnas que no alcanzaban
  para describir la entrega.
* Tablas de **operación**: `dim_ejecucion` (una fila por corrida, con su tasa y su estado),
  `fact_corrida_tienda` (cómo le fue a cada tienda en cada corrida) y `fact_busqueda` (el
  historial de búsquedas puntuales, fuera de la estrella: no alimenta el ranking). La segunda es la que
  permite descartar un snapshot degradado sin descartar la corrida entera.
* `dim_tiendas` hace doble papel: es dimensión de `fact_precios` y además configuración, con
  el flag `activa` y la **comisión** (`comision_pct`) que alimenta el `Precio_Total_CLP`
  (Reglas de Negocio #7). Son atributos de la tienda, no de la corrida: cambian cuando la
  tienda cambia su política, así que viven en la dimensión y no en `fact_precios`. Los costos
  de entrega salieron de acá a `dim_tienda_entrega`, porque no son un dato único por tienda.
* **Alembic es el dueño del esquema.** Todo cambio de columna o tabla se hace con una
  migración (`uv run alembic revision --autogenerate`), no editando `models.py` a solas.
  `Base.metadata.create_all()` en `main.py` existe solo para inicializar una base nueva.
* Cada corrida escribe un `ejecucion_id` (`YYYYMMDD_HHMMSS`); su orden lexicográfico es el
  cronológico, y de eso depende el `MAX(ejecucion_id)` de las consultas analíticas.
  No cambiar el formato. Es además la clave primaria de `dim_ejecucion`, así que tampoco hay
  un id subrogado que invite a ordenar por otra cosa.
* Los índices no son decorativos: la consulta analítica arranca con un `MAX(ejecucion_id)`
  agrupado por tienda sobre la tabla completa, y la tabla crece ~3.200 filas por corrida
  diaria (`ix_fact_precios_tienda_ejecucion`, `ix_fact_precios_carta`).
* Las marcas de tiempo se guardan en **UTC con zona horaria explícita**
  (`datetime.now(timezone.utc)`, no el deprecado `utcnow()`), y se convierten a hora local
  solo al presentarlas.
* Los precios se normalizan a CLP reales al extraer, usando la unidad que declara cada API
  (`currency_minor_unit` en WooCommerce; Shopify `.js` siempre devuelve centésimas).
  No adivinar la escala a partir del valor.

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
  (`ck_pricelist_cache.json` de ~65 MB, `mtg_tracker.db`, `tracker.log`,
  `ultima_corrida_programada.log`, `ultima_renovacion.log`, `ultimo_sondeo.log`, `cache_imagenes.json`, HTML de
  depuración, `publicacion_movil/`, y en `web/` los builds `dist/` y `dist-movil/` y
  `node_modules/`). Van en `.gitignore`.
  Tampoco `chats_whatsapp/`, que no se regenera pero trae nombres y teléfonos de terceros.

## Deuda conocida (actualizar al resolverla)
* `ShopifyExtractor._normalizar` duplica `BaseExtractor._normalizar_nombre`; se mantiene así
  a propósito para no tocar el filtro de Shopify ya validado.
* **huntercardtcg.com responde 200 con lista vacía** para casi toda consulta: su catálogo o
  su buscador están caídos del lado de la tienda. Quedó con 0 filas en la última corrida.
* El **ganador local se elige por precio y preferencia de compra, no por Dólar Efectivo**
  (Reglas de Negocio #4). Sigue sin ser el de mejor indicador: una copia LP más barata puede
  tener peor Dólar Efectivo que la NM de al lado y ganar igual, porque es la que se compra.
  Es defendible —el carrito totaliza lo que vas a pagar— y ahora además la preferencia
  corrige el caso más molesto, que era terminar con una copia en español por unos pesos.
* El usuario dijo que usa **otros criterios de compra que no recordaba** al definir
  `ORDEN_PREFERENCIA`. Los que los datos ya distinguen y quedaron fuera son el acabado
  (descartado a propósito, ver #4), la edición, el stock y la tienda. Cuando aparezca alguno,
  el lugar es `ORDEN_PREFERENCIA` o una clave de desempate en `elegir_mejor_oferta()`.
* La **edición no se empareja** al buscar el benchmark: Card Kingdom la nombra completa
  ("2013 Core Set") y las tiendas locales por código ("M13"), así que dentro de un mismo
  acabado y estado sigue ganando la impresión más barata de cualquier set. Es lo que resuelve
  `dim_edicion` conformada.
* El umbral de cobertura (`UMBRAL_COBERTURA = 0.5`) es un número elegido a ojo. Ya hay con
  qué medirlo: la sección *Salud de las tiendas* de *Evolución* muestra el `Margen` de cada
  tienda (cobertura actual / mediana de sus 10 corridas anteriores, Reglas #2). Al
  2026-11-02 todas están entre 0,93 y 1,11.
* **El benchmark se reconoce por el dominio** (`'cardkingdom' in Tienda`), en la analítica y en
  `tiendas_sin_entrega`. Funciona con un solo benchmark; el segundo pide un flag en
  `dim_tiendas`.
* **Las impresiones publicadas con el nombre traducido se pierden.** En marketplace.scry.cl
  algunos vendedores cargan la carta por su nombre localizado (`anillo solar`,
  `torre de mando`, `befehlsturm`), y el filtro estricto —que compara contra el nombre de
  Scryfall en inglés— las descarta: ~2 de 49 filas en `Sol Ring`, 2 de 11 en
  `Akroma, Angel of Fury`. Es el comportamiento correcto según la regla de igualdad exacta
  (aflojarla traería homónimos), pero deja fuera copias en español que el pipeline sí
  aceptaría. Resolverlo pide una tabla de nombres impresos por idioma (`printed_name` de
  Scryfall), no tocar el filtro.
* Los 403 masivos de las Shopify (paytowin 134, oasisgames 119, reino-eldrazi 101) son
  **todos del 2026-08-20** y no reaparecieron: los resolvió la configuración anti-Cloudflare
  (`HTTP2 = False` + headers de Chrome 124 coherentes). Si vuelven a aparecer, el problema
  es esa configuración, no el backoff. Los 429 de Jumpseller, en cambio, siguieron los tres
  días, y por eso llevan política de reintentos propia.
* **El envío gratis se estima, no se calcula, al comparar cartas sueltas** (Reglas de
  Negocio #7): `calcular_precio_total` decide si el pedido alcanza el umbral multiplicando el
  precio de *esa* carta por la canasta, porque es el único dato de la fila. Donde sí se
  calcula es en `resumen_carrito` (subtotal real por pedido) y en el optimizador de pedido,
  que además elige la asignación con eso en cuenta.
* **Las once tiendas ya tienen su entrega declarada** (cargada a mano el 2026-08-30), así que
  `tiendas_sin_entrega()` no reporta ninguna y la deuda de "todas compiten con envío gratis"
  quedó saldada. Corregirlo reordenó el ranking de arriba abajo: el marketplace pasó de 54 a
  4 cartas de 76 y cardnexus subió de 3 a 28, porque retira gratis en Providencia. El carrito
  bajó de 36 pedidos a 14.
  Falta el `gratis_desde` de las cuatro que cobran despacho: vacío significa **"nunca hay
  envío gratis"**, así que hoy se las trata como si nunca alcanzaras el umbral y quedan
  castigadas de más. La comisión sigue igual: solo marketplace.scry.cl tiene su 5%.
  **Las cuatro sumadas el 2026-10-06** (lacripta, cartaslafortaleza, gameofmagicsingles,
  tiendalacomarca) entraron con despacho a domicilio de **$4.000, el peor caso y no el
  real**: ninguna publica el costo base, lo calcula el checkout. Sí se cargó el envío gratis
  que publican (lacripta desde $50.000, cartaslafortaleza desde $100.000 por Chilexpress).
  gameofmagicsingles despacha desde Concepción (Chilexpress) y tiendalacomarca tiene local
  en San Bernardo (Bluexpress); si alguna resulta tener retiro a mano, se agrega como
  modalidad en *Ajustes → Tiendas y entregas*.
* **El marketplace sigue cargado con el despacho completo ($4.000) como valor por defecto**,
  no con el esperado (la mezcla declarada es 1/2 despacha, 1/4 entrega en PiedraBruja y 1/4 en
  persona, ~$2.000). El zoom por vendedor ya existe (`dim_vendedor_entrega`, Reglas #7), pero
  **está vacío**: al 2026-09-15 hay 75 vendedores vistos y 0 con condición propia. Se llena a
  medida que se les compra; mientras tanto cada vendedor sin fila carga los $4.000.
* **Siete tiendas quedaron con retiro gratis a $0, y el carrito muestra hasta ocho retiros
  distintos como si no costaran nada.** Es la contracara del sesgo que se le corrigió al
  marketplace: allá se penaliza fragmentar en 27 vendedores, acá ocho viajes salen gratis.
  Se evaluó agrupar los retiros por comuna en el carrito —los datos lo permiten, la `comuna`
  está cargada, y serían 3 viajes (Providencia, Las Condes, La Reina) y no 8— y **el usuario
  lo descartó por no ser relevante para decidir qué carta comprar**. Queda anotado para no
  volver a proponerlo sin un motivo nuevo. Si algún día se le pone precio al viaje, hay que
  cobrarlo **una vez por comuna**, no una por tienda.
* **El pase de Cloudflare de Card Kingdom dura menos de un día.** Ya hay una medición: el
  pase minteado el 2026-08-29 a las 22:46 dio 403 (`cf-mitigated=challenge`) en la corrida
  del 2026-08-30 a las 12:46, o sea que no llegó a las 14 h. No alcanza para saber si el
  vencimiento es de horas o si lo mató un cambio de IP, pero sí para descartar que aguante
  días. Por eso existe `scripts/renovar_pase.py`, que ahora estampa `emitido_en` en el
  archivo: con dos o tres renovaciones anotadas se va a poder decir si el pase vence por
  tiempo o si lo mata un cambio de IP, que es la pregunta que sigue abierta. Mientras tanto
  el respaldo funciona: la corrida sigue con el caché anterior y un WARNING que dice su
  antigüedad (Reglas de Negocio #1), así que un pase vencido cuesta frescura del benchmark,
  no la corrida.
  El ciclo completo está verificado de punta a punta el 2026-08-30: el asistente minteó el
  pase y el pipeline bajó el pricelist fresco (72,7 MB) por su camino normal.
  *Lo que sigue sin saberse* es si el pase muere por tiempo o por cambio de IP, y eso lo va
  a responder `emitido_en` con un par de renovaciones anotadas.
  **Desde entonces no se renovó**: las siete corridas entre el 2026-09-01 y el 2026-09-15
  recibieron 403 y midieron contra el pricelist del 2026-08-30. Por eso ahora la fecha del
  benchmark se guarda por corrida y la app web la muestra (Reglas #1).
* **Un token de la wishlist ya no es "cualquier Bird"** (resuelto el 2026-09-17): la
  identidad se declara en `dim_token_impresion`, sembrada desde Scryfall a partir de
  `generado_por`, y las ofertas de otra impresión quedan fuera del ranking y del benchmark
  (ver *Identidad de un token* y Reglas #4). Lo que queda pendiente es que **el filtro es por
  impresión, no por identidad**: dos tokens distintos del mismo set con el mismo nombre
  (`Plant` #6 y #7 de un mismo set de tokens, si existieran) comparten alias y no se pueden
  separar con lo que publican las tiendas. Y el problema general de la **edición de las
  cartas** sigue abierto: `dim_edicion` conformada.
* **Un token publicado pelado es indistinguible de la carta homónima por el nombre**: el
  filtro de las tiendas lo deja pasar y la separación es de la analítica, por edición. Con el
  token identificado y marcado `token_homonimo`, fuera de Card Kingdom solo cuenta el set de
  tokens (ver *Identidad de un token*; caso real: `Coruscation Mage`, 2026-09-26). Lo que
  queda abierto: una oferta de la carta publicada con la edición del set de tokens (error
  del vendedor) seguiría ganando, y un token homónimo con impresión en un set mixto (`PLST`,
  donde también está la carta) no se puede separar por set. El rechazo a mano cubre eso.
* `parsear_atributos_carta` reconocía solo español, japonés y chino: una impresión en
  portugués o italiano caía al idioma por defecto (EN) y pasaba el filtro del pipeline como
  si fuera inglesa. Caso vivo: cardnexus publica un `Demonic Tutor` de Revised **en
  italiano** a $85.990 (`Demonic Tutor [Revised Edition] - Italiano NM`, 2026-09-22) y
  entraba como EN/NM. **Corregido el 2026-10-06**, al sumar gameofmagicsingles, que declara
  el idioma de cada copia (`Sol Ring [FINAL FANTASY Commander] - NM Italian`): ahora se
  reconocen italiano, portugués, alemán, francés, ruso y coreano, en inglés y en español,
  como **palabra entera** (`_OTROS_IDIOMAS`). También cerró una fuga que nadie había visto:
  cartasmagicsur arma su título con "Italiano", "Portugués"... y esas copias también
  entraban como inglesas. Contra las 152.177 filas del pricelist de Card Kingdom ningún
  nombre de carta ni de edición calza con esas palabras; "Phyrexian" queda fuera a
  propósito porque está en el nombre de muchas cartas.
  El error inverso ya está corregido (2026-09-25): el chino se detectaba con la subcadena
  `CHIN`, que calza con "Ma**chin**e", así que una copia inglesa de `[March of the Machine]`
  quedaba como CN y la carga la descartaba en silencio. Ahora es `\bCHIN` (palabra que empieza
  así: Chinese, Chino). Las detecciones de español y japonés siguen siendo por subcadena.
