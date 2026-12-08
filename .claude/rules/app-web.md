---
paths:
  - "tests/test_imagen_impresion.py"
  - "src/api/**"
  - "web/src/**"
  - "web/index.html"
  - "web/public/**"
  - "web/vite.config.*"
  - "scripts/servidor.py"
  - "src/runner.py"
  - "src/progreso.py"
  - "src/extractors/base.py"
  - "marca/**"
  - "tests/test_api*.py"
  - "tests/test_progreso.py"
---

# App web

## Reglas de Negocio Críticas (¡NO MODIFICAR SIN AUTORIZACIÓN!)

5. **Imágenes:** las imágenes de las cartas son las del CDN de Scryfall (`cards.scryfall.io`).
   En la app web las resuelve el **servidor** (`/api/imagen`, que redirige al CDN), nunca el
   navegador contra la API: primero con el **catálogo local** (el id de la impresión arma la URL
   del CDN, sin red), y si el catálogo no la sabe (tokens, un idioma que no tiene), con la API
   pública de Scryfall, que pide no pasar de ~10 pedidos/s: van en fila con
   `PAUSA_ENTRE_PEDIDOS` (0,1 s) y quedan en `cache_imagenes.json` 30 días; una respuesta de
   respaldo por falla de red, 429 o 5xx no se guarda.
   La carta de un mazo pide su impresión exacta (`id`, `numero`, `idioma`), que va primero en
   las búsquedas (`analisis-mazos.md`). **Excepción (2026-12-08):** la vista previa de un mazo
   compartido (`src/api/vista_previa.py`) pone en el HTML la URL del CDN directa (`art_crop`,
   armada con `id_del_catalogo` y sin red), porque WhatsApp y Telegram la piden sin sesión y
   `/api/imagen` la exige (`cuentas.md`).
   **Desde el 2026-11-16 el catálogo local va primero** (cambio a Reglas #5 autorizado por el usuario ese día; ver
   *Deuda conocida*): si se sabe la impresión (su id, su set y número o, con ese nombre, la
   inglesa más reciente; con un idioma que el catálogo no tiene sigue a la API), la URL del CDN
   se arma con su id, sin pedirle nada a la API (los tokens siguen por la API). Armar un mazo pedía 99 imágenes en fila,
   Scryfall respondió 429 y eso se guardaba 30 días como un respaldo que apunta a su API:
   faltaban imágenes y Buscar carta fallaba. Ahora un 429 o un 5xx pone la API en pausa
   (`Retry-After`, hasta 5 min), no se guarda, y mientras dura la ruta responde 503. Medido
   con el caché vacío: 86 de 86 imágenes en 5,7 s, y la API respondiendo en 61 ms a la vez.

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
* **Escucha solo en 127.0.0.1**: lanza corridas y abre Chrome en este equipo. Ya no es toda la
  verdad: con `auth.env` tiene usuarios y se abre a los amigos por Tailscale Funnel (decisión del
  usuario, 2026-12-06, ver `cuentas.md`). Sin `auth.env` sigue sin usuarios y solo atiende
  pedidos locales.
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

## Diseño (2026-11-16)

El usuario pidió refrescar la experiencia con la skill `frontend-design` (plugin oficial). Lo
que se decidió, para que los cambios siguientes partan de aquí y no de un rediseño genérico:

* **Paleta "dorso de carta"** (`web/src/index.css`): los neutros tiran al café del dorso de una
  carta de Magic, el acento es el azul de su óvalo y el latón del logo (`--marca`) queda para
  la marca. `--info` pasó de azul a verde azulado para no confundirse con el acento (lo
  encontró `revisor-reglas`). La PWA del móvil (`theme-color`, manifiesto) y la imagen de
  Telegram (`imagenes_telegram.py`) copian los mismos tokens. Antes: gris azulado con
  turquesa, el tablero oscuro de cualquier producto. Los
  colores de estado y la paleta de los gráficos (`--serie-N`) **no cambiaron**: son
  información. Validada contra las superficies nuevas: la paleta de los gráficos pasa igual que
  antes (en claro, las mismas tres bajo 3:1); el texto tenue sube de 3,9 a 4,2:1 en oscuro y de
  3,1 a 3,9:1 en claro. El *Incoloro* de la curva por color es `--tenue`, gris a propósito: el
  validador lo marca por croma (es gris), pero se separa de sus vecinos (ΔE 18,8 en oscuro).
