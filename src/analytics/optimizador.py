"""
Optimizador de pedido: la combinación de compras que minimiza el total real.

El ranking elige la mejor oferta **carta por carta** y después el carrito suma
los despachos. Eso deja plata en la mesa: a veces conviene pagar $500 más por
una carta en la tienda B si con eso el pedido de B alcanza su envío gratis, o
si evita abrir un pedido nuevo en A solo por esa carta. La pregunta correcta
es sobre el conjunto: *dado este mazo, ¿en qué pedidos compro qué, para pagar
lo menos posible?*

Es un problema de programación entera chico (decenas de cartas por decenas de
pedidos) y se resuelve **exacto** con HiGHS (`scipy.optimize.milp`):

* una variable binaria por (carta, pedido) candidato: comprar esa carta ahí;
* una por pedido: si se abre (paga su entrega);
* una por pedido con umbral: si alcanzó el envío gratis.

Objetivo: precios elegidos + entregas de los pedidos abiertos − entregas
perdonadas. Restricciones: cada carta en exactamente un pedido; no se compra
en un pedido cerrado; el envío gratis solo si el subtotal llega al umbral.

La **unidad es el pedido, no la tienda** (Reglas #7): cada vendedor del
marketplace es un pedido suyo, con su despacho. Y el precio que entra es el
**efectivo** (descuento y comisión aplicados), sin el prorrateo de entrega del
ranking: acá la entrega se cobra una vez por pedido, como en `resumen_carrito`.

La preferencia de compra se respeta **dentro de cada pedido**: el candidato de
una carta en un pedido es la mejor oferta de ese pedido según
`ORDEN_PREFERENCIA` dentro de la tolerancia, igual que en el ranking. Entre
pedidos manda el total.
"""
from dataclasses import dataclass
from typing import List, Optional

import numpy as np
import pandas as pd
from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.sparse import coo_matrix

from .dolar_efectivo import (
    TOLERANCIA_PREFERENCIA,
    elegir_mejor_oferta,
    resumen_carrito,
    unidad_de_pedido,
)

COLUMNAS_ASIGNACION = [
    'Carta', 'Pedido', 'Tienda', 'Edicion', 'Idioma', 'Estado', 'Acabado',
    'Precio_CLP', 'Precio_Efectivo_CLP', 'Precio_Minimo_CLP', 'Sobreprecio_CLP',
    'Pedido_Ranking', 'Cambio', 'URL_Oferta',
]


@dataclass
class ResultadoOptimizacion:
    asignacion: pd.DataFrame       # una fila por carta: dónde comprarla
    pedidos: pd.DataFrame          # una fila por pedido abierto + TOTAL
    total: float                   # lo que se paga con la asignación óptima
    total_ranking: float           # lo que se pagaba comprando carta por carta
    optimo: bool                   # el solver cerró con óptimo probado
    sin_oferta: List[str]          # cartas que no se pudieron asignar

    @property
    def ahorro(self) -> float:
        return self.total_ranking - self.total

    @property
    def cambios(self) -> int:
        return int(self.asignacion['Cambio'].sum()) if not self.asignacion.empty else 0


def _candidatos(df_local: pd.DataFrame, tolerancia: float) -> pd.DataFrame:
    """La mejor oferta de cada carta en cada pedido, con su precio efectivo.

    Reutiliza `elegir_mejor_oferta` pedido por pedido, con `Precio_Total_CLP`
    igual al precio efectivo (sin entrega): la preferencia decide dentro del
    pedido y el optimizador entre pedidos.
    """
    df = df_local.copy()
    for columna in ('Descuento_CLP', 'Comision_CLP', 'Costo_Entrega', 'Entrega_Gratis_Desde'):
        if columna not in df.columns:
            df[columna] = np.nan
    df['Precio_Efectivo_CLP'] = (
        df['Precio_CLP'].astype(float)
        - df['Descuento_CLP'].fillna(0).astype(float)
        + df['Comision_CLP'].fillna(0).astype(float)
    )
    df['Pedido'] = unidad_de_pedido(df)

    partes = []
    for pedido, grupo in df.groupby('Pedido', sort=False):
        grupo = grupo.assign(Precio_Total_CLP=grupo['Precio_Efectivo_CLP'])
        partes.append(elegir_mejor_oferta(grupo, tolerancia=tolerancia))
    candidatos = pd.concat(partes, ignore_index=True)
    return candidatos.drop(columns=['Precio_Total_CLP'])


