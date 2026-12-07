---
paths:
  - "src/analytics/dolar_efectivo.py"
  - "src/analytics/optimizador.py"
  - "src/db/entregas.py"
  - "src/db/vendedores.py"
  - "src/db/tiendas.py"
  - "src/api/rutas/mercado.py"
  - "src/api/rutas/entregas.py"
  - "web/src/paginas/Entregas.tsx"
  - "tests/test_por_persona.py"
  - "tests/test_costos_tienda.py"
  - "tests/test_entregas.py"
  - "tests/test_optimizador.py"
  - "tests/test_marketplace_pedidos.py"
  - "tests/test_vendedores.py"
  - "tests/test_tiendas*.py"
---

# Costo real de compra: comisión, entrega y pedidos

## Reglas de Negocio Críticas (¡NO MODIFICAR SIN AUTORIZACIÓN!)

7. **Costo real de compra (comisión + entrega):** el precio publicado no es lo que sale la
   carta. `dim_tiendas.comision_pct` guarda lo que la tienda cobra **sobre el precio**, y
   `dim_tienda_entrega` guarda **cómo llega la carta**: una fila por modalidad
   (`envio_domicilio`, `retiro_tienda`, `punto_despacho`) con su `costo`, `gratis_desde`,
   `plazo_dias` y `comuna`. `calcular_precio_total()` arma con eso el **`Precio_Total_CLP`**,
   que es la base del Dólar Efectivo y del ranking. Comparar por el precio de la etiqueta hacía
   ganar sistemáticamente a la tienda con el despacho más caro.

   * **La entrega es una tabla y no un par de columnas** porque una tienda ofrece varias formas
     a la vez ("retiro gratis en Providencia" *y* "despacho $3.500, gratis sobre $50.000"), y
     eso con dos booleanos no se puede escribir.
   * **`preferida` decide con cuál se compara la tienda para el administrador** (las demás
     personas eligen la suya desde el 2026-12-07, ver *Cómo recibe cada persona*); a falta de
     una marcada, gana la más barata. Es la respuesta a "para esta tienda, ¿retiro o envío?". Solo puede haber una por
     tienda, y esa invariante la sostienen los helpers de `src/db/entregas.py`, no la base:
     SQLite no tiene índices únicos parciales portables.
   * El viejo `retiro_en_tienda` era **informativo** —no descontaba nada—, así que una tienda
     con retiro gratis a la vuelta perdía contra una que despacha por $4.000. Ahora el retiro
     preferido entra al ranking con su costo real, que suele ser cero.
   * Una tienda **sin ninguna modalidad declarada** se compara como si la entrega fuera gratis
     y queda favorecida sin que nadie lo haya decidido: `tiendas_sin_entrega()` las lista y la
     app web lo avisa en *Ajustes → Tiendas y entregas*.

   * **El descuento es el espejo de la comisión.** `dim_tiendas.descuento_pct` guarda una
     promoción puntual de la tienda (oasisgames al 15% por código, desde el 2026-09-15) y
     `descuento_nota` cómo se obtiene (el código). Se resta **primero** y la comisión va
     sobre lo rebajado, que es lo que cobra la tienda; el envío gratis se mide con el precio
     ya rebajado. Se edita en la grilla de tiendas de Administración, con el mismo rango
     0–100 que la comisión, y el análisis avisa mientras esté vigente porque el precio de la
     etiqueta no lo muestra y el código hay que ingresarlo al comprar. **Hay que volver a
     ponerlo en cero cuando la promoción termina**: como toda condición, re-evalúa también
     las corridas ya cargadas.
   * **La entrega se prorratea; la comisión no.** La entrega se cobra una vez por *pedido*,
     así que su peso por carta depende de cuántas se compren juntas: se divide por
     `CANASTA_CARTAS` (6 por defecto, ajustable en los *Supuestos* de la portada). La
     comisión es un porcentaje sobre el precio y se aplica derecho. Con `canasta=1` se ve
     el peor caso, comprar la carta sola.
   * **A Card Kingdom no se le aplican costos.** Es el benchmark del valor de mercado de la
     carta, no una compra que se vaya a hacer: sumarle despacho subiría el denominador y
     bajaría el Dólar Efectivo de todas las cartas a la vez, moviendo el indicador entero.
   * **El carrito no usa el prorrateo.** `resumen_carrito()` totaliza pedidos reales, donde
     la entrega se paga una sola vez por pedido y su umbral de gratis se mide contra el
     subtotal efectivo. Son dos preguntas distintas: comparar cartas sueltas entre tiendas
     (prorrateo) y saber cuánto se va a pagar (pedido).
   * **El optimizador de pedido responde una tercera pregunta**: dado el conjunto de cartas,
     *en qué pedidos compro qué* para pagar lo menos posible. El ranking elige carta por carta
     y deja plata en la mesa: a veces conviene pagar un poco más por una carta en otro pedido
     si con eso ese pedido alcanza su envío gratis o se evita abrir uno nuevo.
     `src/analytics/optimizador.py` lo resuelve **exacto** con `scipy.optimize.milp` (HiGHS):
     una binaria por (carta, pedido) candidato, una por pedido abierto y una por pedido que
     alcanza su umbral. Medido el 2026-09-15 sobre 82 cartas y 17 pedidos: 0,26 s, ahorra
     $32.889 (2,8%) contra el carrito carta por carta moviendo 29 cartas, casi todas cartas
     sueltas que se juntan en un mismo vendedor del marketplace para pagar su despacho una vez.
     Decisiones: entra el **precio efectivo** (descuento y comisión) y la entrega una vez por
     pedido, como en `resumen_carrito`; la **preferencia de compra decide dentro de cada
     pedido** (el candidato de una carta en un pedido es su mejor oferta ahí, con la tolerancia
     de siempre) y el total decide entre pedidos; `max_pedidos` acota cuántos se abren, que es
     el precio de la comodidad (con tope 12: +$6.269; con 8: +$66.132), y un tope infactible
     devuelve la asignación vacía en vez de inventar una. No reemplaza al ranking: el Dólar
     Efectivo sigue midiendo cartas sueltas; el optimizador arma la compra.
   * **La unidad de costo es el PEDIDO, no la tienda, y en el marketplace no son lo mismo.**
     Cada vendedor de marketplace.scry.cl es un pedido suyo: su despacho, su umbral de envío
     gratis y su coordinación. Agrupar por dominio le regalaba una ventaja que ninguna tienda
     real tiene — medido el 2026-08-30, 54 de las 76 cartas ganadoras salían de ahí,
     repartidas entre **27 vendedores** (16 de ellos vendían una sola carta), y el carrito
     las mostraba como un pedido con un despacho. Es el mismo sesgo que el viejo
     `retiro_en_tienda`, multiplicado por 27. Ahora `resumen_carrito()` agrupa por
     `unidad_de_pedido()` y el carrito pasó de 10 filas a 36, que es la verdad.
   * **`CANASTA_MARKETPLACE` (1) es distinta de `CANASTA_CARTAS` (6).** Al comparar cartas
     sueltas, a un vendedor del marketplace no se le puede repartir el despacho entre seis
     cartas: no tiene catálogo, tiene las que tiene. La mediana medida de cartas por vendedor
     es 1 y el promedio 2, así que el 1 es a la vez el peor caso y el más común.
   * El dato ya está cargado: el marketplace declara $4.000 de despacho, aplicado **por
     vendedor**. Es el peor caso a propósito y no el costo esperado, y se afina **vendedor por
     vendedor** en `dim_vendedor_entrega` (`src/db/vendedores.py`, grilla *Vendedores del
     marketplace* en Administración): un vendedor con fila reemplaza la condición de la tienda
     (`aplicar_entrega_vendedores`, aplicado en el snapshot vigente y en el histórico, porque
     es configuración y no historial); uno sin fila sigue con el peor caso. El vendedor es el
     slug de la URL, como lo recupera `vendedor_de_url`; no hay columna nueva en `fact_precios`.
   * **El snapshot vigente conserva una fila por vendedor en el marketplace.** `OfertaMasBarata`
     se queda con la oferta más barata por impresión y tienda, y en el marketplace eso dejaba
     un solo vendedor por impresión: los demás quedaban invisibles para el optimizador y para
     sus condiciones propias. Por eso la partición agrega la URL solo para el marketplace
     (2.511 → 2.702 filas, 75 vendedores el 2026-09-15). El ranking no cambia: sigue tomando el
     mínimo. Lo que sí sigue colapsado es el grano de `fact_precios`: dos vendedores al **mismo
     precio** de la misma impresión son una fila (el precio está en la clave, la URL no), así
     que sobrevive la URL de uno solo.
   * Igual que la tasa de cambio, son **configuración y no historial**: editarlas re-evalúa
     también las corridas ya cargadas. Por eso la API invalida su caché al guardarlas.
   * Los rangos se validan antes de persistir —`CONDICIONES_EDITABLES` en `src/db/tiendas.py`
     para la comisión y el descuento, `ENTREGA_EDITABLE` en `src/db/entregas.py` para la entrega—: una
     comisión de 500 o un costo negativo no fallan solos, se propagan callados al ranking de
     toda la tienda.
   * Las columnas del snapshot se llaman `Costo_Entrega` / `Entrega_Gratis_Desde` /
     `Modalidad_Entrega`, no `Costo_Envio`: con el retiro como modalidad de primera clase,
     "envío" era falso la mitad de las veces.

