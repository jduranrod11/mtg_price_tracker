---
paths:
  - "src/db/compras.py"
  - "src/db/personas.py"
  - "src/analytics/compras.py"
  - "src/api/rutas/compras.py"
  - "migrations/versions/a4d8e1c7b392_personas_y_compras.py"
  - "web/src/paginas/Compras.tsx"
  - "web/src/componentes/FormularioCompra*"
  - "web/src/componentes/SelectorPersona.tsx"
  - "web/src/lib/persona.ts"
  - "tests/test_compras.py"
---

# «La compré»: compras registradas, personas y estadísticas

Pedido del usuario el 2026-11-21. Hasta entonces el sistema decía dónde comprar, pero no guardaba
qué se compró ni cuánto valía ese día. Sin eso no hay forma de saber si las compras fueron buenas.

## Qué es

* Un botón (bolsa) **«La compré»** en cada oferta del panel de una carta (`DetalleCarta`). **No
  está en la foto del móvil**: es de solo lectura (`movil.md`; `FichaCarta` va sin `comprable`).
* El formulario (`FormularioCompra.tsx`) pide:
  * **Quién**: por defecto «quién soy» (ver *Personas*).
  * **Impresión**: propone la que calza con la edición de la tienda, por código o por nombre
    normalizado del set (`impresiones_para_edicion`, `src/db/catalogo.py`). Dentro del set, la de
    **número de colección más bajo**: las variantes se numeran después del tamaño del set.
    Medido con Cloudsteel Kirin (NEO): normal #8, showcase #364, phyrexiana #435.
    **La carta se ve en la impresión elegida y cambia con ella** (pedido del usuario, 2026-11-21):
    validación visual de lo que se compró, por `/api/imagen` con su id (Reglas #5, del catálogo
    local); sin catálogo, la de la edición de la tienda. Verificado con Mana Tithe: PLST (Planar
    Chaos) y TSR se distinguen al cambiar el selector.
  * **Cantidad** y **pagado c/u**. Por defecto el costo real; si el usuario no lo cambia, el
    front manda `null` y el servidor usa el costo real que midió él.
* El costo real por defecto **incluye la entrega prorrateada por la canasta** (el supuesto queda
  en `canasta`). Decisión: es el costo con que se comparó la oferta. Lo realmente pagado se
  corrige a mano.

## `fact_compra` es historia

* Guarda **lo que valía todo ese día**: costo real, referencia de Card Kingdom en CLP y USD, tasa,
  Dólar Efectivo de lo pagado, comparabilidad y canasta. Los importes son **por unidad**.
* **No se edita ni se borra: se anula** (`anulada_utc`). Una compra anulada sigue en la tabla y
  se ve marcada.
