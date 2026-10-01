"""Consultas sobre `dim_tasa_cambio` (historial de la tasa CLP/USD).

Fuente única de la tasa en tiempo de ejecución, en reemplazo de la constante
`TASA_USD_CLP_REFERENCIA` que vivía en `src/config.py` (CLAUDE.md, Reglas de
Negocio Críticas #3). La constante quedó reducida a semilla de arranque:
nadie la lee para convertir ni para comparar precios.
"""

from datetime import date, timezone, datetime
from typing import List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.db.models import TasaCambio
from src.utils.logger import get_logger

logger = get_logger(__name__)


class TasaCambioNoDisponible(RuntimeError):
    """No hay ninguna tasa vigente para la fecha pedida.

    Se levanta en vez de caer a un valor por defecto: convertir el benchmark de
    Card Kingdom con una tasa inventada escribiría un día entero de precios
    silenciosamente equivocados, y el error solo se vería semanas después en el
    Dólar Efectivo (mismo criterio que el índice vacío de CK, Reglas #1).
    """


def obtener_tasa_vigente(session: Session, fecha: Optional[date] = None) -> float:
    """Tasa CLP/USD aplicable a `fecha` (por defecto, hoy en UTC).

    Vigencia abierta hacia adelante: gana la fila más reciente cuya
    `fecha_vigencia` no sea posterior a `fecha`. Una tasa registrada a futuro
    no afecta a las corridas de hoy.
    """
    fecha = fecha or datetime.now(timezone.utc).date()

    valor = session.execute(
        select(TasaCambio.valor_clp)
        .where(TasaCambio.fecha_vigencia <= fecha)
        .order_by(TasaCambio.fecha_vigencia.desc())
        .limit(1)
    ).scalar_one_or_none()

    if valor is None:
        raise TasaCambioNoDisponible(
            f"No hay tasa CLP/USD registrada con vigencia a {fecha.isoformat()} en "
            "`dim_tasa_cambio`. Siembra una con `uv run scripts/sembrar_catalogo.py` "
            "o registra la del día antes de correr el pipeline."
        )

    return float(valor)


def registrar_tasa(session: Session, fecha_vigencia: date, valor_clp: float) -> TasaCambio:
    """Da de alta (o corrige) la tasa de una fecha de vigencia.

    Insertar una fecha nueva es el camino normal: el historial se construye
    agregando filas. Repetir una fecha ya registrada actualiza su valor, que es
    lo que se necesita cuando se cargó mal el dato del día.
    """
    tasa = session.execute(
        select(TasaCambio).where(TasaCambio.fecha_vigencia == fecha_vigencia)
    ).scalar_one_or_none()

    if tasa is None:
        tasa = TasaCambio(fecha_vigencia=fecha_vigencia, valor_clp=valor_clp)
        session.add(tasa)
        logger.info(f"Tasa CLP/USD registrada: {valor_clp} vigente desde {fecha_vigencia}.")
    elif tasa.valor_clp != valor_clp:
        logger.warning(
            f"Tasa de {fecha_vigencia} corregida: {tasa.valor_clp} -> {valor_clp}. "
            "Los precios ya cargados con la tasa anterior no se recalculan."
        )
        tasa.valor_clp = valor_clp

    session.commit()
    return tasa


def historial_tasas(session: Session) -> List[TasaCambio]:
    """Todas las tasas registradas, de la más antigua a la más reciente."""
    return list(
        session.execute(select(TasaCambio).order_by(TasaCambio.fecha_vigencia)).scalars().all()
    )