### Cómo recibe cada persona (2026-12-07)

Con la app abierta a amigos, el usuario decidió que retiro o envío **es de cada persona**: «yo no
puedo decidir si comprar en una tienda particular es más beneficioso para todos o solo para mí».
Antes la `preferida` de *Ajustes* (retiro en Las Condes o Providencia en cuatro tiendas) armaba el
total de todos, y un amigo de otra comuna veía totales que suponían retirar donde vive Pepe.

* **Qué ofrece cada tienda y cuánto cuesta** sigue siendo configuración del administrador
  (`dim_tienda_entrega`). **Con cuál se le compara a cada persona** es suya: la del administrador
  sigue siendo `preferida` (la usan la corrida, las alertas, el reporte y el móvil, que son
  suyos); la de los demás, `dim_entrega_persona` (migración `b8f1d3a6e249`).
* **Sin elegir, envío a domicilio** (decisión del usuario): sirve viva donde viva. Si la tienda
  no despacha, su opción más barata. Una sola regla en `src/db/entregas.py` (`entrega_de`,
  `entregas_por_tienda`), que usan el snapshot de la persona y la búsqueda puntual.
* **El snapshot de la persona** (`cargar_precios_vigentes(persona=...)`, `cache.snapshot(persona)`)
  reemplaza la entrega de cada tienda **antes** de la de los vendedores del marketplace, que
  sigue mandando. Card Kingdom no tiene modalidades y no se toca. Lo usan el carrito, el
  optimizador, las ofertas de una carta, el costo de completar un mazo (el de su dueño), armar y
  mejorar, «La compré» (el de quien compra) y *Buscar carta*.
