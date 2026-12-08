---
paths:
  - "tests/test_cartas_dobles.py"
  - "src/nombres.py"
  - "src/db/nombres.py"
  - "scripts/unificar_nombres.py"
  - "tests/fixtures/cartas_dobles/**"
  - "src/db/catalogo.py"
  - "src/db/wishlist.py"
  - "src/db/coleccion.py"
  - "src/db/mazos.py"
  - "src/busqueda.py"
  - "src/sondeo_set.py"
  - "src/db/wishlist.py"
  - "src/mazos.py"
  - "src/identidad_tokens.py"
  - "src/db/impresiones.py"
  - "src/db/exclusiones.py"
  - "src/utils/tokens.py"
  - "src/api/rutas/ajustes.py"
  - "scripts/sembrar_catalogo.py"
  - "tests/test_wishlist.py"
  - "tests/test_mazos.py"
  - "tests/test_identidad_tokens.py"
  - "tests/test_impresiones_token.py"
  - "tests/test_tokens_filtro.py"
  - "tests/test_cartas_inactivas.py"
---

# Catálogo: wishlist, mazos e identidad de tokens

## Catálogo de cartas y convenciones de nombres
El catálogo objetivo vive en la tabla **`dim_wishlist`** (`carta_nombre`, `activa`, `tipo`), no
en el código: el pipeline la lee al arrancar con `obtener_wishlist_activa()` y aborta con
`WishlistVacia` si no hay ninguna carta que buscar. Se administra con `src.db.agregar_a_wishlist()`,
`desactivar_carta()` y `marcar_en_coleccion()`; `scripts/sembrar_catalogo.py` deja el catálogo
inicial de 117 cartas y es idempotente.

### Mazos de varias personas (2026-11-08)

Una carta puede estar en **varios mazos, de varias personas**. Hasta esa fecha cada carta tenía
UN mazo (`dim_wishlist.mazo`) y su `activa` mezclaba "ya la compré" con "ya no la sigo": al
importar el mazo de un amigo, las cartas repetidas se quedaban con el tuyo y se perdía que él
también las necesitaba. El modelo separa tres cosas:

| Tabla | Dice |
|---|---|
| `dim_mazo` | El mazo: nombre (único), **dueño** (una etiqueta, "Pepe" por defecto; la app no tiene cuentas), `fuente_url` de Moxfield/Archidekt, interruptor, `armado_utc` (F3: null es "en diseño") y el bracket de Moxfield (F4) |
| `dim_mazo_carta` | Qué cartas trae cada mazo, con su sección; `en_mazo` falso es "salió del mazo" |
| `dim_mazo_entrada` | El mazo entero como lo trae la fuente: cantidades, básicas e impresión, y `editada` si se corrigió a mano (F3, `coleccion-mazos.md`) |
| `dim_coleccion` | Qué cartas ya tiene cada persona, marcado a mano: el "ya la compré" |
| `dim_copia` | Lo que cada persona tiene de verdad: de ManaBox, de un mazo armado o carta suelta (`coleccion-mazos.md`) |

* **Los dueños son "Pepe" y "Mari"** (el usuario y su novia, 2026-11-15). Hasta ese día el
  usuario era "Yo": la migración `c3f9a7d2e418` pasó a "Pepe" sus 13 mazos y sus 173 cartas de
  la colección. El `server_default` de `dim_mazo.dueno` sigue en 'Yo' (cambiarlo reconstruye la
  tabla, y `dim_mazo_carta` le apunta con ON DELETE CASCADE); el ORM manda siempre el valor.
* **Una persona "la tiene"** (`quien_la_tiene`) si la marcó a mano (`dim_coleccion`) **o** tiene
  una copia importada que no sea proxy (`dim_copia`). Lo importado de ManaBox apaga solo lo que
  sus mazos piden; quitarle a mano la marca a una carta que trae su colección importada da error
  (se quita volviendo a importar la lista sin ella).
* **«La compré» también la apaga** (2026-11-21, `compras.md`): con impresión del catálogo suma
  una copia a la lista manual «Compras» (con el nombre de la wishlist, para que `quien_la_tiene`
  calce); sin catálogo (tokens) deja la marca de `dim_coleccion`. Anular la compra quita lo que
  sumó, y la carta vuelve a buscarse si alguien la necesita. `impresiones_para_edicion`
  (`src/db/catalogo.py`) ordena las impresiones de una carta con las de la edición de la oferta
  primero.
