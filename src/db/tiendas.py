"""Consultas sobre `dim_tiendas` (qué tiendas se recorren).

La lista de tiendas dejó de vivir como `TIENDAS_TARGET` en `src/pipeline.py`:
sacar una de la corrida era comentar una línea de código. Ahora es el flag
`activa` de la tabla, editable desde el dashboard, y el pipeline acepta además
una selección puntual para una corrida.
"""

import urllib.parse
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.db.models import Tienda
from src.utils.logger import get_logger

logger = get_logger(__name__)


class SinTiendasActivas(RuntimeError):
    """No hay ninguna tienda que consultar.

    Aborta la corrida en vez de dejarla pasar en vacío, por el mismo motivo que
    la wishlist vacía: un run sin tiendas escribe cero filas y no rompe nada
    visible, así que el dashboard se quedaría con datos viejos sin explicación.
    """


def normalizar_url(url: str) -> str:
    """Forma canónica para comparar URLs: sin barra final.

    `BaseExtractor` la recorta al construir cada resultado, y `dim_tiendas` la
    guarda tal como se escribió, así que todo cruce entre ambas pasa por acá.
    """
    return url.strip().rstrip("/")


def nombre_desde_url(url: str) -> str:
    """Nombre corto de la tienda, como lo muestra el dashboard."""
    return urllib.parse.urlparse(url).netloc.replace("www.", "")


def obtener_tiendas_activas(session: Session) -> List[str]:
    """URLs de las tiendas que entran en la próxima corrida."""
    urls = [
        normalizar_url(url)
        for (url,) in session.execute(
            select(Tienda.url_base).where(Tienda.activa.is_(True)).order_by(Tienda.nombre)
        ).all()
    ]

    if not urls:
        raise SinTiendasActivas(
            "No hay tiendas activas en `dim_tiendas`. Actívalas en la pestaña de "
            "Administración del dashboard o siembra las iniciales con "
            "`uv run scripts/sembrar_catalogo.py`."
        )

    logger.info(f"Tiendas activas para esta corrida: {len(urls)}.")
    return urls


def listar_tiendas(session: Session, solo_activas: bool = False) -> List[Tienda]:
    """Todas las tiendas (o solo las activas), ordenadas por nombre."""
    consulta = select(Tienda).order_by(Tienda.nombre)
    if solo_activas:
        consulta = consulta.where(Tienda.activa.is_(True))
    return list(session.execute(consulta).scalars().all())


def registrar_tienda(
    session: Session,
    url_base: str,
    nombre: Optional[str] = None,
    activa: bool = True,
) -> Tienda:
    """Da de alta una tienda, o actualiza su estado si ya estaba.

    Ojo: dar de alta la URL no alcanza para que el pipeline sepa consultarla.
    El motor se elige por dominio en `ExtractorFactory`, así que una tienda con
    una tecnología nueva necesita además su extractor.
    """
    url = normalizar_url(url_base)
    tienda = session.execute(
        select(Tienda).where(Tienda.url_base == url)
    ).scalar_one_or_none()

    if tienda is None:
        tienda = Tienda(nombre=nombre or nombre_desde_url(url), url_base=url, activa=activa)
        session.add(tienda)
        logger.info(f"Tienda registrada: {tienda.nombre} ({url}).")
    else:
        tienda.activa = activa

    session.commit()
    return tienda


def cambiar_url_tienda(session: Session, url_actual: str, url_nueva: str) -> Tienda:
    """Apunta una tienda a su dirección nueva, conservando su fila.

    Para cuando una tienda se muda de dominio (reino-eldrazi.cl pasó a
    `www.reino-eldrazi.cl` el 2026-11-14). Se edita la fila y no se crea otra
    porque la tienda es la misma: sus precios históricos, su comisión, sus
    entregas y su cobertura cuelgan de su `id`, y una fila nueva empezaría sin
    nada de eso. El nombre no cambia: `dim_tiendas.nombre` es el que identifica a
    la tienda en el tablero y no lleva `www.`.

    Si además cambió de plataforma, la URL nueva necesita su extractor en
    `ExtractorFactory`; esta función no lo verifica.
    """
    actual, nueva = normalizar_url(url_actual), normalizar_url(url_nueva)
    tienda = session.execute(select(Tienda).where(Tienda.url_base == actual)).scalar_one_or_none()
    if tienda is None:
        raise ValueError(f"'{url_actual}' no está en `dim_tiendas`.")
    ocupada = session.execute(select(Tienda).where(Tienda.url_base == nueva)).scalar_one_or_none()
    if ocupada is not None and ocupada.id != tienda.id:
        raise ValueError(f"'{url_nueva}' ya es la URL de otra tienda ({ocupada.nombre}).")
    if nombre_desde_url(nueva) != nombre_desde_url(actual):
        logger.warning(
            f"{tienda.nombre}: el dominio nuevo ({nombre_desde_url(nueva)}) no es el mismo; "
            f"el nombre de la tienda se conserva."
        )

    tienda.url_base = nueva
    session.commit()
    logger.info(f"Tienda {tienda.nombre}: URL {actual} -> {nueva}.")
    return tienda


