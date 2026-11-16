---
paths:
  - "src/analytics/constructor.py"
  - "src/analytics/armar_mazo.py"
  - "src/edhrec.py"
  - "web/src/componentes/MejorarMazo*"
  - "web/src/componentes/ArmarMazo*"
  - "tests/test_constructor.py"
  - "tests/test_armar_mazo.py"
  - "tests/test_edhrec.py"
  - "src/api/rutas/mazos.py"
  - "tests/test_api_mazos.py"
  - "web/src/paginas/Mazos*"
---

# Constructor de Commander (F5)

La F5 del plan de `coleccion-mazos.md`: **mejorar un mazo** (hasta N cambios) y **armar uno
desde cero** (las 99), con el puntaje sin popularidad, cuotas por rol, los límites del bracket
y un presupuesto en pesos. El diseño lo aprobó el usuario el 2026-11-16 (está en el plan);
acá van lo hecho, lo medido y la deuda. EDHREC **nunca entra al puntaje** (decisión del
usuario en el plan): solo se muestra y amplía las candidatas.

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

## EDHREC en el constructor (2026-11-16)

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

## F5: armar un mazo desde cero (2026-11-16)

`POST /api/mazos/armar` ({comandante, dueno, bracket_objetivo, presupuesto_clp | null, fijas}),
`GET /api/mazos/comandantes?q=` (el buscador, sin signos: "krrik" encuentra a K'rrik; se
declaran antes de `GET /{id}`) y el panel *Armar un mazo* de la lista (`ArmarMazo.tsx`). **No
escribe nada**: *Guardar como mazo* pasa la lista por el importador de listas pegadas de
*Ajustes* (comandante y principal), así queda en diseño y lo que falta entra a la wishlist.
`src/analytics/armar_mazo.py` reutiliza el puntaje, los roles, la preselección y EDHREC de
*mejorar*. Decisiones de esta primera versión, medidas con la colección del usuario:

* **Tierras fuera del modelo**: 36 (la plantilla). Las no básicas, **solo las que el dueño
  tiene**, las que más colores de la identidad dan primero (también las que los buscan: fetch),
  hasta una parte que crece con los colores (40 % con uno, 85 % con cinco); a igual color, las
  que además tienen un rol (Cabal Coffers). **EDHREC no elige tierras**: no pasan por el
  puntaje, así que la popularidad decidiría sola (la primera versión desempataba por EDHREC;
  lo encontró `revisor-reglas`). El resto, básicas por los símbolos de los hechizos elegidos.
  Lo que las tierras aportan a un rol se descuenta de su cuota. Comprar tierras, después.
* **Los temas son los que nombra el comandante** (un mazo vacío no tiene densidad) y cada carta
  cuenta a lo más sus 2 temas de más peso. Con todos, Teysa Karlov con $60.000 se llenaba de
  cartas que nombran cuatro o cinco temas a la vez (The Measure of a Man...); una segunda
  pasada con la densidad de las elegidas se retroalimentaba ("robar cartas" en todos).
* **Los roles valen hasta su promedio**: las holguras castigan quedar bajo el piso y el
  promedio, y la carta no suma además su punto por rol. Con ese punto Teysa salía con 53 de
  robo y 47 de removal (promedio 12); sin él, K'rrik queda en robo 12 y removal 17.
* **Curva**: al menos un cuarto de hechizos de valor 2 o menos y a lo más un octavo de 6 o
  más; si no alcanza, se arma sin curva y se dice.
