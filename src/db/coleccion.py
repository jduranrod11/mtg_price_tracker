"""Escrituras y consultas de la colección con copias (`dim_copia`, F2 de `coleccion-mazos.md`).

Una lista importada (dueño, origen, lista) se reemplaza entera: ManaBox exporta una
foto, no un cambio, así que volver a importar la misma lista deja exactamente lo que
trae el archivo (lo que se vendió o se cambió de carpeta desaparece solo).
"""
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from src.db.models import Copia, Mazo
from src.utils.logger import get_logger
from src.db.nombres import guardado, guardados

logger = get_logger(__name__)

# La lista de un mazo armado se llama como el mazo (F3, `armar_mazo` en `src/coleccion.py`).
ORIGEN_MAZO = "mazo"

# Lo que distingue a una copia de otra dentro de una lista (`uq_copia` sin el dueño,
# el origen y la lista, que son fijos al importar).
CAMPOS_CLAVE = ("scryfall_id", "acabado", "idioma", "estado", "proxy", "firmada", "alterada", "mal_impresa")


def _clave(fila: dict) -> Tuple:
    return tuple(fila[c] for c in CAMPOS_CLAVE)


def copias_de_lista(session: Session, dueno: str, origen: str, lista: str) -> List[Copia]:
    return list(session.scalars(
        select(Copia).where(Copia.dueno == dueno, Copia.origen == origen, Copia.lista == lista)
    ))


def reemplazar_lista(session: Session, dueno: str, origen: str, lista: str, filas: Iterable[dict]) -> Dict[str, int]:
    """Deja la lista con exactamente estas copias. Devuelve qué cambió, en copias.

    No hace commit: lo hace quien llama, para que la importación y lo que se calcule
    alrededor (lo que deja de buscarse) vayan juntos.
    """
    filas = list(filas)
    nombres = guardados(session, (f.get("carta_nombre") for f in filas))  # «la tiene» compara por nombre
    filas = [{**f, "carta_nombre": nombres.get(f.get("carta_nombre"), f.get("carta_nombre"))} for f in filas]
    antes = Counter({_clave({c: getattr(f, c) for c in CAMPOS_CLAVE}): f.cantidad
                     for f in copias_de_lista(session, dueno, origen, lista)})
    ahora = Counter({_clave(f): f["cantidad"] for f in filas})
    session.execute(delete(Copia).where(Copia.dueno == dueno, Copia.origen == origen, Copia.lista == lista))
    session.add_all(Copia(dueno=dueno, origen=origen, lista=lista, **f) for f in filas)
    session.flush()
    return {
        "copias": sum(ahora.values()),
        "filas": len(filas),
        "nuevas": sum((ahora - antes).values()),
        "quitadas": sum((antes - ahora).values()),
    }


def _utc(valor: Any) -> Any:
    """SQLite devuelve las marcas sin zona aunque se guarden en UTC: se la devuelve."""
    if isinstance(valor, datetime) and valor.tzinfo is None:
        return valor.replace(tzinfo=timezone.utc)
    return valor


def copias_de(session: Session, dueno: str) -> List[dict]:
    """Las copias de una persona, como diccionarios, ordenadas por carta."""
    columnas = [c.key for c in Copia.__table__.columns]
    filas = session.scalars(select(Copia).where(Copia.dueno == dueno).order_by(Copia.carta_nombre, Copia.set_code))
    return [{c: _utc(getattr(f, c)) for c in columnas} for f in filas]


def listas_de(session: Session, dueno: str) -> List[Dict]:
    """Las listas importadas de una persona: origen, nombre, copias y cuándo se importó."""
    filas = session.execute(
        select(Copia.origen, Copia.lista, func.sum(Copia.cantidad), func.max(Copia.importada_utc))
        .where(Copia.dueno == dueno).group_by(Copia.origen, Copia.lista).order_by(Copia.lista)
    ).all()
    return [{"origen": o, "lista": l, "copias": int(c or 0), "importada": _utc(i)} for o, l, c, i in filas]


def borrar_lista(session: Session, dueno: str, origen: str, lista: str) -> int:
    """Saca de la colección una lista importada entera. Devuelve cuántas filas borró.

    Para corregir una importación equivocada (otro dueño, otro archivo). Hace commit:
    es una escritura puntual de la app (Reglas #6).
    """
    resultado = session.execute(
        delete(Copia).where(Copia.dueno == dueno, Copia.origen == origen, Copia.lista == lista)
    )
    if origen == ORIGEN_MAZO:
        # Sin sus copias, el mazo ya no está armado: si no, diría "armado" con la colección vacía.
        session.execute(update(Mazo).where(Mazo.nombre == lista, Mazo.dueno == dueno).values(armado_utc=None))
    session.commit()
    return resultado.rowcount


