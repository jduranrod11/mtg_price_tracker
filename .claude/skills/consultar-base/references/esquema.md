# mtg_tracker.db: lo que el esquema no dice

Las columnas exactas las da `consultar.py esquema [tabla]`, que lee la base viva: si
esta nota y el esquema no coinciden, manda el esquema (Alembic es el dueño, y esta
nota puede haber quedado atrás). Acá va lo que no se deduce de las columnas.

## Contenido
1. Claves y nombres que se confunden
2. Tiempo: UTC en la base, hora local en el log
3. Precios y ofertas (`fact_precios`)
4. Corridas y cobertura
5. Wishlist: activa no es lo mismo que "se busca"
6. Lo que NO se calcula con SQL suelto
7. Escrituras

## 1. Claves y nombres que se confunden

| Lo que uno escribe | Lo que es |
|---|---|
| `dim_tiendas.tienda_id` | No existe: la clave es `dim_tiendas.id`. Los hechos la llaman `tienda_id` |
| `dim_tiendas.url` | `dim_tiendas.url_base`, **sin barra final** |
| `dim_wishlist.nombre` | `dim_wishlist.carta_nombre`. En cambio `dim_cartas.nombre` sí se llama así |
| `dim_cartas.id` vs `dim_wishlist.id` | Distintas: `fact_precios.carta_id` apunta a `dim_cartas`. Se cruzan por nombre (`dim_cartas.nombre = dim_wishlist.carta_nombre`) |
| `dim_ejecucion.id` | No existe: la clave es `ejecucion_id`, un texto `YYYYMMDD_HHMMSS` |

* `dim_tiendas.nombre` es el dominio **sin `www.`** (`reino-eldrazi.cl`) y es lo que muestra
  el tablero. `url_base` es con lo que la carga cruza los resultados: si cambia en medio de
  una corrida, las ofertas de esa tienda se descartan como "sin dimensión".
* Para filtrar por tienda, `t.nombre LIKE '%reino%'` es más cómodo que la URL.

## 2. Tiempo: UTC en la base, hora local en el log

* `ejecucion_id` está en **UTC**, y su orden lexicográfico es el cronológico: `MAX(ejecucion_id)`
  es la última corrida. `20261114_220002` es el 14-11 a las **19:00 de Chile** (UTC-3).
* `inicio_utc`, `fin_utc`, `fecha_extraccion` son UTC aunque SQLite los devuelva sin zona.
* `tracker.log` escribe en **hora local**. Para ubicar una corrida en el log se busca su
  `RUN ID: <ejecucion_id>`, no la hora.

## 3. Precios y ofertas (`fact_precios`)

* Grano: una fila por corrida × tienda × carta × impresión (edición, idioma, acabado, estado,
  variantes) × **precio**. Dos copias iguales al mismo precio son una fila con `stock` sumado.
* `precio_clp` está en pesos reales. El de Card Kingdom ya viene convertido con la tasa de esa
  corrida (`dim_ejecucion.tasa_usd_clp`).
* `stock` NULL = la tienda no publica cantidades (no es cero). `url_oferta` NULL = sin enlace.
* `idioma` usa códigos (`EN`, `ES`, `JP`...), `acabado` es `Foil` o `Normal` y `estado` va de
  `NM` a `DM`. La carga ya descartó los idiomas y estados que el pipeline no acepta.
* `edicion` es código (`2X2`) o nombre de set (`Double Masters 2022`) según la tienda, y puede
  venir vacía (la Shopify de reino-eldrazi hasta el 2026-11-14).
* Card Kingdom es el benchmark (USD convertido), no una tienda donde comprar: compararla con las
  locales por precio crudo mezcla cosas distintas.

## 4. Corridas y cobertura

* `dim_ejecucion.estado`: `en_curso` (abierta, **o muerta sin cerrar**), `ok`, `parcial` (alguna
  tienda sin filas), `fallida`, `historica`. Una `en_curso` está viva solo si su `pid` sigue
  vivo: para saberlo, la skill `diagnosticar-corrida`.
* `modo`: `completa` o `seleccion` (corrida acotada a algunas tiendas). Una `seleccion` con
  pocas tiendas no es una corrida a la que le faltaron.
* `fact_corrida_tienda`: cartas buscadas, cartas con oferta y ofertas por tienda y corrida. La
  cobertura es `cartas_con_oferta / cartas_buscadas`.

## 5. Wishlist: activa no es lo mismo que "se busca"

`dim_wishlist.activa = 1` cuenta ~500 cartas, pero una corrida busca ~160: una carta entra
solo si está pendiente para alguien (`se_busca` en `src/db/wishlist.py`), así que no se busca
si todos sus mazos están apagados (`dim_mazo.activo`) o si ya la compraron todos los que la
necesitan (`dim_coleccion`). El número real lo da `cartas_buscadas` en `fact_corrida_tienda`, o
`obtener_wishlist_activa()`.

## 6. Lo que NO se calcula con SQL suelto

La lógica de negocio tiene un solo dueño y no se reimplementa en una consulta (Reglas #4):

| Pregunta | Dónde está |
|---|---|
| ¿Cuál es el precio vigente de cada tienda? (descarta corridas degradadas) | `cargar_precios_vigentes()` en `src/analytics/dolar_efectivo.py` |
| ¿Qué corrida de una tienda está degradada? | `marcar_degradadas()` / `cargar_cobertura()` en `src/analytics/salud.py` |
| Dólar Efectivo, ganadora, precio total con comisión y entrega | `src/analytics/dolar_efectivo.py` |

La "última corrida" de una tienda **no es** su snapshot vigente: si esa corrida cayó bajo la
mitad de la mediana de sus 10 anteriores, la app sigue mostrando la anterior. `consultar.py
carta` devuelve las ofertas crudas de la última corrida de cada tienda y lo dice así.

## 7. Escrituras

Esta skill no escribe. Toda escritura de configuración va por los helpers de `src/db/` (Reglas
#6): `registrar_tienda`, `cambiar_url_tienda`, `agregar_a_wishlist`, `registrar_tasa`,
`aplicar_cambios_*`... Y **nunca con una corrida viva**: la carga cruza por URL y nombre lo que
leyó al empezar (ver la memoria `no-editar-durante-corrida`).