* Cada persona elige en **«Cómo recibo de cada tienda»** (`/entregas`, en su menú;
  `GET/PUT /api/entregas`). *Comprar* le avisa a un amigo cuántas tiendas con retiro todavía
  suponen envío. Elegir re-evalúa también las corridas ya cargadas, como toda condición.

## Deuda conocida (actualizar al resolverla)

* **La entrega de un vendedor del marketplace es una para todos** (`dim_vendedor_entrega`): el
  punto de entrega de un vendedor es un dato suyo, pero si conviene ir a buscarlo es de cada
  persona. Hoy manda sobre la elección de cada uno.
* **Las alertas, el reporte, el móvil y *Evolución* miden con la entrega y los rechazos del
  administrador**: son suyos. El «mínimo de 30 días» del carrito de un amigo sí sale con los suyos
  (`cache.resumen(persona=...)`), y lo paga la primera visita suya después de cada corrida (el
  historial de 30 días tarda ~3 s; solo el del administrador se precalienta).

* **El envío gratis se estima, no se calcula, al comparar cartas sueltas** (Reglas de
  Negocio #7): `calcular_precio_total` decide si el pedido alcanza el umbral multiplicando el
  precio de *esa* carta por la canasta, porque es el único dato de la fila. Donde sí se
  calcula es en `resumen_carrito` (subtotal real por pedido) y en el optimizador de pedido,
  que además elige la asignación con eso en cuenta.
* **Las once tiendas ya tienen su entrega declarada** (cargada a mano el 2026-08-30), así que
  `tiendas_sin_entrega()` no reporta ninguna y la deuda de "todas compiten con envío gratis"
  quedó saldada. Corregirlo reordenó el ranking de arriba abajo: el marketplace pasó de 54 a
  4 cartas de 76 y cardnexus subió de 3 a 28, porque retira gratis en Providencia. El carrito
  bajó de 36 pedidos a 14.
  Falta el `gratis_desde` de las cuatro que cobran despacho: vacío significa **"nunca hay
  envío gratis"**, así que hoy se las trata como si nunca alcanzaras el umbral y quedan
  castigadas de más. La comisión sigue igual: solo marketplace.scry.cl tiene su 5%.
  **Las cuatro sumadas el 2026-10-06** (lacripta, cartaslafortaleza, gameofmagicsingles,
  tiendalacomarca) entraron con despacho a domicilio de **$4.000, el peor caso y no el
  real**: ninguna publica el costo base, lo calcula el checkout. Sí se cargó el envío gratis
  que publican (lacripta desde $50.000, cartaslafortaleza desde $100.000 por Chilexpress).
  gameofmagicsingles despacha desde Concepción (Chilexpress) y tiendalacomarca tiene local
  en San Bernardo (Bluexpress); si alguna resulta tener retiro a mano, se agrega como
  modalidad en *Ajustes → Tiendas y entregas*.
* **El marketplace sigue cargado con el despacho completo ($4.000) como valor por defecto**,
  no con el esperado (la mezcla declarada es 1/2 despacha, 1/4 entrega en PiedraBruja y 1/4 en
  persona, ~$2.000). El zoom por vendedor ya existe (`dim_vendedor_entrega`, Reglas #7), pero
  **está vacío**: al 2026-09-15 hay 75 vendedores vistos y 0 con condición propia. Se llena a
  medida que se les compra; mientras tanto cada vendedor sin fila carga los $4.000.
* **Siete tiendas quedaron con retiro gratis a $0, y el carrito muestra hasta ocho retiros
  distintos como si no costaran nada.** Es la contracara del sesgo que se le corrigió al
  marketplace: allá se penaliza fragmentar en 27 vendedores, acá ocho viajes salen gratis.
  Se evaluó agrupar los retiros por comuna en el carrito —los datos lo permiten, la `comuna`
  está cargada, y serían 3 viajes (Providencia, Las Condes, La Reina) y no 8— y **el usuario
  lo descartó por no ser relevante para decidir qué carta comprar**. Queda anotado para no
  volver a proponerlo sin un motivo nuevo. Si algún día se le pone precio al viaje, hay que
  cobrarlo **una vez por comuna**, no una por tienda.

## Archivos de este tema

| Ruta | Rol |
|---|---|
| `src/db/tiendas.py` | Qué tiendas se recorren (`dim_tiendas.activa`), su selección por corrida y sus condiciones comerciales |
| `src/db/entregas.py` | Modalidades de entrega por tienda y su costo (`dim_tienda_entrega`), y con cuál se le compara a cada persona (`dim_entrega_persona`) |
| `src/api/rutas/entregas.py`, `web/src/paginas/Entregas.tsx` | «Cómo recibo de cada tienda»: cada persona elige la modalidad |
| `tests/test_por_persona.py` | Entrega, rechazos y veredictos de cada persona |
| `src/db/vendedores.py` | Cómo entrega cada vendedor del marketplace, cuando se sabe (`dim_vendedor_entrega`) |
| `src/analytics/optimizador.py` | Optimizador de pedido: asignación carta→pedido que minimiza precios + entregas (MILP exacto) |
