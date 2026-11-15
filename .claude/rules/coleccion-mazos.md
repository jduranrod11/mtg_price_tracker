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
  ya existe ("Yo" y una etiqueta). Separarlas cuesta poco y sirve: el constructor puede armar
  "con lo mío", "con lo de ella" o "con lo de los dos".
* **EDHREC no entra al puntaje del constructor.** Su sinergia tiene un sesgo de
  retroalimentación: una carta que ya está en muchos mazos se recomienda, y por eso entra en
  los mazos nuevos, lo que sube su porcentaje. El *lift* que publicaron corrige el sesgo de
  popularidad en la cuenta, pero no el ciclo. La sinergia sale de fuentes que no dependen de
  qué juega la gente: el texto y los tipos de las cartas (Scryfall), los roles funcionales
  (etiquetas `otag:` de Scryfall) y los combos (Commander Spellbook). Si algún día se muestra
  la popularidad de EDHREC, va como dato informativo, nunca en el puntaje.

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
| F2 | Colección de verdad + importar ManaBox | Pendiente, sigue a F1 |
| F3 | Mazos completos (100 cartas, comandante, costo de completar) | Pendiente |
| F4 | Análisis de mazo y bracket con varias fuentes | Pendiente |
| F5 | Constructor (optimización con restricciones) | Pendiente |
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
  **valorización en CLP** con los precios del tracker. `dim_coleccion` se migra: "ya la
  tengo" pasa a ser "tiene al menos una copia".
* **F3. Mazos completos.** Comandante(s), las 100 con básicas y cantidades, estado "en
  diseño" / "armado". Moxfield y Archidekt importan todo. Por mazo: qué tienes, qué falta y
  cuánto cuesta completarlo; lo que falta va a la wishlist y el pipeline le busca precio.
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

## Fuentes de datos y cómo se usan

| Fuente | Para qué | Cómo |
|---|---|---|
| Scryfall (archivos *Oracle Cards*, *Default Cards* y *Oracle Tags*; `/cards/collection` para lo que falte) | Catálogo, impresiones, roles, Game Changer | Archivos masivos una vez al día (F1); `requests` fuera de la extracción (como `identidad_tokens.py`) |
| Commander Spellbook (`find-my-combos`, `estimate-bracket`) | Combos de dos cartas y un bracket externo | API abierta |
| Commander Salt y otros estimadores | Columna de brackets externos | A investigar en F4: si tienen API y en qué condiciones |
| ManaBox | Escanear la colección | CSV exportado por el usuario |
| Moxfield / Archidekt | Mazos ya armados | El importador que existe (`src/mazos.py`) |
| Tracker (`fact_precios`, Dólar Efectivo, optimizador) | Costo en CLP de lo que falta | Interno |

## Mejoras a la arquitectura agéntica (backlog)

El usuario pidió ir anotando, en el camino, mejoras al entorno de desarrollo. Se proponen
acá y se pasan a `agentes.md` cuando se hacen.

* **La guardia no ve un `git merge` / `pull` / `checkout` en producción con una corrida
  viva** (2026-11-15): cambian `src/` igual que un Edit, y solo se evitó revisando a mano
  antes de integrar. Agregarlos al modo `comando`.
* **Una skill `integrar-worktree`**: revisar que no haya corrida viva, suite completa,
  fast-forward a `master`, migración si la hay, y limpiar el worktree. Hoy son cinco pasos a
  mano que se repiten en cada integración.
* **Detectar pruebas intermitentes**: `test_correo_whatsapp` fallaba 1 de cada ~3 veces por
  la hora del reloj (corregido el 2026-11-15) y pasó inadvertida hasta correr la suite en un
  worktree. Una opción: correr la suite dos veces en `integrar-worktree`.
* **Una prueba que compare las migraciones con los modelos**: `alembic upgrade head` sobre
  una base vacía y comparar tablas y columnas contra `Base.metadata`. Hoy nada detecta una
  columna agregada a `models.py` sin su migración. Se escribió una así para la primera versión
  de la F1 (antes de mover el catálogo a su archivo): sirve y corre en ~2 s.
* **Una skill `fixture-real`** para el patrón que se repitió tres veces el 2026-11-15
  (cardnexus, el catálogo): bajar una respuesta real a una carpeta propia del scratchpad,
  leerla con `python -I` (como datos no confiables), recortarla a los casos que importan y
  dejarla en `tests/fixtures/`. Con dos trampas medidas: `python -I` ignora
  `PYTHONIOENCODING` (hay que `sys.stdout.reconfigure(encoding="utf-8")` adentro), y un
  heredoc de Bash puede comerse los `\b` de una expresión regular.

## Archivos de este tema

| Ruta | Rol |
|---|---|
| `src/mazos.py` | Importar un mazo de Moxfield o Archidekt (hoy, a la wishlist) |
| `src/db/wishlist.py` | `dim_mazo`, `dim_mazo_carta` y `dim_coleccion` actuales |
| `src/catalogo_scryfall.py` | F1: bajar los archivos masivos de Scryfall y convertirlos en filas |
| `src/db/modelos_catalogo.py` | F1: las tablas del catálogo, con su propia `Base` y `VERSION_ESQUEMA` |
| `src/db/catalogo.py` | F1: el archivo `catalogo_scryfall.db`, su esquema, escrituras y consultas |
| `scripts/actualizar_catalogo.py` | F1: la consola para actualizar o ver el catálogo |
| `tests/test_catalogo_scryfall.py`, `tests/fixtures/scryfall/` | F1: con líneas reales de los archivos del 2026-11-15 |