def mover_lista(session: Session, origen: str, dueno: str, lista: str, dueno_nuevo: str, lista_nueva: str) -> int:
    """Pasa una lista a otro dueño o a otro nombre. Devuelve cuántas filas movió.

    Para un mazo armado que cambia de dueño o de nombre: si no, sus copias quedaban
    descolgadas (desarmarlo no las encontraba y seguían apagando la wishlist de la otra
    persona). Lo que hubiera con el nombre de destino es un resto viejo y se reemplaza.
    No hace commit: va con el cambio del mazo.
    """
    if (dueno, lista) == (dueno_nuevo, lista_nueva):
        return 0
    session.execute(delete(Copia).where(Copia.dueno == dueno_nuevo, Copia.origen == origen, Copia.lista == lista_nueva))
    resultado = session.execute(
        update(Copia).where(Copia.dueno == dueno, Copia.origen == origen, Copia.lista == lista)
        .values(dueno=dueno_nuevo, lista=lista_nueva)
    )
    return resultado.rowcount


def fisicas(copias: List[dict]) -> List[dict]:
    """Las copias como cartas físicas: **los mazos armados comparten por impresión**.

    El usuario mueve una misma carta de un mazo a otro (decisión del 2026-11-15): la misma
    impresión, acabado, idioma y estado en dos mazos armados es **una** copia física, y
    cuenta la mayor cantidad que pida un mazo. Impresiones distintas son copias distintas
    (Sol Ring en 7 mazos con 6 impresiones son 6); si en realidad es la misma carta, se
    corrige la impresión en el mazo y pasa a contar una vez. Lo que no viene de un mazo
    (ManaBox, sueltas) se suma aparte: son cartas fuera de los mazos.

    Cada fila trae `mazos`: los mazos armados que usan esa copia (vacío si no es de un mazo).
    """
    resultado = [{**c, "mazos": []} for c in copias if c["origen"] != ORIGEN_MAZO]
    grupos: Dict[Tuple, dict] = {}
    for copia in copias:
        if copia["origen"] != ORIGEN_MAZO:
            continue
        clave = (copia["dueno"], *_clave(copia))
        grupo = grupos.get(clave)
        if grupo is None:
            grupos[clave] = {**copia, "mazos": [copia["lista"]]}
        else:
            grupo["cantidad"] = max(grupo["cantidad"], copia["cantidad"])
            grupo["mazos"].append(copia["lista"])
    for grupo in grupos.values():
        grupo["mazos"].sort()
        grupo["lista"] = grupo["mazos"][0] if len(grupo["mazos"]) == 1 else None
    resultado.extend(grupos.values())
    return sorted(resultado, key=lambda c: (c["carta_nombre"], c["set_code"], c["origen"]))


def resumen_por_dueno(session: Session) -> Dict[str, Dict[str, int]]:
    """`{dueño: {copias, cartas distintas, listas}}`, en copias físicas (`fisicas`) y sin
    contar los proxies como copias."""
    columnas = [c.key for c in Copia.__table__.columns]
    todas = [{c: getattr(f, c) for c in columnas} for f in session.scalars(select(Copia))]
    resumen: Dict[str, Dict[str, int]] = {}
    for dueno in sorted({c["dueno"] for c in todas}):
        suyas = [c for c in todas if c["dueno"] == dueno]
        resumen[dueno] = {
            "copias": sum(c["cantidad"] for c in fisicas(suyas) if not c["proxy"]),
            "cartas": len({c["carta_nombre"] for c in suyas}),
            "listas": len({(c["origen"], c["lista"]) for c in suyas}),
        }
    return resumen


def mover_copia(session: Session, dueno: str, origen: str, lista: str, antes: dict, despues: dict, cantidad: int) -> bool:
    """Pasa `cantidad` copias de una impresión a otra dentro de una lista (una entrada de un
    mazo armado que se corrigió). `antes` es la clave exacta de la copia (`CAMPOS_CLAVE`,
    con la impresión resuelta igual que al armar); `despues`, la copia nueva completa.

    Si esa copia no está, o tiene menos de `cantidad` (el mazo se reimportó después de
    armarlo: las copias son una foto), **no toca nada** y devuelve False: restarle a otra
    copia o sumar la nueva duplicaba la colección (lo encontró `revisor-reglas`). Se arregla
    actualizando las copias del mazo. No hace commit: va con la edición de la entrada.
    """
    vieja = session.scalars(select(Copia).filter_by(
        dueno=dueno, origen=origen, lista=lista, **{c: antes[c] for c in CAMPOS_CLAVE})).first()
    if vieja is None or vieja.cantidad < cantidad:
        logger.warning(f"Lista '{lista}' de {dueno}: su copia de '{despues['carta_nombre']}' no calza con el mazo; "
                       "la colección no cambia hasta actualizar las copias.")
        return False
    vieja.cantidad -= cantidad
    if vieja.cantidad <= 0:
        session.delete(vieja)
    session.flush()
    if despues.get("carta_nombre"):
        despues = {**despues, "carta_nombre": guardado(session, despues["carta_nombre"])}
    clave = {c: despues[c] for c in CAMPOS_CLAVE}
    nueva = session.scalars(select(Copia).filter_by(dueno=dueno, origen=origen, lista=lista, **clave)).first()
    if nueva is None:
        session.add(Copia(dueno=dueno, origen=origen, lista=lista, **{**despues, "cantidad": cantidad}))
    else:
        nueva.cantidad += cantidad
    session.flush()
    return True


