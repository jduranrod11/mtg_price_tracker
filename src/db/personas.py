"""Las personas del sistema (`dim_persona`, 2026-11-21, `compras.md`).

La lista que ofrece la app ("quién soy", "¿quién la compró?") es la tabla **más** cualquier
dueño que exista en mazos o colecciones: un mazo importado con un dueño nuevo no puede quedar
fuera de la lista porque nadie creó su persona. Las columnas `dueno` de las otras tablas siguen
siendo texto con el nombre (ver el docstring de `Persona`).
"""
import re
from typing import List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.db.models import Persona
from src.db.wishlist import listar_duenos, validar_dueno
from src.utils.logger import get_logger

logger = get_logger(__name__)

_CORREO = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def listar_personas(session: Session) -> List[dict]:
    """`[{nombre, correo}]`: la tabla y los dueños que ya existen; Pepe y Mari primero."""
    from src.coleccion import DUENOS_COLECCION   # aquí: `src.coleccion` importa los helpers de `src/db/`

    filas = {p.nombre: p.correo for p in session.scalars(select(Persona))}
    for dueno in [*DUENOS_COLECCION, *listar_duenos(session)]:
        filas.setdefault(dueno, None)
    # Las personas con nombre (Pepe, Mari) primero y en su orden, como en *Colección*; después, el resto.
    fijas = list(DUENOS_COLECCION)
    orden = sorted(filas, key=lambda n: (fijas.index(n) if n in fijas else len(fijas), n.lower()))
    return [{"nombre": n, "correo": filas[n]} for n in orden]


def es_persona(session: Session, nombre: str) -> bool:
    """Lo mismo que buscarla en `listar_personas`, sin leer las tablas enteras: «ver como» lo
    pregunta en cada pedido."""
    from src.coleccion import DUENOS_COLECCION   # aquí, como en `listar_personas`
    from src.db.models import Coleccion, Copia, Mazo
    from src.db.wishlist import DUENO_POR_DEFECTO

    if nombre in DUENOS_COLECCION or nombre == DUENO_POR_DEFECTO:
        return True
    return any(session.execute(select(campo).where(campo == nombre).limit(1)).first()
               for campo in (Persona.nombre, Mazo.dueno, Coleccion.dueno, Copia.dueno))


def crear_persona(session: Session, nombre: str, correo: Optional[str] = None) -> Persona:
    """Agrega una persona (o le pone correo a una que ya existe). Hace commit (Reglas #6).

    El nombre se valida como un dueño (sin coma: separa dueños en la consulta de precios) y el
    correo, si viene, con una forma mínima: es la llave de su cuenta en la etapa en la nube.
    """
    if not (nombre or "").strip():
        # `validar_dueno` toma el vacío como el dueño por defecto: acá le cambiaría el correo a Pepe.
        raise ValueError("La persona necesita un nombre.")
    nombre = validar_dueno(nombre)
    correo = (correo or "").strip().lower() or None
    if correo and not _CORREO.match(correo):
        raise ValueError(f"'{correo}' no parece un correo.")
    if correo:
        otra = session.scalars(select(Persona).where(Persona.correo == correo, Persona.nombre != nombre)).first()
        if otra is not None:
            raise ValueError(f"Ese correo ya es de {otra.nombre}.")
    fila = session.scalars(select(Persona).where(Persona.nombre == nombre)).first()
    if fila is None:
        fila = Persona(nombre=nombre, correo=correo)
        session.add(fila)
    elif correo:
        fila.correo = correo
    session.commit()
    logger.info(f"Persona: {nombre}{f' ({correo})' if correo else ''}.")
    return fila


def persona_por_correo(session: Session, correo: Optional[str]) -> Optional[str]:
    """El nombre de la persona con ese correo (sin distinguir mayúsculas), o None: así entra una
    cuenta de Google a la app (`cuentas.md`). Solo entran los correos registrados."""
    if not correo:
        return None
    fila = session.scalars(select(Persona).where(Persona.correo == correo.strip().lower())).first()
    return fila.nombre if fila is not None else None


def quitar_correo(session: Session, nombre: str) -> bool:
    """Le quita el correo a una persona: deja de poder entrar en su próximo pedido (el middleware la
    busca en cada uno, `cuentas.md`). Sus datos no se tocan. Hace commit. Devuelve si tenía uno."""
    fila = session.scalars(select(Persona).where(Persona.nombre == nombre)).first()
    if fila is None or fila.correo is None:
        return False
    fila.correo = None
    session.commit()
    logger.info(f"Persona: {nombre} ya no puede entrar.")
    return True
