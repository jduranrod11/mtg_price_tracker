---
paths:
  - "src/mazos.py"
  - "src/db/wishlist.py"
  - "tests/test_mazos.py"
---

# Colección, mazos y constructor de Commander: el plan

Funcionalidad nueva, pedida por el usuario el 2026-11-15: **colección de cartas, mazos y un
constructor de mazos según criterios y brackets de Commander**. La meta es el mejor
constructor disponible, y se llega por fases. **Esta regla es el plan vigente**: lo que se
decida o se mida en el camino se escribe acá, y cada fase terminada deja su detalle en la
sección de la fase (o en una regla propia si crece). No desviarse sin actualizarla.

## Por qué este sistema y no otro

Lo que ya existe sirve para **comprar**, no para **armar**: `dim_mazo` / `dim_mazo_carta`
deciden qué cartas buscar en las tiendas (sin cantidades, sin básicas, sin el comandante como
entidad) y `dim_coleccion` dice solo "esta persona tiene esta carta", por nombre
(`catalogo.md`). Lo que ningún constructor tiene (Moxfield, Archidekt, EDHREC ni los de IA:
Farseek, ManaTap, MTG Agents, Command Forge, revisados el 2026-11-15) son **precios reales
de tiendas chilenas en CLP**: "te faltan 12 cartas y completarlo cuesta $48.000 en estas 3
tiendas". Ese es el diferencial, y el constructor lo usa como restricción de presupuesto.

## Decisiones del usuario (2026-11-15)

* **ManaBox es el escáner.** El usuario lo usa; nuestro sistema es el cerebro. Su CSV de
  colección trae el Scryfall ID de cada copia, la cantidad, el acabado, el idioma, el estado y
  la carpeta. El flujo hay que hacerlo obvio (ver F2), porque el usuario no veía cómo pasar
  de escanear en ManaBox a tenerlo en el sistema.
* **Dos colecciones por ahora: la del usuario y la de su novia**, con el modelo de dueño que
  ya existe ("Yo" y una etiqueta). Separarlas cuesta poco y sirve: el constructor puede armar
  "con lo mío", "con lo de ella" o "con lo de los dos".
* **EDHREC no entra al puntaje del constructor.** Su sinergia tiene un sesgo de
  retroalimentación: una carta que ya está en muchos mazos se recomienda, y por eso entra en
  los mazos nuevos, lo que sube su porcentaje. El *lift* que publicaron corrige el sesgo de
  popularidad en la cuenta, pero no el ciclo. La sinergia sale de fuentes que no dependen de
  qué juega la gente: el texto y los tipos de las cartas (Scryfall), los roles funcionales
  (etiquetas `otag:` de Scryfall) y los combos (Commander Spellbook). Si algún día se muestra
  la popularidad de EDHREC, va como dato informativo, nunca en el puntaje.

## Cómo se ve un mazo (visión del usuario)

* **El comandante grande, arriba a la izquierda.**
* **A su derecha, indicadores**: costo (lo que falta comprar, en CLP, con los precios del
  tracker), colores, y otras opciones.
* **Una columna de análisis del bracket según varias fuentes del mercado**: Commander
  Spellbook (`estimate-bracket`, combos), Commander Salt y las que aparezcan, al lado del
  estimado propio, cada una con sus razones. Mostrar el desacuerdo entre fuentes es parte del
  valor: los brackets son una conversación, no una regla.

## Fases

Cada fase va en su worktree, con pruebas sobre datos reales, `revisor-reglas` antes de
integrar y su sección acá al cerrar. Ninguna toca el pipeline de precios: se apoyan en él.

| Fase | Qué | Estado |
|---|---|---|
| F1 | Catálogo local de Scryfall | En curso (2026-11-15) |
| F2 | Colección de verdad + importar ManaBox | Pendiente, sigue a F1 |
| F3 | Mazos completos (100 cartas, comandante, costo de completar) | Pendiente |
| F4 | Análisis de mazo y bracket con varias fuentes | Pendiente |
| F5 | Constructor (optimización con restricciones) | Pendiente |
| F6 | Escáner propio | Baja prioridad: ManaBox cumple |

* **F1. Catálogo local de Scryfall.** El archivo masivo *Oracle Cards* (una fila por carta,
  no por impresión), recortado a lo que usan el análisis y el constructor: nombre, coste,
  valor de maná, tipo, texto, colores, identidad de color, legalidad en Commander, Game
  Changer, palabras clave, maná que produce. Se actualiza a pedido o por semana, fuera de la
  corrida. Las impresiones (`scryfall_id` → carta) se resuelven solo para las copias que
  entran, con `/cards/collection` (75 por petición), y se guardan.