* **Una carta está pendiente para una persona** si está en algún mazo encendido suyo y no la
  tiene. **Se busca** (`se_busca`) si su interruptor está encendido y está pendiente
  para alguien; una carta sin mazos (suelta) o un token depende solo de su interruptor, y una
  que salió de todos sus mazos ya no la pide nadie. La consulta de precios repite la regla en
  SQL (`Membresias` / `MazosPorCarta`): las dos tienen que coincidir.
* **Una copia por persona alcanza para todos sus mazos** (decisión del usuario: la carta se
  mueve entre mazos). Por eso la colección es de la persona, no del mazo; y no es de la carta,
  porque eso era lo que fallaba: comprar tu Sol Ring apagaba el que necesita el mazo de un amigo.
* **Por ahora es trazabilidad, no un carrito por persona** (decisión del usuario): el carrito y
  el optimizador siguen comprando una copia por carta. La analítica expone `Mazo` (los mazos que
  la piden, unidos por ` · `) y `Necesitan` (a quiénes les falta, por coma); con dos o más
  personas la carta se marca **compartida** en Comprar y en Ajustes, para comprar una por cada
  una o avisar. Si eso no alcanza, el paso siguiente es un carrito por persona.
* El filtro por mazo de Comprar trae la carta si **alguno** de sus mazos está elegido. Por eso
  un nombre de mazo no puede llevar ` · ` ni un dueño una coma: son los separadores.
* **Un mazo mal importado se corrige en *Ajustes → Wishlist → Mazos***: el lápiz le cambia el
  dueño (`cambiar_dueno_mazo`) y el basurero lo borra, con confirmación (`borrar_mazo`, caso
  real del 2026-11-08: un mazo propio cargado con el nombre de otra persona). Desde el
  2026-12-07 el dueño también lo borra desde *Mazos* (`cuentas.md`). Borrar saca el
  mazo y su lista, no las cartas: las que **solo** estaban en él quedan con `activa` falso,
  porque sin mazo pasarían a ser sueltas y se seguirían buscando. La colección no se toca.
  **Quedan marcadas `apagada_por_mazo`** (migración `f2a7c4d81b36`, decisión del usuario del
  2026-12-07): volver a importar un mazo que las trae las **reactiva solas** (`reactivadas` en
  el resultado, visible solo para el administrador). Antes quedaban apagadas en silencio, y con
  los amigos borrando sus mazos eso dejaba sin buscar el mazo que Mari reimportara. Lo apagado
  a mano (interruptor de *Ajustes*, `desactivar_carta`) no se marca; cualquier interruptor a mano
  limpia la marca. Una carta que ya estaba apagada a mano no se marca al borrar. **Desde el
  2026-12-07 casi no cambia nada**: una carta de mazo se busca esté como esté `activa` (queda
  latente y vuelve a contar solo si la carta se queda sin mazos), así que reactivarla solo deja
  la wishlist como estaba antes de borrar.
* `activa` quedó como "seguir la carta", y **desde el 2026-12-07 solo para las cartas sin mazo
  (sueltas y tokens)**. Decisión del usuario con la app abierta a amigos: «mis decisiones en
  ajustes no debieran afectar la experiencia de los usuarios». Medido ese día: 35 cartas de los
  mazos de Mari y Adriano (Sol Ring, Path to Exile, Grave Titan...) no se buscaban porque Pepe
  las había apagado antes de la colección. Ahora una carta de mazo se busca si está pendiente
  para alguien (`se_busca` y la columna `Activa`, con el mismo predicado), *Ajustes* no le
  muestra interruptor ("por sus mazos") y `PATCH /api/ajustes/wishlist/{id}` responde 409. Cada
  persona dice "ya la tengo" (la colección, un botón por persona en cada carta) o pausa su
  mazo. La migración `a3d9e6f1c072` pasó las apagadas de los mazos de Pepe a marcas suyas para
  que su carrito no cambiara: medido, no agregó ninguna (las 70 ya estaban en su colección);
  la corrida pasó de 217 a 252 cartas (Mari de 79 a 88 buscadas, Adriano de 59 a 87, Pepe 77).