def aplicar_cambios_activa_tiendas(
    session: Session,
    cambios: Dict[Any, Dict[str, Any]],
    filas: List[Dict[str, Any]],
) -> Tuple[List[str], List[str]]:
    """Aplica los toggles de `activa` hechos sobre la grilla de tiendas.

    Mismo contrato que `src.db.wishlist.aplicar_cambios_activa`: `cambios` llega
    como `{posición de la fila: {columna: valor}}` y las posiciones se resuelven
    contra `filas`, que debe ser la lista dibujada, en ese mismo orden.
    """
    activadas: List[str] = []
    desactivadas: List[str] = []

    for posicion, campos in cambios.items():
        if "activa" not in campos:
            continue

        fila = filas[int(posicion)]
        tienda = session.get(Tienda, fila["id"])
        if tienda is None:
            logger.warning(f"La tienda id={fila['id']} ya no existe; se omite el cambio.")
            continue

        tienda.activa = bool(campos["activa"])
        (activadas if tienda.activa else desactivadas).append(tienda.nombre)

    session.commit()
    return activadas, desactivadas


# Condiciones comerciales editables desde el dashboard, con su validación.
# El rango no es cosmético: una comisión de 500 no falla sola, se propaga
# callada al `Precio_Total_CLP` y corrompe el ranking de oportunidades de todas
# las cartas de esa tienda.
#
# Los costos de entrega ya no están acá: son filas de `dim_tienda_entrega` y se
# editan con `src/db/entregas.py`. La comisión se queda porque se aplica sobre
# el precio y no depende de cómo llegue la carta.
CONDICIONES_EDITABLES: Dict[str, Any] = {
    "comision_pct": {"tipo": float, "min": 0.0, "max": 100.0, "obligatorio": True},
    # Promoción puntual de la tienda (código promocional). Cero = sin promoción.
    "descuento_pct": {"tipo": float, "min": 0.0, "max": 100.0, "obligatorio": True},
    "descuento_nota": {"tipo": str},
}


def _normalizar_condicion(columna: str, valor: Any) -> Any:
    """Valida y convierte un valor editado. Levanta `ValueError` si no sirve."""
    regla = CONDICIONES_EDITABLES[columna]

    if regla["tipo"] is bool:
        return bool(valor)

    if regla["tipo"] is str:
        texto = str(valor).strip() if valor is not None else ""
        return texto or None

    # Numéricos: vacío significa "sin dato". En las columnas obligatorias eso
    # es cero (no cobra), en las opcionales es NULL (no existe el beneficio).
    if valor is None or (isinstance(valor, str) and not valor.strip()):
        return 0.0 if regla["obligatorio"] else None

    numero = float(valor)
    if numero != numero:  # NaN, que es lo que manda el editor al borrar la celda
        return 0.0 if regla["obligatorio"] else None

    if numero < regla["min"]:
        raise ValueError(f"{columna} no puede ser menor que {regla['min']:g} (llegó {numero:g})")
    if "max" in regla and numero > regla["max"]:
        raise ValueError(f"{columna} no puede superar {regla['max']:g} (llegó {numero:g})")

    return numero


def aplicar_cambios_condiciones_tiendas(
    session: Session,
    cambios: Dict[Any, Dict[str, Any]],
    filas: List[Dict[str, Any]],
) -> Tuple[List[str], List[str]]:
    """Persiste las condiciones comerciales editadas en la grilla de tiendas.

    Mismo contrato que `aplicar_cambios_activa_tiendas`, con el que se comparte
    el `cambios` de una misma edición: cada función se queda con las columnas
    que le tocan e ignora el resto.

    Devuelve `(descripciones aplicadas, errores)`. Un valor fuera de rango no
    tumba el resto de la edición: se descarta esa columna y se informa, porque
    la grilla manda varias celdas juntas y perder las buenas por una mala sería
    peor que el error.
    """
    aplicados: List[str] = []
    errores: List[str] = []

    for posicion, campos in cambios.items():
        editadas = {c: v for c, v in campos.items() if c in CONDICIONES_EDITABLES}
        if not editadas:
            continue

        fila = filas[int(posicion)]
        tienda = session.get(Tienda, fila["id"])
        if tienda is None:
            logger.warning(f"La tienda id={fila['id']} ya no existe; se omite el cambio.")
            continue

        for columna, valor in editadas.items():
            try:
                normalizado = _normalizar_condicion(columna, valor)
            except (TypeError, ValueError) as e:
                errores.append(f"{tienda.nombre}: {e}")
                logger.warning(f"Condición rechazada en {tienda.nombre}: {e}")
                continue

            setattr(tienda, columna, normalizado)
            aplicados.append(f"{tienda.nombre} · {columna} = {normalizado}")

    session.commit()

    if aplicados:
        logger.info(f"Condiciones comerciales actualizadas: {len(aplicados)} campo(s).")

    return aplicados, errores


def resolver_seleccion(session: Session, urls: List[str]) -> List[str]:
    """Valida una selección puntual de tiendas contra `dim_tiendas`.

    La usa la corrida con `--tienda`: permite recorrer un subconjunto sin tocar
    el flag `activa`, pero solo sobre tiendas que existen en la tabla, para que
    un dominio mal tipeado falle acá y no después de diez minutos de corrida.
    """
    conocidas = {normalizar_url(t.url_base): t for t in listar_tiendas(session)}

    seleccion: List[str] = []
    for url in urls:
        canonica = normalizar_url(url)
        if canonica not in conocidas:
            raise SinTiendasActivas(
                f"'{url}' no está en `dim_tiendas`. Tiendas conocidas: "
                + ", ".join(sorted(conocidas)) + "."
            )
        seleccion.append(canonica)

    if not seleccion:
        raise SinTiendasActivas("La selección de tiendas quedó vacía.")

    return seleccion
