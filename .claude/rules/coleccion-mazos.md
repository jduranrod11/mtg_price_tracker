---
paths:
  - "src/mazos.py"
  - "src/db/wishlist.py"
  - "tests/test_mazos.py"
  - "src/catalogo_scryfall.py"
  - "src/db/catalogo.py"
  - "src/db/modelos_catalogo.py"
  - "scripts/actualizar_catalogo.py"
  - "tests/test_catalogo_scryfall.py"
  - "src/coleccion.py"
  - "src/db/coleccion.py"
  - "scripts/importar_manabox.py"
  - "tests/test_coleccion.py"
  - "src/analytics/valor_coleccion.py"
  - "src/api/rutas/coleccion.py"
  - "web/src/paginas/Coleccion*"
  - "tests/test_valor_coleccion.py"
  - "tests/test_api_coleccion.py"
  - "src/db/mazos.py"
  - "src/analytics/costo_mazo.py"
  - "src/api/rutas/mazos.py"
  - "web/src/paginas/Mazos*"
  - "tests/test_mazo_armado.py"
  - "tests/test_costo_mazo.py"
  - "tests/test_api_mazos.py"
  - "tests/test_mazos_compartidos.py"
  - "web/src/componentes/Mana.tsx"
  - "src/analytics/constructor.py"
  - "src/edhrec.py"
  - "web/src/componentes/MejorarMazo.tsx"
  - "tests/test_constructor.py"
---

# Colección, mazos y constructor de Commander: el plan

Funcionalidad nueva, pedida por el usuario el 2026-11-15: **colección de cartas, mazos y un
constructor de mazos según criterios y brackets de Commander**. La meta es el mejor
constructor disponible, y se llega por fases. **Esta regla es el plan vigente**: lo que se
decida o se mida en el camino se escribe acá, y cada fase terminada deja su detalle en la
sección de la fase (o en una regla propia si crece). No desviarse sin actualizarla.

## Por qué este sistema y no otro

Lo que ya existe sirve para **comprar**, no para **armar**: `dim_mazo` / `dim_mazo_carta`
deciden qué cartas buscar en las tiendas (sin cantidades, sin básicas, sin el comandante como
entidad) y `dim_coleccion` dice solo "esta persona tiene esta carta", por nombre
(`catalogo.md`). Lo que ningún constructor tiene (Moxfield, Archidekt, EDHREC ni los de IA:
Farseek, ManaTap, MTG Agents, Command Forge, revisados el 2026-11-15) son **precios reales
de tiendas chilenas en CLP**: "te faltan 12 cartas y completarlo cuesta $48.000 en estas 3
tiendas". Ese es el diferencial, y el constructor lo usa como restricción de presupuesto.

## Decisiones del usuario (2026-11-15)

* **ManaBox es el escáner.** El usuario lo usa; nuestro sistema es el cerebro. Su CSV de
  colección trae el Scryfall ID de cada copia, la cantidad, el acabado, el idioma, el estado y
  la carpeta. El flujo hay que hacerlo obvio (ver F2), porque el usuario no veía cómo pasar
  de escanear en ManaBox a tenerlo en el sistema.
* **Dos colecciones por ahora: la del usuario y la de su novia**, con el modelo de dueño que
  ya existe: una etiqueta por persona, **"Pepe" y "Mari"** (el usuario era "Yo" hasta la
  migración de la F2a). Separarlas cuesta poco y sirve: el constructor puede armar
  "con lo mío", "con lo de ella" o "con lo de los dos".
* **EDHREC no entra al puntaje del constructor.** Su sinergia tiene un sesgo de
  retroalimentación: una carta que ya está en muchos mazos se recomienda, y por eso entra en
  los mazos nuevos, lo que sube su porcentaje. El *lift* que publicaron corrige el sesgo de
  popularidad en la cuenta, pero no el ciclo. La sinergia sale de fuentes que no dependen de
  qué juega la gente: el texto y los tipos de las cartas (Scryfall), los roles funcionales
  (etiquetas `otag:` de Scryfall) y los combos (Commander Spellbook). Si algún día se muestra
  la popularidad de EDHREC, va como dato informativo, nunca en el puntaje. **Hecho el
  2026-11-16** (ver *F5: EDHREC*): a la vista y para ampliar las candidatas, no en el puntaje.

## Cómo se ve un mazo (visión del usuario)

* **El comandante grande, arriba a la izquierda.**
* **A su derecha, indicadores**: costo (lo que falta comprar, en CLP, con los precios del
  tracker), colores, y otras opciones.
* **Una columna de análisis del bracket según varias fuentes del mercado**: Commander
  Spellbook (`estimate-bracket`, combos), Commander Salt y las que aparezcan, al lado del
  estimado propio, cada una con sus razones. Mostrar el desacuerdo entre fuentes es parte del
  valor: los brackets son una conversación, no una regla.

## Fases

Cada fase va en su worktree, con pruebas sobre datos reales, `revisor-reglas` antes de
integrar y su sección acá al cerrar. Ninguna toca el pipeline de precios: se apoyan en él.

