"""
Series históricas del Dólar Efectivo.

`dolar_efectivo.py` responde "¿cuánto cuesta hoy?"; este módulo responde "¿y
comparado con lo que ha costado?". No agrega un criterio nuevo de decisión
—los umbrales son estáticos por definición (Reglas de Negocio #4)—, sino
contexto: una carta bajo el umbral **y** en el mínimo del mes es una compra
distinta de una que está bajo el umbral porque siempre lo estuvo.

La serie se construye con **snapshots "as-of" por día**: para cada día con
corridas, cada tienda aporta su última corrida sana hasta ese día. Es cómo se
veía el dashboard ese día. Se hace así y no "una corrida = un punto" porque las
corridas acotadas (`--tienda`, selector del dashboard) traen una sola tienda, y
tomarlas como snapshot completo haría que el "mejor local" de ese día fuera el
de la única tienda consultada.

Sobre cada snapshot corre el mismo `calcular_benchmark_dolar_efectivo` que usa
el dashboard: el punto de cada día se calcula con la misma preferencia, canasta
y umbrales que la vista, para que la curva termine exactamente en el número que
muestra el ranking.
"""
from datetime import date, datetime, timedelta, timezone
from typing import Optional

import numpy as np
import pandas as pd
from sqlalchemy.engine import Engine

from .dolar_efectivo import (
    CANASTA_CARTAS,
    TOLERANCIA_PREFERENCIA,
    UMBRAL_COBERTURA,
    UMBRAL_CONVENIENTE,
    UMBRAL_MERCADO,
    a_hora_local,
    aplicar_entrega_persona,
    aplicar_entrega_vendedores,
    calcular_benchmark_dolar_efectivo,
    cargar_elegibilidad,
    cargar_entrega_persona,
    cargar_entrega_vendedores,
    construir_query_precios_historicos,
    marcar_elegibilidad,
)

# Ventana por defecto de la serie. Un mes cubre el ciclo típico de una
# reposición de mazo y mantiene el cálculo barato: cada día es una pasada del
# benchmark completo.
DIAS_HISTORIAL = 30

# Variación mínima entre dos snapshots para que un cambio de precio cuente como
# movimiento. Por debajo es ruido de redondeo o de qué copia quedó primera.
UMBRAL_MOVIMIENTO = 0.10

# Contra cuántos días atrás se mide la tendencia del resumen.
DIAS_TENDENCIA = 7

COLUMNAS_SERIE = [
    'Fecha', 'Carta', 'Mazo', 'Tipo', 'Tienda', 'Edicion', 'Idioma', 'Estado', 'Acabado',
    'Precio_CLP', 'Precio_Total_CLP', 'Precio_CK_CLP', 'CK_USD', 'Dolar_Efectivo',
    'Evaluación', 'Comparabilidad', 'Stock', 'URL_Oferta',
]


def cargar_historial(
    engine: Engine,
    dias: Optional[int] = DIAS_HISTORIAL,
    umbral_cobertura: float = UMBRAL_COBERTURA,
    hoy: Optional[date] = None,
    persona: Optional[str] = None,
) -> pd.DataFrame:
    """Todas las ofertas de todas las corridas sanas de los últimos `dias`.

    Una fila por corrida, tienda e impresión (la más barata de cada impresión,
    como en el snapshot vigente). `dias=None` trae la historia completa.

    `Fecha_Corrida` sale en UTC con zona explícita, igual que `Fecha_Registro`
    en el snapshot vigente, y por el mismo motivo: SQLite guarda la marca sin
    zona y quien la lea no tiene cómo saber que es UTC.
    """
    desde = None
    if dias is not None:
        hoy = hoy or datetime.now(timezone.utc).date()
        desde = (hoy - timedelta(days=int(dias))).strftime("%Y%m%d")

    df = pd.read_sql_query(
        construir_query_precios_historicos(umbral_cobertura, desde_ejecucion=desde), engine
    )
    for columna in ('Fecha_Corrida', 'Fecha_Registro'):
        if columna in df.columns:
            df[columna] = pd.to_datetime(df[columna], utc=True)
    # Las condiciones por vendedor son configuración, no historial: se aplican
    # también hacia atrás, como la comisión y la entrega por tienda. Lo mismo
    # con qué ofertas pueden ganar: declarar hoy qué Plant es el tuyo corrige
    # también la curva, que si no seguiría trazando el token equivocado.
    # Con `persona`, la historia que ve ella (su entrega y sus rechazos, 2026-12-07), como el
    # snapshot vigente: si no, el «mínimo de 30 días» de su carrito sería el del administrador.
    df = aplicar_entrega_persona(df, cargar_entrega_persona(engine, persona))
    df = aplicar_entrega_vendedores(df, cargar_entrega_vendedores(engine))
    return marcar_elegibilidad(df, *cargar_elegibilidad(engine, persona))


