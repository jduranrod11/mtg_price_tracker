---
paths:
  - "src/extractors/**"
  - "tests/test_*_filtro.py"
  - "tests/test_parsers_idioma.py"
---

# Tiendas y plataformas: lo medido de cada una

### Tiendas y plataformas

| Plataforma | Tiendas | Fuente de datos |
|---|---|---|
| Shopify | oasisgames, paytowin, gameofmagicsingles, tiendalacomarca | Storefront API (GraphQL `/api/2026-10/graphql.json`, sin token), desde el 2026-11-08 |
| TCGField | reino-eldrazi (Shopify hasta el 2026-11-14, ahora en `www.`) | HTML de `/search?q=` y la ficha de cada impresión que calza (ver *TCGField*) |
| WooCommerce | cardnexus, huntercardtcg, rhysticbazaar, lacripta | `/wp-json/wc/store/products` |
| Cat Lotus | catlotus | API nativa `/api/cards` (paginada) |
| Jumpseller | magic4ever, gamequest, cartaslafortaleza | HTML de `/search?q=`; magic4ever además la ficha (`product-json`) por sus variantes |
| A medida (Next.js) | cartasmagicsur | Datos RSC de `/catalogo?q=` (subcadena sobre el nombre), una oferta por variante con stock |
| Marketplace | marketplace.scry.cl | HTML de `/filtros?nombre_carta=&pagina=N` (tarjetas `article.scry-search-listing`) |
| Card Kingdom | cardkingdom | `ck_pricelist_cache.json` (ver Reglas de Negocio #1) |

Tokens: los venden las tres Shopify, Cat Lotus, magic4ever, el marketplace y Card Kingdom;
WooCommerce, gamequest y cartasmagicsur no (medido el 2026-09-15, ver *Tokens y emblemas*).
reino-eldrazi los vendía en Shopify y en TCGField no los publica: ninguno de sus 277 sets es
de tokens (2026-11-14).

**Shopify se lee por la Storefront API desde el 2026-11-08.** Es la vía que Shopify publica
para que terceros lean el catálogo de una tienda (GraphQL, acceso público sin token para
productos). Una consulta por carta, `products(query: "title:Bolas's AND title:Citadel AND
available_for_sale:true")`, trae los productos con **todas** sus variantes (estado, idioma,
acabado, precio en pesos y `availableForSale`): lo que antes costaba un `suggest.json` más una
ficha `.js` por producto. La razón fue el límite de las fichas (deuda de abajo): con la API,
~950 consultas a 1/s sobre la wishlist en las cinco tiendas no recibieron un solo freno, con la
IP todavía bloqueada para las fichas. **No es un rodeo del límite**: misma IP, misma huella, la
puerta documentada para leer, y ~10 veces menos peticiones. Si esta API también frena (429, 430
o `THROTTLED` en el cuerpo con 200), se respeta con la misma pausa y el mismo corte.
Calidad, medida ese día contra lo que traían `suggest.json` + `.js`:
* **Mismas ofertas:** en las cartas que la corrida de las 19:00 alcanzó a traer completas, 58 de
  58 idénticas (precio, edición, idioma, acabado, estado). Contra la corrida sana del 11-02, 324
  variantes en común, todas con los mismos atributos (160 cambiaron de precio en 6 días), y las
  10 que faltaban estaban agotadas o se había vendido esa variante (verificado una por una).
* **Más tokens:** ~120 ofertas de más, todas de tokens de nombre común (`Spirit Token`, `Hero
  Token`): la sugerencia devolvía 10 productos como máximo y la API pagina.
* **Lo que no trae:** el stock exacto (`quantityAvailable`) pide un permiso que da la tienda;
  la ficha `.js` tampoco lo traía.
Decisiones que conviene no deshacer:
* **Por palabras del título, no el `search` libre.** El `search` de la API ordena por relevancia
  difusa: en tiendalacomarca devolvía hasta 1.000 productos para muchas cartas, y una
  coincidencia real de `Spirit Token` quedaba en la posición 59, entre ruido. Por título, la
  wishlist entró en **una página por carta** con las mismas coincidencias.
* **Los tokens se consultan sin su marca** (`consulta_token`): `Spirit (002/016) [Ultimate
  Masters Tokens]` no dice "Token" en el título.
* **`first: 100` variantes**: paytowin tiene productos con 40 (con 30 se perdían).
* **Una carta entera o nada**: si se pierde una página, la carta no se carga en esa corrida
  (con las fichas, `Overgrown Tomb` de reino-eldrazi se cargó el 11-08 con una variante menos).
* `VERSION_API` vence a los ~12 meses (Shopify responde con la más vieja vigente): al subirla se
  mide de nuevo.

**Antes, Shopify se aceleró pidiendo menos, no pidiendo más rápido** (histórico, camino
reemplazado el 2026-11-08). `suggest.json` ya trae el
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

**Una edición de cardnexus puede llegar partida en varios términos, y la Store API los
devuelve en orden alfabético** (2026-11-15). La tienda cargó la edición de `sol-ring-28`
(SKU `40K 250`) con coma, "Warhammer 40,000 Commander", y la API la trae como
`['000 Commander', 'Warhammer 40']`. La otra impresión, `sol-ring-16`, vino entera
("40.000", con punto). rhysticbazaar, también WooCommerce, trae esa misma edición con la
coma entera, así que depende de cómo la tienda cargó el atributo, no de la plataforma. El
extractor tomaba el primer término en la ficha y el último en el hijo, así que la oferta
salía como "000 Commander". **No afectaba al Dólar Efectivo**: la edición no entra al cruce
con Card Kingdom (`dolar-efectivo.md`), que además llama a ese set "Universes Beyond:
Warhammer 40,000". Sí afectaba lo que se muestra y `_edicion_calza` (`src/busqueda.py`), que
compara contra el set de Scryfall, "Warhammer 40,000 Commander".
Ahora los dos caminos pasan por `_unir_terminos_edicion`. Si un término empieza con un grupo
de miles ("000 ...") y el otro termina en dígito, los une con coma sin espacio ("Warhammer
40,000 Commander", que `normalizar_edicion` iguala a la forma con punto). Exigir el grupo de
miles evita pegar "2X2" con "Double Masters 2022". Fuera de ese caso los une con ", " en el
orden de la API: una edición completa en otro orden sirve más que la mitad. La prueba usa los
cuatro productos reales de esa respuesta. **El historial no se reescribió**: las 119 filas de
cardnexus con "000 Commander" (del 20260922_220002 al 20261114_165413) quedan así, y en la
serie histórica esa impresión aparece con dos ediciones. La foto vigente se corrige con la
próxima corrida.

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

### TCGField (reino-eldrazi, desde el 2026-11-14)

**reino-eldrazi dejó Shopify por TCGField y se mudó a `www.`** el 2026-11-14 (o poco antes): la
corrida de ese día la abandonó 0/158, porque su Storefront API respondía 301 hacia `www.` y,
detrás, ya no había Shopify (403). Se reconoce por `cdn.tcgfield.com` y el tema "Field 2026".
No hay API pública: el JavaScript solo habla con el carrito, `/search.json` es 404 y
`/search/suggest.json` trae un precio "desde" por impresión, sin variantes. Medido ese día:
* **El listado `/search?q=` engaña; la ficha no.** Cada tarjeta es una impresión con una fila
  por estado, y muestra el idioma y el acabado "preferidos" con las unidades de **todas** sus
  variantes sumadas. Sus botones dicen `nonfoil` siempre (`Teferi's Protection` 2X2 N.º 32 es
  foil). `Bot Bashing Time` decía "13 normales a $350" y eran 11 normales y 2 foils a $490;
  la SLD N.º 1691 de `Teferi's Protection`, "3 normales a $48.440" y eran 1 normal y 2 foils a
  $50.453; `Indebted Spirit` escondía una copia en español. Por eso se pide la ficha de cada
  impresión que calza con stock, y de ella solo el bloque del producto (`article.v-carddetail`
  → `buy-table`): abajo trae ocho tarjetas recomendadas con botonera propia.
* El listado viene **por relevancia** (pagina de a 24): sobre la wishlist entera, la
  coincidencia más tardía fue la **posición 2** y ninguna carta pidió página 2. La cola de 6
  para seguir paginando tiene margen.
* `robots.txt` solo permite las páginas 2 a 10 del listado y con `page=N` **al final** de la
  URL: el extractor lo arma así y topa en 4.
* No expone el tratamiento (borderless, showcase): el párrafo existe vacío y oculto. Sí el
  set (de la ruta, `/cards/mtg/2x2/...`) y el número de coleccionista. La Shopify guardaba la
  edición **vacía**; ahora va el código, como el marketplace y cartasmagicsur.
* No publica tokens (ningún set de tokens entre sus 277).
* **Corrida de validación** sobre las 158 cartas de la wishlist, sin escribir en la base:
  42 cartas con stock y 63 ofertas (19 foils, 11 en español, stock exacto por variante) en
  **10,9 min**, con 211 peticiones (158 listados + 53 fichas), todas 200, sin un 429. Contra
  la última corrida sana de la Shopify (2026-11-12, 44 cartas): 40 en común; faltan
  `On an Adventure Token` (no hay tokens) y `Jace, Reality Sculptor` y `Authority of the
  Consuls` (no aparecen ni en la sugerencia), y aparecen `Godsend` y `Krark-Clan Ironworks`.
  Los precios se movieron con la migración (`Skullclamp` $119.990 → $84.990, `Tezzeret,
  Cruel Captain` quedó solo en foil a $139.990).

## Deuda conocida (actualizar al resolverla)

* **Mejoras del 2026-11-14 que quedaron solo en parte de los extractores**, para replicar:
  - *Racha de formato* (`_formato_no_reconocido`): la usan TCGField, el marketplace y
    cartasmagicsur. Jumpseller (un listado sin `article` corta callado), WooCommerce y Cat
    Lotus (un JSON sin la forma esperada) todavía devuelven cero como si no hubiera stock.
    Cada uno necesita su marca de "sin resultados" medida contra la tienda, como el
    `v-empty` de TCGField o el contador del marketplace.
  - *`titulo_canonico`*: Cat Lotus, el marketplace, cartasmagicsur y Jumpseller arman el mismo
    string a mano. Pasarlos es mecánico y sus pruebas actuales fijan el resultado.
  - *Una carta entera o nada*: Shopify y TCGField descartan la carta si pierden una página o
    una ficha. magic4ever no: si se pierde la ficha, `_variantes_de_ficha` devuelve `[]`
    igual que una ficha sin variantes y se carga el precio "desde" del listado como
    Inglés NM, que es justo el error que la ficha corrige. En `tracker.log` no pasó nunca
    (cero fichas de magic4ever perdidas desde el 2026-08-13), pero la puerta está abierta.
* **Mudar una tienda no tiene botón**: `cambiar_url_tienda` (`src/db/tiendas.py`) se llama a
  mano; *Ajustes → Tiendas* solo activa y desactiva. Y la plataforma sigue elegida por dominio
  en el factory: si una tienda cambia de plataforma sin cambiar de dominio, hay que mover su
  dominio de lista (el log lo deja ver con la redirección o la racha de formato).

* **El límite de tasa de Shopify es de la plataforma, por IP, como el de Jumpseller** (medido el
  2026-11-07). Las cinco tiendas Shopify recibieron su primer 429 con 8 s de diferencia
  (12:47:13 a 12:47:21), y en 34 de 85 minutos estuvieron bloqueadas las cinco a la vez. Ese día
  hubo 1.721 respuestas 429 en las Shopify, contra cero del 2026-10-06 al 11-02 con las mismas
  cinco tiendas; casi todas en las fichas `.js` (paytowin: 2.595 contra 80 en `suggest.json`),
  con `Retry-After: 60` y el cuerpo "You have sent too many requests". El primero de la historia
  es del 2026-11-03 09:43, en una corrida normal y sin cambios de código: el cambio es de Shopify.
  Antes de la corrida del 11-07 había corrido un sondeo en paralelo con otra corrida (10:23 a
  11:16, que también recorre las Shopify y afkstore), así que no está claro si el límite bajó o
  si la IP quedó castigada. **Aplicado ese día, en dos pasos:**
  1. Respetar el `Retry-After` completo (`RETRY_AFTER_MAX`) y que un 429 pause a las cinco.
     Medido en la corrida `20261107_234349`: a los dos minutos las cinco se bloquearon igual, y
     al vencer cada pausa salían juntas y la ráfaga provocaba el 429 siguiente. De 20:46 a 20:50
     las cinco avanzaron 6 cartas entre todas; se canceló.
  2. Un ritmo único para la plataforma (`INTERVALO_PLATAFORMA` = 1,0 s, ~1 petición/s entre las
     cinco), con el mismo mixin que Jumpseller (`RitmoDePlataforma`). **Es provisorio**: sale de
     que ~2,5 peticiones/s ya no caben y ~0,47 de una sola tienda sí, no de una medición del
     umbral. Si en corridas completas sigue habiendo 429, se sube el intervalo; bajarlo es subir
     la carga y no se hace sin medir.
  3. Medido en la corrida `20261107_235321` (con 1 y 2): las cinco se bloquearon igual a los
     2,3 min, y cada reintento tras 60-72 s de silencio total de la plataforma volvió a recibir
     429. En 15 minutos las cinco avanzaron 13 cartas entre todas; se canceló a los 23 min con las
     demás tiendas terminadas. Que el bloqueo llegue a los ~2,2 min tanto a ~2,5 como a ~1
     petición/s, y que el 11-05 y el 11-06 corrieran sin un 429, apunta a que **la IP quedó
     castigada** tras los ~2.600 429 del día, no a un límite fijo de tasa. Se agregó: la pausa
     **escala** si el bloqueo sigue al vencer (`ESCALAR_PAUSA`: 60, 120, 240, hasta 300 s; una vez
     ~2 min de silencio bastaron) y un **tope de tiempo por tienda** (Arquitectura #5), para que
     Shopify no retenga la corrida entera. Si con la IP descansada siguen los 429, el próximo paso
     es subir `INTERVALO_PLATAFORMA`.
  4. **No es la huella de headers** (diagnóstico pedido por el usuario, 2026-11-07 21:32, sin
     intención de usarlo para saltarse el límite). Misma IP, mismo cliente httpx, misma ficha, con
     5 s entre cada una: headers del proyecto (Chrome 124) → 429; un Chrome 157 coherente → 429;
     de nuevo los del proyecto → 200. El `User-Agent` no cambia nada: el límite es por IP, y en ese
     momento se estaba levantando, ~16 min después del último golpeteo fuerte. Que pase una
     petición y la de 5 s antes no calza mejor con un cupo que se recarga de a poco que con un
     castigo de duración fija. No hace falta repetir la prueba.
  5. **El castigo duró ~22 h y no se levanta con un día de descanso** (2026-11-08). Una vigía
     probó una ficha cada 20 min hasta las 23:04 (todas 429) y el PC se suspendió de 23:28 a
     10:46, así que no hay hora exacta. A las 10:48, tras ~11 h sin una sola petición, la ficha de
     paytowin seguía en 429 mientras `suggest.json` y la portada de las cinco, y las fichas de las
     otras cuatro, daban 200; a las 10:50 la de paytowin también. No es una cuota diaria que se
     reinicie a medianoche UTC (21:00 de Chile): a esa hora y después seguía el 429. La corrida
     de las cinco lanzada a las 10:51 (`INTERVALO_PLATAFORMA` 1,0 s) se bloqueó entera a los
     **2,1 min**, igual que las de la noche a ~2,5 y ~1 petición/s, y se canceló a los 8 min con
     10-19 cartas por tienda. O sea: con la IP marcada cabe una ráfaga corta, la tasa no es lo que
     decide, y una corrida más solo suma 429. `suggest.json` **no trae las variantes** (`variants`
     viene vacío también con `resources[options][fields]`), así que la ficha `.js` no se puede
     saltar sin perder estado, idioma y acabado.
     Se corrigió que la escalada de la pausa nunca pasara de 2 (cada búsqueda con 200 reiniciaba
     la cuenta de las fichas; ahora va por familia, como las rachas) y se agregó el corte por
     plataforma: **al cuarto bloqueo seguido (60 + 120 + 240 s de silencio) se abandonan las
     cinco** en esa corrida (`PAUSAS_PARA_ABANDONAR`), en vez de que cada una siga una hora a una
     carta por minuto. Mientras dure el castigo, cada corrida diaria le cuesta a Shopify ~10 min y
     unos pocos 429, y la analítica sigue con el último snapshot sano de cada tienda (Reglas #2).
  6. **Resuelto cambiando de fuente, no de ritmo** (2026-11-08). La corrida de las 19:00, con la
     IP descansada desde la mañana, se bloqueó a los 2 min igual que las anteriores; después
     pasaba una ficha suelta cada pausa (una carta cada 3-4 min por tienda) y el corte de
     plataforma recién saltó a las 19:27, con 13-22 cartas de 119 por tienda. Se pasó a la
     Storefront API (arriba): ninguna ficha `.js`, una consulta por carta. Ya no hace falta saber
     si el castigo de las fichas se levanta.
  El sondeo de un set recorre afkstore con la misma instancia que las Shopify del sistema, para que
  comparta la pausa.

* `ShopifyExtractor._normalizar` duplica `BaseExtractor._normalizar_nombre`; se mantiene así
  a propósito para no tocar el filtro de Shopify ya validado.
* **huntercardtcg volvió con singles y se mudó a `www.`** (medido el 2026-12-07; antes respondía
  200 con lista vacía). Salía en 0 por dos cosas: la Store API del dominio sin `www.` responde
  301, y sus títulos traen las variantes entre paréntesis y el resto con guiones largos
  (`Dwarven Warriors (Borderless) (Dwarvish) (Foil) – #93 – Mythic – Inglés`), sin
  `attributes`. Medido sobre 1.677 de sus singles ese día:
  - **Paréntesis**: solo Foil (1.000), Borderless (251), Surge Foil (79), Extended Art (75),
    Showcase (73) y Dwarvish (10). `_limpiar_nombre` recorta **solo esa lista cerrada**
    (`_VARIANTES_ENTRE_PARENTESIS`, más Foil Etched): la primera versión recortaba cualquier
    paréntesis y `revisor-reglas` encontró que "Unearth (Theme)" calzaba con "Unearth". Lo
    recortado vuelve al título (`_detalle_del_titulo` sin atributos, `_variantes_recortadas`
    con ellos, para que un "(Foil)" no se lea Normal en ninguna tienda WooCommerce).
  - **Idioma y estado**: todo en inglés y **no publica el estado**: se toma NM, el defecto del
    parser.
  - **Edición**: solo por subcategoría de *Singles MTG* (`_edicion_por_categoria`, último
    recurso, después de la ficha de cardnexus): había *The Hobbit* y *Marvel Super Heroes*; el
    resto cuelga directo de *Singles MTG* y queda sin edición. `otras-ediciones-mtg` se ignora.
  - **Nombre alternativo primero**: `Grimm Fate – Beast Within (Borderless) – #75` se corta en el
    primer guion largo y queda "Grimm Fate": Beast Within no la encuentra (se pierde, no se
    confunde).
  - **477 en stock** en todo *Singles MTG*; lo agotado viene con `is_in_stock: false` y precio 0
    (Sol Ring: 12 publicaciones, todas agotadas).
  La URL pasó a `https://www.huntercardtcg.com` con `cambiar_url_tienda` al integrar el arreglo.
* **Las impresiones publicadas con el nombre traducido se pierden.** En marketplace.scry.cl
  algunos vendedores cargan la carta por su nombre localizado (`anillo solar`,
  `torre de mando`, `befehlsturm`), y el filtro estricto —que compara contra el nombre de
  Scryfall en inglés— las descarta: ~2 de 49 filas en `Sol Ring`, 2 de 11 en
  `Akroma, Angel of Fury`. Es el comportamiento correcto según la regla de igualdad exacta
  (aflojarla traería homónimos), pero deja fuera copias en español que el pipeline sí
  aceptaría. Resolverlo pide una tabla de nombres impresos por idioma (`printed_name` de
  Scryfall), no tocar el filtro.
* Los 403 masivos de las Shopify (paytowin 134, oasisgames 119, reino-eldrazi 101, cuando era Shopify) son
  **todos del 2026-08-20** y no reaparecieron: los resolvió la configuración anti-Cloudflare
  (`HTTP2 = False` + headers de Chrome 124 coherentes). Si vuelven a aparecer, el problema
  es esa configuración, no el backoff. Los 429 de Jumpseller, en cambio, siguieron los tres
  días, y por eso llevan política de reintentos propia.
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

## Archivos de este tema

| Ruta | Rol |
|---|---|
| `src/extractors/scry_marketplace.py` | Marketplace scry.cl: tabla server-side, decenas de vendedores |
| `src/extractors/tcgfield.py` | TCGField (reino-eldrazi): listado + ficha por impresión, HTML |
| `tests/fixtures/tcgfield/` | HTML real de reino-eldrazi (2026-11-14), recortado, para sus pruebas |
| `tests/fixtures/woocommerce/` | Respuestas reales de la Store API de huntercardtcg (2026-12-07), recortadas |
