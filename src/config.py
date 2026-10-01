"""
Configuración global del proyecto.

La tasa CLP/USD **ya no se parametriza acá**: vive en la tabla
`dim_tasa_cambio` con historial por fecha de vigencia, y se consulta con
`src.db.obtener_tasa_vigente()` (CLAUDE.md, Reglas de Negocio Críticas #3).
El motivo del cambio: `fact_precios` guarda el benchmark de Card Kingdom ya
convertido a CLP con la tasa del día de extracción, así que una constante
estática no permitía saber con qué tasa se había convertido cada corrida —
editarla reescribía implícitamente la interpretación de todo el histórico.

Lo único que queda es la semilla de arranque, que usa `scripts/sembrar_catalogo.py`
para dejar una primera fila en la tabla de una base recién creada. Nadie la lee
en tiempo de ejecución: ni los extractores, ni la analítica, ni el dashboard.
El nombre distinto del anterior (`TASA_USD_CLP_REFERENCIA`) es a propósito, para
que cualquier import viejo falle con ImportError en vez de seguir funcionando
con un valor que ya no es la fuente de verdad.
"""

TASA_USD_CLP_SEMILLA: float = 800.0