| Fase | Qué | Estado |
|---|---|---|
| F1 | Catálogo local de Scryfall | **Hecha** (2026-11-15, ver *F1 hecha*) |
| F2 | Colección de verdad + importar ManaBox | **F2a hecha** (2026-11-15: copias, importador, Pepe y Mari); **F2b hecha** (2026-11-15: página *Colección*, valor en CLP) |
| F3 | Mazos completos (100 cartas, comandante, costo de completar) | **Hecha** (2026-11-15, ver *F3 hecha*) |
| F4 | Análisis de mazo y bracket con varias fuentes | **Hecha** (2026-11-15; detalle en `analisis-mazos.md`) |
| F5 | Constructor (optimización con restricciones) | **Primer modo hecho** (2026-11-16: mejorar un mazo, ver *F5: mejorar un mazo*); armar desde cero, pendiente |
| F6 | Escáner propio | Baja prioridad: ManaBox cumple |

* **F1. Catálogo local de Scryfall.** El archivo masivo *Oracle Cards* (una fila por carta,
  no por impresión), recortado a lo que usan el análisis y el constructor: nombre, coste,
  valor de maná, tipo, texto, colores, identidad de color, legalidad en Commander, Game
  Changer, palabras clave, maná que produce. Se actualiza a pedido o por semana, fuera de la
  corrida. Las impresiones se cargan **enteras** desde *Default Cards* (120 mil, 13 s): el plan
  original las pedía de a 75 con `/cards/collection` solo para las copias que entraran, pero
  el archivo masivo resultó barato y deja resolver un `scryfall_id` o un set y número sin red.
  `/cards/collection` queda para lo que no traiga (una impresión en otro idioma, si ManaBox
  exporta ese id).
* **F2. Colección.** Una fila por copia (impresión, cantidad, acabado, idioma, estado,
  carpeta, dueño), importador del CSV de ManaBox (subir el archivo en la app, y quizás el
  buzón de Gmail que ya usa WhatsApp, `correo_whatsapp.py`), página *Colección* y
  **valorización en CLP** con los precios del tracker. El plan decía migrar `dim_coleccion` a
  "tiene al menos una copia"; se decidió **mantener las dos** (F2a): la marca a mano sigue
  sirviendo para lo que no se escanea, y "la tiene" es cualquiera de las dos. Si la F2b la
  retira, se anota acá.
* **F3. Mazos completos.** Comandante(s), las 100 con básicas y cantidades, estado "en
  diseño" / "armado". Moxfield y Archidekt importan todo. Por mazo: qué tienes, qué falta y
  cuánto cuesta completarlo; lo que falta va a la wishlist y el pipeline le busca precio.
  Decisiones del usuario (2026-11-15), antes de empezar:
  - **La colección se construye sobre todo por mazo**: marcar un mazo como "armado" pasa sus
    cartas a la colección de su dueño, **con la impresión y el acabado del mazo** (Moxfield
    trae `scryfall_id`, `set`, `cn`, `finish`, `isProxy` y `lang` por carta; el importador
    los descartaba porque la wishlist es por nombre). Las otras dos vías: ManaBox en bloque
    (F2) y una **carta suelta** (nombre → impresión, acabado, idioma, estado, cantidad, con el
    catálogo local), que entra en la F3.
  - **Las copias de un mazo armado son una foto**: si el mazo cambia en Moxfield, no se
    tocan; volver a marcarlo como armado las actualiza. Nada entra a la colección sin que el
    usuario lo diga.
  - **El costo de completar** usa el mejor precio local vigente (el del tracker) y, para lo
    que no tiene oferta en Chile, Card Kingdom × tasa como referencia marcada: una cifra
    completa que dice cuánto es real y cuánto estimado.
* **F4. Análisis.** Rol de cada carta y conteos contra una plantilla (ramp, robo, removal,
  barridas, tierras), curva, fuentes de color contra los requisitos de maná, y el bracket con
  razones. **Las reglas del bracket son datos versionados, no código**: siguen en beta y
  cambian (la última, 2026-02-09: Farewell y Biorhythm a Game Changers, Lutri excluido;
  0 Game Changers en los brackets 1-2, hasta 3 en el 3, sin límite en el 4-5). Se valida
  contra lo que muestran Moxfield y Commander Spellbook para los mazos reales del usuario.
* **F5. Constructor.** Grupo de candidatas legales para la identidad del comandante; puntaje
  por sinergia (texto, tipos, roles, combos), rol que le falta al mazo, si ya se tiene y
  precio en CLP; un **optimizador lineal** (el `scipy` del optimizador de carrito) elige las
  99 con singleton, identidad, cuotas por rol, curva, límites del bracket y un **presupuesto
  en pesos** para lo que haya que comprar. Modos: solo mi colección, colección + $X, y
  mejorar un mazo (propone cambios). Cada carta trae su porqué; determinista y auditable. Un
  modelo de lenguaje, si suma, después y solo para explicar el tema del mazo.
