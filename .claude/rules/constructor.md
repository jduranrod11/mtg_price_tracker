---
paths:
  - "src/analytics/constructor.py"
  - "src/analytics/armar_mazo.py"
  - "src/edhrec.py"
  - "src/edhtop16.py"
  - "src/analytics/senal_juego.py"
  - "src/analytics/arquetipos.py"
  - "tests/test_arquetipos.py"
  - "tests/test_edhtop16.py"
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
desde cero** (las 99), con cuotas por rol, los límites del bracket y un presupuesto en pesos.
El diseño lo aprobó el usuario el 2026-11-16 (está en el plan); acá van lo hecho, lo medido y
la deuda. **Popularidad en el puntaje solo en los brackets 3-5** (decisión del usuario del
2026-11-16, abajo, *Poder por bracket*): en el 1 y el 2 el puntaje sigue sin popularidad
(el mazo promedio solo da las cuotas, ver *Arquetipos y tribales*).

## F5: mejorar un mazo (2026-11-16)

El diseño propuesto lo aprobó el usuario el 2026-11-16. `POST /api/mazos/{id}/mejorar`
({cambios, bracket_objetivo, presupuesto_clp | null, fijas}) y la sección *Mejorar este mazo*
de la vista. **No escribe nada**: propone, y el usuario decide.

* **Candidatas**: las legales en Commander dentro de la identidad, sin tierras
  (`candidatas_de`, ~25 mil en un mazo de 4 colores), sin las del mazo ni **los comandantes de
  los otros mazos** (moverlos rompería ese mazo). Se puntúan todas y se optimiza sobre las 300
  mejores; solo esas se tasan (el precio local que gana o Card Kingdom × tasa, como
  "para completarlo").
