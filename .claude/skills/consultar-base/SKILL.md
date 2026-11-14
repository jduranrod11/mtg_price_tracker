---
name: consultar-base
description: Consulta mtg_tracker.db (la base SQLite del MTG Price Tracker) en solo lectura, con un script que conoce el esquema real y trae las consultas de siempre listas (corridas, tiendas, cobertura de una tienda, ofertas de una tienda en una corrida, una carta en todas las tiendas, wishlist). Úsala siempre que haya que mirar datos de la base, aunque no se pida una consulta (verificar qué cargó una corrida, cuántas cartas trajo una tienda, en qué precio está una carta, qué URL o comisión tiene una tienda, cuántas cartas se buscan, comparar una corrida contra otra o revisar un dato antes de cambiar código). Evita adivinar nombres de columnas (dim_tiendas.id y no tienda_id, url_base y no url, dim_wishlist.carta_nombre). No sirve para escribir, porque las escrituras van por los helpers de src/db/.
---

# Consultar la base

`mtg_tracker.db` es la base SQLite del proyecto (esquema en estrella, `fact_precios` +
dimensiones + tablas de configuración y de operación). Esta skill existe porque consultarla
"a mano" falla por cosas tontas: nombres de columnas que no son los que uno espera, horas UTC
leídas como locales, y la última corrida de una tienda confundida con su precio vigente.

## Cómo consultar

Desde la raíz del proyecto, siempre con el script (abre la base en solo lectura, sale en UTF-8
aunque la consola sea cp1252, y no necesita `PYTHONPATH`):

```bash
S=.claude/skills/consultar-base/scripts/consultar.py
uv run python $S corridas [N]                    # últimas corridas: estado, modo, tiendas, filas, minutos, pid
uv run python $S tiendas                         # id, nombre, url_base, activa, comisión, descuento, entregas
uv run python $S cobertura reino [N]             # una tienda corrida a corrida (acepta parte del nombre)
uv run python $S ofertas paytowin [EJECUCION_ID] # ofertas de una tienda en una corrida (por defecto, su última)
uv run python $S carta "Teferi's Protection"     # ofertas crudas de la carta en la última corrida de cada tienda
uv run python $S wishlist                        # conteos de wishlist y mazos
uv run python $S esquema [tabla ...]             # el esquema vivo: columnas, claves, foráneas y filas
uv run python $S sql "SELECT ..."                # cualquier consulta de lectura
```

Opciones de cualquier subcomando, al final: `--limite N` (50 por defecto), `--completo` (no
recorta celdas largas como `url_oferta`) y `--base RUTA` (por ejemplo, un respaldo descomprimido).

Antes de escribir una consulta libre sobre una tabla que no conoces, corre `esquema <tabla>`:
cuesta un segundo y ahorra el ida y vuelta de un `no such column`.

## Antes de sacar conclusiones

Lee `references/esquema.md` cuando la pregunta toque alguno de estos temas: son los errores
que esta base induce.

- **Tiempo:** `ejecucion_id` e `*_utc` están en UTC (Chile es UTC-3); `tracker.log` en hora
  local. `20261114_220002` es la corrida de las 19:00.
- **Vigente no es lo mismo que última:** la app descarta las corridas degradadas de cada tienda.
  Para "¿qué precio muestra la app?" está `cargar_precios_vigentes()`
  (`src/analytics/dolar_efectivo.py`), no un `MAX(ejecucion_id)`.
- **Lógica de negocio:** el Dólar Efectivo, la ganadora o el precio total con comisión y entrega
  no se recalculan en SQL (Reglas #4): se llama a la analítica.
- **Wishlist:** `dim_wishlist.activa` no es lo que se busca; lo que se busca es
  `cartas_buscadas` de la corrida.
- **`stock` NULL** significa que la tienda no publica cantidades, no que haya cero.

## Qué no hace

No escribe, y la conexión lo impide (`mode=ro` + `query_only`). Si la tarea es cambiar un dato,
es trabajo de los helpers de `src/db/` (Reglas #6), y nunca con una corrida viva. Para saber si
hay una, o por qué falló una corrida, está la skill `diagnosticar-corrida`.

## Al responder

Muestra la consulta que corriste y la parte de la salida que respalda la conclusión, no la
tabla entera. Si comparas corridas, nombra sus `ejecucion_id` con su hora local.