def optimizar_pedido(
    df_local: pd.DataFrame,
    tolerancia: float = TOLERANCIA_PREFERENCIA,
    max_pedidos: Optional[int] = None,
    df_ranking: Optional[pd.DataFrame] = None,
) -> ResultadoOptimizacion:
    """Asigna cada carta a un pedido minimizando precios + entregas.

    `df_local` son **todas** las ofertas locales vigentes de las cartas a
    comprar (no solo las ganadoras), con las columnas de condiciones ya
    resueltas por `calcular_precio_total` (`Descuento_CLP`, `Comision_CLP`,
    `Costo_Entrega`, `Entrega_Gratis_Desde`). `df_ranking` es el ganador carta
    por carta (`elegir_mejor_oferta`), para medir el ahorro contra lo que se
    pagaba; si no viene, se calcula sobre el mínimo por carta.

    `max_pedidos` acota cuántos pedidos distintos se abren: es el precio de la
    comodidad, porque coordinar con veinte vendedores no es gratis aunque el
    despacho lo sea.
    """
    vacio = pd.DataFrame(columns=COLUMNAS_ASIGNACION)
    if df_local.empty:
        return ResultadoOptimizacion(vacio, resumen_carrito(pd.DataFrame()), 0.0, 0.0, True, [])

    cand = _candidatos(df_local, tolerancia).reset_index(drop=True)
    if cand.empty:
        # Hay ofertas pero ninguna puede ganar: pasa cuando todas quedaron fuera
        # por no ser la impresión buscada o por estar rechazadas a mano (ver
        # `marcar_elegibilidad`). Sin candidatas no hay problema que resolver, y
        # `milp` revienta con un vector de costos vacío.
        return ResultadoOptimizacion(vacio, resumen_carrito(pd.DataFrame()), 0.0, 0.0, True, [])

    cartas = sorted(cand['Carta'].unique())
    pedidos = list(cand['Pedido'].unique())
    idx_carta = {c: i for i, c in enumerate(cartas)}
    idx_pedido = {p: j for j, p in enumerate(pedidos)}

    # Condiciones por pedido: constantes dentro del grupo (dependen de la tienda).
    condiciones = cand.groupby('Pedido', sort=False).agg(
        Costo_Entrega=('Costo_Entrega', 'first'),
        Entrega_Gratis_Desde=('Entrega_Gratis_Desde', 'first'),
    ).reindex(pedidos)
    entrega = condiciones['Costo_Entrega'].fillna(0).astype(float).to_numpy()
    umbral = condiciones['Entrega_Gratis_Desde'].astype(float).to_numpy()
    con_umbral = np.where(~np.isnan(umbral))[0]

    n_x, n_p, n_g = len(cand), len(pedidos), len(con_umbral)
    precio = cand['Precio_Efectivo_CLP'].to_numpy(dtype=float)
    ci = cand['Carta'].map(idx_carta).to_numpy()
    pj = cand['Pedido'].map(idx_pedido).to_numpy()

    # Variables: [x_ij ... | y_j ... | g_k ...]
    off_y, off_g = n_x, n_x + n_p
    n_var = n_x + n_p + n_g
    costo = np.concatenate([precio, entrega, -entrega[con_umbral]])

    filas, cols, vals, lb, ub = [], [], [], [], []
    fila = 0

    def _agregar(coefs, lo, hi):
        nonlocal fila
        for col, val in coefs:
            filas.append(fila); cols.append(col); vals.append(val)
        lb.append(lo); ub.append(hi); fila += 1

    # Cada carta en exactamente un pedido.
    for i in range(len(cartas)):
        _agregar([(k, 1.0) for k in np.where(ci == i)[0]], 1, 1)
    # No se compra en un pedido cerrado: x_ij - y_j <= 0.
    for k in range(n_x):
        _agregar([(k, 1.0), (off_y + pj[k], -1.0)], -np.inf, 0)
    # Envío gratis solo si el pedido está abierto y el subtotal llega al umbral.
    for g, j in enumerate(con_umbral):
        _agregar([(off_g + g, 1.0), (off_y + j, -1.0)], -np.inf, 0)
        coefs = [(off_g + g, float(umbral[j]))] + [(k, -precio[k]) for k in np.where(pj == j)[0]]
        _agregar(coefs, -np.inf, 0)
    # Tope de pedidos abiertos, si se pidió.
    if max_pedidos is not None:
        _agregar([(off_y + j, 1.0) for j in range(n_p)], -np.inf, max(int(max_pedidos), 1))

    A = coo_matrix((vals, (filas, cols)), shape=(fila, n_var))
    resultado = milp(
        c=costo,
        constraints=LinearConstraint(A, lb, ub),
        integrality=np.ones(n_var),
        bounds=Bounds(0, 1),
    )
    if resultado.x is None:
        # Infactible (un tope de pedidos menor que lo necesario): sin asignación.
        return ResultadoOptimizacion(
            vacio, resumen_carrito(pd.DataFrame()), 0.0, 0.0, False, cartas
        )

    elegidas = cand[resultado.x[:n_x] > 0.5].copy()

    # Contra qué se compara: el ganador carta por carta del ranking.
    if df_ranking is None or df_ranking.empty:
        # Aproximación sin el prorrateo de entrega del ranking real: la mejor
        # oferta de cada carta por precio efectivo y preferencia.
        df_ranking = elegir_mejor_oferta(
            cand.assign(Precio_Total_CLP=cand['Precio_Efectivo_CLP']), tolerancia=tolerancia
        )
    ranking = df_ranking.copy()
    ranking['Pedido_Ranking'] = unidad_de_pedido(ranking)
    ranking = ranking.set_index('Carta')

    minimo = cand.groupby('Carta')['Precio_Efectivo_CLP'].min()
    elegidas['Precio_Minimo_CLP'] = elegidas['Carta'].map(minimo)
    elegidas['Sobreprecio_CLP'] = elegidas['Precio_Efectivo_CLP'] - elegidas['Precio_Minimo_CLP']
    elegidas['Pedido_Ranking'] = elegidas['Carta'].map(ranking['Pedido_Ranking'])
    elegidas['Cambio'] = elegidas['Pedido'] != elegidas['Pedido_Ranking']

    for columna in COLUMNAS_ASIGNACION:
        if columna not in elegidas.columns:
            elegidas[columna] = np.nan
    asignacion = (
        elegidas[COLUMNAS_ASIGNACION]
        .sort_values(['Pedido', 'Carta'])
        .reset_index(drop=True)
    )

    pedidos_df = resumen_carrito(elegidas)
    total = float(pedidos_df.loc[pedidos_df['Tienda'] == 'TOTAL', 'Total_CLP'].iloc[0])
    carrito_ranking = resumen_carrito(ranking.reset_index())
    total_ranking = float(carrito_ranking.loc[carrito_ranking['Tienda'] == 'TOTAL', 'Total_CLP'].iloc[0])

    sin_oferta = [c for c in cartas if c not in set(asignacion['Carta'])]
    return ResultadoOptimizacion(
        asignacion, pedidos_df, total, total_ranking, bool(resultado.status == 0), sin_oferta
    )