* **El número no lo calcula la ruta ni el front** (Reglas #4). El servidor vuelve a encontrar la
  oferta en el snapshot vigente y la mide con `dolar_efectivo.medir_oferta`; el Dólar Efectivo de
  lo pagado sale de `dolar_efectivo_de` (`dolar-efectivo.md`).
* **409** si la oferta ya no está en el snapshot (hay que recargar la carta) y **409** con su
  motivo si es de Card Kingdom: es la referencia, no una compra (Reglas #7).

## A dónde va la carta

Registrar hace dos cosas en la misma transacción (`registrar_compra`, `src/db/compras.py`):

* **Con impresión del catálogo**: una **copia** en la lista manual **«Compras»** de la persona
  (`dim_copia`, origen manual, suma como «Sueltas»; se puede sacar desde *Colección*). La copia
  lleva el nombre de la wishlist (el de la oferta), para que `quien_la_tiene` calce, y
  `precio_compra` = lo pagado. Destino `copia`.
* **Sin catálogo** (un token, que Scryfall no trae como carta): la marca de `dim_coleccion`.
  Destino `marca`. Si la persona ya tenía la marca: `ya_la_tenia`.
* Cualquiera de las dos **apaga la carta para esa persona**: deja de buscarse y ofrecerse si
  nadie más la necesita (`catalogo.md`). Medido en una copia de la base: Cloudsteel Kirin salió
  del carrito al comprarla Pepe.

**Anular** (`anular_compra`) saca lo que la compra sumó: la copia de «Compras» (si ya no estaba,
no es error) o la marca. Bug que encontró `revisor-reglas` y quedó corregido: la compra B
`ya_la_tenia` existía porque A había puesto la marca; anular A borraba la marca aunque B seguía
vigente. Ahora, si otra compra vigente de esa persona y carta (marca o `ya_la_tenia`) la sostiene,
la marca pasa a ser de esa (su destino pasa a `marca`), y anular después a B la quita. **Una
`ya_la_tenia` con la marca puesta a mano nunca la quita.**

## Personas

* `dim_persona`: **nombre único** y **correo único opcional** (minúsculas, forma mínima). El correo
  es la llave con que una cuenta se reconocerá en la etapa 2.
* **Las columnas `dueno` de las otras tablas siguen siendo texto.** Una FK obligaba a reconstruir
  `dim_wishlist` y `dim_mazo`, que chocan con las FK que les apuntan. `listar_personas` = la
  tabla ∪ `DUENOS_COLECCION` ∪ los dueños que ya existen, con Pepe y Mari primero.
* La migración siembra a los dueños existentes (en producción: Pepe, Mari, Adriano).
* **Un nombre en blanco se rechaza.** `validar_dueno` lo convertía en Pepe y le cambiaba el correo
  (lo encontró `revisor-reglas`).
* **«Quién soy»** va en la barra, guardado en `localStorage` (es por navegador), y en el teléfono
  se achica a un ícono. *Colección* parte en esa persona.

## Estadísticas (*Colección → Compras*, `src/analytics/compras.py`)

* **Gastado**, **valor Card Kingdom** y **ahorro**, estos dos solo sobre las compras que tenían
  referencia.
* El **Dólar Efectivo de un grupo** es lo pagado dividido por los dólares de mercado del grupo:
  ponderado, no el promedio simple de los de cada compra.
* Por **tienda** (el marketplace cuenta como una tienda: la pregunta es por tienda, aunque cada
  vendedor sea un pedido), por **mes en hora local** (las fechas viajan con zona UTC) y por
  **persona**.
* **Mejor tienda** = menor Dólar Efectivo con al menos 3 compras.

## Etapa 2: la nube (propuesta, pendiente de decisión del usuario)

Hoy la app corre en el PC y no tiene cuentas. Lo propuesto:

* **Cloudflare Tunnel + Cloudflare Access**: la app y la corrida siguen en el PC; login por
  correo; plan gratis hasta 50 usuarios. Pide un dominio en Cloudflare y el PC encendido.
* Reconocer a la persona por el correo de Access (de ahí `dim_persona.correo`), un administrador
  para correr, renovar el pase y *Ajustes*, y que cada uno compre a su nombre.
* Alternativa más cara: mudar la app a un servidor con base compartida.

## Deuda conocida (actualizar al resolverla)

* **Borrar la lista «Compras» desde *Colección* saca las copias sin anular las compras**: el
  historial queda con destino `copia`.
* **`ck_usd` usa la tasa vigente al comprar sobre un precio de Card Kingdom convertido con la tasa
  de la corrida** (la misma deuda de Reglas #3). Tampoco se guarda el `ejecucion_id` de la oferta:
  el snapshot vigente no lo trae.
* **Al sumarse a una copia existente de «Compras», la copia conserva el precio de la primera
  compra.**
* Falta el **valor de hoy contra lo pagado**.
* **Sin cuentas**: cualquiera puede registrar a nombre de otro (etapa 2).

## Archivos de este tema

| Ruta | Rol |
|---|---|
| `src/db/compras.py` | Registrar, anular y listar compras (`fact_compra`), con su efecto en la colección |
| `src/db/personas.py` | `dim_persona`: crear, validar y `listar_personas` |
| `src/analytics/compras.py` | Estadísticas: gastado, ahorro, Dólar Efectivo ponderado, por tienda, mes y persona |
| `src/api/rutas/compras.py` | API: personas, impresiones de una oferta, registrar, anular y listar |
| `migrations/versions/a4d8e1c7b392_personas_y_compras.py` | Crea `dim_persona` y `fact_compra` y siembra a los dueños existentes |
| `web/src/paginas/Compras.tsx` | *Colección → Compras*: historial y estadísticas |
| `web/src/componentes/FormularioCompra.tsx` | El formulario de «La compré» |
| `web/src/componentes/SelectorPersona.tsx`, `web/src/lib/persona.ts` | «Quién soy» en la barra y su almacenamiento |
| `tests/test_compras.py` | Registrar, anular (con el caso de la marca compartida), personas y estadísticas |