* **Puntaje** (`constructor.py`; sin popularidad en los brackets 1-2, con la señal de juego
  en el 3-5, ver *Poder por bracket*): sinergia por los **temas** del mazo leídos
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
* **Al principio no entraba al puntaje; desde el 2026-11-16 entra en los brackets 3-5** (ver
  *Poder por bracket*, que revierte esa decisión). Los dos usos originales siguen: (1) **a la vista**, cada carta que entra o sale dice en
  qué % de esos mazos va y su synergy (en k'rrik irl el modelo propuso sacar Jet Medallion,
  que va en el **85 %** de los mazos de K'rrik en el 4: el dato para apretar "Mantener"); (2)
  **amplía las candidatas**: las 60 de mayor synergy positiva entran al grupo del modelo
  aunque su puntaje no alcance (`preseleccionar(aseguradas=...)`), y el modelo las juzga con
  el mismo puntaje. En atraxa irl el grupo pasó de 300 a 301 (las demás ya estaban).
* **Nombres**: el slug es el nombre sin acentos ni signos, con guiones, y los compañeros
  juntos en orden alfabético; una carta de dos caras se busca también por su primera cara.
  Tergrid (dos caras) no aparece en la página de K'rrik: su dato sale vacío.
* **Página vacía** (2026-11-16): una página que existe sin cardlists (trae `header` y
  `container.json_dict.card`) es "0 mazos", no un fallo de red. Antes se tomaba por fallo y
  bloqueaba EDHREC 10 minutos para todos los comandantes (medido con Chandler en cEDH).
  Fixture: `tests/fixtures/edhrec/chandler_cedh_vacia.json`.

## F5: armar un mazo desde cero (2026-11-16)

`POST /api/mazos/armar` ({comandante, dueno, bracket_objetivo, presupuesto_clp | null, fijas}),
`GET /api/mazos/comandantes?q=` (el buscador, sin signos: "krrik" encuentra a K'rrik; se
declaran antes de `GET /{id}`) y el panel *Armar un mazo* de la lista (`ArmarMazo.tsx`). **No
escribe nada**: *Guardar como mazo* pasa la lista por el importador de listas pegadas de
*Ajustes* (comandante y principal), así queda en diseño y lo que falta entra a la wishlist.
`src/analytics/armar_mazo.py` reutiliza el puntaje, los roles, la preselección y EDHREC de
*mejorar*. Decisiones de esta primera versión, medidas con la colección del usuario:

* **Tierras dentro del modelo** (2026-11-16, *Poder por bracket*; la primera versión las
  dejaba fuera: 36 fijas, solo las del dueño, elegidas por colores). Hoy las no básicas entran
  al MILP, comprables con presupuesto, y el resto se completa con básicas por los símbolos de
  los hechizos elegidos. Lo que las tierras aportan a un rol se descuenta de su cuota.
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
* **El bracket estimado del resultado** sale con las reglas de la F4 y, desde el 2026-11-17,
  con los combos del mazo (*Combos como paquetes*, abajo); antes iba sin combos.
* **Medido**: K'rrik con la colección de Pepe, 0,6 s, 100 cartas, 63 hechizos propios,
  muchos con alta inclusión en EDHREC (Reanimate 75 %, Necropotence 64 %); Atraxa, 0,9 s, 28
  no básicas propias; Teysa con presupuesto, 5,3 s (cotiza ~300), 23 de sus 63 hechizos en la
  página de Teysa en EDHREC (Skullclamp 86 %, Pitiless Plunderer 83 %) y otros que el texto no
  distingue (Zulaport, Blood Artist quedan fuera): para eso está *¿Falta alguna?*, que las
  pide y vuelve a armar.

* **Lo que manda para la vista** (2026-11-16): cada hechizo con `valor` (7+ juntos) y `pips`
  (símbolos de color, para el plano) y cada tierra con `da` (los colores que da, para agruparlas
  por color a lo ancho); el promedio de la curva con el valor de maná real.

## Poder por bracket (2026-11-16)

Sale de la investigación `reports/Construcción de mazos Commander por bracket.md`. El usuario
aprobó el plan (plantillas por bracket, tierras dentro del modelo y comprables, optimizar al
máximo con presupuesto amplio) y **autorizó datos de juego (popularidad) en el puntaje para
los brackets 4 y 5 "y hasta quizás 3"**, con EDHTop16 para el 5 ("no todos los comandantes
sirven para bracket 5"). **Esto revierte "EDHREC nunca entra al puntaje" en los brackets 3-5**;
en el 1 y el 2 sigue sin popularidad.

* **Señal de juego** (`src/analytics/senal_juego.py`): `PESO_JUEGO` {3: 3, 4: 6, 5: 8} × tasa
  × n/(n+10), con n = mazos (o entradas en torneos) de esa fuente; una tasa bajo 5 % no cuenta.
  Los motivos dicen "se juega (mucho) con este comandante en el bracket". Lo usan `puntaje`,
  `preseleccionar` y `mejorar` en `constructor.py`.
* **Bracket 5**: EDHREC cedh (o optimized si cedh tiene menos de 10 mazos) + EDHTop16. Si el
  comandante no está en EDHTop16, promedia los staples de hasta 3 comandantes cEDH de sus
  colores (ponderados por entradas) y las tierras de sus páginas cEDH de EDHREC, con el aviso
  "no se espera que compita en un torneo". Si EDHTop16 no responde, el aviso es "no
  respondió", sin decir que la carta no se juega.
* **EDHTop16** (`src/edhtop16.py`): su GraphQL solo acepta consultas registradas por su sitio,
  así que se leen las páginas públicas (su `robots.txt` no restringe):
  `/commander/<nombre>?tab=staples` (100 cartas más jugadas el último año, `playRateLastYear`,
  sin tierras; `count` = entradas del último año, uno solo en la página) y la portada
  (comandantes con 20+ entradas en 6 meses, con su identidad). Caché semanal
  `cache_edhtop16.json` (en `.gitignore`) y 1 s de pausa entre pedidos de red. Sin página o con
  0 entradas se guarda vacío (Chandler: la página trae igual 100 cartas con 0 entradas).
* **Plantillas** (`armar_mazo.py`): `PLANTILLA_POR_BRACKET` (B4 ramp 11/14, barridas 1/3; B5
  ramp 15/19, barridas 0/1), `TIERRAS_POR_BRACKET` 37/36/36/34/29 (medianas de EDHTuner, 18.504
  mazos de Moxfield, y ScrollVault, 6.532 de Archidekt; tierras + ramp ≈ 49) y
  `VALOR_MANA_MAXIMO` 3,4/3,4/3,3/2,9/2,3 (algo sobre las medianas 3,18/2,80/2,10).
* **Tierras no básicas en el MILP** (comprables con presupuesto, cobradas en el pedido,
  Reglas #7): valen lo que suman sobre una básica. Señal + temas a la mitad (sin el del color)
  + 2,5 por color extra (con 2+ colores) - 2 de costo de oportunidad de una básica (1 si tiene
  rol de la plantilla y queda si su rol hace falta) - 1 si entra girada (B1-3; en B4-5 ninguna
  girada: Evolving Wilds, Terramorphic, guildgates) - 0,5 si no da color. Sin bono de
  eficiencia ni de Game Changer. Tope de no básicas sin color: 30 %. Las pedidas en *¿Falta
  alguna?* entran con +100 (o se dice por qué no). `elegir_tierras` y `PARTE_NO_BASICAS`
  desaparecieron.
* **Medido** (copia de la base, antes -> después): Chandler B5 con $10M, de 36 tierras (14 no
  básicas de cualquier color en monorrojo: Evolving Wilds, Terramorphic, City of Brass, Mana
  Confluence, Command Tower; promedio 1,63-1,9; sin Sol Ring) a 29 (18 no básicas y 11 básicas:
  Ancient Tomb, Urza's Saga, Gemstone Caverns, Cavern of Souls) con Sol Ring, Mana Vault,
  Chrome Mox, Mox Diamond, Jeska's Will y Goblin Welder, y el aviso de que Chandler no se
  juega en cEDH (referencia Magda). Magda B5: 29 tierras (21/8, con sus tierras de girar
  criaturas, Holdout Settlement 93 %), Sol Ring, Lotus Petal, Deflecting Swat; promedio 2,21.
  K'rrik B4 con $300k: 34 tierras (8 no básicas/26 básicas; antes 14 con Evolving Wilds),
  Necropotence, Vampiric, Demonic, Bolas's Citadel. Chandler B3 con la colección: 36 básicas
  (antes 14 no básicas de cualquier color).
* **Iteraciones descartadas**: sin costo de oportunidad, Magda quedaba con 29 no básicas y 0
  básicas; con costo 1, entraban las de 16-19 % (Arena of Glory, Dwarven Mine); el tema del
  color llenaba a K'rrik de tierras que dicen {B}; el bono de Game Changer metía Glacial Chasm
  en Chandler.
* **Mejorar en el B4** (colección): k'rrik irl ya no propone sacar Jet Medallion (85 % de sus
  mazos); atraxa irl suma Vampiric, Enlightened y Mystical Tutor y Force of Will; sigue
  sacando Karn y Oko (poco jugados en Atraxa optimized): Mantener.
* **Pruebas**: 1585 pytest y 90 vitest el 2026-11-16.

### Techos y regímenes (2026-11-17)

Sale del informe `reports/Videos de tres canales Commander.md`: 73 videos transcritos (Play to
Win, MTGGoldfish Commander, The Spike Feeders) y 343 listas públicas enlazadas, medidas con las
etiquetas del proyecto (`research_notes/Videos de tres canales Commander/datos/listas_medidas.tsv`).
Pedido por el usuario. **Esta subsección corrige los números de plantilla de arriba** (B5
29 tierras y ramp 15/19, pisos de B1-3).

* **Medianas de las listas por bracket declarado**: B2 (n=201) 36 tierras, MV 3,29, ramp 12,
  robo 15, removal 8, barridas 2. B3 (48) 35, 3,34, 11, 16, 8, 3. B5 (49) 27 tierras, MV 2,01,
  ramp 15, robo 13, removal 14, tutores 9. **B4 (37) son dos grupos**: 26 de comandantes cEDH
  (27 tierras, MV 2,19, 13,5 Game Changers, 9,5 tutores) y 11 casuales (34 tierras, MV 3,29).
  En B2 solo el 33 % llegaba al piso de removal (10) y el 43 % al de barridas (3): los pisos
  eran más altos que lo que juega la gente.
* **Techos** (`armar_mazo.py`, `TECHOS_POR_BRACKET` {rol: (P75 blando, P90 duro)}): son
  holguras penalizadas, no prohibiciones. `PESO_SOBRE_TECHO` = 2 por carta sobre el blando y
  `PESO_SOBRE_TECHO_DURO` = 10 más sobre el duro. B5: robo 16/18, removal 17/20, ramp 18/20,
  barridas 1/2, tutores 12/16. Medido: con penalidades 1 y 3 no cambiaba nada en Chandler (sus
  quemas traen señal de Magda, hasta 8).
* **Candidatas sin rol**: el grupo de candidatas suma hasta 2n cartas sin roles con techo. Sin
  eso Chandler B5 seguía en 38 de robo y 44 de removal aunque pasar el duro costara 12: en un
  mazo vacío todos los roles faltan y la preselección solo traía cartas con rol.
* **B5 más liviano**: 27 tierras y ramp (12, 15). Antes 29 y (15, 19): 48 fuentes contra 41 de
  las listas.
* **Pisos de B1-3**: removal (6, 9), barridas (1, 2) y (1, 3) en el 3.
* **B4 en dos regímenes**: un 4 cuyo comandante tiene 20 o más entradas en EDHTop16 (último
  año) usa el régimen "4cedh": 28 tierras, ramp (12, 15), barridas (0, 1), tutores (5, 8),
  tope de MV 2,5 y techos de cEDH. Si no, el 4 de antes (34 tierras). La ruta consulta EDHTop16
  **solo en el 4** y la vista avisa qué régimen aplicó. Si EDHTop16 no responde, el 4 sale
  casual y se dice (`aviso_regimen`), como en el 5: no se sabe si el comandante se juega en cEDH.
* **Medido (antes -> después)**: Chandler B5 robo 35 -> 10, removal 45 -> 17, ramp 20 -> 15,
  tierras 29 -> 27 (gana Lotus Petal y Deflecting Swat). Magda B5: robo 11, removal 17, 27
  tierras. Kinnan B4 pasa al régimen cEDH: 28 tierras, robo 24 -> 16, ramp 28 -> 18, tutores 13.
  K'rrik B4 pasa al régimen cEDH (240 entradas), 28 tierras. Teysa B2: robo 46 -> 19, removal
  29 -> 9, barridas 6 -> 2, MV 3,13 -> 3,40 (llega al tope: sin señal en B1-2 la llenan cartas
  de tema caras).
* **Pruebas**: 1587 pytest y 90 vitest el 2026-11-17.

### Núcleo de referencia, techo de no básicas y EDHTop16 (2026-11-17)

Punto 7 del mismo informe, más un techo de no básicas. Pedido por el usuario.

* **Núcleo de referencia** (`senal_juego.py`): para un comandante sin cEDH en el 5, con 2 o más
  referencias solo cuenta lo que juegan al menos 2 (`MINIMO_REFERENCIAS` = 2). Cada carta
  prestada se descuenta por su synergy en la página cEDH de EDHREC de su referencia: tasa x
  (1 - max(0, synergy)). Las páginas solo se piden al armar: en *mejorar* no hay descuento por
  synergy, solo la regla de 2+. Medido: Chandler B5 dejó de heredar Bloodfire Dwarf y Dwarven
  Scorcher (la tribu de Magda) y ganó Liquimetal Coating y Mycosynth Lattice (su estrategia real
  en EDHREC); robo 12, removal 12, 27 tierras.
* **Techo de no básicas** (`armar_mazo.py`, `TECHO_NO_BASICAS`): (P75 blando, P90 duro) de las
  343 listas, por grupo y colores. Casual (B1-B4 casual): 1 color (10, 14), 2 (19, 23), 3+ (26,
  29). cEDH (4cedh y 5): 1 (20, 24), 2 (25, 27), 3+ sin techo. Medianas medidas: B2 mono 8, dos
  colores 15, tres o más 23; B3 8/18/25; cEDH 17/24/27. Medido: Teysa B2 con $200.000 pasó de 36
  no básicas a 19 (gasta $65.000 en vez de $126.000); Tsagan B3 y B4 con $500.000 de 36 y 34 a
  29; Ekthi (monoblanco) sin cambios (2-10 no básicas).
* **EDHTop16** (`edhtop16.py`): desde el 2026-11-17 responde 500 a un comandante que no conoce
  (medido con Ekthi y Tsagan; antes 200 con 0 entradas). Ante 404 o 500 de la página de un
  comandante, si la portada responde y no lo lista, se toma como "no se juega en cEDH" sin
  bloquear el sitio 10 minutos, **y no se guarda en caché** (un 500 de una caída real, con la
  portada fresca, quedaría una semana como "no se juega"; se pregunta de nuevo en el próximo
  armado). Si la portada no responde o sí lo lista, es caída. Sin esto, en el 5 Ekthi y Tsagan
  salían con "EDHTop16 no respondió" y sin referencias. Las páginas de EDHREC de las referencias
  se emparejan con ellas antes de filtrar las vacías (si no, una caída al frente las corría).
* **Comandantes de prueba**: los cambios del constructor se miden con Ekthi, Contaminator
  Priest (W) y Tsagan, Raider Warlord (WBR), que el usuario quiere armar, en B3-B4 (sus mazos
  apuntan ahí); ninguno está en EDHTop16.
* **Pruebas**: 1592 pytest y 90 vitest el 2026-11-17.

### Tierras con básica girada y temas de las listas del usuario (2026-11-17)

* **Tierras que traen una básica girada** (Evolving Wilds, Terramorphic Expanse, Myriad
  Landscape; `trae_basica_girada`) **quedan fuera de *armar* en todo bracket**, salvo que el
  usuario las pida. Pedido suyo: "simplemente malas; solo en un precon de B2", y armar nunca
  arma un precon. También las que piden una básica de un tipo y la traen girada (las Panoramas,
  los Landscapes tricolores de MH3), que hacen lo mismo. Fabled Passage queda como antes (se
  endereza con cuatro tierras, pero `entra_girada` la ve girada): con castigo en B1-3 y fuera en
  B4-5. Esto reemplaza el castigo de 1 por entrar girada y el de B4-5 de arriba para las otras.
  Los temas de tipo no cuentan la ficha que se le da a un rival (Beast Within, Stroke of
  Midnight, Pongify), y "double strike" es solo de `golpe_primero` (contaba dos temas).
* **Temas nuevos**: `golpe_primero` (dañar primero y doble daño), `velocidad` (start your
  engines) y `living_weapon` (living weapon y gérmenes). Un tema de tipo (`tipo:Phyrexian`) lo
  toca también la carta que crea fichas de esa tribu (Blade/Master Splicer, Batterskull).
* **De dónde salen**: las listas de referencia del usuario. Ekthi (moxfield
  `qCGbz58AREehkX033cQV8g`, B3): ramp 4, robo 7, removal 3, protección 12; equipos con germen,
  Splicers, tribu pirexiana. Tsagan (`pxp82uM7c0KuOgJhJdj_rA`, declarado B3): ramp 0, robo 5,
  removal 4, protección 6; criaturas con dañar primero/doble daño, velocidad, 29 no básicas
  con fetches, shocks y ABUR.
* **Medido**: Tsagan suma ahora por esos temas (Boros Charm, Akroma's Will, Odric, Alesha) y ya
  no lleva Kozilek ni Evolving Wilds/Terramorphic/Myriad. Ekthi casi no cambia (46 cartas de
  equipos).
* **Pruebas**: 1598 pytest el 2026-11-17.

### Arquetipos y tribales (2026-11-17)

* **Pedido del usuario**: "profundizar en arquetipos de mazos y tribales: no se trata de armar un
  mazo generalmente bueno, sino maximizar las capacidades y colores del comandante". Contra sus
  listas de Ekthi (ramp 4, robo 7, removal 3, protección 12) y Tsagan (ramp 0, robo 5, removal 4,
  protección 6), el constructor reservaba cuotas genéricas por bracket.
* **Decisiones del usuario**: (1) el arquetipo es **automático** (el de más mazos del comandante
  en EDHREC) y **elegible en *armar*** (selector con todos y "Sin arquetipo"); (2) en B1-B2 el
  mazo promedio de EDHREC se usa **solo para las cuotas** (la forma del mazo), **no para el
  puntaje**, que sigue sin popularidad.
* **`src/edhrec.py`**: lee los arquetipos del comandante (`panels.taglinks`: Ekthi equipos 366,
  fichas 159, artefactos 98, pirexianos 81, voltron 40; Tsagan aggro 197, combates extra 57,
  velocidad 56), la composición por tipo, la página comandante+arquetipo
  (`commanders/<slug>/<tema>.json`), el mazo promedio (`average-decks/<slug>/<tema>.json`) y la
  página de un tema (`tags/<tema>.json`; las tribus son temas, `tags/phyrexians`; `typal/` y
  `tribes/` dan 403). Mismo caché semanal; un resumen guardado sin arquetipos se renueva una vez.
* **`src/analytics/arquetipos.py`** (nuevo): `tribu_de` (el arquetipo es tribu si su singular es
  el subtipo de al menos 25 % de las criaturas del mazo promedio; el changeling cuenta);
  `plantilla` (el mazo promedio contado con las etiquetas del proyecto: roles con protección,
  tipos, tierras, densidad de tribu); y las cuotas:
  * roles con promedio: el del mazo promedio (sin pasar el techo blando del bracket); piso 30 %
    más abajo (al menos 2); techo propio +3/×1,3 y +6/×1,6 sin pasar el del bracket;
  * tipos con 8 o más cartas: piso 80 %, techos 120 %+1 y 140 %+2; tribu: piso 70 %;
  * tierras del arquetipo entre 27 y 38.
* **`armar_mazo.py`**: cuotas de tipo (`tipo:Creature`) y de tribu (`tribu:Phyrexian`) en el
  MILP, con "cumple"; el grupo suma las mejores que cumplen cada cuota.
* **Ruta** (`src/api/rutas/mazos.py`): `PedidoArmar.arquetipo` (slug o `"ninguno"`). En B3-B4 la
  señal de juego es el máximo por carta entre la página del bracket y la del arquetipo. Las
  cuotas del arquetipo **reemplazan** las del bracket, salvo en los regímenes cEDH (4cedh y 5):
  ahí solo se aplican las de tipo y tribu y las tierras siguen las del bracket. Candidatas
  aseguradas: el mazo promedio, la synergy de la página del arquetipo y, si es tribu, lo más
  jugado de `tags/<tribu>`.
* **Vista**: selector de arquetipo en el resultado (vuelve a armar con el elegido), con la tribu.
* **Medido** (B3/B4, presupuesto $500.000): Ekthi equipos, protección 12 (la lista del usuario
  lleva 12; antes sin cuota), 16 criaturas, 41 artefactos, 34 tierras, removal 7. Ekthi
  pirexianos, tribu Phyrexian con densidad 6 (su mazo promedio, 5). Tsagan aggro B3: 41
  criaturas, robo 10 (19 sin el techo del arquetipo; su promedio, 7), protección 7, 36 tierras;
  B4: 35 criaturas, protección 9. El ramp sigue el mazo promedio de EDHREC (Tsagan 10: Sol Ring,
  Arcane Signet, Fellwar Stone), no la lista del usuario (0).
* **Pruebas**: 1603 pytest y 91 vitest el 2026-11-17.

### Tribales, changelings y arquetipos en *mejorar* (2026-11-17)

Pedido del usuario: validar tribales con The Ur-Dragon, Edgar Markov y The Unbeatable Squirrel
Girl, considerar los changelings y seguir con lo pendiente.

* **Tribus validadas**: The Ur-Dragon elige "dragons" (3.952 mazos) y arma 28-30 dragones (su
  mazo promedio, 26) con el apoyo tribal (Cavern of Souls, Path of Ancestry, Secluded Courtyard,
  Unclaimed Territory, Urza's Incubator). Edgar Markov elige "vampires" (4.960): 33 vampiros en B3
  y 39 en B4. Squirrel Girl elige "tokens" (629); "squirrels" (274) queda en el selector.
* **Changelings**: `es_changeling` (`constructor.py`: criatura con la palabra clave al inicio de
  una línea; Maskwood Nexus no) cuenta para el tema `tipo:X` en `temas_de`, no solo para la
  cuota. Medido: sin esto no entraba ningún changeling (puntuaban sin el tema). Ahora The
  Ur-Dragon por defecto lleva 1 (Amoeboid Changeling) junto a 30 dragones, y con el arquetipo
  "shapeshifters", 12. La tribu del comandante (`tipo:X`) solo se crea si el comandante es una
  criatura: el subtipo de un planeswalker no es tribu.
* **Arquetipos en *mejorar***: `cumple` vive en `constructor.py` (lo usan los dos modelos).
  `mejorar` tiene techos (holguras `PESO_SOBRE_TECHO` 2 y `PESO_SOBRE_TECHO_DURO` 10, definidos
  ahora solo en `constructor.py`) y cuotas `tipo:` y `tribu:` con candidatas extra. La ruta
  comparte `_arquetipo` y `_mezclar_senal` con *armar*. *Mejorar* aplica el régimen del bracket
  como *armar* (4cedh si el comandante tiene 20 o más entradas en EDHTop16; en cEDH solo las
  cuotas de tipo y tribu del arquetipo) y los techos del bracket también sin arquetipo. Un piso
  o promedio sobre el techo blando se recorta, y ningún techo queda bajo su piso. Selector de
  arquetipo en `MejorarMazo.tsx`.
* **Decisión confirmada por el usuario el 2026-11-17 ("Eso!")**: al *mejorar*, el
  arquetipo por defecto no es el de más mazos sino el que más se parece al mazo entre los 5 más
  jugados (`arquetipos.mas_parecido`: suma de la inclusión de sus cartas en la página de cada
  uno). Medido: con el de más mazos, Atraxa (mazo del usuario) se mejoraba como "infect" sin
  serlo. Ahora Atraxa sale planeswalkers, K'rrik reanimator, Sheoldred wheels, Zhulodok ramp,
  Jin equipment y Squiwels tokens. Una página de arquetipo que no existe (403/404) se guarda en
  caché como vacía y no se vuelve a pedir en cada mejora.
* **Pruebas**: unas 1610 pytest y 91 vitest el 2026-11-17.

### Combos como paquetes, remates y ajustes (2026-11-17)

Pedido del usuario: "todo lo pendiente" del informe de techos.

* **Combos como paquetes** (*armar*): Commander Spellbook (`POST /estimate-bracket`) busca los
  combos entre las candidatas, **hasta 600** (su límite: "no more than 600 elements"; el grupo
  de K'rrik pasaba y respondía 400). Van las tierras primero y, si hay más, salen del grupo los
  hechizos de menor puntaje: ninguno entra sin revisar. Cada combo es una variable binaria
  (y <= cada pieza; el comandante ya está; piezas sin repetir y sin duplicar combos).
* **Por bracket**: B1-B2, un combo de dos cartas no se completa. B3, se decide **por
  consistencia**, como el bracket estimado de la F4 (decisión del usuario del 2026-11-15:
  "consistencia, no costo"): se resuelve, se simula el mazo (`consistencia.probabilidades`, con
  sus básicas) y si tiene un combo de dos cartas armado al turno 6 en el 25 % o más de las
  partidas, esos combos se bloquean y se resuelve de nuevo (hasta dos veces). Desde el 3,
  completar un combo "relevant" suma `PESO_COMBO` 1/3/8 (el régimen 4cedh usa el del 5).
* **Si Spellbook no responde**, se arma igual y se avisa (`aviso_combos`). Un 4xx de Spellbook ya
  no marca `_ultimo_fallo` (apagaba el análisis F4 de los demás mazos). `TIMEOUT` 40 s.
* **La ruta** pasa los combos del mazo al bracket estimado del resultado (antes
  `estimar_bracket(fichas, None)`). La vista lista los combos completos con su enlace y avisa
  cuántos se evitaron.
* **Rol "remate"** (`constructor.es_remate`): etiquetas `overrun` y `alternate-win-condition`;
  "you win the game"; drenaje o daño de 2 o más / X a cada oponente. Un drenaje fijo de 1
  (Zulaport) es un motor, no un remate. Pisos desde el 3: B3 (1, 2), B4 (2, 3), 4cedh y B5
  (1, 2). Un combo completo vale por dos remates en el modelo; en la salida, tener combo suma
  dos (no dos por variante: K'rrik mostraba 52).
* **Ajustes**: tutores (6, 9) en el 5 (las listas cEDH juegan 9); 35 tierras en el 3 (como sus
  listas); `PESO_GIRADA_TRES_COLORES` 0,5 (triome). **Efectos que no se acumulan** como techos
  en todo bracket (`constructor.EFECTOS`): sin máximo de mano 1, prisa a todas tus criaturas 2,
  no perder por la vida 1, no perder por la biblioteca 1; no se muestran como roles.
* **Medido**: K'rrik B4 completa Chainer, Dementia Master + Gray Merchant (+ tercera pieza),
  estimado 4. Chandler B5: Mycosynth Lattice + Hellkite Tyrant (su estrategia real) y
  Krark-Clan Ironworks + Scrap Trawler. Edgar B3: Vito + Bloodthirsty Conqueror (no temprano por
  consistencia), estimado 3. Ekthi B3: Blightsteel Colossus + Blade of Selves. Teysa B2:
  ninguno. Armar tarda ~3-12 s (Spellbook ~5 s).
* **Pruebas**: 1615 pytest y 91 vitest el 2026-11-17.

## Deuda conocida

* **Arquetipos (2026-11-17)**: el ramp según el coste del comandante y la curva solo lo cubre
  el mazo promedio cuando hay arquetipo. Las cuotas de tipo en un mazo con mucha colección
  propia pueden dejar el modelo sin curva. Las tierras con etiquetas de rol (Wasteland, Blast
  Zone: spot-removal) cuentan en los roles del mazo pero no en la plantilla del promedio (solo
  hechizos). Los changelings que no son criaturas (Kindred: Crib Swap) no cuentan. Elegir por
  parecido cuesta hasta 5 páginas por mejora (en caché una semana).
* **Combos y remates (2026-11-17)**: cada re-armado vuelve a consultar Spellbook (la clave es el
  grupo exacto) y las entradas de 600 cartas agrandan `cache_spellbook.json`. `MAX_COMBOS` toma
  los primeros 60 en el orden de Spellbook. Los remates no se agregan al grupo de candidatas.
  Thought Vessel (ramp) cae bajo el techo de "sin máximo de mano" si ya hay Reliquary Tower.
  *Mejorar* no busca combos nuevos (solo protege los del mazo) y sus cambios pareados por rol
  están pendientes.

* **Cuotas de rol y protección (2026-11-17)**: la diferencia de fondo con las listas del
  usuario son las cuotas de rol (ramp, robo y removal genéricos) y la falta de cuota de
  protección; el tema solo desempata. Próximo paso: cuota de protección y de ramp según el
  comandante y la curva.
* **F5**: el presupuesto del modelo usa unitarios con la entrega prorrateada (el costo que se
  muestra sí es el de los pedidos); la destrucción masiva de tierras y los turnos extra solo
  se filtran en lo que entra (una Armageddon que ya está no se obliga a salir). El puntaje no mide el poder de una carta (Karn, Oko) y el paquete de una estrategia
  sin tema declarado se lee como "no aporta"; *mejorar* no toca tierras; los pesos
  ajustables desde la app, pendientes.
* **Poder por bracket**: las fuentes de color de Karsten no se modelan (solo el tope de
  incoloras).
* **Techos y regímenes (2026-11-17)**: en el régimen "4cedh" la señal de juego sigue siendo la
  de EDHREC del 4, sin los staples de EDHTop16 que ya se bajaron para elegir el régimen
  (pendiente decidir si suman).
  El techo de no básicas rige solo en *armar*. El robo cuenta los cantrips a peso 1. Pendiente del informe: ramp
  según el valor de maná del comandante (punto 5). Los videos de YouTube ya se revisaron (73 transcritos).
* **EDHREC**: un fallo de red bloquea las consultas de todos los comandantes 10 minutos
  (`_ultimo_fallo` es uno solo, como en Commander Salt). Las cartas de dos caras se cruzan
  por nombre completo o primera cara; no se ha visto todavía cómo las nombra EDHREC (ni
  K'rrik ni Atraxa traen una), y Tergrid no aparece en la página de K'rrik.

* **Armar desde cero**: un solo comandante (los compañeros, después); la curva y los pesos
  de las tierras son valores de partida, no medidos contra mazos ganadores; los pisos son la plantilla de The Command Zone (Commander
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
| `src/edhtop16.py`, `tests/test_edhtop16.py`, `tests/fixtures/edhtop16/` | EDHTop16 (staples de torneo y comandantes) para el bracket 5, con páginas reales recortadas |
| `src/analytics/senal_juego.py` | La señal de juego (EDHREC + EDHTop16) que entra al puntaje en los brackets 3-5 |
| `reports/Videos de tres canales Commander.md` | Informe de origen de los techos y regímenes (2026-11-17); datos en `research_notes/` |
| `tests/fixtures/edhrec/chandler_cedh_vacia.json` | Página de EDHREC que existe sin cardlists (0 mazos) |
| `src/analytics/arquetipos.py`, `tests/test_arquetipos.py` | Arquetipos del comandante en EDHREC: tribu, plantilla del mazo promedio y cuotas |
| `src/analytics/armar_mazo.py`, `web/src/componentes/ArmarMazo.tsx` | F5: armar un mazo desde cero (tierras, modelo, básicas) y su panel |
| `tests/test_armar_mazo.py`, `web/src/componentes/ArmarMazo.test.tsx` | F5: con los textos reales de K'rrik, Teysa y Zulaport, y lo que destapó medirlo |
