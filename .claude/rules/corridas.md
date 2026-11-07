---
paths:
  - "main.py"
  - "src/pipeline.py"
  - "src/runner.py"
  - "src/db/ejecuciones.py"
  - "src/programacion.py"
  - "scripts/programar_corrida.py"
  - "src/utils/energia.py"
  - "scripts/sondear_set.py"
  - "tests/test_ejecuciones.py"
  - "tests/test_programacion.py"
  - "tests/test_runner.py"
  - "tests/test_pipeline_carga.py"
---

# Corridas: registro y programación

## Reglas de Negocio Críticas (¡NO MODIFICAR SIN AUTORIZACIÓN!)

8. **Toda corrida se registra en `dim_ejecucion`, y `fact_precios` no puede escribir sin ella.**
   `ejecucion_id` dejó de ser un string suelto: es clave foránea contra `dim_ejecucion`, y las
   claves foráneas ahora **se aplican de verdad** (ver `base-de-datos.md`). El pipeline abre la corrida
   después de resolver la configuración —sin tasa no hay corrida que registrar— y antes de
   salir a la red, porque la fila tiene que existir y estar comprometida antes de la carga.

   * Estados: `en_curso` (abierta; una corrida que muere de un corte se queda así, que es
     exactamente lo que pasó), `ok`, `parcial`, `fallida` y `historica` (las anteriores a la
     tabla, backfilleadas con la tasa en NULL porque **no se sabe** con cuál corrieron).
   * `parcial` es una señal gruesa a propósito: se marca cuando alguna tienda pedida no
     devolvió una sola fila, sin distinguir un bloqueo de un stock real en cero. Sirve como
     etiqueta de la corrida completa; **quien decide qué se muestra es la cobertura por
     tienda** de `fact_corrida_tienda` (Reglas #2), porque el daño es por tienda: una corrida
     parcial igual trae datos buenos de las tiendas que sí respondieron.
   * Las corridas `fallida` y `en_curso` nunca son el snapshot vigente de nadie: lo que
     alcanzó a escribir una corrida que reventó no representa a la tienda.
   * `modo` distingue una corrida completa de una acotada (`--tienda`, selección de *Actualizar*),
     porque si no una selección de dos tiendas parece una corrida a la que le faltaron diez.
   * **El disparo es exclusivo entre procesos, y el cerrojo es esta tabla.** `PipelineEnCurso`
     del runner solo ve las corridas lanzadas desde ese servidor; la corrida programada o una
     segunda consola no lo conocen. Por eso `ejecutar_pipeline` consulta `corrida_en_curso()`
     antes de abrir la suya y, si hay una viva, aborta con `CorridaEnCurso` y código de salida
     distinto de cero. `--forzar` lo salta.
   * **Viva es que su proceso exista, no que sea reciente** (`dim_ejecucion.pid`, 2026-11-07,
     autorizado por el usuario). La regla era "`en_curso` de menos de `HORAS_CORRIDA_VIVA` (2 h)",
     y ese día se equivocó en las dos direcciones: a las 11:17 *Renovar pase y actualizar todo*
     abortó por una corrida detenida minutos antes, y a las 19:00 la programada partió con otra
     viva que llevaba más de 2 h porque **el equipo se suspendió 4 h 48 min a mitad de la
     corrida**. Las dos en paralelo duplicaron la carga sobre las Shopify, que ya respondían 429.
     Decisiones que conviene no deshacer:
     - El pipeline guarda `os.getpid()` al abrir la corrida, y `creacion_proceso` pregunta al
       sistema si ese proceso sigue vivo (ctypes en Windows: ahí `os.kill(pid, 0)` **mata** el
       proceso en vez de consultarlo).
     - **Un PID reciclado no la mantiene viva**: el proceso tiene que haberse creado antes de
       abrirse la corrida (`HOLGURA_CREACION`, 1 min de holgura de reloj). Medido en la
       corrida real: el intérprete se creó 0,4 s antes.
     - **Se revisan todas las `en_curso`**, no solo la última: una muerta más nueva tapaba a una
       viva más vieja.
     - Las filas **sin PID** (anteriores a la columna) siguen con la regla de las 2 h.
     - Es el PID del intérprete, no del lanzador del `.venv` (`Scripts\python.exe` es un
       lanzador que crea otro proceso): matar solo el lanzador deja vivo al intérprete, y el
       cerrojo dice la verdad, que la corrida sigue.
   * **El equipo no se suspende por inactividad mientras corre** (`src/utils/energia.py`,
     2026-11-07). `main.py` y `scripts/sondear_set.py` envuelven el trabajo en
     `mantener_despierto`, que llama a `SetThreadExecutionState(ES_CONTINUOUS |
     ES_SYSTEM_REQUIRED)`. Ese día una corrida lanzada desde la app web quedó congelada de 14:11
     a 18:59 (evento Kernel-Power 42, "Sleep Reason: System Idle"); `-WakeToRun` de la tarea solo
     despierta el equipo para empezar. No impide suspender a mano ni cerrar la tapa, no enciende
     la pantalla, y se libera solo si el proceso muere. Si la API no responde, la corrida sigue
     igual. Verificarlo con `powercfg /requests` pide una consola de administrador.

9. **La corrida diaria es una tarea del Programador de tareas de Windows, no un proceso
   residente.** `scripts/programar_corrida.py` la registra por PowerShell
   (`src/programacion.py`) con `-StartWhenAvailable` (si el equipo dormía a esa hora, corre al
   despertar en vez de perderse hasta mañana), `-WakeToRun`, `-MultipleInstances IgnoreNew` y
   un tope de `LIMITE_HORAS` (3). La tarea llama `programar_corrida.py --ejecutar`, que fija la
   raíz como directorio de trabajo, manda la salida a `ultima_corrida_programada.log` (se
   sobrescribe; el histórico es `tracker.log`) y devuelve el código del pipeline tal cual, así
   que un abort (sin tasa, otra corrida viva, sin benchmark) queda como fallo en la tarea.
   Usa `sys.executable` y no `uv run`, como el runner: la tarea corre sin el PATH de la consola.
   El estado de la tarea se muestra en *Actualizar* (`estado_tarea`, cacheado 5 min).
   **La tarea no renueva el pase de Card Kingdom**: eso abre un navegador y es semiasistido
   (Reglas #1); la corrida programada sigue con el caché y lo anota como WARNING. El botón
   de la app web sí lo renueva, porque ahí hay alguien mirando la pantalla.
   Detalle de PowerShell que costó encontrar: el script de estado termina con `exit 0` porque,
   si la tarea no existe, el último comando es el `Get-ScheduledTask` fallido y PowerShell
   devuelve 1 aunque `-ErrorAction SilentlyContinue` se haya tragado el error.

## Archivos de este tema

| Ruta | Rol |
|---|---|
| `main.py` | Punto de entrada: dispara el pipeline, sin configuración propia |
| `src/pipeline.py` | Orquestación: motores por tienda, `asyncio.gather`, dimensiones y carga |
| `src/runner.py` | Dispara y vigila el pipeline, el asistente del pase y el sondeo de un set como subprocesos (para la app web) |
| `src/utils/energia.py` | Que Windows no suspenda el equipo por inactividad mientras corre el pipeline o un sondeo |
| `src/db/ejecuciones.py` | Ciclo de vida de una corrida: abrirla, cerrarla y su estado (`dim_ejecucion`) |
| `scripts/programar_corrida.py` | Consola de la corrida diaria; la lógica está en `src/programacion.py` |
| `src/programacion.py` | Tarea diaria del Programador de tareas (PowerShell) y su ejecutor con log propio |