* **F5, diseño propuesto (2026-11-16, para que el usuario lo apruebe; sin código todavía).**
  Decisiones tomadas en su ausencia, cada una revisable:
  - **Primero "mejorar un mazo", después "armar desde cero".** Con 7 mazos reales, el valor
    inmediato es proponer cambios (qué sacar, qué meter) con su porqué y su costo; armar 99
    desde cero reusa todo lo mismo con más restricciones.
  - **Candidatas**: cartas legales en Commander dentro de la identidad del comandante (catálogo
    de Scryfall), sin las prohibidas, y con al menos un rol o sinergia; el grupo se acota a
    unas pocas centenas antes de optimizar.
  - **Puntaje sin popularidad** (decisión del usuario sobre EDHREC, que vale igual para la
    inclusión de Commander Salt): sinergia por texto y tipos con el comandante y el mazo
    (palabras clave, tipos de criatura, disparadores que el mazo alimenta), rol que le falta
    contra el promedio de su comandante y bracket (F4), combos de Spellbook que completa, y
    si ya se tiene (colección del dueño, copias compartidas por impresión).
  - **Optimizador**: programación lineal entera con `scipy.optimize.milp` (ya está en el
    stack por el optimizador del carrito): una carta 0/1 por candidata, singleton salvo
    básicas, 99 cartas, cuotas por rol con rango, curva aproximada por tramos de valor de
    maná, tope de Game Changers y de combos tempranos según el **bracket objetivo** (las
    reglas versionadas de la F4) y **presupuesto en CLP** para lo que no se tiene, con el
    precio local vigente o la referencia de Card Kingdom marcada (como el costo de completar).
  - **Modos**: solo mi colección; mi colección + $X; mejorar un mazo con a lo más N cambios.
  - **Salida auditable**: cada carta que entra o sale con su porqué (rol, sinergia, combo,
    precio) y el bracket estimado del resultado con las mismas razones de la F4.
* **F6. Escáner propio.** Cámara del móvil, OCR del código de set y número de coleccionista
  (las cartas modernas lo imprimen abajo a la izquierda), validación contra Scryfall y el
  nombre como respaldo. Solo si, medido con cartas del usuario, se acerca a ManaBox.

## F1 hecha: el catálogo local de Scryfall (2026-11-15)

`uv run scripts/actualizar_catalogo.py` (`--estado`, `--forzar`, `--solo <archivo>`) baja
tres archivos masivos y los carga en **`catalogo_scryfall.db`**:

| Archivo | Comprimido | Filas | Carga |
|---|---|---|---|
| `oracle_cards` → `dim_carta_oracle` | 25 MB | 39.295 cartas (53 Game Changers, 32.643 legales en Commander) | 4,5 s |
| `default_cards` → `dim_impresion` | 81 MB | 120.135 impresiones, ninguna sin carta | 13 s |
| `oracle_tags` → `dim_etiqueta_oracle` + `rel_carta_etiqueta` | 6 MB | 4.603 etiquetas, 240.247 relaciones | 9 s |

Primera carga real, 34 s en total; la siguiente, 1 s, porque pregunta el `updated_at` de cada
archivo y no baja lo que no cambió (Scryfall los regenera una vez al día). Decisiones:

* **Un archivo aparte y no la base principal** (decisión del usuario). Dentro de
  `mtg_tracker.db` el catálogo duplicaba el respaldo de cada corrida: 32 → 64 MB comprimido,
  ~11 copias en rotación, de datos que se vuelven a bajar en 30 s (medido sobre una copia de
  producción). Por eso tiene su propia `BaseCatalogo` (`modelos_catalogo.py`), su motor
  (`MTG_CATALOGO_URL` lo cambia) y **no usa Alembic**: si cambia la forma de una tabla se sube
  `VERSION_ESQUEMA` y `asegurar_esquema` lo recrea vacío (`PRAGMA user_version`); la próxima
  actualización lo llena. La base principal **no puede apuntarle con claves foráneas**: lo que
  guarde un `scryfall_id` guarda también lo necesario para mostrarse sin el catálogo.
* **Scryfall publica JSON Lines comprimido** (`jsonl_download_uri`): se lee línea a línea con
  `gzip` + `json`, sin dependencias nuevas y sin cargar el archivo en memoria. El archivo
  bajado se borra al cargarlo.
* **Upsert para cartas e impresiones; reemplazo entero para las etiquetas.**
* **Tamaño**: `WITHOUT ROWID` en las tablas con clave de texto y clave entera para las
  etiquetas (la relación repetía el UUID de 36 caracteres en 240 mil filas). Con eso, 77 MB.
* **Las etiquetas son jerárquicas**: `removal` no etiqueta cartas, sus hijas sí. El rol de una
  carta se resuelve bajando desde la etiqueta del rol (F4), con `padres`. El archivo trae solo
  etiquetas `oracle` y ninguna relación repetida (medido).
* **El `id` entero de una etiqueta cambia en cada carga** (se reemplazan enteras): fuera del
  catálogo, una etiqueta se nombra por `slug` o `scryfall_id`, nunca por ese `id`.
* **Robustez** (lo encontró `revisor-reglas`): reconstruir borra todas las tablas del archivo
  con las claves foráneas apagadas, no solo las de los modelos de hoy (si no, una tabla vieja
  que apunte a las cartas lo dejaba trabado); impresiones y etiquetas no registran su versión
  si no había cartas cargadas; si las cartas se recargan, lo que cuelga de ellas se recarga en
  la misma pasada; una descarga cortada no deja el `.parcial`; y `--estado` solo mira.
