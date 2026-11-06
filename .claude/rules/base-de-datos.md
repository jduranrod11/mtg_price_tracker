---
paths:
  - "src/db/**"
  - "migrations/**"
  - "tests/test_configuracion_sqlite.py"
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

## Archivos de este tema

| Ruta | Rol |
|---|---|
| `src/db/models.py` | Modelos SQLAlchemy: estrella + tablas de configuración |
| `src/db/session.py` | Motor, sesiones y los PRAGMA de SQLite (WAL, claves foráneas) |
| `migrations/` | Alembic: dueño del esquema |
