---
paths:
  - "src/db/**"
  - "migrations/**"
  - "tests/test_configuracion_sqlite.py"
  - "tests/test_respaldo.py"
  - "scripts/respaldar_base.py"
---

# Base de datos y migraciones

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
* **Qué base se abre** también lo decide `src/db/session.py`: `MTG_DB_URL` manda sobre la URL
  por defecto, y desde un worktree la por defecto no se abre (crearía una vacía). Ver `agentes.md`.
* Tablas de **configuración**, fuera de la estrella: `dim_wishlist` (qué cartas se siguen),
  `dim_mazo` (los mazos: dueño, origen, interruptor y cuándo se armó), `dim_mazo_carta` (qué cartas trae cada
  mazo; una carta puede estar en varios), `dim_mazo_entrada` (la lista completa con su impresión), `dim_coleccion` (qué cartas ya tiene cada persona,
  marcado a mano) y `dim_copia` (sus copias: de ManaBox, de un mazo armado o sueltas), ver `catalogo.md`,
  `dim_tasa_cambio` (historial de la tasa CLP/USD por fecha de vigencia),
  `dim_tienda_entrega` (cómo llega la carta y cuánto cuesta, una fila por modalidad),
  `dim_entrega_persona` (con qué modalidad recibe cada persona, salvo el administrador, desde el
  2026-12-07; ver `costos-compra.md`),
  `dim_solicitud_acceso` (quien entró con Google sin cuenta y espera la aprobación del
  administrador, desde el 2026-12-07; ver `cuentas.md`),
  `dim_persona` (quiénes usan el sistema: nombre y correo opcional; las columnas `dueno` de las
  demás tablas **siguen siendo texto**, porque una FK obligaba a reconstruir `dim_wishlist` y
  `dim_mazo`, que tienen FK apuntándoles; ver `compras.md`),
  `dim_token_impresion` (qué impresiones son el token buscado), `dim_oferta_excluida`
  (ofertas rechazadas a mano) y `dim_oferta_impresion` (si una publicación es la impresión
  pedida en la búsqueda puntual), las dos **de cada persona** desde el 2026-12-07 (`persona`). Las dos últimas deciden **qué oferta puede ganar**, no qué se
  busca: el pipeline sigue trayendo todo y el descarte es de la analítica, así que cambiar de
  opinión no obliga a volver a extraer. Las dos
  primeras sacaron del código al diccionario `CARTAS_TARGET` y a la constante
  `TASA_USD_CLP_REFERENCIA`; la tercera sacó de `dim_tiendas` cuatro columnas que no alcanzaban
  para describir la entrega.
* `fact_compra` (2026-11-21) es un **hecho fuera de la estrella**: las compras registradas con
  «La compré», con lo que valía todo ese día. Es historia: no se edita ni se borra, se anula
  (`anulada_utc`). Ver `compras.md`. Por eso `unificar_nombres.py` no le cambia el nombre a una
  doble: anular busca la marca por el nombre de entonces y por el de hoy.
* **Fusiones de datos que dependen del catálogo de Scryfall** (el nombre oficial de una doble,
  `catalogo.md`) van en un **script** y no en una migración: el catálogo es un caché por máquina
  fuera de Alembic, y una migración no puede depender de él.
* Tablas de **operación**: `dim_ejecucion` (una fila por corrida, con su tasa y su estado),
  `fact_corrida_tienda` (cómo le fue a cada tienda en cada corrida) y `fact_busqueda` (el
  historial de búsquedas puntuales, fuera de la estrella: no alimenta el ranking). La segunda es la que
  permite descartar un snapshot degradado sin descartar la corrida entera. `cache_consulta_tienda`
  (2026-12-06) es una **memoria**, no historia: lo último que trajo cada tienda por cada carta en
  una búsqueda puntual, una fila por carta y tienda que se reemplaza y se purga a los 2 días
  (`busqueda.md`, *Memoria y fila*).