def quitar_copia_suelta(session: Session, copia_id: int, cantidad: int = 1) -> int:
    """Saca `cantidad` de una carta suelta (la lista «Sueltas»). Devuelve cuántas quedaron.

    Solo las sueltas: una copia de ManaBox se corrige volviendo a importar su lista, y una
    de un mazo armado, editando el mazo. Hace commit (Reglas #6).
    """
    copia = session.get(Copia, copia_id)
    if copia is None or copia.origen != ORIGEN_MANUAL:
        raise ValueError("Solo se puede sacar una carta suelta: las de un mazo se editan en el mazo.")
    copia.cantidad -= cantidad
    quedan = max(copia.cantidad, 0)
    if quedan == 0:
        session.delete(copia)
    session.commit()
    logger.info(f"Carta suelta: sale {cantidad} de {copia.carta_nombre} de {copia.dueno}; quedan {quedan}.")
    return quedan


ORIGEN_MANUAL = "manual"
LISTA_SUELTAS = "Sueltas"
# Lo comprado con "La compré" (`compras.md`): una lista manual más, que suma como «Sueltas» y
# se puede sacar igual desde *Colección*.
LISTA_COMPRAS = "Compras"


def agregar_copia(session: Session, dueno: str, copia: dict, lista: str = LISTA_SUELTAS,
                  commit: bool = True) -> int:
    """Suma una carta a una lista manual de una persona («Sueltas», o «Compras»). Devuelve la
    cantidad que quedó.

    A diferencia de una lista importada, esta no se reemplaza: cada carta que se agrega
    se suma a la misma copia si ya estaba (misma impresión, acabado, idioma y estado).
    Hace commit (Reglas #6), salvo `commit=False`: registrar una compra la suma junto con su fila.
    """
    if copia.get("carta_nombre"):
        copia = {**copia, "carta_nombre": guardado(session, copia["carta_nombre"])}
    clave = {c: copia[c] for c in CAMPOS_CLAVE}
    fila = session.scalars(select(Copia).filter_by(dueno=dueno, origen=ORIGEN_MANUAL, lista=lista, **clave)).first()
    if fila is None:
        fila = Copia(dueno=dueno, origen=ORIGEN_MANUAL, lista=lista, **copia)
        session.add(fila)
    else:
        fila.cantidad += copia["cantidad"]
    if commit:
        session.commit()
    else:
        session.flush()
    logger.info(f"{lista}: {copia['carta_nombre']} ({copia['set_code']} #{copia['numero']}, {copia['acabado']}) "
                f"x{copia['cantidad']} para {dueno}; quedan {fila.cantidad}.")
    return fila.cantidad


def restar_copia(session: Session, dueno: str, lista: str, clave: dict, cantidad: int) -> int:
    """Saca hasta `cantidad` de esa copia de una lista manual, sin commit. Devuelve cuántas
    sacó: 0 si ya no estaba (se sacó a mano desde *Colección*), y no es un error."""
    fila = session.scalars(select(Copia).filter_by(dueno=dueno, origen=ORIGEN_MANUAL, lista=lista, **clave)).first()
    if fila is None:
        return 0
    sacadas = min(cantidad, fila.cantidad)
    fila.cantidad -= sacadas
    if fila.cantidad <= 0:
        session.delete(fila)
    session.flush()
    return sacadas


def mazos_por_impresion(session: Session, dueno: str) -> Dict[Tuple[str, str, str], List[str]]:
    """`{(carta, scryfall_id, acabado): [mazos armados que usan esa copia]}`: lo que se
    comparte de verdad (`fisicas`). Por nombre solo sería la misma carta, quizá otra copia."""
    resultado: Dict[Tuple[str, str, str], List[str]] = {}
    for nombre, scryfall_id, acabado, lista in session.execute(
        select(Copia.carta_nombre, Copia.scryfall_id, Copia.acabado, Copia.lista)
        .where(Copia.dueno == dueno, Copia.origen == ORIGEN_MAZO).distinct().order_by(Copia.lista)
    ):
        resultado.setdefault((nombre, scryfall_id, acabado), []).append(lista)
    return resultado