* **F2. Colección.** Una fila por copia (impresión, cantidad, acabado, idioma, estado,
  carpeta, dueño), importador del CSV de ManaBox (subir el archivo en la app, y quizás el
  buzón de Gmail que ya usa WhatsApp, `correo_whatsapp.py`), página *Colección* y
  **valorización en CLP** con los precios del tracker. `dim_coleccion` se migra: "ya la
  tengo" pasa a ser "tiene al menos una copia".
* **F3. Mazos completos.** Comandante(s), las 100 con básicas y cantidades, estado "en
  diseño" / "armado". Moxfield y Archidekt importan todo. Por mazo: qué tienes, qué falta y
  cuánto cuesta completarlo; lo que falta va a la wishlist y el pipeline le busca precio.
* **F4. Análisis.** Rol de cada carta y conteos contra una plantilla (ramp, robo, removal,
  barridas, tierras), curva, fuentes de color contra los requisitos de maná, y el bracket con
  razones. **Las reglas del bracket son datos versionados, no código**: siguen en beta y
  cambian (la última, 2026-02-09: Farewell y Biorhythm a Game Changers, Lutri excluido;
  0 Game Changers en los brackets 1-2, hasta 3 en el 3, sin límite en el 4-5). Se valida
  contra lo que muestran Moxfield y Commander Spellbook para los mazos reales del usuario.
* **F5. Constructor.** Grupo de candidatas legales para la identidad del comandante; puntaje
  por sinergia (texto, tipos, roles, combos), rol que le falta al mazo, si ya se tiene y
  precio en CLP; un **optimizador lineal** (el `scipy` del optimizador de carrito) elige las
  99 con singleton, identidad, cuotas por rol, curva, límites del bracket y un **presupuesto
  en pesos** para lo que haya que comprar. Modos: solo mi colección, colección + $X, y
  mejorar un mazo (propone cambios). Cada carta trae su porqué; determinista y auditable. Un
  modelo de lenguaje, si suma, después y solo para explicar el tema del mazo.
* **F6. Escáner propio.** Cámara del móvil, OCR del código de set y número de coleccionista
  (las cartas modernas lo imprimen abajo a la izquierda), validación contra Scryfall y el
  nombre como respaldo. Solo si, medido con cartas del usuario, se acerca a ManaBox.

## Fuentes de datos y cómo se usan

| Fuente | Para qué | Cómo |
|---|---|---|
| Scryfall (bulk *Oracle Cards*, `/cards/collection`, búsqueda `otag:`) | Catálogo, impresiones, roles, Game Changer | API pública, con su pausa de cortesía; `requests` fuera de la extracción (como `identidad_tokens.py`) |
| Commander Spellbook (`find-my-combos`, `estimate-bracket`) | Combos de dos cartas y un bracket externo | API abierta |
| Commander Salt y otros estimadores | Columna de brackets externos | A investigar en F4: si tienen API y en qué condiciones |
| ManaBox | Escanear la colección | CSV exportado por el usuario |
| Moxfield / Archidekt | Mazos ya armados | El importador que existe (`src/mazos.py`) |
| Tracker (`fact_precios`, Dólar Efectivo, optimizador) | Costo en CLP de lo que falta | Interno |

## Mejoras a la arquitectura agéntica (backlog)

El usuario pidió ir anotando, en el camino, mejoras al entorno de desarrollo. Se proponen
acá y se pasan a `agentes.md` cuando se hacen.

* **La guardia no ve un `git merge` / `pull` / `checkout` en producción con una corrida
  viva** (2026-11-15): cambian `src/` igual que un Edit, y solo se evitó revisando a mano
  antes de integrar. Agregarlos al modo `comando`.
* **Una skill `integrar-worktree`**: revisar que no haya corrida viva, suite completa,
  fast-forward a `master`, migración si la hay, y limpiar el worktree. Hoy son cinco pasos a
  mano que se repiten en cada integración.
* **Detectar pruebas intermitentes**: `test_correo_whatsapp` fallaba 1 de cada ~3 veces por
  la hora del reloj (corregido el 2026-11-15) y pasó inadvertida hasta correr la suite en un
  worktree. Una opción: correr la suite dos veces en `integrar-worktree`.

## Archivos de este tema

| Ruta | Rol |
|---|---|
| `src/mazos.py` | Importar un mazo de Moxfield o Archidekt (hoy, a la wishlist) |
| `src/db/wishlist.py` | `dim_mazo`, `dim_mazo_carta` y `dim_coleccion` actuales |