* La migración (`b7e4c2d9f150`) convirtió cada `mazo` en un mazo de "Yo" y cada carta de mazo
  desactivada en una carta de la colección de "Yo", reactivada. Medido sobre la base real: busca
  exactamente las mismas 119 cartas que antes, y el downgrade vuelve al estado anterior. Borra la
  columna con `ALTER TABLE ... DROP COLUMN` y no con `batch_alter_table`: reconstruir
  `dim_wishlist` choca con las claves foráneas que ahora le apuntan. Cualquier migración futura
  que reconstruya `dim_wishlist` tiene el mismo problema.

`dim_wishlist` es configuración, no dimensión de hechos: `fact_precios` sigue apuntando a
`dim_cartas`, que conserva cartas ya retiradas de la wishlist pero con historial de precios
(por eso `dim_cartas` tiene más filas que la wishlist). Desactivar una carta la saca de las
próximas corridas sin tocar su historial.

**Lo que ya no se busca deja de ofrecerse para comprar al instante** (comprada por todos los
que la necesitan, o desactivada). Sacarla de las próximas corridas no alcanzaba, porque el
snapshot vigente de cada tienda es su última corrida sana y puede ser de antes. La consulta de
precios expone `Activa` (la regla de `se_busca`; una carta sin fila en la wishlist tampoco se
busca) y `solo_activas()` filtra con eso. Es configuración y no historial, como la tasa o la entrega.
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
Wishlist → Mazos*. Una carta de mazo se busca y se ofrece si **algún mazo encendido** la pide y a
su dueño le falta (su fila de la wishlist ya no decide, ver arriba):
`obtener_wishlist_activa`, `listar_wishlist(solo_activas=True)` y la columna `Activa` de la
consulta de precios cruzan con `dim_mazo`, así que lo respetan el pipeline, el carrito, el
optimizador, el reporte, las alertas y el conteo de cartas activas. Decisiones:
* **Es un flag aparte y no un "desactivar todas sus cartas"**, porque dicen cosas distintas:
  "ya la compré" es de la persona (`dim_coleccion`) y el mazo es "este mazo no me importa por
  ahora". Encendido de nuevo, cada carta queda como estaba.
* Desde el 2026-11-08 todo mazo tiene fila (es la entidad): darlo de alta con una carta lo crea
  encendido. Apagar un nombre que no existe es un error, no una fila huérfana. Los tokens no
  tienen mazo y no los alcanza.
* Una carta dada de alta en un mazo apagado, o que su dueño ya tiene, no se busca, y la app lo
  avisa.
* No hay selección de mazos por corrida (como `--tienda`). Si hiciera falta, la cobertura ya
  se mide como razón sobre las cartas buscadas: acotar la lista no haría ver degradada a una
  tienda.

La lista de tiendas sigue en `src/pipeline.py` (`TIENDAS_TARGET`), porque el motor de cada una
lo decide `ExtractorFactory` por dominio.

* Los nombres se escriben **exactamente como en Scryfall**, que es también como los guardan
  las tiendas.
* Las cartas dobles, transformables y split usan ` // ` (doble barra con espacios), nunca
  ` / `. Un nombre con una sola barra no calza con ninguna tienda y la carta desaparece del
  seguimiento en silencio. **Se guardan con su nombre oficial** (2026-12-08, *Nombre oficial*
  abajo): una doble por su cara de adelante, una split con sus dos mitades.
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
completo* de Administración deja elegir. Desde la F3 (`coleccion-mazos.md`) se guarda además
el mazo entero, con básicas, cantidades e impresión, en `dim_mazo_entrada`. Reglas que conviene no deshacer:
* **Una carta que ya estaba queda también en este mazo** (2026-11-08; antes se dejaba con el
  suyo para no "robársela", y se perdía que el mazo nuevo la necesitaba). No se toca su
  `activa`, que no decide por los mazos (2026-12-07). Se elige el **dueño** del mazo, y
  el resultado avisa las cartas que **también le faltan a otra persona**.
* **Volver a importar sincroniza**: el mazo se reconoce por su URL (o por su nombre, si no
  tiene; así los mazos de antes de la migración se vinculan al importarlos una vez). Lo nuevo
  entra, lo que volvió recupera su lugar y lo que ya no está queda `en_mazo` falso, sin
  borrarse. Un mazo del mismo nombre que viene de **otra** URL es otro mazo
  (`MazoEnConflicto`, 409): se pide otro nombre en vez de mezclar las cartas.