* **El tema de muertes** (`sacrificio y muertes`: "dies", "dying") lo destapó Teysa, que no
  dice "sacrifice"; vale también para *mejorar*. Medido en los 7 mazos reales: no cambia nada
  (solo k'rrik irl tenía el tema, y sigue en 0,62).
* **Las pedidas** (*¿Falta alguna?*) se buscan sin mayúsculas y pesan +100 en el modelo (muy
  preferidas, no obligatorias); las que no entran se dicen con su motivo (`fijas_fuera`: es
  tierra o de otros colores, comandante de otro mazo, no la tienes sin presupuesto, Game
  Changer sin cupo, o no cupo). Antes se descartaban sin aviso.
* **El bracket estimado del resultado** sale con las reglas de la F4, sin combos (Spellbook
  pide un mazo); se ve completo al guardarlo y abrirlo.
* **Medido**: K'rrik con la colección de Pepe, 0,6 s, 100 cartas, 63 hechizos propios,
  muchos con alta inclusión en EDHREC (Reanimate 75 %, Necropotence 64 %); Atraxa, 0,9 s, 28
  no básicas propias; Teysa con presupuesto, 5,3 s (cotiza ~300), 23 de sus 63 hechizos en la
  página de Teysa en EDHREC (Skullclamp 86 %, Pitiless Plunderer 83 %) y otros que el texto no
  distingue (Zulaport, Blood Artist quedan fuera): para eso está *¿Falta alguna?*, que las
  pide y vuelve a armar.

* **Lo que manda para la vista** (2026-11-16): cada hechizo con `valor` (7+ juntos) y `pips`
  (símbolos de color, para el plano) y cada tierra con `da` (los colores que da, para agruparlas
  por color a lo ancho); el promedio de la curva con el valor de maná real.

## Deuda conocida

* **F5**: el presupuesto del modelo usa unitarios con la entrega prorrateada (el costo que se
  muestra sí es el de los pedidos); la destrucción masiva de tierras y los turnos extra solo
  se filtran en lo que entra (una Armageddon que ya está no se obliga a salir). El puntaje no mide el poder de una carta (Karn, Oko) y el paquete de una estrategia
  sin tema declarado se lee como "no aporta"; las candidatas no incluyen tierras; los combos
  que una candidata completaría y su efecto en el bracket no se calculan todavía; armar desde
  cero quedó hecho (2026-11-16, abajo); los pesos ajustables desde la app, pendientes.
* **EDHREC**: un fallo de red bloquea las consultas de todos los comandantes 10 minutos
  (`_ultimo_fallo` es uno solo, como en Commander Salt). Las cartas de dos caras se cruzan
  por nombre completo o primera cara; no se ha visto todavía cómo las nombra EDHREC (ni
  K'rrik ni Atraxa traen una), y Tergrid no aparece en la página de K'rrik.

* **Armar desde cero**: un solo comandante (los compañeros, después); las tierras solo de la
  colección (no se compran); la curva y la parte de no básicas son valores de partida, no
  medidos contra mazos ganadores; los pisos son la plantilla de The Command Zone (Commander
  Salt pide el id interno de un mazo ya importado, que un mazo nuevo no tiene). El costo con
  presupuesto se muestra con los pedidos reales y puede pasar el presupuesto (el modelo
  reparte la entrega por carta): la interfaz lo avisa. La ruta con presupuesto no tiene prueba
  de API (sí la lógica, en `test_armar_mazo.py`).

## Archivos de este tema

| Ruta | Rol |
|---|---|
| `src/analytics/constructor.py`, `web/src/componentes/MejorarMazo.tsx` | F5: mejorar un mazo (temas, puntaje, modelo) y su sección |
| `tests/test_constructor.py`, `web/src/componentes/MejorarMazo.test.tsx` | F5: con textos reales de K'rrik, Atraxa y las cartas que el modelo sacaba de más |
| `src/edhrec.py`, `tests/test_edhrec.py`, `tests/fixtures/edhrec/` | EDHREC en *mejorar un mazo*, con su respuesta real recortada (K'rrik en el 4) |
| `src/analytics/armar_mazo.py`, `web/src/componentes/ArmarMazo.tsx` | F5: armar un mazo desde cero (tierras, modelo, básicas) y su panel |
| `tests/test_armar_mazo.py`, `web/src/componentes/ArmarMazo.test.tsx` | F5: con los textos reales de K'rrik, Teysa y Zulaport, y lo que destapó medirlo |
