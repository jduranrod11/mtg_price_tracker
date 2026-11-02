"""
Salud de los extractores: la cobertura de cada tienda a lo largo de las corridas.

`fact_corrida_tienda` guarda cuántas cartas se buscaron y cuántas tuvieron
oferta en cada corrida. La Regla de Negocio #2 lo usa para descartar un
snapshot degradado; este módulo lo usa para **ver venir** el problema: una
tienda cuya cobertura baja semana a semana está cambiando su HTML, o su
buscador, antes de romperse del todo, y hoy eso se descubre recién cuando llega
a cero.

También es la vara para medir `UMBRAL_COBERTURA`, que se eligió a ojo: `Margen`
dice a qué distancia del corte está cada tienda respecto de su cobertura de
referencia (la mediana de sus `VENTANA_COBERTURA` corridas anteriores, la misma
vara que usa la consulta del snapshot vigente).
"""
from datetime import date, datetime, timedelta
from typing import Optional

import numpy as np
import pandas as pd
from sqlalchemy.engine import Engine

from .dolar_efectivo import UMBRAL_COBERTURA, VENTANA_COBERTURA
from .historico import dia_local_de_ejecucion

# Cuántos DÍAS con corrida se promedian en cada extremo del período para medir
# la tendencia. Se cuenta en días y no en corridas porque las corridas se
# apiñan (tres el mismo día) y una ventana de corridas compara la mañana con la
# tarde. Se compara el final del período contra su inicio, y no contra la
# ventana anterior, porque una baja de semanas es gradual: entre dos ventanas
# contiguas cae un 5% y en el período entero un 30%. Medido el 2026-09-15 sobre
# 30 días: oasisgames -28%, gamequest -30%, magic4ever -26%, y ninguna de las
# tres pasaba del -10% contra la ventana contigua.
VENTANA_TENDENCIA = 3

# Caída del promedio del final del período contra el del inicio a partir de la
# cual una tienda se declara "en baja". Es más sensible que `UMBRAL_COBERTURA`
# a propósito: avisa antes de que el snapshot empiece a descartarse.
UMBRAL_EN_BAJA = 0.15

DIAGNOSTICO_SANA = "sana"
DIAGNOSTICO_EN_BAJA = "en baja"
DIAGNOSTICO_CAIDA = "caída"
DIAGNOSTICO_SIN_HISTORIA = "sin historia"

QUERY_COBERTURA = """
    SELECT
        ct.ejecucion_id AS Ejecucion,
        t.nombre AS Tienda,
        e.modo AS Modo,
        e.estado AS Estado,
        ct.cartas_buscadas AS Cartas_Buscadas,
        ct.cartas_con_oferta AS Cartas_Con_Oferta,
        ct.ofertas AS Ofertas
    FROM fact_corrida_tienda ct
    JOIN dim_tiendas t ON t.id = ct.tienda_id
    JOIN dim_ejecucion e ON e.ejecucion_id = ct.ejecucion_id
    -- Una tienda desactivada ya no se recorre: diagnosticarla la dejaría "caída"
    -- en las alertas hasta que su última corrida saliera de la ventana.
    WHERE COALESCE(t.activa, 1) = 1
    ORDER BY ct.ejecucion_id ASC, t.nombre ASC
"""


