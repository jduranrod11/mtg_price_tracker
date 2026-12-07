---
paths:
  - "src/extractors/**"
  - "src/pipeline.py"
  - "src/utils/parsers.py"
  - "src/utils/tokens.py"
  - "tests/test_*_filtro.py"
  - "tests/test_reintentos.py"
  - "tests/test_errores_red.py"
  - "tests/test_parsers_idioma.py"
---

# Extractores: arquitectura y filtro local

## Arquitectura de Extractores (`src/extractors/`)

1. **Patrón Factory:** todos los extractores se instancian a través de `ExtractorFactory`
   (`factory.py`) según el dominio de la tienda. Agregar una tienda es agregarla a la lista
   del dominio correspondiente, no crear una rama nueva en el pipeline.
   *Qué* tiendas se recorren ya no se decide en el código: sale de `dim_tiendas.activa`
   (`obtener_tiendas_activas()`), administrable desde la app web (*Ajustes → Tiendas*). `TIENDAS_SEMILLA` en
   `src/pipeline.py` quedó solo como punto de partida para sembrar una base nueva. Dar de
   alta la fila no alcanza: la tienda necesita además su extractor y su dominio en el
   factory. Hay dos niveles de exclusión y conviene no confundirlos: `activa=False` es
   permanente (una tienda caída o sin singles, como estuvo huntercardtcg hasta el 2026-12-07),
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
   app web, búsqueda puntual, identidad de tokens y el catálogo local, `catalogo_scryfall.py`.)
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
   Delays vigentes (por tienda): Shopify 1.5 s, WooCommerce 2.0 s, Cat Lotus 2.0 s, Jumpseller 2.0 s,
   cartasmagicsur 2.0 s, scry marketplace 2.0 s, TCGField 2.0 s.
   Además, por plataforma (`INTERVALO_PLATAFORMA`, entre dos peticiones cualesquiera de sus
   tiendas): Jumpseller 2,5 s, Shopify 1,0 s (provisorio, 2026-11-07), TCGField 2,0 s.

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
   * **Una API GraphQL responde 200 aunque frene o falle** (Shopify Storefront, 2026-11-08).
     `_get_with_retry` hace POST si recibe `cuerpo_json`, y dos ganchos leen el cuerpo:
     `_bloqueo_en_el_cuerpo` (se trata como un 429: pausa, reintento, escalada) y
     `_error_en_el_cuerpo` (fallo definitivo sin reintento, que **sí** cuenta para el
     cortacircuitos: una tienda que corta su API se abandona en vez de parecer sin stock).
   * **Una redirección que no se sigue abandona la tienda a la primera** (2026-11-14). El GET
     sigue las redirecciones; el POST no, y un 301 se trataba como un 5xx: reino-eldrazi se
     mudó a `www.` y dejó Shopify, y su API respondió 301 tres veces por carta, ocho cartas,
     con un "Fallo definitivo" que nunca decía adónde apuntaba. Ahora `_registrar_redireccion`
     la abandona sin reintentar y el log trae el destino. Un GET que **termina en otro
     dominio** sigue funcionando, pero avisa una vez (`_avisar_cambio_de_dominio`): hay que
     actualizar la URL con `cambiar_url_tienda` (`src/db/tiendas.py`), que conserva la fila.
   * **Una página sin el formato esperado lleva su propia racha** (`FAMILIA_FORMATO`,
     2026-11-14). El extractor que la detecta llama a `_formato_no_reconocido` (y a
     `_formato_reconocido` con una página buena). Va aparte porque cada página llega con
     200, que reinicia la racha de su familia: con una sola, una tienda que cambió de diseño
     respondía "bien" siempre y quedaba en cero callada, como el marketplace el 2026-09-18
     durante una semana. La usan TCGField, el marketplace y cartasmagicsur, los que
     distinguen "sin resultados" de "no reconozco la página"; los demás todavía no (deuda en
     `tiendas.md`).

   Para imponer un ritmo propio sin tocar el algoritmo hay dos ganchos vacíos en la base,
   `_antes_de_pedir()` y `_al_bloquearse()`. Los implementa el mixin `RitmoDePlataforma`
   (`src/extractors/plataforma.py`), que usan Jumpseller y Shopify: un intervalo mínimo entre
   dos peticiones cualesquiera a la plataforma (`INTERVALO_PLATAFORMA`) y una pausa compartida
   ante un 429. Al vencer la pausa las tiendas salen de a una, separadas por el intervalo, y no
   en ráfaga; ver `tiendas.md`. Con `ESCALAR_PAUSA` la pausa se duplica si el bloqueo sigue al
   vencer, y la cuenta de bloqueos seguidos va **por familia de petición**, como las rachas del
   cortacircuitos: una búsqueda sana no reinicia la de las fichas (2026-11-08; hoy ninguna
   plataforma separa familias, porque Shopify dejó las fichas ese mismo día). Con
   `PAUSAS_PARA_ABANDONAR` (Shopify 4) se abandonan **todas** las tiendas de la plataforma en
   esa corrida; una petición que esperaba turno o pausa ya no sale (`_get_with_retry` revisa
   `_tienda_caida` antes de cada intento).

   **Un `Retry-After` del servidor manda sobre `BACKOFF_MAX`**, hasta `RETRY_AFTER_MAX`
   (120 s), con el jitter encima. `BACKOFF_MAX` acota lo que adivinamos, no lo que la tienda
   pide. Hasta el 2026-11-07 el `Retry-After: 60` de Shopify se recortaba a 30 s: el
   reintento caía dentro de la ventana y la ficha se perdía igual (paytowin, 190 de 292
   fichas bloqueadas). Medido ese día: dos minutos sin pedirle nada bastaron para que
   respondiera 30 de 30 fichas al primer intento.

   **Cortacircuitos por tienda (`FALLOS_PARA_ABANDONAR`, por defecto 8).** Tras esa cantidad
   de fallos definitivos **seguidos**, `_procesar_tienda` abandona esa tienda y sigue con las
   demás. Existe porque una tienda caída se llevaba la corrida entera de rehén: el
   2026-08-30 cardnexus devolvió `ReadTimeout` en todas las cartas —44 fallos seguidos, cero
   ofertas— gastando la escalera de reintentos completa a 1m25s por carta, con las otras diez
   tiendas ya terminadas y la carga bloqueada esperándola. La carga ocurre al final de todo
   (`asyncio.gather` y recién después `cargar_precios`), así que el costo de una tienda
   muerta lo paga la corrida entera.
   * El contador va **por host, no por instancia**: un mismo extractor atiende varias tiendas
     (Shopify cinco, Jumpseller tres) y que una se caiga no dice nada de las otras.
   * **Una respuesta buena reinicia la racha.** Solo cuentan los fallos consecutivos: una
     tienda que responde de a ratos no se abandona.
   * **Dentro de una tienda, cada familia de petición lleva su racha** (`_familia_peticion`,
     2026-11-07), y basta que una llegue al umbral. Por defecto hay una sola; Shopify separaba
     la búsqueda de las fichas hasta pasar a la Storefront API (2026-11-08), que es una sola
     consulta por carta. Con una sola racha, el `suggest.json` bueno de cada carta la
     reiniciaba y paytowin, con todas sus fichas en 429, perdió 111 búsquedas en 7 horas sin
     abandonarse. El 8 vale también para las fichas, medido igual: en los días de bloqueo
     leve (11-03 y 11-04) la racha de fichas perdidas más larga en una tienda que siguió
     trayendo ofertas fue de 2; en el bloqueo del 11-07, de 14 a 36.
   * **Un 4xx que no es bloqueo no cuenta.** Un 404 es una respuesta legítima de una tienda
     viva, no un síntoma de que esté caída.
   * El 8 está **medido** sobre `tracker.log`, no elegido a ojo: la racha más larga de fallos
     seguidos en una tienda que igual terminó aportando ofertas fue de **2**, contra 44 de
     cardnexus caída y 7 de huntercardtcg. Deja 4x de margen sobre lo peor visto en una
     tienda sana.
   * **Tope de tiempo por tienda** (`SEGUNDOS_MAXIMOS_POR_CARTA` = 30 s × cartas buscadas,
     2026-11-07). El cortacircuitos no ve una tienda lenta pero viva: ese día las cinco Shopify
     avanzaban de a una carta por minuto, intercalando fichas buenas y perdidas, sin la racha de
     8. Como la carga es al final, retenían la corrida entera, y si la tarea programada la mata
     a las 3 h (`LIMITE_HORAS`) se pierden también las tiendas que ya terminaron. Medido sobre
     las corridas completas del 2026-10-06 al 11-02: la tienda sana más lenta fue magic4ever,
     30,1 min para 177 cartas (~10 s por carta); 30 s es 3x eso. Va en proporción a las cartas
     para que una wishlist más grande no lo dispare sola. Con más de ~360 cartas el tope pasa las
     3 h de la tarea y habría que revisar los dos.
   * La tienda abandonada **igual emite su línea de cierre** para el tablero, y lo que
     alcanzó a traer se carga: abandonar no es descartar. Su cobertura baja queda en
     `fact_corrida_tienda` y la analítica decide con eso (Reglas de Negocio #2).

6. **Búsqueda Amplia + filtro estricto local:** los buscadores internos de las tiendas fallan
   con apóstrofes y comas, así que la consulta a la API se hace con la **raíz** del nombre
   (`re.split(r"[',\/]", carta_nombre)[0]` o equivalente) para traer de más, y **el descarte
   se hace en Python**. Dos tiendas consultan distinto porque está medido: el marketplace
   (apóstrofe cambiado por espacio) y cartasmagicsur (nombre completo). El filtro
   estricto local no cambia en ninguna.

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

Al revés, el extractor que recibe idioma, estado y acabado **como datos** los escribe como
título para que la carga los lea con `parsear_atributos_carta`. Ese formato vive junto al
parser, en `titulo_canonico` (`src/utils/parsers.py`), con una prueba de ida y vuelta para
cada idioma × estado × acabado. Exige los códigos ya traducidos y falla con uno
desconocido: nunca se cae a EN/NM. Lo usa TCGField; Cat Lotus, el marketplace,
cartasmagicsur y Jumpseller arman el mismo string a mano (deuda en `tiendas.md`). Medido el
2026-11-14: las 3.289 ediciones de `fact_precios` pasadas por el parser no alteraron idioma,
estado ni acabado en ninguna, así que el ida y vuelta no pierde datos y no hizo falta un
canal estructurado aparte.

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

## Archivos de este tema

| Ruta | Rol |
|---|---|
| `src/extractors/base.py` | Clase base: red, reintentos, normalización y filtro de nombres |
| `src/extractors/*.py` | Un extractor por tecnología de tienda + `factory.py` |
| `src/extractors/plataforma.py` | `RitmoDePlataforma`: intervalo y pausa compartidos por las tiendas de una plataforma (Jumpseller, Shopify) |
| `src/utils/parsers.py` | Extracción de edición/idioma/acabado/estado desde el título de tienda, `titulo_canonico` (el formato inverso) y el marco (`marco_de`, `marcos_en_texto`: benchmark por marco, `dolar-efectivo.md`) |
| `tests/fixtures/` | Respuestas reales de tiendas, recortadas, para las pruebas de parseo (TCGField; WooCommerce de huntercardtcg) |
| `src/utils/tokens.py` | Tokens y emblemas: convención de nombres de la wishlist y su filtro de coincidencia |
