---
paths:
  - "tests/test_benchmark_marco.py"
  - "src/analytics/dolar_efectivo.py"
  - "src/analytics/historico.py"
  - "src/analytics/salud.py"
  - "src/db/tasas.py"
  - "src/config.py"
  - "reporte_oportunidades.py"
  - "src/api/rutas/mercado.py"
  - "src/api/rutas/evolucion.py"
  - "tests/test_dolar_efectivo.py"
  - "tests/test_benchmark_comparable.py"
  - "tests/test_cobertura.py"
  - "tests/test_preferencia_compra.py"
  - "tests/test_tasa_cambio.py"
  - "tests/test_historico.py"
  - "tests/test_salud.py"
  - "tests/test_precios.py"
---

# Dólar Efectivo: snapshot, tasa y ganador

## Reglas de Negocio Críticas (¡NO MODIFICAR SIN AUTORIZACIÓN!)

2. **Asincronía de datos entre tiendas:** las tiendas no se actualizan al mismo tiempo.
   Las consultas analíticas deben buscar la última `ejecucion_id` **de cada tienda por
   separado** (`GROUP BY tienda_id`), nunca una ejecución global.
   Un run **degradado** ya no se convierte en "lo vigente": `fact_corrida_tienda` guarda la
   cobertura de cada tienda en cada corrida (`cartas_buscadas` / `cartas_con_oferta`) y la
   consulta descarta la corrida cuya cobertura cayó por debajo de `UMBRAL_COBERTURA` (la mitad)
   de la **mediana de las `VENTANA_COBERTURA` (10) corridas anteriores** de esa misma tienda,
   quedándose con el último snapshot sano. Se compara contra su propia historia y no contra las
   demás porque una tienda chica tiene cobertura baja de forma legítima; lo que delata un
   bloqueo es que se derrumbe respecto de sí misma. Las corridas sin cobertura registrada (las
   anteriores a esa tabla) no se pueden juzgar y entran, y también la primera de cada tienda.

   **La vara era el récord histórico de la tienda, y se cambió el 2026-11-02** (autorizado por
   el usuario). Usar la razón y no la cantidad cubría que la wishlist creciera, pero no que
   cambiara de **contenido**: el 2026-10-31 una corrida con tres mazos de staples encendidos
   (Urtet, Too Fast Too Scaly, Lightning: Sol Ring, shocklands, fetchlands, que toda tienda
   tiene) dejó récords de 50/87 en cartaslafortaleza y 56/87 en gamequest. Apagados esos mazos,
   su cobertura de siempre (10/73, 20/73) quedó bajo la mitad del récord para siempre: el
   carrito siguió con sus precios del 31-10 (1 carta activa cada una en vez de 10 y 20) y la
   alerta las daba por caídas con las páginas funcionando. Sobre el historial completo, la
   mediana marca las mismas caídas reales (cardnexus 2026-08-30, marketplace 2026-09-18 a 25,
   lacripta 2026-10-22) y ninguna de las falsas (5 en cartaslafortaleza, 6 en gamequest, 6 en
   oasisgames con el récord). Dos detalles:
   * **Cero cartas en una tienda que alguna vez trajo algo es degradada siempre.** Sin eso, una
     caída de más de media ventana (el marketplace estuvo una semana en cero) deja la mediana
     en cero y pasa por normal.
   * **La regla vive dos veces y tiene que coincidir**: en SQL (`CorridasDegradadas`, que decide
     el snapshot) y en pandas (`marcar_degradadas` en `salud.py`, que decide el diagnóstico de
     *Evolución* y de las alertas). Medido sobre la base real: las dos marcan las mismas 14
     corridas. La referencia se calcula sobre la historia completa antes de recortar el
     período, como en la consulta.

   **La misma tabla sirve para ver venir el problema**, no solo para descartarlo después:
   `src/analytics/salud.py` diagnostica cada tienda por su cobertura en el tiempo (`caída` si
   la última corrida quedó bajo el corte, `en baja` si cayó más de `UMBRAL_EN_BAJA` = 15% de
   punta a punta del período, `sana`), y *Evolución* lo muestra con `Margen`
   (cobertura actual / referencia: la distancia al corte). Dos decisiones medidas:
   * **La tendencia se mide por día y contra el inicio del período**, no corrida contra
     corrida: las corridas se apiñan (tres el 2026-09-15) y una baja de semanas es gradual.
     Medido sobre 30 días: oasisgames -28%, gamequest -27%, magic4ever -25%, y ninguna
     pasaba del -10% contra la ventana contigua.
   * **El corte ya no castiga una baja lenta**: la mediana de las últimas corridas la sigue,
     así que una baja gradual y legítima (menos stock) no termina cruzándolo, como pasaba
     contra el récord. Verla es trabajo de `en baja`. El costado opuesto: una tienda que se
     degrada de a poco, sin derrumbarse, nunca se descarta. Mover `UMBRAL_COBERTURA` o
     `VENTANA_COBERTURA` sigue siendo decisión del usuario.
   * **`en baja` también se confunde con un cambio de wishlist**: compara el inicio del período
     con el final, y si en medio se apagaron mazos de cartas comunes la cobertura cae sin
     que la tienda haya cambiado (reino-eldrazi el 2026-11-02). Es un aviso chico al pie de la
     alerta y no descarta nada, así que no se tocó.