* **Tipografía**: Spectral 600 para `h1`/`h2` y los nombres de mazos (`font-titulo`), una serif
  de pantalla que recuerda al texto de reglas; IBM Plex Sans para todo lo demás, por sus cifras
  tabulares. La app decía "Inter" pero nunca la cargó: caía a Segoe UI. Cinzel sigue solo en
  el nombre de la barra.
* **Un solo elemento llamativo por página.** En el mazo, el arte del comandante (`art_crop` de
  `/api/imagen`, la impresión exacta) detrás de la cabecera, apagado (`--opacidad-arte`) y
  fundido hacia abajo y hacia la izquierda, donde van el título y las cifras (encima de la
  ilustración se leían mal). Las cifras van en una fila con filetes, sin cajas. El resto de la
  página no cambia de estructura.
* **Un elemento entretenido por página**, que además sirva (pedido del usuario al aprobar la
  paleta). En el mazo, la **mano de prueba** (`ManoDePrueba.tsx`, lógica en `lib/mano.ts`):
  baraja el principal, roba siete en abanico, mulligan de Londres (se eligen las que van al
  fondo; el primero es gratis, regla 103.5c de multijugador) y robo por turno (en Commander
  se roba también en el primero). Las tierras se cuentan con la curva del análisis; si la mano
  trae una carta sin catálogo (o no hay análisis), no se dice cuántas son tierras. El reparto
  es la única animación sin clic.
  En **Comprar**, las cinco mejores que hoy están en su **mínimo de 30 días** (`enSuMinimo`,
  el mismo criterio de la columna "vs. mín. 30d") brillan como foil: un arcoíris quieto, y con
  el mouse la carta se inclina y el brillo lo sigue. Lo dicen también en texto ("mínimo 30
  días"): el efecto no es la única señal.
  En **Colección**, la **carpeta** (`Carpeta.tsx`, `lib/carpeta.ts`): nueve bolsillos por
  página, dos páginas abiertas en pantalla ancha y una en el teléfono, las más valiosas
  primero, cada carta en su impresión exacta con su valor debajo; las foil y etched brillan
  (recién cuando la carta cargó: antes el arcoíris aparecía sobre el bolsillo vacío). Se pasa
  de página con botones o flechas y **la hoja gira sobre el lomo** (3D: por delante la página
  que se va, por detrás la que llega, con sombra al pasar de canto); las páginas vecinas se
  precargan para que el reverso no llegue vacío. Al pie, "N mazos" si la copia se mueve entre mazos
  y "≈" si el valor es de otra impresión (como la insignia de la tabla). La tabla sigue al lado
  (*Carpeta | Tabla*, se recuerda en el navegador), con la misma búsqueda, y **sacar una
  suelta se hace desde la tabla**.
  El resto (2026-11-16, ideas del usuario para el deckbox): **lista de Mazos**, cada mazo en
  su deckbox **3D** (`Deckbox.tsx`, caras con CSS), como una caja de Commander real (fotos
  del usuario): casi cúbica, con el comandante tras una ventana de acrílico en el frente, que
  **mira hacia el nombre**, la caja en los colores de su identidad y, por la ventana del
  costado, la pila de cartas que ya tiene, de atrás hacia adelante (`lleno`: lo que no falta,
  sin básicas). La tapa es abatible, con la bisagra en el borde de arriba de la pared trasera:
  con el puntero se levanta hacia atrás y deja ver su forro de gamuza y el mazo enfundado. Las
  caras ocultan su reverso, así que las paredes llevan forro por dentro (sin él, la tapa
  abierta parecía flotar). Descartadas por el usuario: la caja plana con el comandante
  saliendo (lo tapaba y lo mostraba dos veces) y la primera 3D (miraba lejos del nombre, era
  delgada y su tapa no parecía tapa). **La tapa abierta se superpone a la tarjeta de arriba**
  a propósito: el usuario lo prefirió a bajar la caja dentro de su tarjeta.
  Sin lista (o sin comandante), la caja vacía.
  **Actualizar**: cada tienda del tablero es un dorso en miniatura que **se gira** al terminar
  (como una carta usada), y mientras busca dice qué carta (`ultima_carta`; leerla con su
  apóstrofo, "Akroma's Memorial", pidió arreglar `src/progreso.py`). **Buscar carta**:
  la carta espera boca abajo y se da vuelta cuando llegan los precios; la página vacía muestra
  el dorso. **El dorso es el real** (pedido del usuario): `web/src/assets/dorso.jpg`, bajado
  una vez del CDN de Scryfall (`backs.scryfall.io`, 488 × 680, 80 KB) y servido con la app,
  como los símbolos de maná; también en miniatura en Actualizar. Es arte de Wizards en uso de
  fan, no comercial, como el logo: si el sistema se publica, se revisa. **Sondear set**: el
  cuadro del set (`CuadroDelSet.tsx`), cada número con el color de su rareza y lleno si tiene
  oferta, enlazado a la mejor. **WhatsApp**: cada grupo como una saga de `dias_mensajes`
  capítulos, uno por día desde la importación (verde, ámbar desde `dias_aviso`, rojo al
  perder mensajes). **Evolución**: la carta asoma al pasar el puntero por su nombre
  (`CartaAsomada.tsx`, en un portal: las tablas con scroll la recortarían; por nombre, porque
  los movimientos no traen la edición, así que puede ser otra impresión que la del panel). **Ajustes** queda
  sobria a propósito: es una página de trabajo.
  **Armar un mazo** (2026-11-16, pedido del usuario: "mejorar exponencialmente esta vista"):
  la cabecera con el arte del comandante (como la vista del mazo), cifras y una barra de lo
  propio contra lo que hay que comprar; la curva en barras y los roles como medidores con la
  franja piso–promedio; y las 99 en **pilas por tipo** (`PilaDeCartas.tsx`): superpuestas
  mostrando la franja del nombre, la carta sube entera con el puntero, las de comprar con un
  filete del acento y su precio, las propias con ✓. Una pila de más de 16 se reparte en
  columnas (lado a lado en pantalla ancha, una bajo otra en el teléfono); mientras una
  imagen no llega, un marco con el nombre guarda su lugar (sin él la pila se desarmaba: las
  99 imágenes salen en fila por `/api/imagen`). *Visual | Lista* se recuerda en el navegador.
  Con el teclado cada pila es una sola parada (Tab entra, las flechas recorren; `lib/pila.ts`).
  La curva usa alturas en px (en % dentro de la columna se achataban: 10, 11 y 16 iguales, lo
  midió `revisor-reglas`) y su promedio lo manda el servidor con el valor de maná real. Medido
  con el caché de imágenes frío: un pedido a la API lanzado al aparecer el mazo esperó 2,5 s
  (las imágenes visibles ocupan las conexiones del navegador) y después 12 ms; las de más
  abajo se piden al bajar (`loading="lazy"`).
  **Tierras a todo el ancho, por el color que dan** (monocolor en WUBRG, varios colores,
  utilidad, básicas), y la vista **Plano** (`PlanoDeCartas.tsx`, idea del usuario): cada
  hechizo en su casilla por valor de maná y por símbolos de color (`simbolos_de_color` en
  `analisis_mazo.py`: {B}{B}{B} son 3, un híbrido o un phyrexiano uno), con la intensidad de un
  solo tono por cuántas hay. Muestra dónde se carga el mazo (arriba a la izquierda: baratas que
  piden mucho color). Está en armar y como modo *Plano* de la curva de cada mazo.
* **Los símbolos de maná llevan la sombra de Scryfall** (abajo a la izquierda): los círculos
  claros se perdían sobre el fondo claro.
* **Se verifica mirando**, no solo con pruebas: capturas en oscuro, claro y a 390 px de ancho
  (Playwright desde fuera del repo, o el navegador de Orca) contra el servidor de
  desarrollo del worktree (`npx vite --port 5181`). **Es solo para mirar**: su proxy pasa todo
  `/api` a producción, también lo que escribe (Ajustes, armar un mazo, lanzar una corrida), y
  ninguna guardia ve los clics del navegador.
  El corte de la carta bajo la barra (2026-11-16) no lo habría visto ninguna prueba.
* **Al integrar un cambio de diseño** hay que recompilar en producción (`npm ci`, `npm run
  build` y `build:movil` en `web/`): `integrar-worktree` no lo hace, y sin `npm ci` las fuentes
  nuevas no están y `build:movil` falla.

## En el teléfono (2026-12-07)

La app pasó a ser de varios usuarios que entran desde el celular (Fase 2 del feedback de los
amigos). Lo que se decidió:
* **Pestañas abajo** (`Layout.tsx`): Comprar, Buscar, Mazos y Colección van en una barra fija al
  pie, al alcance del pulgar; arriba quedan solo las del administrador. La barra de arriba cortaba
  las secciones a 390 px.
* **Buscar carta**: las ofertas en tarjetas en vez de tabla (la tabla pedía desplazarse de lado),
  sugerencias del catálogo al escribir (`BuscadorDeCarta.tsx`, `/api/coleccion/buscar`; elegir
  una busca de inmediato) y la versión de la carta (`SelectorVersion.tsx`, `?v=` en la URL, ver
  `busqueda.md`).
* **Instalable** (`web/public/manifest.webmanifest`, íconos copiados de `web/movil/publico`):
  **sin service worker a propósito**, porque cada integración cambia el front y un caché viejo
  serviría la versión anterior. Falta probar el login de Google dentro de la app instalada en
  iPhone: la ventana de Google puede abrirse fuera de la app y no volver.

## Claridad para los amigos (Fase 3, 2026-12-08)

Preguntas reales de los amigos («¿qué es costo real?», «el precio lo daría vuelta»). Lo decidido:
* **Conceptos explicados al tocarlos** (`Concepto.tsx` + `lib/glosario.ts`, fuente única de los
  textos): subrayado punteado o un «?», y un globo (`ui/globo.tsx`). El glosario **no repite
  umbrales ni cifras** (viven en `dolar_efectivo.py`, Reglas #4) ni dice «el dólar del día»: la
  tasa es la vigente (Reglas #3) y los colores no siguen a la tasa. La explicación va también como
  `aria-describedby`. En las filas de una tabla «real» es texto: lo explica el «?» del encabezado
  (cien botones iguales serían cien paradas de Tab).
* **Precio de la tienda grande, costo real abajo** (`Precio.tsx`), autorizado por el usuario. Es
  solo presentación: **todo orden, ganador y comparación sigue por `precio_total`** (Reglas #7);
  el encabezado «Precio» de la tabla ordena por el costo real. «vs. mín. 30d» compara costos reales.
* **El globo**: con mouse se abre al pasar, con el dedo al tocar (`(hover: none)`). Escape lo
  cierra **sin propagar** (en captura en `window`), para no cerrar también el panel de la carta o
  *Supuestos*; el desplegable ignora los toques dentro de un `[data-globo]`. Con `hoja`, en un
  teléfono **táctil** sale desde abajo, con `aria-modal` y el foco en su X; con mouse en una
  ventana angosta no (la hoja tapaba la barra y parpadeaba). En el teléfono el `blur` no lo
  cierra: Chrome móvil mueve el foco al tocar y lo cerraba al medio segundo.
* **Las cartas de una barra de la curva o una casilla del plano** (`CartasDelConjunto.tsx`, idea
  del usuario): se calibra por cuántas distintas son, para que 25 no tapen la página: hasta 6 como
  cartas que se leen (una sola, grande), hasta 12 como miniaturas con nombre, más como lista de dos
  columnas con el `art_crop` y scroll (máx. 60vh). Los nombres se anuncian en una región
  `aria-live` (el globo va en un portal que Tab no alcanza).
* **«Dónde comprarlo»** (`DondeComprarlo.tsx`) en vez de la línea «Pedidos:»: una tarjeta por
  pedido (en el marketplace, cada vendedor) con su total con envío, cartas y una barra de cuánto
  pesa; al tocarla, sus cartas con **su parte del subtotal** (`subtotal_clp`: precio − descuento +
  comisión), no el costo real prorrateado: así suman lo del pedido y el envío no se cuenta dos
  veces. Card Kingdom va aparte, punteada («Sin oferta en Chile»).
* **Importador de ManaBox**: los pasos plegables dentro del importador y una zona para tocar o
  soltar el CSV (se rechaza lo que no termine en `.csv`).
* **Nada más ancho que la pantalla** (el «corrido al alejar el zoom» del usuario): se medía con
  `scrollWidth` a 360 px. Lo ensanchaban los botones de un `Aviso` (ahora bajan bajo el texto en
  el teléfono), el `Segmentado` de cinco opciones (ahora con scroll propio) y grids sin
  `grid-cols-[minmax(0,1fr)]` (una tabla interna estiraba la columna). Comprar, Buscar, Mazos,
  Colección, Actualizar y Sondeos quedaron sin desborde.
* **Las páginas del administrador también** (2026-12-08, medidas todas las rutas a 360 px):
  el `GraficoLineas` de Evolución nacía con 600 px y fijaba el mínimo de su columna, así que el
  observador nunca medía menos (ahora `max-w-full` en el SVG y columnas `minmax(0,1fr)`); un
  `<select>` toma el ancho de su opción más larga (el nombre de un mazo: `max-w-full`); y en
  Rechazos la tienda y la oferta bajan bajo la carta en el teléfono. Las tablas anchas de
  Evolución (6 a 8 columnas) y de la wishlist se desplazan dentro de su tarjeta, a propósito.

## Deuda conocida

* ~~El historial de búsquedas sigue mostrando grande el costo real~~ (resuelto el 2026-12-08): la
  comparación trae `precio` y `publicado_antes`/`publicado_ahora` y los muestra grandes, con el costo
  real abajo. La lista del historial solo guarda el total (`fact_busqueda.mejor_precio_total`, sin
  migración por esto): se rotula «costo real».
* **El camino del CDN no es un contrato de Scryfall** (`cards.scryfall.io/<versión>/front/<a>/<b>/<id>.jpg`):
  se dedujo de lo que devuelve su API (comprobado el 2026-11-16 con una carta normal, una de dos
  caras y la K'rrik Phyrexian) y pierde el `?<timestamp>` con que Scryfall renueva su caché. Si
  Scryfall lo cambia, las imágenes del catálogo darían 404 (la pila muestra el marco con el
  nombre); una carta recién anunciada sin imagen da 404 en vez del dorso de Scryfall.

## Archivos de este tema

| Ruta | Rol |
|---|---|
| `src/api/app.py` | App web (FastAPI): arma la API y sirve el front compilado (`web/dist`) |
| `src/api/cache.py` | Caché de lo que la API lee, invalidado por `PRAGMA data_version` y precalentado |
| `src/api/rutas/*.py` | Una ruta por área: `operacion` (estado, corrida, pase), `mercado` (carrito, ofertas, optimizador), `evolucion`, `busqueda`, `sondeos`, `ajustes`, `imagenes`, `whatsapp`, `coleccion`, `mazos` |
| `src/api/serializar.py` | De DataFrame a JSON (NaN, numpy, marcas de tiempo) |
| `scripts/servidor.py` | Levanta la app web en 127.0.0.1 (`--abrir`, `--compilar`, `--puerto`) |
| `web/` | Front: React + TypeScript + Vite. `src/paginas/` (Comprar, Actualizar, Buscar, Sondeos, Evolución, WhatsApp, Mazos, Colección, Ajustes), `src/componentes/`, `src/api/` (tipos y hooks) |
| `marca/` | Logo: el medallón (`medallon.svg`, y `medallon-1024.png` para la foto del bot). El sello chico es `web/public/sello.svg` |
| `cache_imagenes.json` | URLs de imágenes resueltas en Scryfall por la app web (fuera de git, se regenera) |
| `src/api/rutas/imagenes.py`, `tests/test_imagen_impresion.py` | Reglas #5: la imagen de una carta (del catálogo local primero), también por impresión exacta, y los 429 |
| `web/src/componentes/PlanoDeCartas.tsx` | El plano de un mazo: valor de maná contra símbolos de color |
| `web/src/componentes/ui/globo.tsx`, `Concepto.tsx`, `web/src/lib/glosario.ts`, `Precio.tsx` | Fase 3: el globo, los conceptos explicados, el glosario y el precio (tienda arriba, costo real abajo) |
| `web/src/componentes/CartasDelConjunto.tsx`, `DondeComprarlo.tsx`, `Claridad.test.tsx` | Fase 3: las cartas de una barra o casilla, «Dónde comprarlo» y sus pruebas |
| `web/src/componentes/BuscadorDeCarta.tsx`, `SelectorVersion.tsx` | Buscar carta: sugerencias al escribir y la versión de la carta |
| `web/public/manifest.webmanifest` | La app principal instalable en el teléfono (sin service worker) |
| `web/src/componentes/ManoDePrueba.tsx`, `web/src/lib/mano.ts` | Mano de prueba del mazo (barajar, mulligan, robar) |
| `web/src/componentes/Carpeta.tsx`, `web/src/lib/carpeta.ts` | La colección como carpeta de nueve bolsillos |
| `web/src/componentes/PilaDeCartas.tsx` | Las cartas de un mazo en pilas por tipo (armar un mazo) |
| `web/src/componentes/Deckbox.tsx`, `Dorso.tsx` (con `web/src/assets/dorso.jpg`, el dorso real), `CuadroDelSet.tsx`, `CartaAsomada.tsx` (y `elementos.test.tsx`) | El elemento de Mazos, Buscar carta, Sondear set y Evolución |
| `web/src/index.css` | Diseño: los tokens de color (claro y oscuro), las fuentes y el arte de la cabecera del mazo |
| `src/progreso.py` | Traduce el log de una corrida al avance por tienda del tablero |
