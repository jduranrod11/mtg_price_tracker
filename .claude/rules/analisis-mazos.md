---
paths:
  - "src/analytics/analisis_mazo.py"
  - "src/analytics/brackets.py"
  - "src/analytics/consistencia.py"
  - "src/spellbook.py"
  - "src/commander_salt.py"
  - "web/src/componentes/AnalisisMazo.tsx"
  - "tests/test_analisis_mazo.py"
  - "tests/test_consistencia.py"
  - "tests/test_commander_salt.py"
  - "src/api/rutas/mazos.py"
  - "web/src/paginas/Mazos.test.tsx"
---

# Análisis de un mazo y bracket según varias fuentes (F4)

F4 del plan de `coleccion-mazos.md` (decisiones del usuario, visión de la página del mazo).
`GET /api/mazos/{id}/analisis`, aparte del detalle porque consulta fuentes externas (2 a 6 s
la primera vez, después de caché): el panel *Bracket* y la sección *Análisis*. Mostrar el
desacuerdo entre fuentes es parte del valor: los brackets son una conversación.

## Estado del arte (investigado el 2026-11-15)

| Fuente | Qué da | Cómo se usa acá |
|---|---|---|
| **Wizards** (brackets beta, 2025-02 a 2026-02-09) | Game Changers 0/0/3/libre; sin destrucción masiva de tierras hasta el 3; turnos extra sin encadenar hasta el 3; combos de dos cartas: ninguno hasta el 2, no tempranos en el 3. Desde el **2025-10-21**, turnos esperados por bracket (al menos 9 / 8 / 6 / 4 / cualquiera) y **sin límite de tutores** (los eficientes van a Game Changers) | Las reglas, como datos versionados (`brackets.py`) |
| **Commander Spellbook** (`POST /estimate-bracket`, abierta) | Su escala propia (Exhibition, Core, Oddball, Powerful, Spicy, Ruthless) y los combos con `definitelyTwoCard` / `arguablyTwoCard` | Columna y combos del estimado propio (`spellbook.py`) |
| **Moxfield** (`autoBracket`, `bracket` en el mazo) | Su estimado y el declarado por el dueño | Columna; se guardan al importar (migración `f7c3d9e2b518`) |
| **Commander Salt** (API interna de su sitio, sin cuenta) | Bracket (`csBracket` y uno continuo), poder 0-10, arquetipo, razones ("redundant combo lines", "tutor support is light", "fast mana is light"...), la categoría de cada carta y estadísticas por comandante y bracket | Columna, razones y la comparación de roles (`commander_salt.py`) |
| **TableCommander** | Combo de dos cartas → al menos 3; al 4 si se arma y dispara con 5 de maná o menos, o Spellbook lo marca Ruthless | Criterio considerado; se prefirió la consistencia |
| **ScrollVault** | Pisos por señal (Game Changers, combos) más un puntaje; un combo S/R de dos cartas va al 4 solo con "aceleración" (6+ tutores, 5+ fast mana); simulación para combos de 3+: 3 si gana al turno 8 en el 8% de las partidas, 4 si la mayoría termina hacia el 6. Validado con 1.229 listas de torneo (77% exacto). Medianas por bracket de 6.532 mazos de Archidekt | Inspiró la consistencia simulada; sus medianas quedaron como alternativa a Commander Salt |
| **playgroup.gg** (461 mil partidas) | Los Game Changers predicen la tasa de victoria (+5% con 1-3, +12% con 4+); el bracket declarado explica 2-3% de los resultados | Contexto: por qué se estima y no se confía en el declarado |

## Bracket propio (`estimar_bracket`)

* El bracket más bajo cuyas reglas cumple la lista, **criterio por criterio contra los datos**
  de la versión (`VERSIONES`, `VIGENTE = 2026-02-09`), con las razones también desde los datos:
  una versión nueva cambia el estimado sin tocar el código (hay prueba). El 1 y el 5 los
  distingue la intención (`por_intencion`): no se eligen; la nota dice si la lista cumple el 1.
* **Armar también usa esta consistencia** (2026-11-17, `constructor.md`): en el bracket 3 el
  constructor simula el mazo y bloquea los combos de dos cartas tempranos (25 % al turno 6).