def cargar_cobertura(
    engine: Engine, dias: Optional[int] = None, hoy: Optional[date] = None
) -> pd.DataFrame:
    """Una fila por corrida y tienda, con su cobertura (`Cartas_Con_Oferta /
    Cartas_Buscadas`). `dias` acota a las corridas de los últimos N días;
    `None` trae todo. La tabla es chica (una fila por corrida y tienda), así
    que el recorte se hace en pandas sobre el día local de cada corrida.

    Entran también las corridas fallidas: acá interesa cómo respondió la
    tienda, no si sus precios valen como snapshot.
    """
    df = pd.read_sql_query(QUERY_COBERTURA, engine)
    if df.empty:
        return df.assign(Fecha=pd.Series(dtype="object"), Cobertura=pd.Series(dtype="float64"))

    df['Fecha'] = dia_local_de_ejecucion(df['Ejecucion'])
    df['Cobertura'] = np.where(
        df['Cartas_Buscadas'] > 0, df['Cartas_Con_Oferta'] / df['Cartas_Buscadas'], np.nan
    )
    # La referencia se calcula sobre la historia completa y recién después se
    # recorta el período: las primeras corridas del período se juzgan contra
    # las anteriores, igual que en la consulta del snapshot vigente.
    df = marcar_degradadas(df)
    if dias is not None:
        hoy = hoy or datetime.now().astimezone().date()
        df = df[df['Fecha'] >= hoy - timedelta(days=int(dias))]
    return df.reset_index(drop=True)


def marcar_degradadas(
    df_cobertura: pd.DataFrame,
    umbral_cobertura: float = UMBRAL_COBERTURA,
    ventana: int = VENTANA_COBERTURA,
) -> pd.DataFrame:
    """Agrega `Referencia` y `Degradada` a cada corrida, con la misma regla que
    `CorridasDegradadas` en la consulta del snapshot vigente (Reglas #2).

    * `Referencia`: mediana de la cobertura de las `ventana` corridas anteriores
      de la tienda. NaN en su primera corrida, que entra siempre.
    * `Degradada`: cobertura bajo `umbral_cobertura` × `Referencia`, o cero
      cartas en una tienda que alguna vez trajo algo (una caída larga deja la
      mediana en cero y pasaría por normal).

    Las corridas sin cartas buscadas no tienen cobertura, no cuentan para la
    ventana y no se marcan, como en la consulta.
    """
    df = df_cobertura.copy()
    df['Referencia'] = np.nan
    df['Degradada'] = False
    if df.empty:
        return df
    con_cobertura = df[df['Cobertura'].notna()].sort_values('Ejecucion')
    for _, grupo in con_cobertura.groupby('Tienda', sort=False):
        previa = grupo['Cobertura'].shift(1)
        referencia = previa.rolling(ventana, min_periods=1).median()
        hubo_oferta = previa.cummax().fillna(0) > 0
        degradada = (grupo['Cobertura'] < umbral_cobertura * referencia) | (
            (grupo['Cobertura'] == 0) & hubo_oferta
        )
        df.loc[grupo.index, 'Referencia'] = referencia
        df.loc[grupo.index, 'Degradada'] = degradada
    df['Degradada'] = df['Degradada'].astype(bool)
    return df