def dia_local_de_ejecucion(ejecuciones: pd.Series) -> pd.Series:
    """El día local en que corrió cada `ejecucion_id` (`YYYYMMDD_HHMMSS`, UTC).

    Se usa el id y no `inicio_utc` porque el id es la clave cronológica del
    esquema y siempre está; en las corridas `historica` la marca se backfilleó
    desde los hechos y no coincide.
    """
    momento_utc = pd.to_datetime(ejecuciones, format="%Y%m%d_%H%M%S", utc=True)
    return a_hora_local(momento_utc).dt.date


def snapshots_por_dia(df_hist: pd.DataFrame) -> pd.DataFrame:
    """Reparte las corridas en snapshots diarios "as-of".

    Devuelve el mismo DataFrame con una columna `Fecha` (día local): para cada
    día en que hubo al menos una corrida, cada tienda aporta las filas de su
    **última** corrida hasta ese día, inclusive. Una tienda que no corrió ese
    día repite su snapshot anterior, que es lo que el dashboard mostraba.

    El día es el local y no el UTC porque una corrida de las 23:30 hora de
    Chile es "de hoy" para quien la lanzó, aunque en UTC ya sea mañana. Y sale
    del `ejecucion_id` (`YYYYMMDD_HHMMSS` en UTC, la clave cronológica del
    esquema) y no de `inicio_utc`: en las corridas `historica` esa marca se
    backfilleó desde los hechos y no coincide con el id.
    """
    if df_hist.empty:
        return df_hist.assign(Fecha=pd.Series(dtype="object"))

    corridas = df_hist[['Ejecucion', 'Tienda']].drop_duplicates()
    corridas = corridas.assign(Dia=dia_local_de_ejecucion(corridas['Ejecucion']))
    dias = sorted(corridas['Dia'].unique())

    # Para cada día y tienda, la corrida más reciente cuyo día es <= ese día.
    # `Ejecucion` es cronológica por construcción (YYYYMMDD_HHMMSS), así que el
    # máximo lexicográfico es la última.
    vigentes = []
    for dia in dias:
        hasta_hoy = corridas[corridas['Dia'] <= dia]
        ultima = hasta_hoy.groupby('Tienda', sort=False)['Ejecucion'].max().reset_index()
        ultima['Fecha'] = dia
        vigentes.append(ultima)
    vigentes = pd.concat(vigentes, ignore_index=True)

    return df_hist.merge(vigentes, on=['Tienda', 'Ejecucion'], how='inner')


def serie_mejor_oferta(
    df_hist: pd.DataFrame,
    tasa_ref: float,
    umbral_conveniente: float = UMBRAL_CONVENIENTE,
    umbral_mercado: float = UMBRAL_MERCADO,
    canasta: int = CANASTA_CARTAS,
    tolerancia: float = TOLERANCIA_PREFERENCIA,
) -> pd.DataFrame:
    """Una fila por carta y día: la oferta ganadora de ese día y su Dólar Efectivo.

    Es el ranking del dashboard, calculado día por día con los mismos parámetros.
    Cambiar la canasta o la tolerancia en la barra lateral mueve también la
    curva, igual que mueve el ranking: son configuración y no historial.
    """
    snapshots = snapshots_por_dia(df_hist)
    if snapshots.empty:
        return pd.DataFrame(columns=COLUMNAS_SERIE)

    puntos = []
    for fecha, snapshot in snapshots.groupby('Fecha', sort=True):
        benchmark = calcular_benchmark_dolar_efectivo(
            snapshot.drop(columns=['Fecha']), tasa_ref=tasa_ref,
            umbral_conveniente=umbral_conveniente, umbral_mercado=umbral_mercado,
            canasta=canasta, tolerancia=tolerancia,
        )
        if benchmark.empty:
            continue
        benchmark = benchmark.assign(Fecha=fecha)
        puntos.append(benchmark[[c for c in COLUMNAS_SERIE if c in benchmark.columns]])

    if not puntos:
        return pd.DataFrame(columns=COLUMNAS_SERIE)
    serie = pd.concat(puntos, ignore_index=True)
    return serie.sort_values(['Carta', 'Fecha']).reset_index(drop=True)


