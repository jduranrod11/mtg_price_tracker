import re
import html # <-- IMPORTANTE: Agregamos esta librería nativa
import unicodedata

# Idiomas que las tiendas declaran y el pipeline no acepta (solo EN y ES): basta
# con reconocerlos para que la carga los descarte. Las formas en español son las
# que escriben cardnexus ("Italiano") y cartasmagicsur al armar su título.
# "Phyrexian" queda fuera a propósito: es parte del nombre de muchas cartas.
_OTROS_IDIOMAS = [
    ("IT", re.compile(r"\b(ITALIAN|ITALIANO)\b")),
    ("PT", re.compile(r"\b(PORTUGUESE|PORTUGU[EÉ]S)\b")),
    ("DE", re.compile(r"\b(GERMAN|DEUTSCH|ALEM[AÁ]N)\b")),
    ("FR", re.compile(r"\b(FRENCH|FRAN[CÇ]AIS|FRANC[EÉ]S)\b")),
    ("RU", re.compile(r"\b(RUSSIAN|RUSO)\b")),
    ("KO", re.compile(r"\b(KOREAN|COREANO)\b")),
]

def parsear_atributos_carta(titulo_tienda: str) -> dict:
    # Decodificar entidades HTML (Convierte '&#8211;' en '-')
    titulo_limpio = html.unescape(titulo_tienda)
    titulo_upper = titulo_limpio.upper()
    
    # 1. Extraer Edición
    match_edicion = re.search(r'\[(.*?)\]', titulo_limpio)
    edicion = match_edicion.group(1).strip() if match_edicion else ""
    
    # 2. Extraer Idioma
    idioma = "EN"
    if "ESPAÑOL" in titulo_upper or "SPANISH" in titulo_upper or "/ ES " in titulo_upper:
        idioma = "ES"
    elif "JAPANESE" in titulo_upper or "JAPON" in titulo_upper or "/ JP " in titulo_upper:
        idioma = "JP"
    # Palabra que EMPIEZA con "CHIN" (Chinese, Chino), no la subcadena: "CHIN" a
    # secas calzaba con "Machine" y un `[March of the Machine]` en inglés quedaba
    # como CN, que la carga descarta en silencio.
    elif re.search(r"\bCHIN", titulo_upper) or "/ CN " in titulo_upper:
        idioma = "CN"
    else:
        # Sin esto caían al idioma por defecto y pasaban el filtro de la carga
        # como inglesas: cardnexus publica `Demonic Tutor [Revised Edition] -
        # Italiano NM` y Game of Magic `Sol Ring [FINAL FANTASY Commander] - NM
        # Italian`. Palabra entera y no subcadena, por lo de "Machine" arriba.
        for codigo, patron in _OTROS_IDIOMAS:
            if patron.search(titulo_upper):
                idioma = codigo
                break

    # 3. Identificar Acabado (El orden importa: Primero descartar 'No Foil')
    acabado = "Normal"
    if "NO FOIL" in titulo_upper or "NON FOIL" in titulo_upper or "NON-FOIL" in titulo_upper:
        acabado = "Normal"
    elif "FOIL" in titulo_upper:
        acabado = "Foil"

    # 4. Identificar Estado (Condition)
    estado = "NM" # Default si no se especifica
    if re.search(r'\b(LP|LIGHTLY PLAYED|SLIGHTLY PLAYED|SP)\b', titulo_upper):
        estado = "LP"
    elif re.search(r'\b(MP|MODERATELY PLAYED|PLAYED)\b', titulo_upper):
        estado = "MP"
    elif re.search(r'\b(HP|HEAVILY PLAYED)\b', titulo_upper):
        estado = "HP"
    elif re.search(r'\b(DM|DAMAGED)\b', titulo_upper):
        estado = "DM"
    elif re.search(r'\b(NM|NEAR MINT|MINT|M)\b', titulo_upper):
        estado = "NM"
        
    # 5. Identificar Variantes Especiales
    variantes = []
    if "SHOWCASE" in titulo_upper: variantes.append("Showcase")
    if "TIMESHIFTED" in titulo_upper: variantes.append("Timeshifted")
    if "PROMO" in titulo_upper: variantes.append("Promo")
    if "RETRO" in titulo_upper: variantes.append("Retro")
    if "BORDERLESS" in titulo_upper: variantes.append("Borderless")
    if "EXTENDED ART" in titulo_upper: variantes.append("Extended Art")
    
    # --- NUEVO: Extraer Número de Coleccionista ---
    # Ahora que el HTML está decodificado, el regex encontrará el número real
    match_numero = re.search(r'#\s*\d+', titulo_upper)
    if match_numero:
        variantes.append(match_numero.group(0))
    
    return {
        "edicion": edicion,
        "idioma": idioma,
        "acabado": acabado,
        "estado": estado,
        "variantes": ", ".join(variantes) if variantes else "Normal"
    }

# Palabras que las tiendas agregan al nombre de un set de tokens y que no
# forman parte de su identidad: Scryfall lo llama "Ixalan Tokens", Card Kingdom
# "Ixalan" y las dos cosas son el mismo set a estos efectos.
_RUIDO_EDICION = re.compile(r"\b(tokens?|emblems?)\b")
_NO_ALFANUMERICO = re.compile(r"[^a-z0-9]+")


def normalizar_edicion(texto, estricta: bool = False) -> str:
    """Forma canónica de una edición, para comparar entre tiendas.

    Cada tienda escribe la misma impresión distinto: `TXLN` (marketplace,
    catlotus, magic4ever), "Ixalan Tokens" (oasisgames), "Ixalan" (Card
    Kingdom). Se baja todo a minúsculas sin acentos, se saca la palabra
    "tokens" y se quitan los separadores, así los tres primeros quedan
    comparables contra los alias que declara Scryfall.

    No intenta resolver el problema general de `dim_edicion` conformada: acá
    solo se comparan candidatos contra una lista corta y conocida de alias de
    un token, no dos catálogos enteros.

    `estricta` conserva la palabra "tokens": "Bloomburrow Tokens" y "Bloomburrow"
    dejan de ser iguales. Hace falta para un token que se llama igual que una
    carta, donde "Bloomburrow" puede ser la carta (ver `alias_locales_por_token`).
    """
    if texto is None:
        return ""
    plano = unicodedata.normalize("NFKD", str(texto))
    plano = "".join(c for c in plano if not unicodedata.combining(c)).lower()
    if not estricta:
        plano = _RUIDO_EDICION.sub(" ", plano)
    return _NO_ALFANUMERICO.sub("", plano)