def evaluar_salud(
    df_cobertura: pd.DataFrame,
    umbral_cobertura: float = UMBRAL_COBERTURA,
    ventana: int = VENTANA_TENDENCIA,
    umbral_en_baja: float = UMBRAL_EN_BAJA,
) -> pd.DataFrame:
    """Diagnóstico por tienda a partir de su historial de cobertura.

    * `Cobertura_Actual` / `Mejor_Cobertura` / `Mediana_Cobertura`: la última
      corrida, la mejor y la típica.
    * `Referencia_Cobertura`: contra qué se juzgó la última corrida, la mediana
      de las `VENTANA_COBERTURA` anteriores (`marcar_degradadas`).
    * `Margen`: `Cobertura_Actual / Referencia_Cobertura`. Por debajo de
      `umbral_cobertura` la corrida se descarta como degradada (Reglas #2), así
      que es la distancia al corte. Una tienda con margen 0,6 y en baja está a
      una corrida mala de desaparecer del dashboard.

    Si `df_cobertura` no trae `Degradada` (lo agrega `cargar_cobertura`, sobre
    la historia completa), se calcula acá sobre las filas que vienen.
    * `Tendencia_Pct`: promedio de los últimos `ventana` días con corrida
      contra el de los primeros `ventana` del período. NaN si no hay suficientes
      días distintos.
    * `Descartadas`: cuántas corridas del período quedaron bajo el corte.
    * `Diagnostico`: `caída` si la última corrida está bajo el corte, `en baja`
      si la tendencia cae más de `umbral_en_baja`, `sana` en otro caso, y
      `sin historia` con menos de dos corridas.
    """
    columnas = [
        'Tienda', 'Ultima_Corrida', 'Cobertura_Actual', 'Mejor_Cobertura', 'Mediana_Cobertura',
        'Referencia_Cobertura', 'Margen', 'Tendencia_Pct', 'Corridas', 'Descartadas', 'Diagnostico',
    ]
    if df_cobertura.empty:
        return pd.DataFrame(columns=columnas)
    if 'Degradada' not in df_cobertura.columns:
        df_cobertura = marcar_degradadas(df_cobertura, umbral_cobertura)

    filas = []
    for tienda, grupo in df_cobertura.sort_values('Ejecucion').groupby('Tienda', sort=True):
        medidas = grupo[grupo['Cobertura'].notna()]
        serie = medidas['Cobertura']
        if serie.empty:
            continue
        actual = float(serie.iloc[-1])
        mejor = float(serie.max())
        referencia = float(medidas['Referencia'].iloc[-1])
        margen = actual / referencia if referencia > 0 else np.nan
        ultima_degradada = bool(medidas['Degradada'].iloc[-1])
        descartadas = int(medidas['Degradada'].sum())

        # Un valor por día (el de la última corrida del día) para la tendencia.
        por_dia = grupo.groupby('Fecha', sort=True)['Cobertura'].last().dropna()
        tendencia = np.nan
        if len(por_dia) >= 2 * ventana:
            reciente = float(por_dia.iloc[-ventana:].mean())
            inicial = float(por_dia.iloc[:ventana].mean())
            if inicial > 0:
                tendencia = (reciente - inicial) / inicial

        if len(serie) < 2:
            diagnostico = DIAGNOSTICO_SIN_HISTORIA
        elif ultima_degradada:
            diagnostico = DIAGNOSTICO_CAIDA
        elif pd.notna(tendencia) and tendencia <= -umbral_en_baja:
            diagnostico = DIAGNOSTICO_EN_BAJA
        else:
            diagnostico = DIAGNOSTICO_SANA

        filas.append({
            'Tienda': tienda,
            'Ultima_Corrida': grupo['Fecha'].iloc[-1],
            'Cobertura_Actual': actual,
            'Mejor_Cobertura': mejor,
            'Mediana_Cobertura': float(serie.median()),
            'Referencia_Cobertura': referencia,
            'Margen': margen,
            'Tendencia_Pct': tendencia,
            'Corridas': int(len(serie)),
            'Descartadas': descartadas,
            'Diagnostico': diagnostico,
        })

    resultado = pd.DataFrame(filas, columns=columnas)
    # Lo que necesita atención primero.
    orden = {DIAGNOSTICO_CAIDA: 0, DIAGNOSTICO_EN_BAJA: 1, DIAGNOSTICO_SIN_HISTORIA: 2, DIAGNOSTICO_SANA: 3}
    return (
        resultado.assign(_orden=resultado['Diagnostico'].map(orden))
        .sort_values(['_orden', 'Margen'])
        .drop(columns=['_orden'])
        .reset_index(drop=True)
    )


def cobertura_por_dia(df_cobertura: pd.DataFrame) -> pd.DataFrame:
    """Cobertura por día y tienda para graficar: si una tienda corrió dos veces
    el mismo día, queda la última."""
    if df_cobertura.empty:
        return pd.DataFrame()
    ultima = df_cobertura.sort_values('Ejecucion').groupby(['Fecha', 'Tienda'], sort=False).tail(1)
    ancho = ultima.pivot_table(index='Fecha', columns='Tienda', values='Cobertura', aggfunc='first')
    ancho.index = pd.to_datetime(ancho.index)
    return ancho