* **Combos tempranos = consistencia, no costo** (pedido del usuario, 2026-11-15): un combo de
  dos cartas barato que el mazo no puede buscar no lo hace 4; la redundancia sí. Los combos
  son tempranos si **en el 25% o más de las partidas hay uno armado y lanzable al turno 6**
  (los turnos, de los datos de `brackets.py`). `consistencia.py` simula 3.000 partidas
  (semilla fija): mano de 7 en primera posición, sin mulligan; una tierra por turno; el ramp
  del rol de la plantilla (sin rituales) de valor 2 o menos, visto un turno antes, suma un
  maná; el comandante siempre disponible; los símbolos phyrexianos (también los híbridos) se
  pagan con vida, y con **K'rrik en juego** (lanzado un turno antes) también cada {B}.
  **Tutores**: por lo que buscan sus etiquetas (`tutor-card` cualquiera; `tutor-creature`,
  `-artifact`, `-instant`... su tipo), contando solo la más específica (Stoneforge trae
  `tutor-artifact-equipment` y hereda `tutor-artifact`: no busca cualquier artefacto) y solo
  si deja la carta a mano, arriba o en el campo (Entomb no cuenta); un tutor por pieza, con
  emparejamiento exacto. Las cartas sin catálogo ocupan su lugar como cartas en blanco. No
  modela robo extra, el coste de los tutores ni al rival: es para comparar. Un combo con una
  pieza sin catálogo no se simula y **se asume temprano** (lo conservador; la razón lo dice).
* **Calibrado con los mazos del usuario**: k'rrik irl 36% al turno 6 y 12% al 4 (14 tutores
  útiles; el usuario y Commander Salt lo ven 4), zhulodok irl 6%, atraxa irl 3,5% (1 tutor;
  el usuario y Commander Salt, 3). La primera simulación daba 66% a k'rrik: contaba rituales
  como ramp, tutores de cementerio y de equipos como si buscaran todo, y K'rrik pagando con
  vida antes de estar en juego (lo encontró `revisor-reglas`). Las versiones sin simulación no
  servían: sumar el maná de las piezas, y después "ninguna pieza de más de 5", ponían a
  atraxa en el 4 y a k'rrik en el 3 (Peer into the Abyss cuesta 7, pero K'rrik paga el negro
  con vida).
* Otras heurísticas propias: 3 o más cartas de turno extra se asumen encadenadas; "de dos
  cartas" incluye `arguablyTwoCard` (un combo de tres con el comandante: la razón lo nombra).

**Medido el 2026-11-15** (propio / Commander Salt / Moxfield / Spellbook): atraxa irl 3 / 3
(3,44) / 3 / Spicy; jin irl 3 / 3 (3,72) / 3 / Powerful; k'rrik irl **4 / 4 (5,00; poder 9)** /
3 / Spicy; multiverse reforged 2 / 2 / 2 / Exhibition; odds and ends 2 / 2 / 2 / Exhibition;
sheoldred irl 3 / 3 (3,71) / 3 / Spicy; zhulodok irl 3 / **4 (4,45)** / 3 / Ruthless. El
propio coincide con Commander Salt en 6 de 7.

## Commander Salt (`commander_salt.py`)

* **Decisión del usuario: importar automáticamente.** `POST api.commandersalt.com/decks?url=`
  **crea o actualiza el mazo en su sitio** (es lo mismo que pegar el enlace en su web), sin
  cuenta. Solo para mazos con URL de Moxfield o Archidekt. Una prueba de solo lectura que
  adivinaba ids fue bloqueada por el control de permisos: no se adivina nada, se usa lo que
  devuelve la importación.
* `GET /commandercardstats?id=<comandante>&bracket=<n>`: los mazos del comandante en ese
  bracket (Atraxa en el 3: 2.535; ~2,8 MB). Pocos mazos (`eligible` falso) es una respuesta
  y la página lo dice; una respuesta sin el mazo analizado es un fallo y no se guarda.
* **Dos hipótesis, sin confirmar**: (1) un cuarto de esos mazos viene sin categorías y se
  asume que su promedio los cuenta como cero, así que se divide por la fracción que las
  tiene (en contra: su `avgFastManaCount` de la base de maná, 0,51, calza más con el promedio
  sin dividir); (2) la categoría `cantrip` de cada carta del mazo es la `draw` de las
  estadísticas (así lo nombra su puntaje de poder).
* Commander Salt analiza **la lista que está en la URL**, y el caché se renueva por el
  contenido local: si se cambia el mazo en Moxfield sin volver a importarlo, su lectura queda
  vieja hasta una semana. Timeout de 20 s por lectura.
* Caché `cache_commandersalt.json` (fuera de git), una semana: el mazo por su contenido
  (nombres y cantidades; edición e idioma no lo cambian, como pidió el usuario), las
  estadísticas por comandante y bracket. Sin red, lo último; espera 10 minutos entre intentos.

## La vista del mazo (rehecha el 2026-11-16)