3. **Tasa de cambio (SCD por fecha de vigencia):** la tasa CLP/USD vive en la tabla
   `dim_tasa_cambio` y se consulta **únicamente** con `src.db.obtener_tasa_vigente()`, que
   devuelve la fila más reciente con `fecha_vigencia <= fecha` (por defecto, hoy en UTC).
   No hay constante de tasa en el código: `src/config.py` solo conserva
   `TASA_USD_CLP_SEMILLA` para sembrar una base nueva, y nadie la importa en runtime.
   Registrar una tasa nueva es **insertar una fila**, jamás editar la anterior: el histórico
   de `fact_precios` guarda el precio de Card Kingdom **ya convertido a CLP** con la tasa que
   regía al extraer, así que corregir una fila vieja no recalcula nada — solo destruye la
   trazabilidad de con qué tasa se convirtió cada corrida.
   Si no hay tasa aplicable, `obtener_tasa_vigente` levanta `TasaCambioNoDisponible` y el
   pipeline aborta: nunca se cae a un valor por defecto (mismo criterio que la Regla #1).
   Desde `dim_ejecucion`, **cada corrida guarda la tasa con la que convirtió** (`tasa_usd_clp`),
   así que una corrida vieja ya se puede volver a interpretar con su propia vara.
   *Pendiente conocido:* la app web y el reporte siguen comparando el snapshot actual contra
   la tasa de **hoy**; el dato ya está en la base, falta que las vistas lo usen.

4. **Umbrales del Dólar Efectivo:** viven en `src/analytics/dolar_efectivo.py`
   (`UMBRAL_CONVENIENTE`, `UMBRAL_MERCADO`) y son la fuente única para la app web y los reportes.
   Ninguna vista recalcula el indicador por su cuenta.

   **La oferta ganadora de cada carta no es solo la más barata: hay una preferencia de
   compra.** `ORDEN_PREFERENCIA` la declara —EN/NM, EN/LP, ES/NM, ES/LP— y sale de cómo
   compra el usuario, no de una regla de mercado: el idioma pesa **más** que el estado, así
   que una inglesa LP se prefiere a una española NM. `elegir_mejor_oferta()` toma, entre las
   ofertas que caben en un `TOLERANCIA_PREFERENCIA` (15%) sobre el precio mínimo de esa
   carta, la mejor del orden; a igual posición vuelve a mandar el precio.
   * **El 15% está medido**, no elegido a ojo. Sobre el snapshot del 2026-08-30, aplicar la
     preferencia sin tope cambiaba 11 de 76 cartas por $12.125 CLP, pero el reparto es muy
     desparejo: cinco de esas once costaban menos de $200 (`Nature's Lore`: +$20, o sea
     regalado) y tres costaban entre $1.840 y $5.092 (`Tribute to the World Tree`: +32% por
     pasar de ES/NM a EN/NM). Con 15% quedan 7 cambios por $2.615: se compran los baratos y
     se descartan los tres caros.
   * **El acabado no entra al ranking a propósito.** Foil y Normal compiten solo por precio.
     Hay foils poco comunes que sí valdrían una preferencia, pero son un puñado de casos y
     distinguirlos pediría separar "foil normal" de "foil especial", dato que ninguna tienda
     publica de forma parseable.
   * La columna **`Preferencia`** declara cuál criterio ganó: `preferida` o `más barata`.
     Sin eso, ver una copia en español arriba del ranking parece un error del filtro.
   * Es **configuración y no historial**, como la tasa y las comisiones: el slider de la
     barra lateral la mueve en vivo y re-evalúa también las corridas ya cargadas. Por eso la
     preferencia vive en la analítica y **no** se aplica como filtro en la carga: descartar
     ofertas al escribirlas impediría cambiar de opinión sin volver a extraer.
   * Con `tolerancia = 0` se recupera el comportamiento anterior, salvo que un empate exacto
     ahora lo rompe la preferencia en vez del orden de las filas.

   **No toda oferta puede ganar.** Dos cosas dejan una fuera del ranking sin sacarla
   del detalle, y las dos son configuración (re-evalúan también las corridas ya cargadas):

   * **No es esa impresión.** El nombre de un token no lo identifica: `Plant Token` son el
     0/1 de Zendikar, el 0/2 de Ixalan y el 1/1 de Karlov Manor, y el filtro de nombres —que
     es correcto— acepta a los tres. Como gana el más barato, el tablero recomendaba comprar
     el que no era: medido el 2026-09-17, ganaba un `TBFZ` a $300 cuando el que servía (el
     0/2 de `Dowsing Dagger`) estaba a $500 en oasisgames. `dim_token_impresion` declara
     cuáles sirven (ver *Identidad de un token*).
   * **La rechazaste a mano** (`dim_oferta_excluida`), que es la salida para lo que ninguna
     regla cubre: un título mal parseado, un vendedor que publica cualquier cosa. Se rechaza
     y se deshace desde el panel de ofertas de la carta. **Desde el 2026-12-07 el rechazo es
     de quien lo hace** (`persona`, decisión del usuario): saca la oferta de su ranking y no
     del de los demás; *Ajustes → Rechazos* lista los del administrador.

   **El snapshot es el de una persona** (2026-12-07): `cargar_precios_vigentes(persona=...)` y
   `cargar_historial(persona=...)` aplican su entrega (`costos-compra.md`) y sus rechazos; sin
   persona, los del administrador, que usan la corrida, el reporte, las alertas y el móvil. El
   cálculo y los umbrales no cambian: solo con qué configuración se mide.

   `marcar_elegibilidad()` las marca con `Elegible` y `Motivo_Descarte`; `elegir_mejor_oferta`
   y el benchmark solo miran las elegibles. Decisiones que conviene no deshacer:
   * **Se marcan, no se borran.** La oferta sigue en el detalle con su motivo al lado: una
     que desaparece sin explicación parece un filtro roto.
   * **La no elegible tampoco entra al presupuesto** de la tolerancia de preferencia. Si
     entrara, el mínimo de la carta sería el precio de otra carta y la tolerancia se
     calcularía sobre él.
   * **El benchmark se filtra igual.** El Plant más barato de Card Kingdom también puede ser
     otro Plant, y comparar contra él inventa un Dólar Efectivo de una carta que no se compra
     (medido: `Otter Token` pasó de DE $5.046 a $1.865 al emparejar la impresión).
   * **El benchmark excluye las publicaciones "Not Tournament Legal" de Card Kingdom**
     (2026-11-17, autorizado por el usuario; detalle y cifras en `card-kingdom.md`): la
     más barata de una carta no puede ser una edición que no se juega (Underground Sea
     US$399,99 de 30th Anniversary contra US$1.499,99 legal). **La serie tiene un salto en la
     primera corrida después del cambio** en esas 31 cartas (las corridas ya cargadas conservan
     sus filas no legales): en *Evolución* y en los movimientos es el benchmark corregido, no
     un movimiento del mercado.
   * **Una carta sin ninguna oferta elegible desaparece del ranking**, no se queda con "la
     más barata de lo que hay". El optimizador también lo contempla: sin candidatas devuelve
     la asignación vacía en vez de reventar con un vector de costos vacío.
   * Un token **sin impresiones declaradas** compite por precio, como siempre: la tabla es
     una restricción que se agrega token por token, no un requisito.

   **El benchmark es de la misma impresión que la carta local**: se compara contra el precio
   más barato de Card Kingdom con el mismo `Acabado` y el mismo `Estado`. Tomar la impresión
   más barata de la carta, cualquiera fuera, metía un sesgo con dirección conocida: una copia
   LP vale menos que el NM contra el que se la medía, así que aparecía como oportunidad **por
   estar gastada** (medido: +25% de Dólar Efectivo al corregirlo, en 13 de 125 cartas),
   mientras que una foil comparada contra un no-foil barato quedaba castigada (un caso llegó
   a marcar 27.609).

   Lo que **no** se puede emparejar es el idioma: el pricelist de Card Kingdom es solo en
   inglés. Ahí se conserva la comparación cruzada —perder la referencia deja la carta en
   "⚪ Sin Ref." y fuera del ranking, que es peor— y la columna **`Comparabilidad`** lo
   declara: `exacta`, `idioma distinto`, `sin impresión equivalente` o las dos salvedades
   juntas. La edición tampoco se empareja todavía (deuda conocida).

   **El marco sí se empareja** (2026-12-07, cambio a la Regla #4 **autorizado por el usuario**
   al aprobar la F1.2 del plan de feedback de los amigos). Lo destapó un amigo: una Icetill
   Explorer Showcase foil se medía contra la normal foil de Card Kingdom (US$34,99) cuando la
   Japan Showcase foil vale US$149,99 ahí mismo, y parecía un sobreprecio de cuatro veces. El
   marco es Showcase, Borderless, Extended Art o Retro (`MARCOS`, `marco_de` en
   `src/utils/parsers.py`); "Promo" no, porque en Card Kingdom los Promo Pack valen lo mismo que
   la normal. Decisiones:
   * **Card Kingdom no declaraba el marco**: su título se armaba sin la `variation` y todas sus
     filas salían "Normal" (o "Promo"/"Retro" por el nombre de la edición). Ahora el título
     lleva **solo la palabra del marco** (`marcos_en_texto`): la `variation` entera no, porque
     "0362 - Japan Showcase" se leería como japonesa. Se nota desde la próxima corrida.
   * Una oferta **con marco** se mide contra Card Kingdom **del mismo marco**, en las dos
     pasadas (equivalente y respaldo). **Sin marco declarado, como siempre**: muchas tiendas no
     lo publican, y "no lo dice" no es "es la normal".
   * **Si Card Kingdom no tiene ese marco, se mide como siempre y se declara** (`Comparabilidad`
     "sin marco equivalente", como el idioma). La primera versión la dejaba sin referencia y
     `revisor-reglas` midió el daño: Card Kingdom muchas veces **sí tiene la carta pero no
     escribe el marco** (toda la edición lo tiene, o lo llama distinto: Secret Lair, BRC, los
     sets de marco antiguo que las tiendas llaman "Retro", la Showcase de ONE que CK llama
     "Ichor"). 170 ofertas de 80 cartas perdían la referencia y 5 ganadoras salían del ranking
     (Mox Diamond de Stronghold "Retro" en magic4ever, Dimir Signet BRC, Comeuppance...).
   * **La historia no salta**: las corridas viejas de CK no traen marco, así que sus ofertas con
     marco caen a la comparación de siempre (declarada). Lo que cambia, desde la próxima corrida,
     son las que ahora tienen con qué medirse exacto: en el snapshot de ese día, 6 ganadoras
     mejoran (Undercity Sewers 921 → 552 y Foundry Inspector 886 → 707 pasan a Conveniente,
     Tergrid 834 → 744). El snapshot de CK sube ~1,2% (~106 filas): `OfertaMasBarata` ya
     separaba por `Variantes`, y sin eso la Japan Showcase colapsaba con la Extended Art.
   * **Sin marco declarado se mide contra cualquier marco**, el mínimo de siempre, aunque sea
     una fila con marco más barata que la normal (medido: 36 de 1.256 llaves de CK; 4 ganadoras
     ese día, entre ellas Cryptolith Rite y Esper Sentinel). Asimetría a sabiendas: "no lo dice"
     no es "es la normal".
   * La *Referencia Card Kingdom* de *Buscar carta*, del bot y de `buscar_carta.py` lista
     también el marco.
   * **Una impresión elegida en *Buscar carta* que Card Kingdom no numera** (autorizado por el
     usuario el 2026-12-07): si ninguna fila de CK queda confirmada como esa impresión, se mide
     contra sus filas del mismo set sin número, declarado ("aprox."). Detalle en `busqueda.md`,
     *Elegir la versión*; no aplica al pipeline ni a «solo Universes Beyond/Within».

   **La serie histórica no agrega un criterio de decisión: los umbrales son estáticos por
   definición.** `src/analytics/historico.py` responde "¿y comparado con lo que ha costado?",
   que es contexto y no otro semáforo: una carta bajo el umbral **y** en el mínimo del mes es
   una compra distinta de una que está bajo el umbral porque siempre lo estuvo. Decisiones
   que conviene no deshacer:
   * **Cada punto es un snapshot "as-of" por día** (`snapshots_por_dia`): para cada día con
     corridas, cada tienda aporta su última corrida sana hasta ese día, exactamente como lo
     veía el ranking. No es "una corrida = un punto" porque una corrida acotada (`--tienda`,
     selector) trae una sola tienda, y tomarla como snapshot haría que el "mejor local" de ese
     día fuera el de la única tienda consultada.
   * **El día sale del `ejecucion_id`** (UTC por construcción), convertido a día local, y no
     de `inicio_utc`: en las corridas `historica` esa marca se backfilleó desde los hechos y
     no coincide con el id.
   * **La consulta es la misma que la del snapshot vigente** (`_construir_query_precios`, con
     `solo_vigentes=False`): comparten qué corrida es usable —estado y cobertura— porque una
     corrida que no representa a la tienda hoy tampoco la representaba ese día.
   * **Sobre cada snapshot corre `calcular_benchmark_dolar_efectivo` con los mismos supuestos
     de la portada** (canasta, tolerancia): la curva termina exactamente en el número que
     muestra el carrito, y mover un supuesto mueve también la historia, como toda
     configuración. Por eso *Evolución* manda a la API los mismos parámetros que *Comprar*.
   * `resumen_historico` marca `Vigente` (tiene oferta en el último snapshot): una carta
     retirada de la wishlist conserva su historia, pero su "precio actual" es el de la última
     vez que se vio y las vistas la separan. El carrito toma de ahí la columna
     `Vs_Minimo_Pct` ("vs. mín. 30d").
   * `movimientos` compara los **dos últimos snapshots** por carta (baja / alza / nueva / sin
     oferta, con `UMBRAL_MOVIMIENTO` = 10%) y ordena las bajas primero: son las que hay que
     mirar antes de que se agoten. Es la base de las alertas.
   * Costo medido sobre la base real (35 corridas, 66.700 filas en 30 días): ~1,7 s la
     consulta y ~0,3 s la serie; la API cachea ambas hasta que la base cambie
     (`src/api/cache.py`, ver *App web*).

   **Dos puntos de entrada más de la fuente única** (2026-11-21, para «La compré», `compras.md`):
   * `medir_oferta` mide **una oferta concreta** del snapshot: reutiliza `calcular_precio_total`
     y `_emparejar_benchmark`, así que su costo real y su referencia son los del ranking. Si la
     oferta ya no está, devuelve `None`.
   * `dolar_efectivo_de(costo, ck_usd)` es la misma cuenta para un costo suelto (una compra, o la
     suma de un grupo). Un comentario la ata al `np.where` del benchmark: si uno cambia, cambia
     el otro.

## Deuda conocida (actualizar al resolverla)

* **Lo que las tiendas llaman marco y cómo lo nombra Card Kingdom no siempre calzan** (benchmark
  por marco, 2026-12-07): CK no escribe "Retro" en los sets de marco antiguo ni en BRC, llama
  "Ichor" a la Showcase de ONE, y "Anime" e "Invisible Ink Dossier" no se leen como marco. Esas
  ofertas se miden como siempre, declaradas ("sin marco equivalente"). Una tabla de alias por
  edición lo cerraría.

* **"En su mínimo de 30 días" tiene dos umbrales**: el front usa 0,5% (`enSuMinimo` en
  `TablaCarrito.tsx`: la insignia "mínimo" y el foil de Comprar) y las alertas 2%
  (`MARGEN_MINIMO` en `src/alertas.py`). Una alerta puede decir "en su mínimo" de una carta que
  en Comprar no brilla. Lo correcto (Reglas #4) es que el servidor mande `en_minimo` con un solo
  umbral; lo encontró `revisor-reglas` el 2026-11-16.

* El **ganador local se elige por precio y preferencia de compra, no por Dólar Efectivo**
  (Reglas de Negocio #4). Sigue sin ser el de mejor indicador: una copia LP más barata puede
  tener peor Dólar Efectivo que la NM de al lado y ganar igual, porque es la que se compra.
  Es defendible —el carrito totaliza lo que vas a pagar— y ahora además la preferencia
  corrige el caso más molesto, que era terminar con una copia en español por unos pesos.
* El usuario dijo que usa **otros criterios de compra que no recordaba** al definir
  `ORDEN_PREFERENCIA`. Los que los datos ya distinguen y quedaron fuera son el acabado
  (descartado a propósito, ver #4), la edición, el stock y la tienda. Cuando aparezca alguno,
  el lugar es `ORDEN_PREFERENCIA` o una clave de desempate en `elegir_mejor_oferta()`.
* La **edición no se empareja** al buscar el benchmark: Card Kingdom la nombra completa
  ("2013 Core Set") y las tiendas locales por código ("M13"), así que dentro de un mismo
  acabado y estado sigue ganando la impresión más barata de cualquier set. Es lo que resuelve
  `dim_edicion` conformada.
* El umbral de cobertura (`UMBRAL_COBERTURA = 0.5`) es un número elegido a ojo. Ya hay con
  qué medirlo: la sección *Salud de las tiendas* de *Evolución* muestra el `Margen` de cada
  tienda (cobertura actual / mediana de sus 10 corridas anteriores, Reglas #2). Al
  2026-11-02 todas están entre 0,93 y 1,11.
* **El benchmark se reconoce por el dominio** (`'cardkingdom' in Tienda`), en la analítica y en
  `tiendas_sin_entrega`. Funciona con un solo benchmark; el segundo pide un flag en
  `dim_tiendas`.

## Archivos de este tema

| Ruta | Rol |
|---|---|
| `src/config.py` | Solo la semilla de arranque de la tasa; nadie la lee en runtime |
| `src/db/tasas.py` | Tasa CLP/USD vigente por fecha (`dim_tasa_cambio`) |
| `src/analytics/dolar_efectivo.py` | Lógica de negocio del Dólar Efectivo (fuente única) |
| `src/analytics/historico.py` | Series históricas: snapshots as-of por día, resumen del período y movimientos |
| `src/analytics/salud.py` | Salud de los extractores: cobertura por corrida, tendencia y diagnóstico por tienda |