* **Layouts que no son cartas** (`LAYOUTS_NO_CARTA`): tokens, emblemas, `art_series`... y
  `front_card`, memorabilia de 2026 que nunca es legal. `carta_por_nombre` prefiere la carta
  jugable al token homónimo (`Coruscation Mage`).
* **`prepare`** (Secrets of Strixhaven, 2026) es de dos caras y trae `oracle_text: ""` arriba,
  con el texto en las caras: vacío no es "sin texto". Las reversibles traen el `oracle_id` solo
  en sus caras.
* **El número de coleccionista lleva estrella en las variantes** (`250★`, foil de 40K): es otra
  impresión, no la misma que `250`.

## F2a hecha: la colección con copias y el importador de ManaBox (2026-11-15)

`uv run scripts/importar_manabox.py <archivo.csv> --dueno Pepe|Mari [--lista X] [--guardar]`
(sin `--guardar` es vista previa; `--resumen` muestra cada colección). El flujo para el
usuario: en ManaBox, *Collection* (o una carpeta) → menú de arriba a la derecha → *Export* →
CSV; el archivo al PC; importar.

* **El CSV, medido con la exportación real del usuario** (588 filas, 653 copias): columnas
  `Name, Set code, Set name, Collector number, Foil, Rarity, Quantity, ManaBox ID, Scryfall ID,
  Purchase price, Misprint, Altered, Signed, Condition, Language, Proxy, Purchase price
  currency, Added`. **No trae la carpeta**: la lista se llama como el archivo (o `--lista`).
  `Foil` es `normal | foil | etched`; `Condition` fue `near_mint` en el 100%; el `ManaBox ID`
  se repite entre acabados de la misma impresión (no es clave).
* **El `Scryfall ID` es el de la impresión en inglés aunque la copia sea en español** (el
  idioma va aparte): las 588 filas se resolvieron contra el catálogo local, sin red y sin
  `/cards/collection`. Con el catálogo, nombre y set salen de Scryfall; sin él, del archivo.
* **Un valor desconocido no se adivina**: un estado o acabado fuera de las tablas
  (`ESTADOS`, `ACABADOS` en `src/coleccion.py`) deja la fila como error con su línea. Las de
  escala europea de ManaBox (`excellent`, `good`) quedan así hasta ver una copia real.
* **Una lista se reemplaza entera al volver a importarla** (ManaBox exporta una foto): lo que
  ya no está, se va. Dos filas con la misma clave de `uq_copia` se suman (en el CSV real no
  hay; si ManaBox separara copias que solo difieren en precio o fecha, no tumban la
  importación). `Added` sin zona se toma como UTC.
* **Lo importado apaga lo que los mazos de esa persona piden** (`quien_la_tiene`, ver
  `catalogo.md`), en Python y en el SQL de la consulta de precios, con el mismo predicado
  (`_COPIA_CUENTA`: no proxy y cantidad > 0).
