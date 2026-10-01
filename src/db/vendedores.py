"""Consultas sobre `dim_vendedor_entrega` (cómo entrega cada vendedor del marketplace).

Es el zoom por vendedor que la deuda conocida pedía: `dim_tienda_entrega` tiene
una fila por tienda y en marketplace.scry.cl la unidad de costo es el vendedor.
Un vendedor con fila reemplaza la condición de la tienda en la analítica
(`aplicar_entrega_vendedores`); uno sin fila sigue con el peor caso cargado a
nivel de tienda.
"""

from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.db.entregas import MODALIDADES, ModalidadDesconocida, _normalizar_campo
from src.db.models import VendedorEntrega
from src.utils.logger import get_logger

logger = get_logger(__name__)

# Campos editables desde la grilla, con la misma validación que las entregas
# por tienda (`ENTREGA_EDITABLE`), más la modalidad y la nota.
VENDEDOR_EDITABLE: Dict[str, Any] = {
    "modalidad": {"tipo": str, "obligatorio": True},
    "costo": {"tipo": float, "min": 0.0, "obligatorio": True},
    "gratis_desde": {"tipo": float, "min": 0.0, "obligatorio": False},
    "plazo_dias": {"tipo": int, "min": 0, "max": 365, "obligatorio": False},
    "comuna": {"tipo": str, "obligatorio": False},
    "nota": {"tipo": str, "obligatorio": False},
}


def listar_vendedores(session: Session, tienda_id: Optional[int] = None) -> List[VendedorEntrega]:
    consulta = select(VendedorEntrega).order_by(VendedorEntrega.tienda_id, VendedorEntrega.vendedor)
    if tienda_id is not None:
        consulta = consulta.where(VendedorEntrega.tienda_id == tienda_id)
    return list(session.execute(consulta).scalars())


def _modalidad_clave(valor: str) -> str:
    """Acepta la clave (`retiro_tienda`) o la etiqueta ("Retiro en tienda")."""
    valor = (valor or "").strip()
    if valor in MODALIDADES:
        return valor
    for clave, etiqueta in MODALIDADES.items():
        if etiqueta.lower() == valor.lower():
            return clave
    raise ModalidadDesconocida(
        f"'{valor}' no es una modalidad válida. Opciones: {', '.join(MODALIDADES)}."
    )


def guardar_vendedor(
    session: Session,
    tienda_id: int,
    vendedor: str,
    modalidad: str,
    costo: float = 0.0,
    gratis_desde: Optional[float] = None,
    plazo_dias: Optional[int] = None,
    comuna: Optional[str] = None,
    nota: Optional[str] = None,
) -> VendedorEntrega:
    """Da de alta o actualiza cómo entrega un vendedor."""
    vendedor = (vendedor or "").strip().lower()
    if not vendedor:
        raise ValueError("El vendedor no puede estar vacío.")
    modalidad = _modalidad_clave(modalidad)

    fila = session.execute(
        select(VendedorEntrega).where(
            VendedorEntrega.tienda_id == tienda_id, VendedorEntrega.vendedor == vendedor
        )
    ).scalar_one_or_none()
    if fila is None:
        fila = VendedorEntrega(tienda_id=tienda_id, vendedor=vendedor)
        session.add(fila)

    fila.modalidad = modalidad
    fila.costo = float(costo or 0.0)
    fila.gratis_desde = float(gratis_desde) if gratis_desde is not None else None
    fila.plazo_dias = int(plazo_dias) if plazo_dias is not None else None
    fila.comuna = (comuna or "").strip() or None
    fila.nota = (nota or "").strip() or None
    session.commit()
    logger.info(f"Vendedor guardado: tienda {tienda_id}, {vendedor}, {modalidad}, costo {fila.costo:g}.")
    return fila


def eliminar_vendedor(session: Session, tienda_id: int, vendedor: str) -> bool:
    fila = session.execute(
        select(VendedorEntrega).where(
            VendedorEntrega.tienda_id == tienda_id,
            VendedorEntrega.vendedor == (vendedor or "").strip().lower(),
        )
    ).scalar_one_or_none()
    if fila is None:
        return False
    session.delete(fila)
    session.commit()
    logger.info(f"Vendedor eliminado: tienda {tienda_id}, {vendedor}.")
    return True


def aplicar_cambios_vendedores(
    session: Session,
    cambios: Dict[Any, Dict[str, Any]],
    filas: List[Dict[str, Any]],
) -> Tuple[List[str], List[str]]:
    """Persiste la grilla de vendedores del dashboard.

    Mismo contrato que `aplicar_cambios_entregas`, con una diferencia: la
    grilla mezcla vendedores **guardados** (con `id`) y vendedores **vistos** en
    el snapshot que todavía no tienen fila (`id` vacío). Editar uno de estos
    últimos lo da de alta con lo editado más los valores que mostraba la fila.
    Marcar `quitar` borra la fila y el vendedor vuelve a la condición de la tienda.
    """
    aplicados: List[str] = []
    errores: List[str] = []

    for posicion, campos in cambios.items():
        fila = filas[int(posicion)]
        etiqueta = fila.get("vendedor", "?")

        if campos.get("quitar"):
            if fila.get("id") is not None and eliminar_vendedor(session, int(fila["tienda_id"]), fila["vendedor"]):
                aplicados.append(f"{etiqueta}: vuelve a la condición de la tienda")
            continue

        editadas = {c: v for c, v in campos.items() if c in VENDEDOR_EDITABLE}
        if not editadas:
            continue

        valores = {c: fila.get(c) for c in VENDEDOR_EDITABLE}
        valores.update(editadas)
        try:
            modalidad = _modalidad_clave(valores.get("modalidad") or "")
            normalizados = {
                c: _normalizar_campo(c, v) if c in ("costo", "gratis_desde", "plazo_dias", "comuna") else v
                for c, v in valores.items() if c != "modalidad"
            }
        except (TypeError, ValueError) as e:
            errores.append(f"{etiqueta}: {e}")
            logger.warning(f"Vendedor rechazado en {etiqueta}: {e}")
            continue

        guardar_vendedor(
            session, int(fila["tienda_id"]), fila["vendedor"], modalidad,
            costo=normalizados.get("costo") or 0.0,
            gratis_desde=normalizados.get("gratis_desde"),
            plazo_dias=normalizados.get("plazo_dias"),
            comuna=normalizados.get("comuna"),
            nota=normalizados.get("nota"),
        )
        aplicados.append(f"{etiqueta}: " + ", ".join(f"{c} = {v}" for c, v in editadas.items()))

    if aplicados:
        logger.info(f"Vendedores actualizados: {len(aplicados)}.")
    return aplicados, errores