def resumen_historico(serie: pd.DataFrame, dias_tendencia: int = DIAS_TENDENCIA) -> pd.DataFrame:
    """Contexto histórico por carta: dónde está el precio de hoy en el período.

    Por carta devuelve el costo real actual y el mínimo, la mediana y el máximo
    del período, cuánto está hoy por sobre el mínimo (`Vs_Minimo_Pct`, 0 si hoy
    es el mínimo), la variación contra `dias_tendencia` días atrás
    (`Variacion_Pct`, NaN si no hay un punto tan viejo) y el mejor Dólar
    Efectivo visto. `Dias` cuenta los puntos de la serie, para saber cuánta
    historia respalda el resumen.

    `Vigente` dice si la carta tiene oferta en el último snapshot de la serie.
    Una carta retirada de la wishlist, o sin oferta hoy, conserva su historia
    pero su "precio actual" es el de la última vez que se vio, y las vistas
    tienen que poder separarla.
    """
    columnas = [
        'Carta', 'Mazo', 'Tipo', 'Tienda', 'Fecha', 'Vigente', 'Precio_Total_CLP', 'Dolar_Efectivo',
        'Evaluación', 'Min_Periodo', 'Fecha_Min', 'Tienda_Min', 'Mediana_Periodo', 'Max_Periodo',
        'Vs_Minimo_Pct', 'Variacion_Pct', 'Dolar_Efectivo_Min', 'Dias',
    ]
    if serie.empty:
        return pd.DataFrame(columns=columnas)

    ultima_fecha = serie['Fecha'].max()
    filas = []
    for carta, grupo in serie.sort_values('Fecha').groupby('Carta', sort=True):
        actual = grupo.iloc[-1]
        idx_min = grupo['Precio_Total_CLP'].idxmin()
        minimo = grupo.loc[idx_min]

        fecha_ref = actual['Fecha'] - timedelta(days=dias_tendencia)
        anteriores = grupo[grupo['Fecha'] <= fecha_ref]
        variacion = np.nan
        if not anteriores.empty:
            precio_ref = float(anteriores.iloc[-1]['Precio_Total_CLP'])
            if precio_ref > 0:
                variacion = (float(actual['Precio_Total_CLP']) - precio_ref) / precio_ref

        filas.append({
            'Carta': carta,
            'Mazo': actual.get('Mazo'),
            'Tipo': actual.get('Tipo'),
            'Tienda': actual['Tienda'],
            'Fecha': actual['Fecha'],
            'Vigente': bool(actual['Fecha'] == ultima_fecha),
            'Precio_Total_CLP': float(actual['Precio_Total_CLP']),
            'Dolar_Efectivo': actual['Dolar_Efectivo'],
            'Evaluación': actual.get('Evaluación'),
            'Min_Periodo': float(minimo['Precio_Total_CLP']),
            'Fecha_Min': minimo['Fecha'],
            'Tienda_Min': minimo['Tienda'],
            'Mediana_Periodo': float(grupo['Precio_Total_CLP'].median()),
            'Max_Periodo': float(grupo['Precio_Total_CLP'].max()),
            'Vs_Minimo_Pct': (
                (float(actual['Precio_Total_CLP']) - float(minimo['Precio_Total_CLP']))
                / float(minimo['Precio_Total_CLP'])
                if float(minimo['Precio_Total_CLP']) > 0 else np.nan
            ),
            'Variacion_Pct': variacion,
            'Dolar_Efectivo_Min': grupo['Dolar_Efectivo'].min(),
            'Dias': int(grupo['Fecha'].nunique()),
        })
    return pd.DataFrame(filas, columns=columnas)