* **"Ya no le falta" no es "deja de buscarse"** (lo encontró `revisor-reglas`): una carta que
  Pepe ya tiene puede seguir buscándose porque otra persona la pide, o puede no buscarse desde
  antes porque estaba apagada a mano. El resultado las separa: `ya_no_le_faltan`,
  `dejan_de_buscarse`, `siguen_buscandose` y, en la consola, las que ya estaban apagadas.
  **Medido con el CSV real sobre una copia de producción** (0,6 s): 18 cartas de los mazos de
  Pepe ya no le faltan (Ancient Tomb, Farewell, Enlightened Tutor, Urza's Saga...), pero
  **ninguna deja de buscarse**: las 18 ya estaban apagadas a mano en la wishlist (el usuario las
  había marcado antes de tener colección). La primera versión del informe decía "18 dejan de
  buscarse", y estaba mal. El valor real aparece con lo que se escanee después: se apaga
  solo, sin tocar la wishlist.
* **La guardia bloquea `importar_manabox.py --guardar`** en producción con una corrida viva,
  como la siembra; la vista previa pasa (hace rollback).
* La app ve la importación al instante, aunque se haga por consola: su caché se invalida con
  `PRAGMA data_version` (`src/api/cache.py`).
* `dim_copia.scryfall_id` no es clave foránea (el catálogo vive en otro archivo): la copia
  guarda nombre, set y número para mostrarse sola.

## F2b hecha: página *Colección* y valor en CLP (2026-11-15)

* `/coleccion` en la app (`web/src/paginas/Coleccion.tsx`) y `src/api/rutas/coleccion.py`.
  Muestra a Pepe y a Mari, el valor, las listas (cada una se puede sacar) y las copias, y deja
  importar en dos pasos: primero la vista previa, después guardar. El CSV viaja como texto en
  un JSON, así que no hace falta una dependencia multipart.
* **El valor sale del `ck_pricelist_cache.json`, que trae el `scryfall_id` de cada impresión**
  (`src/analytics/valor_coleccion.py`; Reglas #1, no sale a la red). Se toma la misma impresión,
  el mismo acabado y el precio de su estado, por la tasa vigente. El foil y el etched de una
  misma impresión se distinguen por la variación "Foil Etched": Damn MH2 cuesta US$4,99 en foil
  y US$3,99 en etched. Si no está esa impresión, se usa la más barata con el mismo nombre (y
  con la primera cara, porque Card Kingdom nombra así las de dos caras), y se marca.
* **Medido con el CSV real sobre una copia de la base** (el usuario prefirió no cargarlo en
  producción y partir vacío): 588 de 589 filas con precio exacto y una por nombre; 653 copias
  valen $3.725.928 a la tasa 800; la API responde en 0,09 s.
* **Lo que corrigió `revisor-reglas`**: "Guardar" mandaba la lista que dijera el formulario y
  no la de la vista previa (previsualizar "Todo" y guardar "Todo 2" duplicaba la colección):
  ahora guarda el pedido exacto de la vista previa, y cambiar el archivo o la lista la
  descarta. Los proxies no cuentan ni como valor ni como "sin precio" (`resumir`), un
  pricelist ilegible es "sin pricelist" y no un error 500, y el precio por estado sale de
  `CardKingdomExtractor._precio`, la misma función del pipeline. Los dueños con nombre
  (`DUENOS_COLECCION`) viven en `src/coleccion.py`.
* **El usuario quiere ir llenando la colección desde los mazos que cargue**: la F3 debería
  dejar marcar un mazo como "armado" para pasar sus cartas a la colección de su dueño.

## F3 hecha: mazos completos, armado y carta suelta (2026-11-15)

* **El mazo entero se guarda** en `dim_mazo_entrada` (migración `d8a1e5c3f027`): sección,
  cantidad, básicas incluidas, y la impresión de la fuente (`scryfall_id`, set, número,
  acabado, idioma, proxy). `dim_mazo_carta` sigue siendo el vínculo con la wishlist, por
  nombre. Moxfield trae la impresión por carta; el texto pegado la trae si viene como
  `1 Sol Ring (40K) 250 *F*`. **Archidekt todavía no la captura** (entra solo con el nombre).
* **Los mazos de antes de la F3 no tienen lista** (`sin_lista`): en producción, 14 de 15. Se
  traen con *Traer su lista completa* (`POST /api/mazos/{id}/reimportar`), que vuelve a bajar
  la URL, conserva nombre y dueño y usa **las secciones con que se importó** más comandante
  y principal (`secciones_de`): con solo las por defecto, lo traído del sideboard pasaba a
  "salió del mazo". La página muestra qué cambió en la wishlist.
* **Armar** (`armar_mazo` en `src/coleccion.py`) pasa las cartas de comandante y principal a la
  colección del dueño como la lista del mazo (`origen="mazo"`), en dos pasos como ManaBox: la
  vista previa no escribe. La impresión se resuelve contra el catálogo (`resolver_impresion`:
  id → set y número → la impresión más reciente con ese nombre, y lo cuenta). Volver a armar
  reemplaza la lista entera (es una foto), también con vista previa (*Actualizar copias*);
  *Volver a en diseño* la saca, sin vista previa (la API rechaza `armado=false` sin
  `guardar`). **La lista sigue al mazo**: si cambia de dueño (*Ajustes*) o de nombre (al
  reimportarlo), `seguir_copias_armadas` la mueve; antes quedaba descolgada, desarmar no la
  encontraba y seguía apagando la wishlist del dueño anterior. Sacar esa lista desde
  *Colección* desarma el mazo. **Medido con el mazo
  real de Moxfield** (`J66hAYatT3yGS_koIQXXEw`): las 34 entradas resuelven por id, 62 copias,
  31 cartas dejan de faltarle a Pepe.
* **El costo de completar** (`src/analytics/costo_mazo.py`) no recalcula nada: las que faltan
  pasan por `calcular_benchmark_dolar_efectivo` y `resumen_carrito` (Reglas #4 y #7: pedidos
  reales con su entrega); lo que no tiene oferta local, Card Kingdom × tasa de esa impresión
  (`precio_usd` de la F2b), marcado *CK*. **El pedido lleva cada copia que falta** (20
  Relentless Rats son 20 filas: el umbral de envío gratis ve el subtotal real); la primera
  versión contaba una. Si ninguna oferta local es elegible, la carta cae a la referencia (el
  benchmark vacío daba un 500). Sin tasa no hay cifra: la página dice "sin tasa" y no $0. Las
  cartas que entran a la wishlist con la importación no tienen precio local hasta la próxima
  corrida: mientras, todo es referencia.
* **Página *Mazos*** (`/mazos` y `/mazos/:id`): el comandante grande arriba a la izquierda, los
  indicadores a su derecha (para completarlo, separado en tiendas y referencia; le faltan;
  cartas), la columna del bracket reservada para la F4 y la lista por sección con quién la
  tiene y de dónde sale cada precio. Sin lista no se muestra la identidad (no se sabe el
  comandante). El detalle tarda 5,7 s en frío (el índice del pricelist) y 0,04 s después.
* **Carta suelta** en *Colección*: nombre (`/api/coleccion/buscar`) → impresión
  (`/impresiones`) → acabado que exista en esa impresión (el servidor también lo valida),
  idioma, estado, cantidad; entra a la lista «Sueltas» (`agregar_copia`, `origen="manual"`)
  y repetirla suma. El idioma va aparte de la impresión, como en ManaBox.
* **Las impresiones solo digitales no entran al catálogo** (`digital` de Scryfall: Arena,
  MTGO) y una carga las borra si quedaron de antes: la carta suelta ofrecía Damn de *Arena
  Anthology 2* y *Magic Online Promos*, y "la más reciente" de `resolver_impresion` podía
  ser una de ellas. La recarga de producción sacó 9.172 (de 120.135 a 110.963).

## Ajustes después de la F3 (2026-11-15)

El usuario armó sus 7 mazos reales ("atraxa irl", "jin irl"...) y pidió tres cosas:

* **Una carta en varios mazos armados no son varias copias: la va moviendo.** Decisión del
  usuario: **se comparte por impresión**. La misma impresión, acabado, idioma y estado en
  dos mazos es una copia física y cuenta la mayor cantidad que pida un mazo
  (`fisicas` en `src/db/coleccion.py`); impresiones distintas son copias distintas, y lo que
  no viene de un mazo (ManaBox, sueltas) se suma aparte. Medido en sus mazos: 77 cartas (sin contar básicas)
  están en más de uno, pero solo 27 con la misma impresión en todos (Sol Ring está en 7 mazos con
  6 impresiones: son copias de los precon); 36 impresiones se comparten, y la colección
  baja de 700 a 662 copias (las listas siguen mostrando sus 100 cada una: su suma no es el
  total físico). *Colección* muestra "se mueve entre N mazos"; en el mazo, "también en" es la
  misma copia (impresión y acabado, `mazos_por_impresion`) y "otra impresión en", la misma
  carta en otra copia. Si en realidad es la misma carta física, se corrige la impresión y pasa
  a contar una.
* **Corregir una carta del mazo** (otra edición cargada sin querer): impresión, acabado,
  idioma y proxy (`corregir_entrada`, `POST /api/mazos/{id}/entradas/{entrada}`). Valida que
  la impresión sea de esa carta y exista en ese acabado; si el mazo está armado, mueve su copia
  (`mover_copia`), buscándola por su clave exacta con la impresión resuelta igual que al
  armar. **Si la copia no calza** (el mazo se reimportó después de armarlo) la colección no se
  toca y la página pide *Actualizar copias*: la primera versión buscaba por nombre y podía
  duplicar la carta o descontar la otra impresión (lo encontró `revisor-reglas`). La entrada
  queda `editada` (migración `e5b2c8a1d904`) y **volver a importar la respeta** si la carta
  vuelve en una sola fila de su sección. Las sueltas se pueden sacar desde
  *Colección*; las de ManaBox se corrigen reimportando su lista.
* **Los símbolos de maná reales** (`web/src/componentes/Mana.tsx`): los SVG de Scryfall de
  W, U, B, R, G y C, guardados en `web/src/assets/mana/` (sin red al mostrarlos). Una
  identidad vacía es el símbolo incoloro.

## F5: mejorar un mazo (2026-11-16)

El diseño propuesto lo aprobó el usuario el 2026-11-16. `POST /api/mazos/{id}/mejorar`
({cambios, bracket_objetivo, presupuesto_clp | null, fijas}) y la sección *Mejorar este mazo*
de la vista. **No escribe nada**: propone, y el usuario decide.

* **Candidatas**: las legales en Commander dentro de la identidad, sin tierras
  (`candidatas_de`, ~25 mil en un mazo de 4 colores), sin las del mazo ni **los comandantes de
  los otros mazos** (moverlos rompería ese mazo). Se puntúan todas y se optimiza sobre las 300
  mejores; solo esas se tasan (el precio local que gana o Card Kingdom × tasa, como
  "para completarlo").
* **Puntaje sin popularidad** (`constructor.py`): sinergia por los **temas** del mazo leídos
  del texto (contadores, fichas, sacrificio, cementerio, reanimar, artefactos, equipos, vida,
  hechizos, el color o los tipos que nombra el comandante...: los que nombra el comandante
  pesan 3, los que el mazo juega en densidad, hasta 6), a la mitad; 1 punto por rol de la
  plantilla (máximo 2), 0,25 por rol informativo, eficiencia (rol con valor de maná bajo 3),
  3 por Game Changer. Las cartas del mazo suman 3 por estar (el dueño las eligió) y lo que
  Commander Salt ve en ellas (maná rápido 3, tutor, stax, wincon...).
* **Modelo** (`scipy.optimize.milp`): mismo número de cartas, a lo más N salidas,
  presupuesto en pesos para lo que no se tiene (sin presupuesto: solo cartas propias, de la
  colección o de otro mazo), tope de Game Changers del bracket objetivo, sin destrucción
  masiva de tierras ni turnos extra en lo que entra si el bracket no los admite, y cada rol con dos holguras
  penalizadas: bajo su piso (3) y bajo el promedio de su comandante (1), según Commander Salt
  si lo tiene o la plantilla. Fijos: comandante, tierras, **todas las piezas de los combos del
  mazo** y lo que el usuario marca **Mantener**.
* **Medido con atraxa irl y k'rrik irl**: la primera versión (sinergia a peso completo, rol
  0,5) sacaba Sol Ring, Lotus Petal, Mox Amber y Karn por "no tocar temas", y luego Necrotic
  Ooze y Blood Celebrant (piezas de combos de tres cartas). Con los pesos de arriba ya no;
  sigue proponiendo sacar Karn, Oko o Tangle Wire en atraxa: **el texto no ve el poder de una
  carta que no toca los temas**. Por eso existe "Mantener" (fija la carta y vuelve a
  proponer). Una propuesta tarda ~1 s (7 s la primera vez: carga el catálogo y sus etiquetas).

## F5: EDHREC en mejorar un mazo (2026-11-16)

Pedido del usuario ("pueden ser relevantes, con la consideración del feedback loop"). Se le
propusieron los dos usos de abajo (a la vista y para ampliar las candidatas) y respondió
"vamos con EDHREC". `src/edhrec.py` lee el JSON que usa su sitio
(`json.edhrec.com/pages/commanders/<slug>[/<bracket>].json`, sin API pública; su `robots.txt`
no lo restringe) y lo guarda resumido una semana en `cache_edhrec.json`, como Commander Salt.

* **Página del bracket objetivo** (`/exhibition`, `/core`, `/upgraded`, `/optimized`, `/cedh`):
  como los pisos de Commander Salt, se compara con los mazos del mismo comandante y bracket.
  Medido: K'rrik en el 4, 1.913 mazos; Atraxa en el 3, 4.171; ~280 cartas por página.
* **Nunca entra al puntaje.** Dos usos: (1) **a la vista**, cada carta que entra o sale dice en
  qué % de esos mazos va y su synergy (en k'rrik irl el modelo propuso sacar Jet Medallion,
  que va en el **85 %** de los mazos de K'rrik en el 4: el dato para apretar "Mantener"); (2)
  **amplía las candidatas**: las 60 de mayor synergy positiva entran al grupo del modelo
  aunque su puntaje no alcance (`preseleccionar(aseguradas=...)`), y el modelo las juzga con
  el mismo puntaje. En atraxa irl el grupo pasó de 300 a 301 (las demás ya estaban).
* **Nombres**: el slug es el nombre sin acentos ni signos, con guiones, y los compañeros
  juntos en orden alfabético; una carta de dos caras se busca también por su primera cara.
  Tergrid (dos caras) no aparece en la página de K'rrik: su dato sale vacío.

## Fuentes de datos y cómo se usan

| Fuente | Para qué | Cómo |
|---|---|---|
| Scryfall (archivos *Oracle Cards*, *Default Cards* y *Oracle Tags*; `/cards/collection` para lo que falte) | Catálogo, impresiones, roles, Game Changer | Archivos masivos una vez al día (F1); `requests` fuera de la extracción (como `identidad_tokens.py`) |
| Commander Spellbook (`find-my-combos`, `estimate-bracket`) | Combos de dos cartas y un bracket externo | API abierta |
| EDHREC (páginas de comandante por bracket) | Inclusión y synergy por carta: a la vista y para ampliar las candidatas de *mejorar*, nunca en el puntaje | El JSON de su sitio, `src/edhrec.py` |
| Commander Salt y otros estimadores | Columna de brackets, razones y roles por comandante | Ver `analisis-mazos.md` (estado del arte del 2026-11-15) |
| ManaBox | Escanear la colección | CSV exportado por el usuario |
| Moxfield / Archidekt | Mazos ya armados | El importador que existe (`src/mazos.py`) |
| Tracker (`fact_precios`, Dólar Efectivo, optimizador) | Costo en CLP de lo que falta | Interno |

## Mejoras a la arquitectura agéntica (backlog)

El usuario pidió ir anotando, en el camino, mejoras al entorno de desarrollo. Se proponen
acá y se pasan a `agentes.md` cuando se hacen.

* **Hechas el 2026-11-15** (a pedido del usuario, ver `agentes.md`): la guardia de git en
  producción con una corrida viva, la prueba que compara migraciones y modelos, y las skills
  `integrar-worktree` (con la suite dos veces, para las intermitentes) y `fixture-real`.
* Pendientes: ninguna por ahora. Lo que aparezca en la F2 se anota acá.

## Deuda conocida

* **EDHREC**: un fallo de red bloquea las consultas de todos los comandantes 10 minutos
  (`_ultimo_fallo` es uno solo, como en Commander Salt). Las cartas de dos caras se cruzan
  por nombre completo o primera cara; no se ha visto todavía cómo las nombra EDHREC (ni
  K'rrik ni Atraxa traen una), y Tergrid no aparece en la página de K'rrik.

* **Archidekt no trae la impresión** de cada carta al importar (solo Moxfield y el texto con
  `(SET) número`): armar un mazo de Archidekt usa la impresión más reciente de cada carta.
* **La referencia de Card Kingdom usa la impresión del mazo**, y lo local, la oferta ganadora
  de cualquier impresión: una carta foil o de Secret Lair en Moxfield infla "para completarlo"
  con otra base. Se dejó así porque es la carta que el mazo pide; si molesta, usar NM no foil
  por nombre.
* **Las cartas apagadas a mano en la wishlist aparecen como faltantes** en el mazo y se
  cotizan (son las que el usuario marcó antes de tener colección, ver F2a).
* **Borrar un mazo armado deja su lista** en la colección (las cartas siguen siendo suyas):
  se saca desde *Colección* si hace falta.
* **F5**: el presupuesto del modelo usa unitarios con la entrega prorrateada (el costo que se
  muestra sí es el de los pedidos); la destrucción masiva de tierras y los turnos extra solo
  se filtran en lo que entra (una Armageddon que ya está no se obliga a salir). El puntaje no mide el poder de una carta (Karn, Oko) y el paquete de una estrategia
  sin tema declarado se lee como "no aporta"; las candidatas no incluyen tierras; los combos
  que una candidata completaría y su efecto en el bracket no se calculan todavía; armar desde
  cero (99 cartas) y los pesos ajustables desde la app, pendientes.
* **Lo editado se pierde al reimportar** si la carta vuelve en más de una fila de la misma
  sección (una línea repetida al pegar), sin aviso; y `editada` no se puede deshacer: si
  después se arregla la impresión en Moxfield, la reimportación la sigue ignorando.

## Archivos de este tema

| Ruta | Rol |
|---|---|
| `src/mazos.py` | Importar un mazo de Moxfield o Archidekt: a la wishlist y, desde la F3, entero con su impresión |
| `src/db/wishlist.py` | `dim_mazo`, `dim_mazo_carta`, `dim_coleccion` y `quien_la_tiene` (que también lee `dim_copia`) |
| `src/catalogo_scryfall.py` | F1: bajar los archivos masivos de Scryfall y convertirlos en filas |
| `src/db/modelos_catalogo.py` | F1: las tablas del catálogo, con su propia `Base` y `VERSION_ESQUEMA` |
| `src/db/catalogo.py` | F1: el archivo `catalogo_scryfall.db`, su esquema, escrituras y consultas |
| `scripts/actualizar_catalogo.py` | F1: la consola para actualizar o ver el catálogo |
| `tests/test_catalogo_scryfall.py`, `tests/fixtures/scryfall/` | F1: con líneas reales de los archivos del 2026-11-15 |
| `src/coleccion.py` | F2: leer el CSV de ManaBox, resolverlo contra el catálogo e importarlo |
| `src/db/coleccion.py` | F2: `dim_copia`, reemplazar una lista y el resumen por dueño; después de la F3, las copias físicas (`fisicas`), mover y sacar copias y qué se comparte |
| `scripts/importar_manabox.py` | F2: la consola para importar (con vista previa) o ver las colecciones |
| `tests/test_coleccion.py`, `tests/fixtures/manabox/` | F2: 9 filas reales del CSV del usuario, sus líneas de Scryfall y del pricelist de Card Kingdom |
| `src/analytics/valor_coleccion.py` | F2b: el valor de cada copia a precio de Card Kingdom por impresión, acabado y estado |
| `src/api/rutas/coleccion.py` | F2b: la API de la colección (ver, importar con vista previa, sacar una lista); F3: agregar y sacar una carta suelta |
| `web/src/paginas/Coleccion.tsx` | F2b: la página *Colección* |
| `tests/test_valor_coleccion.py`, `tests/test_api_coleccion.py`, `web/src/paginas/Coleccion.test.tsx` | F2b: el valor, la API y la página |
| `src/db/mazos.py` | F3: `dim_mazo_entrada` (la lista completa), leer un mazo y corregir una entrada |
| `src/analytics/costo_mazo.py` | F3: cuánto cuesta completar un mazo (local + referencia de Card Kingdom) |
| `src/api/rutas/mazos.py` | F3: la API de los mazos (lista, detalle, armar, volver a importar, corregir una carta) |
| `web/src/paginas/Mazos.tsx` | F3: la página *Mazos* y la vista de un mazo |
| `web/src/componentes/Mana.tsx`, `web/src/assets/mana/` | Los símbolos de maná y la identidad de color |
| `src/analytics/constructor.py`, `web/src/componentes/MejorarMazo.tsx` | F5: mejorar un mazo (temas, puntaje, modelo) y su sección |
| `tests/test_constructor.py`, `web/src/componentes/MejorarMazo.test.tsx` | F5: con textos reales de K'rrik, Atraxa y las cartas que el modelo sacaba de más |
| `src/edhrec.py`, `tests/test_edhrec.py`, `tests/fixtures/edhrec/` | EDHREC en *mejorar un mazo*, con su respuesta real recortada (K'rrik en el 4) |
| `tests/test_mazos_compartidos.py` | Copias compartidas entre mazos y corregir una carta, con las copias reales del usuario |
| `tests/test_mazo_armado.py`, `tests/fixtures/moxfield/`, `tests/test_costo_mazo.py`, `tests/test_api_mazos.py`, `web/src/paginas/Mazos.test.tsx` | F3: con el mazo real de Moxfield y sus líneas de Scryfall |