El usuario vio un hueco enorme: el bracket era una tercera columna angosta que se alargaba
con las razones de Commander Salt. Ahora la carta del comandante va **fija a la izquierda**
(acompaña al bajar, con la proporción de una carta reservada mientras carga) y todo lo demás
en una columna ancha. El bracket es una **escala de 1 a 5** con un marcador animado por fuente
(Commander Salt en su valor continuo, el declarado de Moxfield hueco si difiere) y **cuatro
fichas** que hacen de pestañas: el detalle de una fuente a la vez, a todo el ancho. Las
animaciones (marcadores, fichas, carta, curva) se apagan con `prefers-reduced-motion`; las fichas siguen el patrón ARIA de pestañas (flechas, Inicio, Fin). Marcadores que coinciden van juntos. **La imagen del comandante es su impresión
exacta**: `/api/imagen` acepta `id`, `numero` e `idioma` y los consulta antes que nombre y
set (el de "k'rrik irl" es la SLD #1204 en phyrexiano y salía la #2732 en inglés). Cada campo
se valida (`impresion_valida`) y lo inválido se ignora; van escapados enteros, también la "/".

## Roles, curva y colores

* **Roles contra los mazos del mismo comandante en el bracket estimado** (idea del usuario):
  con Commander Salt, sus categorías (ramp, maná rápido, robo, tutores, removal puntual,
  barridas) para este mazo y para el promedio del comandante, más tierras; rango promedio ±
  un cuarto (mínimo 2), tierras ± 3 (un cuarto de 35 casi nunca salía de "ok"). Sin Commander
  Salt (mazo pegado, no respondió o pocos mazos de ese comandante: la página dice cuál), las
  etiquetas `otag:` de Scryfall con sus ancestros contra la plantilla de The Command Zone (ramp
  10, robo 12, removal 12, barridas 6, tierras 36-38), más tutores, protección y recursión sin
  objetivo. Ramp por etiquetas son las hijas de `ramp` salvo `ritual` y `combat-ramp`: la madre
  metía Dark Ritual y Mana Drain y subía el ramp de todos (jin irl 15 → 11, k'rrik irl 18 → 12).
* **Curva** (sin tierras, 7+ juntas), separable por **color** (mono, multicolor, incoloro),
  **tipo**, **permanentes** y el **plano** (2026-11-16: valor de maná contra símbolos de color,
  `pips` de `simbolos_de_color`; ver *Diseño* en `app-web.md`), con las cartas de cada segmento y vista de tabla. Colores de la
  paleta `--serie-N` de la app, validada para daltonismo (`dataviz`): cada maná a la ranura de
  tono más parecido, en el orden de las ranuras, y el incoloro en el gris de texto tenue, como
  categoría "otro"; la identidad la lleva la leyenda con los símbolos. Los colores reales de
  Magic no pasaban el validador (el negro y el incoloro son grises sin croma).
* **Colores**: lo que piden los costes (híbrido, medio de cada uno; cara de adelante) contra las
  fuentes (tierras, la cara de tierra de una de dos caras, ramp; lo que busca una tierra o un
  Cultivate da los colores que busca: "Island" contiene "land", lo encontró `revisor-reglas`).

## Deuda conocida

* El umbral de consistencia (25% al turno 6) está calibrado con dos mazos etiquetados por el
  usuario; validar con más. La simulación no cuenta robo extra ni el coste de los tutores, y
  `tutor-mv` (busca por valor de maná) o Urza's Saga cuentan como sus etiquetas digan. El campo
  `speed` de los combos de Spellbook podría sumarse cuando se sepa qué mide.
* La plantilla de roles no se edita desde la app.
* `land-ramp` trae removal que le da la tierra al rival (Path to Exile); *Robo* por etiquetas
  hereda `cantrip`, `loot`, `rummage` y `sift` (solo en el modo sin Commander Salt).
* Commander Salt es una API no documentada: si cambia su forma, el resumen devuelve vacío y
  la columna lo dice. Sus razones vienen en inglés, tal cual.
* Estadísticas por comandante solo para el primero (parejas y fondos, sin probar).
* No se pudo confirmar que no haya brackets oficiales después del 2026-02-09.

## Archivos de este tema

| Ruta | Rol |
|---|---|
| `src/analytics/brackets.py` | Las reglas del bracket como datos versionados y las heurísticas declaradas |
| `src/analytics/analisis_mazo.py` | Roles, curva, colores, bracket estimado y la comparación con el comandante |
| `src/analytics/consistencia.py` | La simulación: qué tan seguido el mazo arma un combo de dos cartas |
| `src/spellbook.py`, `src/commander_salt.py` | Las fuentes externas, con caché |
| `src/api/rutas/mazos.py` | La ruta `/api/mazos/{id}/analisis`: junta catálogo, fuentes y análisis (la lógica vive arriba) |
| `web/src/componentes/AnalisisMazo.tsx`, `web/src/paginas/Mazos.test.tsx` | El panel *Bracket* (`PanelBracket`) y la sección *Análisis*, y su prueba |
| `tests/test_analisis_mazo.py`, `tests/test_consistencia.py`, `tests/test_commander_salt.py`, `tests/fixtures/spellbook/`, `tests/fixtures/commander_salt/` | Con cartas reales del catálogo y las respuestas reales para "atraxa irl" |