* **Las tierras básicas se omiten** (`TIERRAS_BASICAS`): no se rastrean.
* La wishlist es por nombre: una carta repetida dentro del mazo entra una vez.
* En Archidekt una carta sin categoría es del mazo principal; `Commander`, `Sideboard` y
  `Maybeboard` tienen significado propio y cualquier otra categoría con `includedInDeck=False`
  (Archidekt deja crear categorías fuera del mazo con nombre libre) es "considerando".
* Los parseos se prueban con fragmentos reales de las dos APIs (`tests/test_mazos.py`); la
  descarga se verificó a mano el 2026-09-15 (`Fun With Fungus`, `Frodo and Sam`).

## Cartas dobles por su cara de adelante (2026-12-07)

Feedback de un amigo: «parece que la importación falla con las cartas dobles». El mazo que Matías
pegó como texto traía «Fell the Profane», «Kefka, Court Mage», «Malakir Rebirth», «Sink into
Stupor» y su comandante «Tergrid, God of Fright», y el catálogo las guarda con las dos caras
(3.386 así): el análisis las dejaba «sin el catálogo», y el comandante sin imagen ni identidad.
Medido ese día: las 5 entradas sin catálogo de todos los mazos eran caras de adelante.

* **`carta_por_nombre` acepta la cara de adelante**: igualdad exacta con la primera cara (rango
  sobre el índice de `nombre`), nunca con la segunda, como el filtro de las tiendas. Entre los
  objetos con esa cara gana el jugable: «Kefka, Court Mage» es la *transform*, no su *art series*
  («Kefka, Court Mage // Kefka, Court Mage»); entre dos jugables («Start // Finish» y el playtest
  «Start // Fire») gana la legal en Commander. También se intenta cuando lo exacto no es jugable
  («Armed» es la `front_card` suelta de «Armed // Dangerous»). Así lo encuentran el análisis, el
  comandante, la imagen y el constructor, con el nombre corto o el completo.
* **No se completa el nombre al importar** (se probó y se deshizo tras `revisor-reglas`): la
  wishlist ya tenía 13 cartas con los dos nombres y Pepe 5 marcas de «la tengo» con el corto, y
  completar solo en la importación las volvía «falta». Se resolvió al revés, con el corto
  (*Nombre oficial*).
* Pruebas con los objetos reales de Scryfall: `tests/test_cartas_dobles.py`.

## Nombre oficial: la cara de adelante (2026-12-08)

Pedido del usuario (punto 1 del backlog): unificar las cartas con dos nombres. Medido sobre
producción: 185 cartas dobles, split o aventura en uso; 14 con los dos nombres a la vez (dos filas
de wishlist, **dos historiales de precio** y marcas que no cubrían al otro nombre) y el resto con
el completo, casi todas solo en las listas de WhatsApp.
* **Se eligió el corto, no el completo**, porque el completo **perdía tiendas**: Shopify busca
  cada palabra del nombre en el título (`_consulta_titulo`) y tiendalacomarca publica solo la cara
  de adelante. En la corrida del 2026-12-07, «Malakir Rebirth» traía tiendalacomarca (y Card
  Kingdom) y «Malakir Rebirth // Malakir Mire» no. El filtro estricto ya acepta con el corto el
  título «A // B» de las tiendas que publican las dos caras, y nunca la segunda cara sola. Es
  además el nombre de la carta por las reglas del juego y el que usa Card Kingdom.
* **`src/nombres.py`** decide por el **layout** de Scryfall: `transform`, `modal_dfc`,
  `adventure`, `prepare` y `flip` se llaman por su cara de adelante; una `split` (y una room)
  con sus dos mitades («Fire // Ice»). Sin layout no se adivina: sin catálogo, o con una carta
  que no conoce, el nombre queda como llegó (una art series «Kefka, Court Mage // Kefka, Court
  Mage» no decide).
* **Se aplica al guardar**, en los helpers: `agregar_a_wishlist`, `poner_en_mazo`,
  `marcar_en_coleccion`, `reemplazar_entradas`, las copias (`src/db/coleccion.py`), los
  comandantes elegidos, y una vez al entrar a `importar_a_wishlist` (lo que sigue compara por
  nombre). Buscar carta, el bot y el sondeo lo toman del layout de la respuesta de Scryfall.
* **Contra lo guardado, no a ciegas** (`guardado`/`guardados` en `src/db/nombres.py`): si la
  wishlist ya tiene la carta con el nombre completo (entró cuando el catálogo no la conocía, o antes
  de unificar), se usa ese; si no, el oficial. Normalizar a ciegas partía la carta en dos filas y
  hacía que marcarla respondiera «no está en la wishlist» (lo encontró `revisor-reglas`). Si el
  catálogo falla al consultarlo, el nombre queda como llegó: nunca impide guardar.
* **Lo que compara contra el catálogo usa el oficial**: *mejorar* y *armar* nombran sus candidatas
  con `nombre_oficial(c.nombre, c.layout)`, porque el catálogo las trae completas y la colección,
  las entradas del mazo y las ofertas las tienen cortas (sin esto, una doble propia no contaba como
  propia, se cotizaba con Card Kingdom y se proponía agregar una que el mazo ya tenía). Las fuentes
  externas (EDHREC, listas de torneo, Spellbook, las listas de WhatsApp del sondeo) pueden traer
  cualquiera de los dos: se leen con `por_nombre`/`frente`, nunca por la cara de atrás.
* **`scripts/unificar_nombres.py`** (respalda, no corre con una corrida viva, idempotente) pasa
  lo ya guardado con `src/db/nombres.py`: junta las dos filas de wishlist, marcas, veredictos y
  mazo (un comandante sigue siéndolo), mueve el historial de precios al id del nombre oficial (las
  ofertas repetidas en una misma corrida, `uq_fact_precios_grano`, se descartan) y vacía la memoria
  de búsquedas de ese nombre. No toca `fact_compra` (historia: anular busca la marca por los dos
  nombres), `fact_carta_lista_venta` (lo que escribió el vendedor) ni los tokens. **Es un script y
  no una migración** porque depende del catálogo local, que es un caché por máquina fuera de Alembic.
  **Se corre con `--aplicar` al integrar el cambio**, sin una corrida viva: mientras no corra,
  volver a importar un mazo marca como «salieron» las filas con el nombre completo y crea las cortas.
  Sobre una copia de producción: 29 nombres, 13 pares juntados (wishlist 1331 → 1318), Malakir
  Rebirth con un historial de 33 corridas en vez de dos, 38 ofertas repetidas fuera.

## Deuda conocida (actualizar al resolverla)

* **Una carta doble con dos nombres**: resuelto el 2026-12-08 (*Nombre oficial*). Queda: el
  mapa sale del catálogo local, así que una carta de un set que el catálogo todavía no trae
  entra con el nombre de la fuente (y sigue calzando consigo misma, `guardado`) hasta actualizarlo
  (`actualizar_catalogo.py`) y volver a correr `unificar_nombres.py`. Mientras tanto, un mazo que
  la pide con el corto no la ve como tenida. Medido el 2026-12-08 con «Malakir Rebirth» contra las
  tiendas reales: 9 tiendas en marketplace, Shopify, WooCommerce, Jumpseller y TCGField (las que la
  titulan «A // B» y tiendalacomarca, que solo con la cara de adelante). Falta catlotus (sin stock).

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

## Archivos de este tema

| Ruta | Rol |
|---|---|
| `src/db/wishlist.py` | Catálogo objetivo: `dim_wishlist`, los mazos (`dim_mazo`, `dim_mazo_carta`), la colección de cada persona (`dim_coleccion`, y `dim_copia` vía `quien_la_tiene`) y la regla de qué se busca (`se_busca`) |
| `scripts/sembrar_catalogo.py` | Siembra inicial de wishlist, tiendas y tasa (idempotente) |
| `src/nombres.py` | El nombre oficial de una carta (la cara de adelante de una doble), por el layout del catálogo |
| `src/db/nombres.py`, `scripts/unificar_nombres.py` | Pasar una carta a su nombre oficial en toda la base, juntando los pares |
| `src/mazos.py` | Importar un mazo entero (Moxfield, Archidekt o lista pegada) a la wishlist por secciones, y desde la F3 su lista completa (`dim_mazo_entrada`) |
| `src/identidad_tokens.py` | Quién es cada token según Scryfall y en qué impresiones existe |
| `src/db/impresiones.py` | Impresiones que **sí** son el token buscado (`dim_token_impresion`) |
| `src/db/exclusiones.py` | Ofertas rechazadas a mano (`dim_oferta_excluida`) |
