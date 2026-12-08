"""La vista previa de un mazo compartido al pegar su enlace en WhatsApp o Telegram (2026-12-08).

Esos servicios piden la página **sin sesión**, así que lo único que ven son las etiquetas Open
Graph del HTML. Decisión del usuario: solo el **nombre del mazo y la imagen de su comandante**,
y solo de un mazo **público**; uno privado (o que no existe) recibe el index de siempre, sin nada
que delate que existe. La imagen es la del CDN de Scryfall (`art_crop`, apaisada como la piden
las vistas previas), que se abre sin login: no pasa por `/api/imagen`, que lo pide.
"""
import html
import re
from typing import Optional

from sqlalchemy.orm import Session

from src.api.rutas.imagenes import _id_del_catalogo, url_del_cdn
from src.db.mazos import entradas_de
from src.db.models import Mazo

RUTA_MAZO = re.compile(r"^mazos/(\d+)/?$")
SECCION_COMANDANTE = "comandante"


def meta_de_mazo(sesion: Session, mazo_id: int) -> Optional[str]:
    """Las etiquetas de la vista previa del mazo, o None si no es público (o no existe)."""
    mazo = sesion.get(Mazo, mazo_id)
    if mazo is None or not mazo.publico:
        return None
    comandantes = [e for e in entradas_de(sesion, mazo_id) if e.seccion == SECCION_COMANDANTE]
    nombres = [e.carta_nombre for e in comandantes]
    descripcion = f"Mazo de Commander con {' y '.join(nombres)}" if nombres else "Mazo de Commander"
    etiquetas = {
        "og:type": "website", "og:site_name": "MTG Tracker", "og:title": mazo.nombre, "og:description": descripcion,
        "twitter:title": mazo.nombre, "twitter:description": descripcion,
    }
    imagen = None
    if comandantes:
        c = comandantes[0]
        sid = _id_del_catalogo(c.carta_nombre, c.set_code, c.scryfall_id, c.numero, c.idioma)
        imagen = url_del_cdn(sid, "art_crop") if sid else None
    if imagen:
        etiquetas.update({"og:image": imagen, "og:image:alt": nombres[0], "twitter:image": imagen})
    etiquetas["twitter:card"] = "summary_large_image" if imagen else "summary"
    lineas = [f'<meta {"name" if k.startswith("twitter:") else "property"}="{k}" content="{html.escape(v, quote=True)}" />'
              for k, v in etiquetas.items()]
    return "\n    ".join([f"<title>{html.escape(mazo.nombre)} · MTG Tracker</title>", *lineas])


def con_meta(index: str, meta: str) -> str:
    """El index con las etiquetas del mazo (y su título en vez del de la app)."""
    index = re.sub(r"<title>.*?</title>", "", index, count=1, flags=re.S)
    return index.replace("</head>", f"    {meta}\n  </head>", 1)