def movimientos(serie: pd.DataFrame, umbral: float = UMBRAL_MOVIMIENTO) -> pd.DataFrame:
    """Qué cambió entre el último snapshot y el anterior, carta por carta.

    Una fila por carta cuyo costo real se movió al menos `umbral` (fracción),
    o que apareció (`nueva`: hoy tiene oferta y ayer no) o desapareció
    (`sin oferta`: ayer la tenía y hoy no). `Tipo_Movimiento` vale `baja`,
    `alza`, `nueva` o `sin oferta`. Ordenado con las bajas grandes primero,
    porque son las que hay que mirar antes de que se agoten.
    """
    columnas = [
        'Carta', 'Tipo_Movimiento', 'Tienda_Anterior', 'Tienda', 'Precio_Anterior',
        'Precio_Total_CLP', 'Variacion_Pct', 'Dolar_Efectivo', 'Evaluación', 'URL_Oferta',
    ]
    if serie.empty or serie['Fecha'].nunique() < 2:
        return pd.DataFrame(columns=columnas)

    fechas = sorted(serie['Fecha'].unique())
    hoy = serie[serie['Fecha'] == fechas[-1]].set_index('Carta')
    ayer = serie[serie['Fecha'] == fechas[-2]].set_index('Carta')

    filas = []
    for carta in sorted(set(hoy.index) | set(ayer.index)):
        en_hoy, en_ayer = carta in hoy.index, carta in ayer.index
        if en_hoy and en_ayer:
            actual, previo = hoy.loc[carta], ayer.loc[carta]
            precio_previo = float(previo['Precio_Total_CLP'])
            if precio_previo <= 0:
                continue
            variacion = (float(actual['Precio_Total_CLP']) - precio_previo) / precio_previo
            if abs(variacion) < umbral:
                continue
            filas.append({
                'Carta': carta,
                'Tipo_Movimiento': 'baja' if variacion < 0 else 'alza',
                'Tienda_Anterior': previo['Tienda'],
                'Tienda': actual['Tienda'],
                'Precio_Anterior': precio_previo,
                'Precio_Total_CLP': float(actual['Precio_Total_CLP']),
                'Variacion_Pct': variacion,
                'Dolar_Efectivo': actual['Dolar_Efectivo'],
                'Evaluación': actual.get('Evaluación'),
                'URL_Oferta': actual.get('URL_Oferta'),
            })
        elif en_hoy:
            actual = hoy.loc[carta]
            filas.append({
                'Carta': carta, 'Tipo_Movimiento': 'nueva',
                'Tienda_Anterior': None, 'Tienda': actual['Tienda'],
                'Precio_Anterior': np.nan, 'Precio_Total_CLP': float(actual['Precio_Total_CLP']),
                'Variacion_Pct': np.nan, 'Dolar_Efectivo': actual['Dolar_Efectivo'],
                'Evaluación': actual.get('Evaluación'), 'URL_Oferta': actual.get('URL_Oferta'),
            })
        else:
            previo = ayer.loc[carta]
            filas.append({
                'Carta': carta, 'Tipo_Movimiento': 'sin oferta',
                'Tienda_Anterior': previo['Tienda'], 'Tienda': None,
                'Precio_Anterior': float(previo['Precio_Total_CLP']), 'Precio_Total_CLP': np.nan,
                'Variacion_Pct': np.nan, 'Dolar_Efectivo': np.nan,
                'Evaluación': None, 'URL_Oferta': None,
            })

    resultado = pd.DataFrame(filas, columns=columnas)
    if resultado.empty:
        return resultado
    # Bajas grandes primero; las alzas y los cambios de disponibilidad después.
    orden = resultado['Variacion_Pct'].fillna(np.inf)
    return resultado.iloc[np.argsort(orden.values, kind="stable")].reset_index(drop=True)
