---
paths:
  - "main.py"
  - "src/pipeline.py"
  - "src/runner.py"
  - "src/db/ejecuciones.py"
  - "src/programacion.py"
  - "src/consola_corrida.py"
  - "scripts/programar_corrida.py"
  - "tests/test_consola_corrida.py"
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
     - **Un PID heredado por un proceso del sistema tampoco** (2026-11-15, autorizado por el
       usuario). Windows niega la hora de creación de esos procesos (`ERROR_ACCESS_DENIED`) y
       `creacion_proceso` devuelve `CREACION_DESCONOCIDA`, que antes contaba como vivo: el pid
       24944 de `20261114_132932`, muerta el 14-11, lo heredó `WmiPrvSE.exe` y la corrida
       figuraba viva 15 h después, lo que habría hecho abortar la programada. Ahora, en ese caso,
       `_sigue_viva` lee el nombre del ejecutable con `nombre_proceso` (`CreateToolhelp32Snapshot`,
       que no abre el proceso) y solo un intérprete de Python (`es_interprete_python`) puede ser la
       corrida. Si ni el nombre se puede leer, sigue siendo viva: ante la duda, bloquear.
       Verificado con un `svchost.exe` real con acceso denegado.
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
   **La ventana de la tarea** (`src/consola_corrida.py`, 2026-11-14). Quedaba en blanco (la
   salida iba al log) y la forma natural de decir "hoy no, ya corrí una a mano" era cerrarla:
   eso mataba el pipeline y la corrida quedaba `en_curso` sin explicación (el 12-11 y dos veces
   el 14-11; el código 0xC000013A de la tarea era el único rastro, y el usuario confirmó que
   había sido él). Ahora `ejecutar_corrida_programada`:
   - **se salta sola** si hubo una corrida `completa` que cerró `ok` o `parcial` en las
     últimas `HORAS_CORRIDA_RECIENTE` (8) horas, con código 0: saltarla es una decisión, no un
     fallo. Una `seleccion` no la reemplaza. `--repetir` corre igual;
   - **espera `SEGUNDOS_PARA_SALTAR` (30) antes de abrir nada**: cerrar o Ctrl+C en ese lapso
     no deja rastro en la base. Enter parte ya; `--sin-pausa` no espera ni deja la ventana abierta;
   - **muestra cada tienda** cada 5 s (avance, cartas con stock, ofertas, bloqueos y el motivo
     de un abandono), leyendo su propio log con el contrato de `src/progreso.py`, y al final un
     resumen con el estado de la corrida y lo que hay que revisar;
   - **cancelada a mitad de camino** (Ctrl+C, o cerrar la ventana: Windows da ~5 s) cierra la
     corrida como `fallida` con `cerrar_corridas_cortadas` y lo anota en `tracker.log`, en vez
     de dejarla huérfana. El pipeline no atrapa `KeyboardInterrupt`: lo cierra el envoltorio.
   El subproceso corre con `PYTHONIOENCODING=utf-8`: con la salida a un archivo, un traceback
   o un `print` salían en cp1252 y el log quedaba con dos codificaciones.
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
| `src/consola_corrida.py` | La ventana de la tarea: saltarla si hubo una reciente, avance por tienda, cancelación limpia |