* `dim_tiendas` hace doble papel: es dimensión de `fact_precios` y además configuración, con
  el flag `activa` y la **comisión** (`comision_pct`) que alimenta el `Precio_Total_CLP`
  (Reglas de Negocio #7). Son atributos de la tienda, no de la corrida: cambian cuando la
  tienda cambia su política, así que viven en la dimensión y no en `fact_precios`. Los costos
  de entrega salieron de acá a `dim_tienda_entrega`, porque no son un dato único por tienda.
* **Alembic es el dueño del esquema.** Todo cambio de columna o tabla se hace con una
  migración (`uv run alembic revision --autogenerate`), no editando `models.py` a solas.
  `Base.metadata.create_all()` en `main.py` existe solo para inicializar una base nueva.
  **La excepción es el catálogo de Scryfall**, que vive en otro archivo
  (`catalogo_scryfall.db`, desde el 2026-11-15): es un caché que se vuelve a bajar en ~30 s,
  así que no entra al respaldo ni usa Alembic; con otra forma, se recrea vacío
  (`VERSION_ESQUEMA`). La base principal no le apunta con claves foráneas. Ver
  `coleccion-mazos.md`.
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

* **Nunca `batch_alter_table` sobre una tabla con hijos en cascada** (`dim_mazo`: `dim_mazo_carta`,
  `dim_mazo_entrada` y `dim_propuesta_mazo` con ON DELETE CASCADE, y `PRAGMA foreign_keys=ON` también corre en Alembic).
  El modo batch reconstruye la tabla (copia, DROP, RENAME) y el DROP borra los hijos. Medido el
  2026-12-08 con la primera versión de `a4c9e1f7b352` sobre una copia de producción: los 14 mazos
  quedaron sin sus 1281 cartas. Para agregar o quitar una columna simple, `op.add_column` /
  `op.drop_column` nativos de SQLite (NOT NULL exige un default constante). Lo prueba
  `test_agregar_publico_no_borra_las_cartas_de_los_mazos`, subiendo y bajando.
* **Deuda**: el downgrade de `b7e4c2d9f150` (mazos compartidos) todavía usa batch sobre `dim_mazo`:
  bajar esa migración hoy borraría las cartas de los mazos. No bajarla sin reescribirla.

## Respaldo y revisión de índices

Hasta el 2026-11-08 la base no tenía respaldo, y es lo único del sistema que no se puede volver
a bajar: cada corrida es una foto del mercado de ese día. Al cerrar bien cada corrida, después
de la foto del móvil y las alertas, el pipeline corre `_mantener_base` (cada paso falla por su
cuenta y ninguno marca la corrida como fallida):

1. **Estadísticas del planificador** (`indices.actualizar_estadisticas`, `PRAGMA
   optimize=0x10002`). La base nunca había corrido `ANALYZE`; medido ese día sobre una copia, el
   snapshot vigente bajó de 0,52 s a 0,18 s. Cuesta ~0,2 s.
2. **Respaldo** (`src/db/respaldo.py`): copia con la API de respaldo de SQLite (con WAL, copiar
   el `.db` a mano pierde lo que sigue en el `-wal`), `PRAGMA quick_check` sobre la copia antes
   de guardarla, zip (147 MB → 28 MB, ~3 s en total) y rotación: el más nuevo de cada uno de los
   últimos 7 días y de las últimas 4 semanas con respaldo. Solo borra archivos con su propio
   nombre. La carpeta va en `respaldo.env` (`CARPETA=...`); sin él, `respaldos/` en la raíz,
   que no protege de que falle el disco: conviene una carpeta sincronizada. Cómo restaurar
   está en `scripts/respaldar_base.py`.
3. **Revisión de índices, una vez al mes** (`indices.revisar_si_toca`, `DIAS_ENTRE_REVISIONES`).
   Mide las consultas que pagan la app, el reporte y las alertas (las arma la analítica misma,
   no copias), guarda tiempos y planes en `reportes/indices/<fecha>.json` y avisa con WARNING si
   una pasa su tope (`TOPES_SEGUNDOS`), si tardó más del doble que en la revisión anterior o si
   su plan lee `fact_precios` entera. Línea base del 2026-11-08, con 448.386 filas: vigentes
   0,20 s, historial de 30 días 3,10 s (el costo es procesar 175 mil filas, no un índice
   faltante), cobertura < 0,01 s. Los `SCAN p` del plan son el CTE `Cobertura p`, no la tabla.

**Qué hacer con un aviso de la revisión:** no se crea un índice "por si acaso". Se reproduce la
consulta con `EXPLAIN QUERY PLAN` sobre una copia (un respaldo sirve), se prueba el índice ahí
midiendo antes y después, y si gana va en una migración de Alembic con la medición en su
docstring. Un índice cuesta en cada INSERT de la carga y en tamaño de base. Si un tope se queda
corto porque la base creció de forma normal, se sube el tope con la medición nueva, no se apaga
el aviso.

## Archivos de este tema

| Ruta | Rol |
|---|---|
| `src/db/models.py` | Modelos SQLAlchemy: estrella + tablas de configuración |
| `src/db/session.py` | Motor, sesiones y los PRAGMA de SQLite (WAL, claves foráneas) |
| `migrations/` | Alembic: dueño del esquema |
| `src/db/respaldo.py` | Respaldo de la base al cerrar cada corrida: copia verificada, zip y rotación |
| `src/db/indices.py` | Estadísticas del planificador y revisión mensual de las consultas críticas |
| `scripts/respaldar_base.py` | Respaldo a mano, lista de respaldos y revisión de índices sin esperar el mes |
