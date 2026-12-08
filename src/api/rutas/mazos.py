"""
Los mazos como objeto de juego: su lista completa, qué tiene el dueño, cuánto cuesta
completarlos y la marca de "armado" (F3 de `.claude/rules/coleccion-mazos.md`).

La lógica vive en `src/coleccion.py` (armar), `src/analytics/costo_mazo.py` (el costo) y
`src/db/` (lo que se lee y escribe); acá se compone. El vínculo de los mazos con la
wishlist sigue en *Ajustes* (`ajustes.py`) para el administrador; lo que el dueño hace con su
propio mazo (pausar su búsqueda, borrarlo, marcar "ya la tengo" carta por carta) está también acá,
para que un amigo no dependa de *Ajustes* (pedido del usuario, 2026-12-07; `cuentas.md`).
"""
from dataclasses import asdict
from typing import Annotated, Callable, Dict, List, Optional, Tuple, Set

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session
from pydantic import BaseModel, Field

from src import commander_salt, edhrec, edhtop16, spellbook
from src.analytics.consistencia import probabilidades
from src.analytics import analisis_mazo, constructor
from src.analytics import comandante as reglas_comandante
from src.analytics import armar_mazo as desde_cero
from src.analytics import arquetipos as arq
from src.analytics import senal_juego
from src.analytics.brackets import VERSIONES, VIGENTE
from src.analytics.costo_mazo import costo_de_completar
from src.analytics.valor_coleccion import cargar_indice
from src.api.acceso import exigir_propia, persona_de, recortar_importacion, usuario_de
from src.api.cache import CacheDatos
from src.api.dependencias import obtener_cache
from src.api.serializar import valor_json
from src.coleccion import SECCIONES_ARMADAS, armar_mazo, corregir_entrada, desarmar_mazo
from src.db import coleccion as db_coleccion
from src.db import catalogo as db_catalogo
from src.db import mazos as db_mazos
from src.db import propuestas as db_propuestas
from src.db.models import Mazo, PropuestaMazo
from src.db.modelos_catalogo import CartaOracle
from src.db.wishlist import (DUENO_POR_DEFECTO, borrar_mazo, cambiar_mazo_activo, marcar_en_coleccion, marcas_de,
                             quien_la_tiene)
from src.nombres import frente, nombre_oficial
from src.mazos import (
    COMANDANTE,
    MAINBOARD,
    SECCIONES_POR_DEFECTO,
    CartaImportada,
    MazoEnConflicto,
    MazoNoDisponible,
    descargar_mazo,
    es_tierra_basica,
    aplicar_cambio,
    MazoImportado,
    cambiar_comandantes,
    copiar_mazo,
    importar_a_wishlist,
    poner_comandantes,
)

router = APIRouter(prefix="/api/mazos", tags=["mazos"])

_ORDEN_COLORES = "WUBRG"


def _identidad(nombres: List[str]) -> Optional[str]:
    """La identidad de color de los comandantes, según el catálogo.

    `None` es "no se sabe" (sin catálogo, o sin comandante): "" sería incoloro, y no lo es.
    """
    sesion = db_catalogo.sesion_si_hay_catalogo() if nombres else None
    if sesion is None:
        return None
    try:
        colores = set()
        for nombre in nombres:
            carta = db_catalogo.carta_por_nombre(sesion, nombre)
            colores |= set(carta.identidad_color if carta is not None else "")
        return "".join(c for c in _ORDEN_COLORES if c in colores)
    finally:
        sesion.close()


def _resumen(mazo: Mazo, entradas: list, tiene: set, mirada: Optional[str] = None) -> Dict:
    """`mirada`: con la colección de quién se cuenta lo que falta. Por defecto la del dueño; en un
    mazo público ajeno, la de quien lo mira (Fase 4: «¿cuánto me cuesta armarlo?», y sin mostrar la
    colección del dueño)."""
    quien = mirada or mazo.dueno
    jugadas = [e for e in entradas if e.seccion in SECCIONES_ARMADAS]
    sin_basicas = [e for e in jugadas if not es_tierra_basica(e.carta_nombre)]
    faltan = [e for e in sin_basicas if (quien, e.carta_nombre) not in tiene]
    comandantes = [e.carta_nombre for e in jugadas if e.seccion == "comandante"]
    primero = next((e for e in jugadas if e.seccion == "comandante"), None)
    return {
        "id": mazo.id,
        "nombre": mazo.nombre,
        "dueno": mazo.dueno,
        "activo": bool(mazo.activo) if quien == mazo.dueno else True,
        "publico": bool(mazo.publico),
        # La fuente es del dueño (su enlace de Moxfield puede ser privado): a otro no se le muestra.
        "fuente_url": mazo.fuente_url if quien == mazo.dueno else None,
        "armado": mazo.armado_utc if quien == mazo.dueno else None,
        "comandantes": comandantes,
        # La impresión exacta del primer comandante, para su imagen (la SLD en phyrexiano, no otra).
        "imagen_comandante": None if primero is None else {
            "id": primero.scryfall_id, "edicion": primero.set_code, "numero": primero.numero, "idioma": primero.idioma},
        "cartas": sum(e.cantidad for e in jugadas),
        "distintas": len(sin_basicas),
        "faltan": len(faltan),
        # Un mazo de antes de la F3 no tiene su lista completa hasta volver a importarlo.
        "sin_lista": not entradas,
        # El comandante se eligió a mano (2026-12-07): se puede volver al de la fuente.
        "comandante_elegido": bool(mazo.comandantes_elegidos),
    }


def _mazo_propio(mazo_id: int, request: Request, cache: CacheDatos = Depends(obtener_cache)) -> None:
    """Un amigo solo abre y cambia sus mazos (`cuentas.md`); el administrador, todos."""
    usuario = usuario_de(request)
    if usuario.admin:
        return
    with cache.sesiones() as sesion:
        mazo = sesion.get(Mazo, mazo_id)
        dueno = mazo.dueno if mazo is not None else None
    if mazo is not None:
        exigir_propia(usuario, dueno)


def _espectador(request: Request, mazo: Mazo) -> Optional[str]:
    """La persona que mira un mazo público que no es suyo (Fase 4), o None si es su dueño o el
    administrador: ellos lo ven y lo cambian como siempre."""
    usuario = usuario_de(request)
    if usuario.admin or usuario.persona == mazo.dueno:
        return None
    return usuario.persona


def _mazo_visible(mazo_id: int, request: Request, cache: CacheDatos = Depends(obtener_cache)) -> None:
    """Abrir un mazo: el propio, cualquiera el administrador, y uno público cualquiera que entró a
    la app (Fase 4). Cambiarlo sigue pidiendo `_mazo_propio`."""
    usuario = usuario_de(request)
    if usuario.admin:
        return
    with cache.sesiones() as sesion:
        mazo = sesion.get(Mazo, mazo_id)
        dueno, publico = (mazo.dueno, bool(mazo.publico)) if mazo is not None else (None, False)
    if mazo is not None and not publico:
        exigir_propia(usuario, dueno)


@router.get("/publicos")
def listar_publicos(request: Request, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """Los mazos que compartieron los demás (Fase 4). Lo que falta se cuenta con la colección de
    quien mira. Los propios no van: ya están en «Mis mazos»."""
    usuario = usuario_de(request)
    with cache.sesiones() as sesion:
        tiene = quien_la_tiene(sesion)
        # Lo que falta, con el mismo criterio que el detalle (`_espectador`): un amigo, con su
        # colección; el administrador, con la del dueño (al abrirlo lo ve y lo cambia como suyo).
        mazos = [_resumen(m, db_mazos.entradas_de(sesion, m.id), tiene, _espectador(request, m))
                 for m in db_mazos.publicos(sesion)
                 if m.dueno != usuario.persona]
    for m in mazos:
        m["identidad"] = _identidad(m["comandantes"])
    return valor_json({"mazos": [m for m in mazos if not m["sin_lista"]]})


@router.get("")
def listar(request: Request, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    persona = persona_de(usuario_de(request), None)
    with cache.sesiones() as sesion:
        tiene = quien_la_tiene(sesion)
        consulta = sesion.query(Mazo).order_by(Mazo.dueno, Mazo.nombre)
        if persona is not None:   # un amigo ve solo sus mazos
            consulta = consulta.filter(Mazo.dueno == persona)
        mazos = [_resumen(m, db_mazos.entradas_de(sesion, m.id), tiene) for m in consulta]
        # Lo que le propusieron sus amigos y espera respuesta (2026-12-08): una insignia en la tarjeta.
        pendientes = db_propuestas.pendientes_por_mazo(sesion, [m["id"] for m in mazos])
    for m in mazos:
        m["identidad"] = _identidad(m["comandantes"])
        m["propuestas_pendientes"] = pendientes.get(m["id"], 0)
    return valor_json({"mazos": mazos})


@router.get("/comandantes")
def comandantes(q: str = "", companero: bool = False) -> dict:
    """Cartas que pueden ser comandante con ese texto (el buscador de *armar un mazo*). Con
    `companero`, también los Background (el segundo comandante de *cambiar el comandante*)."""
    sesion_catalogo = db_catalogo.sesion_si_hay_catalogo()
    if sesion_catalogo is None:
        return {"comandantes": []}
    try:
        return {"comandantes": db_catalogo.comandantes_que_calzan(sesion_catalogo, q, con_fondos=companero)}
    finally:
        sesion_catalogo.close()


def _senal_de_juego(comandantes: List[str], identidad: str, bracket: int, resumen_edhrec: Optional[dict],
                    tierras: Optional[set] = None) -> Optional[dict]:
    """La señal de juego del bracket objetivo (`senal_juego.py`): EDHREC de su bracket y, en el 5,
    EDHTop16. En el 5, si EDHREC casi no tiene mazos cEDH del comandante, su página optimizada
    (las tierras, que EDHTop16 no lista); si EDHTop16 no lo tiene, los comandantes de cEDH de sus
    colores."""
    if bracket not in senal_juego.PESO_JUEGO:
        return None
    pagina = resumen_edhrec
    if bracket == 5 and (not pagina or pagina.get("mazos", 0) < senal_juego.CONFIANZA):
        pagina = edhrec.consultar(comandantes, 4) or pagina
    staples = referencias = paginas = None
    if bracket == 5:
        staples = edhtop16.staples(comandantes)
        portada = edhtop16.comandantes_cedh() if staples is not None and not staples.get("cartas") else None
        if portada is not None:
            nombres = senal_juego.referencias_de_colores(portada, identidad, edhtop16.nombre_de(comandantes))
            referencias = [edhtop16.staples([n]) for n in nombres]
            # Las tierras (que EDHTop16 no lista) de sus páginas cEDH en EDHREC; solo al armar.
            paginas = [edhrec.consultar(n.split(" / "), 5) for n in nombres] if tierras else None
    return senal_juego.senal(bracket, " / ".join(comandantes), pagina, staples, referencias, paginas, tierras)


ARQUETIPOS_A_COMPARAR = 5   # al mejorar, entre cuántos de los más jugados se busca el del mazo


def _arquetipo(comandantes: List[str], pedido_arquetipo: Optional[str], cartas: List[CartaOracle],
               etiquetas: Dict[str, Set[str]], mazo: Optional[Set[str]] = None) -> dict:
    """El arquetipo con que armar o mejorar (`arquetipos.py`): {"lista", "elegido", "pagina",
    "promedio", "plantilla"}. El pedido si está en la lista del comandante (uno que no está daría una
    página que no existe), "ninguno" para no usar, o: al armar, el de más mazos; al mejorar (`mazo`,
    las cartas que ya tiene), el que más se parece a ese mazo entre los más jugados. Medido el
    2026-11-17: con el de más mazos, atraxa irl se mejoraba como "infect" sin serlo."""
    general = edhrec.consultar(comandantes, None)
    lista = (general or {}).get("arquetipos") or []
    slugs = {a["slug"] for a in lista}
    valido = pedido_arquetipo if pedido_arquetipo in slugs or pedido_arquetipo == "ninguno" else None
    elegido = None if valido == "ninguno" else (valido or (lista[0]["slug"] if lista else None))
    paginas: Dict[str, Optional[dict]] = {}
    if mazo and not valido and lista:
        candidatos = [a["slug"] for a in lista[:ARQUETIPOS_A_COMPARAR]]
        paginas = {slug: edhrec.consultar(comandantes, None, tema=slug) for slug in candidatos}
        elegido = arq.mas_parecido(candidatos, mazo, paginas) or elegido
    por_nombre = {c.nombre: c for c in cartas}
    # EDHREC puede nombrar una carta de dos caras por su primera cara.
    for c in cartas:
        if " // " in c.nombre:
            por_nombre.setdefault(c.nombre.split(" // ")[0], c)
    pagina = promedio = plantilla = None
    if elegido:
        pagina = paginas.get(elegido) or edhrec.consultar(comandantes, None, tema=elegido)
        promedio = edhrec.mazo_promedio(comandantes, tema=elegido)
    if promedio:
        fichas = [analisis_mazo.ficha(por_nombre[n].nombre, q, "mainboard", por_nombre[n],
                                      etiquetas.get(por_nombre[n].oracle_id, set()))
                  for n, q in promedio["cartas"] if n in por_nombre]
        basicas = sum(q for n, q in promedio["cartas"] if n not in por_nombre and es_tierra_basica(n))
        plantilla = arq.plantilla(fichas, arq.tribu_de(elegido, fichas))
        plantilla["tierras"] += basicas
    return {"lista": lista, "elegido": elegido, "pagina": pagina, "promedio": promedio, "plantilla": plantilla}


def _mezclar_senal(juego: Optional[dict], pagina: Optional[dict], bracket: int, comandante: str) -> Optional[dict]:
    """En los brackets 3-4, la señal de juego es la mayor por carta entre la del bracket y la de la
    página del comandante en su arquetipo. En el 5 manda EDHTop16."""
    if juego is None or not pagina or bracket not in (3, 4):
        return juego
    del_tema = senal_juego.senal(bracket, comandante, pagina, None) or {}
    valores = dict(juego.get("valores", {}))
    for n, v in (del_tema.get("valores") or {}).items():
        valores[n] = max(valores.get(n, 0.0), v)
    return {**juego, "valores": valores, "fuente": "; ".join(x for x in [juego.get("fuente"), del_tema.get("fuente")] if x)}


def _combos_de(comandantes: List[str], nombres: List[str]) -> Optional[List[analisis_mazo.Combo]]:
    """Los combos de Commander Spellbook entre esas cartas (las candidatas de un armado): ~5 s con
    ~300 cartas (medido el 2026-11-17). None si no respondió: se arma igual y se avisa."""
    resumen = spellbook.consultar([(c, 1) for c in comandantes], [(n, 1) for n in nombres])
    return spellbook.combos_de(resumen) if resumen else None


def _apoyo_de_tribu(plantilla_arq: Optional[dict], tema: Optional[str], maximo: int = 40) -> Set[str]:
    """Si el arquetipo es una tribu, lo que más juegan los mazos de esa tribu en EDHREC (Herald's
    Horn, Cavern of Souls...): entra al grupo de candidatas, no al puntaje."""
    if not plantilla_arq or not plantilla_arq.get("tribu") or not tema:
        return set()
    pagina = edhrec.consultar_tag(tema)
    if not pagina:
        return set()
    orden = sorted(((d.get("inclusion") or 0.0, n) for n, d in pagina["cartas"].items()), reverse=True)
    return {n for _, n in orden[:maximo]}


class PedidoArmar(BaseModel):
    comandante: str = Field(min_length=1, max_length=200)
    dueno: str = Field(min_length=1, max_length=100)
    bracket_objetivo: int = Field(default=3, ge=1, le=5)
    presupuesto_clp: Optional[float] = Field(default=None, gt=0)
    fijas: List[Annotated[str, Field(min_length=1, max_length=200)]] = Field(default_factory=list, max_length=60)
    # El arquetipo de EDHREC con que armar (su slug: "equipment", "aggro", "phyrexians"); None: el de
    # más mazos del comandante; "ninguno": la plantilla del bracket, sin arquetipo.
    arquetipo: Optional[str] = Field(default=None, max_length=60, pattern=r"^[a-z0-9-]+$")


@router.post("/armar")
def armar_nuevo(pedido: PedidoArmar, request: Request, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """Un mazo de 100 para ese comandante, con la colección del dueño o con un presupuesto (F5,
    `armar_mazo.py`). No escribe nada: guardarlo es importar su lista como cualquier mazo."""
    pedido.dueno = persona_de(usuario_de(request), pedido.dueno) or pedido.dueno   # un amigo, con lo suyo
    with cache.sesiones() as sesion:
        propias = {carta for d, carta in quien_la_tiene(sesion) if d == pedido.dueno}
        # Los comandantes de los mazos que ya existen no entran: moverlos rompería ese mazo.
        comandantes_ajenos = db_mazos.comandantes_de_otros(sesion, 0, persona_de(usuario_de(request), None))
    sesion_catalogo = db_catalogo.sesion_si_hay_catalogo()
    if sesion_catalogo is None:
        raise HTTPException(status_code=409,
                            detail="El catálogo de Scryfall no está cargado: uv run scripts/actualizar_catalogo.py")
    try:
        carta = db_catalogo.carta_por_nombre(sesion_catalogo, pedido.comandante.strip())
        if carta is None or not db_catalogo.puede_ser_comandante(carta):
            raise HTTPException(status_code=422, detail=f"«{pedido.comandante}» no puede ser comandante.")
        identidad = carta.identidad_color or ""
        hechizos = db_catalogo.candidatas_de(sesion_catalogo, identidad)
        tierras = db_catalogo.tierras_de(sesion_catalogo, identidad)
        etiquetas = db_catalogo.etiquetas_con_ancestros(sesion_catalogo, {c.oracle_id for c in [carta, *hechizos, *tierras]})
    finally:
        sesion_catalogo.close()
    # Con el nombre oficial (la cara de adelante de una doble, `src/nombres.py`): es el que tienen la
    # colección, los comandantes de los otros mazos y las ofertas con que se cotiza.
    comandante = analisis_mazo.ficha(nombre_oficial(carta.nombre, carta.layout), 1, "comandante", carta,
                                     etiquetas.get(carta.oracle_id, set()))

    def candidata(c: CartaOracle) -> constructor.Candidata:
        nombre = nombre_oficial(c.nombre, c.layout)
        return constructor.Candidata(analisis_mazo.ficha(nombre, 1, "mainboard", c, etiquetas.get(c.oracle_id, set())),
                                     propia=nombre in propias)

    reglas = VERSIONES[VIGENTE][pedido.bracket_objetivo]
    resumen_edhrec = edhrec.consultar([carta.nombre], pedido.bracket_objetivo)
    juego = _senal_de_juego([carta.nombre], identidad, pedido.bracket_objetivo, resumen_edhrec,
                            tierras={c.nombre for c in tierras})
    # El arquetipo (`arquetipos.py`): los de EDHREC para el comandante, el pedido o el de más mazos.
    elegido_arq = _arquetipo([carta.nombre], pedido.arquetipo, [*hechizos, *tierras], etiquetas)
    lista_arquetipos, elegido = elegido_arq["lista"], elegido_arq["elegido"]
    pagina_tema, promedio, plantilla_arq = elegido_arq["pagina"], elegido_arq["promedio"], elegido_arq["plantilla"]
    juego = _mezclar_senal(juego, pagina_tema, pedido.bracket_objetivo, carta.nombre)
    # Un 4 cuyo comandante se juega en cEDH arma casi como cEDH (`armar_mazo.REGIMEN_CEDH`): sus
    # entradas en EDHTop16 (de su caché de una semana o, si venció, de la red). Si no responde, el
    # 4 sale casual y se dice: no se sabe si el comandante se juega en cEDH.
    entradas_cedh, aviso_regimen = 0, None
    if pedido.bracket_objetivo == 4:
        staples = edhtop16.staples([carta.nombre])
        if staples is None:
            aviso_regimen = ("EDHTop16 no respondió: el bracket 4 se armó con la plantilla casual (34 tierras), sin saber "
                             "si este comandante se juega en cEDH.")
        else:
            entradas_cedh = staples.get("entradas", 0)
    restricciones = desde_cero.restricciones_del_bracket(
        pedido.bracket_objetivo, entradas_cedh=entradas_cedh, presupuesto_clp=pedido.presupuesto_clp, tope_game_changers=reglas.max_game_changers,
        admite_tierras_masivas=reglas.destruccion_masiva_de_tierras, admite_turnos_extra=reglas.turnos_extra != "ninguno",
        fijas=set(pedido.fijas), juego=(juego or {}).get("valores", {}))
    # La forma del arquetipo: sus cuotas (roles, tipos, tribu) y sus tierras, salvo en los regímenes
    # de cEDH, donde manda la plantilla medida del bracket (sí la tribu y los tipos).
    if plantilla_arq:
        pisos, promedios_arq, techos_arq = arq.cuotas(plantilla_arq, restricciones.techos)
        es_cedh = restricciones.regimen in (desde_cero.REGIMEN_CEDH, 5)
        for clave in pisos:
            if es_cedh and not clave.startswith(("tipo:", "tribu:")):
                continue
            restricciones.pisos[clave], restricciones.promedios[clave] = pisos[clave], promedios_arq[clave]
        for clave, (blando, duro) in techos_arq.items():
            if es_cedh and not clave.startswith(("tipo:", "tribu:")):
                continue
            piso = restricciones.pisos.get(clave, 0.0)
            restricciones.techos[clave] = (max(blando, piso), max(duro, piso))
        if not es_cedh:
            restricciones.tierras = arq.tierras_de(plantilla_arq)
    con_plata = pedido.presupuesto_clp is not None
    pedido_de, tasar = _tasadores(cache, con_plata, pedido.dueno)
    resultado = desde_cero.armar([comandante], identidad, [candidata(c) for c in hechizos], [candidata(c) for c in tierras],
                                 restricciones, tasar if con_plata else None, excluidas=comandantes_ajenos,
                                 aseguradas=set(edhrec.mas_sinergicas(resumen_edhrec)) | set(edhrec.mas_sinergicas(pagina_tema))
                                 | {n for n, _ in (promedio or {}).get("cartas", [])} | _apoyo_de_tribu(plantilla_arq, elegido),
                                 buscar_combos=lambda nombres: _combos_de([carta.nombre], nombres))
    for c in resultado.get("hechizos", []) + resultado.get("tierras", []):
        c["edhrec"] = None if c.get("basica") else edhrec.dato_de(resumen_edhrec, c["nombre"])
    # Las no básicas también se compran ahora (las básicas se dan por tenidas).
    compras = [x["nombre"] for x in resultado.get("hechizos", []) + resultado.get("tierras", [])
               if not x.get("propia", True)]
    if con_plata and compras:
        costo = pedido_de(compras)   # lo que se paga es el pedido (Reglas #7)
        resultado["costo_clp"], resultado["pedidos"] = costo["total_clp"], costo["pedidos"]
    resultado["edhrec"] = ({"mazos": resumen_edhrec["mazos"], "bracket": resumen_edhrec["bracket"],
                            "enlace": edhrec.enlace(resumen_edhrec)} if resumen_edhrec else None)
    resultado["juego"] = {"fuente": juego["fuente"], "aviso": juego["aviso"]} if juego else None
    resultado["entradas_cedh"] = entradas_cedh
    resultado["regimen"] = "cedh" if restricciones.regimen == desde_cero.REGIMEN_CEDH else None
    resultado["aviso_regimen"] = aviso_regimen
    resultado["arquetipos"] = lista_arquetipos[:10]
    resultado["aviso_arquetipo"] = (f"No se pudo leer el mazo promedio de {carta.nombre} en «{elegido}» (EDHREC): se armó "
                                    f"con la plantilla del bracket." if elegido and not plantilla_arq else None)
    resultado["arquetipo"] = ({"slug": elegido, "nombre": next((a["nombre"] for a in lista_arquetipos if a["slug"] == elegido), elegido),
                               "mazos": (pagina_tema or {}).get("mazos", 0), "tribu": (plantilla_arq or {}).get("tribu"),
                               "plantilla": plantilla_arq} if elegido else None)
    combos_mazo = resultado.pop("_combos", None)
    if resultado.get("ok"):
        # El bracket estimado del resultado, con las reglas de la F4 y los combos del mazo (los que
        # Spellbook encontró entre las candidatas y quedaron completos; None si no respondió).
        nombres = {h["nombre"] for h in resultado["hechizos"]} | {t["nombre"] for t in resultado["tierras"] if not t["basica"]}
        fichas = [comandante] + [candidata(c).ficha for c in [*hechizos, *tierras] if c.nombre in nombres]
        estimado = analisis_mazo.estimar_bracket(fichas, combos_mazo if resultado.get("aviso_combos") is None else None)
        resultado["bracket_estimado"] = {"bracket": estimado["bracket"], "nombre": estimado["nombre"]}
    return valor_json({**resultado, "dueno": pedido.dueno, "identidad": identidad, "bracket_objetivo": pedido.bracket_objetivo,
                       "modo": "coleccion" if pedido.presupuesto_clp is None else "presupuesto"})


def _tasadores(cache: CacheDatos, con_plata: bool, dueno: Optional[str] = None
               ) -> Tuple[Callable[[List[str]], dict], constructor.Tasador]:
    """`(pedido_de, tasar)`: el costo de comprar unas cartas (el mismo cálculo que "para
    completarlo": la oferta local que gana o Card Kingdom × tasa) y su precio por carta, con la
    entrega y los rechazos de `dueno`. Sin presupuesto no se lee nada: "solo mi colección" no compra."""
    tasa = cache.tasa() if con_plata else None
    indice = cargar_indice() if con_plata else None
    snapshot = cache.snapshot(dueno) if con_plata else None

    def pedido_de(nombres: List[str]) -> dict:
        return costo_de_completar([{"carta_nombre": n, "cantidad": 1, "scryfall_id": None, "acabado": "nonfoil"}
                                   for n in nombres], snapshot, tasa, indice)

    def tasar(nombres: List[str]) -> Dict[str, dict]:
        return {c["carta_nombre"]: c for c in pedido_de(nombres)["cartas"]}

    return pedido_de, tasar


@router.get("/{mazo_id}", dependencies=[Depends(_mazo_visible)])
def detalle(mazo_id: int, request: Request, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """Un mazo: comandante(s), indicadores, el costo de completarlo y su lista con lo que falta.
    Un mazo público ajeno (Fase 4) dice qué cartas le faltan a quien lo mira, con su colección, sin
    ver la colección ni los otros mazos del dueño. **Sin pesos ni dónde comprarlo** (2026-12-08):
    «un mazo se comparte para mostrarlo, no para cotizarlo»."""
    with cache.sesiones() as sesion:
        try:
            mazo = db_mazos.obtener_mazo(sesion, mazo_id)
        except ValueError as e:
            raise HTTPException(status_code=404, detail=str(e))
        espectador = _espectador(request, mazo)
        entradas = db_mazos.entradas_de(sesion, mazo_id)
        tiene = quien_la_tiene(sesion)
        dueno = espectador or mazo.dueno
        marcadas = marcas_de(sesion, dueno)
        resumen = _resumen(mazo, entradas, tiene, dueno)
        usadas = db_coleccion.mazos_por_impresion(sesion, dueno)
        por_nombre: Dict[str, List[str]] = {}
        for (nombre_carta, _, _), mazos in usadas.items():
            por_nombre.setdefault(nombre_carta, []).extend(mazos)
        lista = [{
            "id": e.id, "editada": bool(e.editada),
            # Los otros mazos armados con esta misma copia (impresión y acabado): la va moviendo.
            "otros_mazos": [m for m in usadas.get((e.carta_nombre, e.scryfall_id, e.acabado), []) if m != mazo.nombre],
            # Y los que tienen la misma carta en otra impresión: otra copia, salvo que se corrija.
            "otra_impresion_en": sorted(
                set(por_nombre.get(e.carta_nombre, []))
                - set(usadas.get((e.carta_nombre, e.scryfall_id, e.acabado), [])) - {mazo.nombre}),
            "seccion": e.seccion, "carta_nombre": e.carta_nombre, "cantidad": e.cantidad,
            "scryfall_id": e.scryfall_id, "set_code": e.set_code, "numero": e.numero,
            "acabado": e.acabado, "idioma": e.idioma, "proxy": e.proxy,
            "basica": es_tierra_basica(e.carta_nombre),
            "la_tiene": (dueno, e.carta_nombre) in tiene,
            # La tiene por una marca a mano (y no por una copia): "ya no la tengo" la puede quitar.
            "marcada": e.carta_nombre in marcadas,
        } for e in entradas]
    resumen["identidad"] = _identidad(resumen["comandantes"])
    faltantes = [
        {k: f[k] for k in ("carta_nombre", "cantidad", "scryfall_id", "acabado")}
        for f in lista if f["seccion"] in SECCIONES_ARMADAS and not f["basica"] and not f["la_tiene"]
    ]
    tasa = cache.tasa()
    # Con la entrega y los rechazos de su dueño (2026-12-07): es lo que le costaría a él. A quien
    # mira un mazo ajeno no se le cotiza: ni se calcula.
    costo = (costo_de_completar(faltantes, cache.snapshot(dueno), tasa, cargar_indice()) if espectador is None
             else {"cartas": []})
    # Por entrada: la misma carta en dos impresiones tiene dos referencias de Card Kingdom.
    precios = {(c["carta_nombre"], c["scryfall_id"], c["acabado"]): c for c in costo["cartas"]}
    for fila in lista:
        precio = precios.get((fila["carta_nombre"], fila["scryfall_id"], fila["acabado"])) if not fila["la_tiene"] else None
        # Lo que cuesta completar esa fila: el precio de una copia por las que faltan.
        fila["precio_clp"] = precio["precio_clp"] * fila["cantidad"] if precio and precio["precio_clp"] is not None else None
        fila["origen_precio"] = precio["origen_precio"] if precio else None
        fila["tienda"] = precio["tienda"] if precio else None
        fila["pedido"] = precio.get("pedido") if precio else None
        fila["subtotal_clp"] = (precio["subtotal_clp"] * fila["cantidad"]
                                if precio and precio.get("subtotal_clp") is not None else None)
    revision = _revisar_comandante([(e.carta_nombre, e.cantidad, e.seccion) for e in entradas]) if lista else None
    with cache.sesiones() as sesion:
        # El dueño (o el administrador) ve todas; quien mira, solo las suyas, con su estado.
        propuestas = [_propuesta_json(p) for p in db_propuestas.de_mazo(sesion, mazo_id, espectador)]
    resumen["propuestas"] = propuestas
    resumen["pide_ofertas"] = bool(mazo.pide_ofertas)
    # «Yo la tengo»: si el dueño lo pidió, las cartas que le faltan a él y tiene quien mira.
    resumen["puedes_ofrecer"] = (_puede_ofrecer(entradas, tiene, mazo.dueno, espectador)
                                 if espectador is not None and mazo.pide_ofertas else [])
    if espectador is not None:
        # Si lo armó (tiene esas cartas) o pausó su búsqueda es del dueño, no de quien mira.
        resumen.update(armado=None, activo=True)
        for fila in lista:
            # Sus otros mazos serían los de quien mira, con la impresión elegida por el dueño:
            # confunde y no los puede corregir.
            fila["otros_mazos"], fila["otra_impresion_en"] = [], []
    return valor_json({**resumen, "propio": espectador is None, "tasa": tasa,
                       "costo": {k: v for k, v in costo.items() if k != "cartas"} if espectador is None else None,
                       "entradas": lista, **(revision or {"avisos_comandante": None, "posibles_comandantes": []})})


# --- Cambiar el comandante (2026-12-07) -----------------------------------------------------------

def _revisar_comandante(filas: List[Tuple[str, int, str]]) -> Optional[dict]:
    """Los avisos del comandante del mazo (`src/analytics/comandante.py`) y las cartas del mazo que
    podrían serlo. None sin catálogo: no se puede revisar."""
    sesion_catalogo = db_catalogo.sesion_si_hay_catalogo()
    if sesion_catalogo is None:
        return None
    try:
        cartas: Dict[str, Optional[CartaOracle]] = {}
        for nombre, _, _ in filas:
            if nombre not in cartas:
                cartas[nombre] = db_catalogo.carta_por_nombre(sesion_catalogo, nombre)
        comandantes = [(n, cartas[n]) for n, _, s in filas if s == COMANDANTE]
        resto = [(n, q, cartas[n]) for n, q, s in filas if s == MAINBOARD]
        avisos = reglas_comandante.validar(comandantes, resto)
        posibles = sorted({n for n, _, s in filas if s == MAINBOARD and cartas[n] is not None
                           and reglas_comandante.puede_mandar(cartas[n]) and cartas[n].legal_commander == "legal"})
    finally:
        sesion_catalogo.close()
    return {"avisos_comandante": avisos, "posibles_comandantes": posibles}


def _carta_escrita(sesion_catalogo: Session, texto: str) -> Optional[CartaOracle]:
    """La carta con ese nombre, sin importar mayúsculas («ekthi, contaminator priest»): exacta, y si
    no, la que se llama igual en el buscador del catálogo. Nunca una que solo lo contiene."""
    carta = db_catalogo.carta_por_nombre(sesion_catalogo, texto)
    if carta is not None:
        return carta
    buscado = texto.lower()
    for nombre in db_catalogo.buscar_nombres(sesion_catalogo, texto, 50):
        if nombre.lower() == buscado or nombre.split(" // ")[0].lower() == buscado:
            return db_catalogo.carta_por_nombre(sesion_catalogo, nombre)
    return None


class PedidoComandante(BaseModel):
    comandantes: List[Annotated[str, Field(min_length=1, max_length=200)]] = Field(min_length=1, max_length=2)
    # El comandante que estaba: al principal (por defecto) o fuera del mazo.
    quitar_anteriores: bool = False
    # Sin guardar es la vista previa: los avisos, sin tocar nada (como armar y ManaBox).
    guardar: bool = False
    # Guardar con avisos (un comandante ilegal, cartas fuera de su identidad) exige decirlo.
    aceptar_avisos: bool = False


@router.post("/{mazo_id}/comandante", dependencies=[Depends(_mazo_propio)])
def cambiar_comandante(mazo_id: int, pedido: PedidoComandante, request: Request,
                       cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """Cambia el comandante de un mazo ya cargado, con la vista previa de lo que no calza.

    Para un mazo que llegó sin comandante (una lista pegada sin «Commander») o para probar otra
    carta. Se valida contra el catálogo: que sea legal, que pueda ser comandante, que dos vayan
    juntos, la identidad de color del resto del mazo y su tamaño.
    """
    sesion_catalogo = db_catalogo.sesion_si_hay_catalogo()
    if sesion_catalogo is None:
        raise HTTPException(status_code=409, detail="El catálogo de Scryfall no está cargado: uv run scripts/actualizar_catalogo.py")
    with cache.sesiones() as sesion:
        try:
            mazo = db_mazos.obtener_mazo(sesion, mazo_id)
        except ValueError as e:
            raise HTTPException(status_code=404, detail=str(e))
        entradas = db_mazos.entradas_de(sesion, mazo_id)
    if not entradas:
        raise HTTPException(status_code=422, detail="El mazo no tiene su lista completa: tráela desde su fuente.")
    try:
        # El nombre con que queda: el de la carta en el mazo si ya está (aunque esté con su cara de
        # adelante), y si no, el del catálogo.
        por_oracle = {}
        for e in entradas:
            carta = db_catalogo.carta_por_nombre(sesion_catalogo, e.carta_nombre)
            if carta is not None:
                por_oracle.setdefault(carta.oracle_id, e.carta_nombre)
        elegidos: List[str] = []
        for texto in pedido.comandantes:
            carta = _carta_escrita(sesion_catalogo, texto.strip())
            nombre = por_oracle.get(carta.oracle_id, carta.nombre) if carta is not None else texto.strip()
            if nombre not in elegidos:
                elegidos.append(nombre)
    finally:
        sesion_catalogo.close()
    anteriores = [e.carta_nombre for e in entradas if e.seccion == COMANDANTE]
    despues = poner_comandantes(
        [CartaImportada(e.carta_nombre, e.cantidad, e.seccion) for e in entradas], elegidos,
        anteriores if pedido.quitar_anteriores else ())
    revision = _revisar_comandante([(c.nombre, c.cantidad, c.seccion) for c in despues]) or {}
    avisos = revision.get("avisos_comandante") or []
    respuesta = {"comandantes": elegidos, "anteriores": anteriores, "avisos": avisos, "guardado": False}
    if not pedido.guardar:
        return valor_json(respuesta)
    # Una carta que no está en el catálogo no se acepta nunca: entraría a la wishlist con el nombre
    # mal escrito y la corrida la buscaría en todas las tiendas (lo encontró `revisor-reglas`).
    desconocidas = [n for a in avisos if a["codigo"] == "desconocida" for n in a["cartas"]]
    if desconocidas:
        raise HTTPException(status_code=422, detail=f"{', '.join(desconocidas)}: no está en el catálogo de Scryfall.")
    if avisos and not pedido.aceptar_avisos:
        raise HTTPException(status_code=409, detail="Hay avisos sobre este comandante: revísalos y acéptalos para cambiarlo igual.")
    with cache.sesiones() as sesion:
        try:
            cambiar_comandantes(sesion, mazo_id, elegidos, pedido.quitar_anteriores)
        except MazoEnConflicto as e:
            raise HTTPException(status_code=409, detail=str(e))
    cache.invalidar()
    return valor_json({**respuesta, "guardado": True})


class Armado(BaseModel):
    armado: bool
    guardar: bool = True


@router.post("/{mazo_id}/armado", dependencies=[Depends(_mazo_propio)])
def cambiar_armado(mazo_id: int, pedido: Armado, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """Marca el mazo como armado (sus cartas pasan a la colección del dueño) o lo vuelve a diseño.

    Con `armado` y sin `guardar` es la vista previa: dice qué entraría, sin escribir nada.
    Volver a "en diseño" no tiene vista previa (el front lo confirma), así que sin
    `guardar` se rechaza en vez de borrar.
    """
    if not pedido.armado and not pedido.guardar:
        raise HTTPException(status_code=422, detail="Volver a en diseño no tiene vista previa: manda guardar=true.")
    sesion_catalogo = db_catalogo.sesion_si_hay_catalogo()
    try:
        with cache.sesiones() as sesion:
            if pedido.armado:
                resultado = armar_mazo(sesion, mazo_id, sesion_catalogo, guardar=pedido.guardar)
                respuesta = {**resultado.__dict__,
                             "errores": [{"linea": l, "motivo": m} for l, m in resultado.errores]}
            else:
                respuesta = {"sacadas": desarmar_mazo(sesion, mazo_id)}
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    finally:
        if sesion_catalogo is not None:
            sesion_catalogo.close()
    if pedido.guardar or not pedido.armado:
        cache.invalidar()
    return valor_json({"armado": pedido.armado, "guardado": pedido.guardar, **respuesta})


@router.post("/{mazo_id}/comandante/fuente", dependencies=[Depends(_mazo_propio)])
def volver_al_comandante_de_la_fuente(mazo_id: int, request: Request, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """Olvida el comandante elegido a mano y vuelve a importar el mazo desde su fuente, que trae el
    suyo (2026-12-08). Solo con URL: una lista pegada vuelve a su comandante pegándola de nuevo con
    «Commander», que manda sobre la elección."""
    with cache.sesiones() as sesion:
        try:
            mazo = db_mazos.obtener_mazo(sesion, mazo_id)
        except ValueError as e:
            raise HTTPException(status_code=404, detail=str(e))
        if not mazo.fuente_url:
            raise HTTPException(status_code=422, detail="Este mazo no tiene fuente: pega de nuevo su lista con «Commander» y esa manda.")
    # Se baja primero: si la fuente no responde, la elección sigue como estaba.
    try:
        descargado = descargar_mazo(mazo.fuente_url)
    except MazoNoDisponible as e:
        raise HTTPException(status_code=502, detail=str(e))
    return _reimportar(mazo_id, request, cache, descargado, olvidar_eleccion=True)


@router.post("/{mazo_id}/reimportar", dependencies=[Depends(_mazo_propio)])
def reimportar(mazo_id: int, request: Request, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    return _reimportar(mazo_id, request, cache)


def _reimportar(mazo_id: int, request: Request, cache: CacheDatos,
                descargado: Optional[MazoImportado] = None, olvidar_eleccion: bool = False) -> dict:
    """Vuelve a bajar el mazo de su URL (Moxfield, Archidekt) y lo sincroniza.

    Para los mazos de antes de la F3, que no tienen su lista completa, y para traer los
    cambios de Moxfield. Usa las secciones con que se importó (más comandante y principal):
    si no, lo que se trajo del sideboard pasaba a "salió del mazo" y dejaba de buscarse. Un
    mazo armado no cambia su colección: es una foto hasta que se vuelva a armar.
    """
    with cache.sesiones() as sesion:
        try:
            mazo = db_mazos.obtener_mazo(sesion, mazo_id)
        except ValueError as e:
            raise HTTPException(status_code=404, detail=str(e))
        nombre, dueno, url = mazo.nombre, mazo.dueno, mazo.fuente_url
        secciones = set(SECCIONES_POR_DEFECTO) | db_mazos.secciones_de(sesion, mazo_id)
    if not url:
        raise HTTPException(status_code=422, detail="Este mazo no tiene URL de origen: impórtalo de nuevo desde Ajustes.")
    if descargado is None:
        try:
            descargado = descargar_mazo(url)
        except MazoNoDisponible as e:
            raise HTTPException(status_code=502, detail=str(e))
    with cache.sesiones() as sesion:
        if olvidar_eleccion:
            db_mazos.olvidar_comandantes_elegidos(sesion, mazo_id)
        try:
            resultado = importar_a_wishlist(sesion, descargado, secciones, nombre_mazo=nombre, dueno=dueno)
        except MazoEnConflicto as e:
            raise HTTPException(status_code=409, detail=str(e))
    cache.invalidar()
    return recortar_importacion(usuario_de(request), asdict(resultado))


class Interruptor(BaseModel):
    activo: bool


class Compartir(BaseModel):
    publico: bool
    # «Yo la tengo» (2026-12-08): que quien mira vea cuáles de las que te faltan tiene, para ofrecértelas.
    pide_ofertas: Optional[bool] = None


@router.post("/{mazo_id}/copiar", dependencies=[Depends(_mazo_visible)])
def copiar(mazo_id: int, request: Request, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """Copia un mazo que se puede abrir (uno compartido, o el propio) a los mazos de quien mira,
    para armar su versión (2026-12-08). Privado y sin la fuente del original."""
    dueno = usuario_de(request).persona or DUENO_POR_DEFECTO
    with cache.sesiones() as sesion:
        try:
            nuevo = copiar_mazo(sesion, mazo_id, dueno)
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))
        except MazoEnConflicto as e:
            raise HTTPException(status_code=409, detail=str(e))
        respuesta = {"id": nuevo.id, "nombre": nuevo.nombre}
    cache.invalidar()
    return respuesta


@router.put("/{mazo_id}/publico", dependencies=[Depends(_mazo_propio)])
def compartir(mazo_id: int, pedido: Compartir, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """Comparte el mazo (o deja de compartirlo): lo abre, sin poder cambiarlo, cualquiera que
    entró a la app (Fase 4)."""
    with cache.sesiones() as sesion:
        try:
            mazo = db_mazos.cambiar_publico(sesion, mazo_id, pedido.publico, pedido.pide_ofertas)
        except ValueError as e:
            raise HTTPException(status_code=404, detail=str(e))
        respuesta = {"id": mazo_id, "publico": bool(mazo.publico), "pide_ofertas": bool(mazo.pide_ofertas)}
    cache.invalidar()
    return respuesta


# --- Lo que un amigo le propone al dueño (2026-12-08) ---------------------------------------------

def _propuesta_json(p: PropuestaMazo) -> dict:
    return {"id": p.id, "autor": p.autor, "tipo": p.tipo, "pon": p.pon, "saca": p.saca, "nota": p.nota,
            "estado": p.estado, "creada_utc": p.creada_utc, "resuelta_utc": p.resuelta_utc}


def _puede_ofrecer(entradas: list, tiene: set, dueno: str, quien: str) -> List[str]:
    """Las cartas del mazo que le faltan al dueño y tiene `quien`: solo esas se le muestran (no todo
    lo que le falta al dueño)."""
    return sorted({e.carta_nombre for e in entradas
                   if e.seccion in SECCIONES_ARMADAS and not es_tierra_basica(e.carta_nombre)
                   and (dueno, e.carta_nombre) not in tiene and (quien, e.carta_nombre) in tiene})


class PedidoPropuesta(BaseModel):
    tipo: str = Field(pattern=r"^(tengo|cambio)$")
    pon: Optional[str] = Field(default=None, max_length=200)
    saca: Optional[str] = Field(default=None, max_length=200)
    nota: Optional[str] = Field(default=None, max_length=db_propuestas.NOTA_MAX)


@router.post("/{mazo_id}/propuestas", dependencies=[Depends(_mazo_visible)])
def proponer(mazo_id: int, pedido: PedidoPropuesta, request: Request, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """Un amigo le propone algo al dueño de un mazo compartido: «yo la tengo» (si el dueño lo pidió)
    o un cambio. Se valida aquí lo que el dueño no tendría cómo arreglar: una carta que no existe, que
    no calza con la identidad del mazo o que ya está."""
    with cache.sesiones() as sesion:
        try:
            mazo = db_mazos.obtener_mazo(sesion, mazo_id)
        except ValueError as e:
            raise HTTPException(status_code=404, detail=str(e))
        autor = _espectador(request, mazo)
        if autor is None:
            raise HTTPException(status_code=403, detail="Es tu mazo: cámbialo directamente.")
        entradas = db_mazos.entradas_de(sesion, mazo_id)
        pon, saca = (pedido.pon or "").strip() or None, (pedido.saca or "").strip() or None
        if pedido.tipo == db_propuestas.TENGO:
            if not mazo.pide_ofertas:
                raise HTTPException(status_code=403, detail=f"{mazo.dueno} no pidió que le ofrezcan cartas.")
            if pon not in _puede_ofrecer(entradas, quien_la_tiene(sesion), mazo.dueno, autor):
                raise HTTPException(status_code=422, detail="Solo puedes ofrecer una carta que le falte y que tú tengas.")
            saca = None
        else:
            if saca is not None and saca not in {e.carta_nombre for e in entradas if e.seccion == MAINBOARD}:
                raise HTTPException(status_code=422, detail=f"«{saca}» no está en el mazo principal.")
            if pon is not None:
                pon = _carta_para_el_mazo(pon, entradas)
        try:
            propuesta = db_propuestas.crear_propuesta(sesion, mazo_id, autor, pedido.tipo, pon, saca, pedido.nota)
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))
        return valor_json(_propuesta_json(propuesta))


def _carta_para_el_mazo(texto: str, entradas: list) -> str:
    """El nombre oficial de la carta que se propone agregar, o 422: que exista, que sea legal en
    Commander, que calce con la identidad de los comandantes y que no esté ya en el principal ni de
    comandante (salvo una básica; si está en el maybeboard o el sideboard, el cambio la pasa al principal)."""
    comandantes = [e.carta_nombre for e in entradas if e.seccion == COMANDANTE]
    en_mazo = {e.carta_nombre for e in entradas if e.seccion in (MAINBOARD, COMANDANTE)}
    sesion_catalogo = db_catalogo.sesion_si_hay_catalogo()
    if sesion_catalogo is None:
        raise HTTPException(status_code=409, detail="El catálogo de Scryfall no está cargado: no se puede revisar la carta.")
    try:
        carta = _carta_escrita(sesion_catalogo, texto)
    finally:
        sesion_catalogo.close()
    if carta is None:
        raise HTTPException(status_code=422, detail=f"«{texto}» no está en el catálogo de Scryfall.")
    nombre = nombre_oficial(carta.nombre, carta.layout)
    if (carta.legal_commander or "") != "legal":
        raise HTTPException(status_code=422, detail=f"«{nombre}» no es legal en Commander.")
    identidad = _identidad(comandantes)
    if identidad is not None and not set(carta.identidad_color or "") <= set(identidad):
        raise HTTPException(status_code=422, detail=f"«{nombre}» no calza con la identidad de color del mazo.")
    if nombre in en_mazo and not es_tierra_basica(nombre):
        raise HTTPException(status_code=422, detail=f"«{nombre}» ya está en el mazo.")
    return nombre


class Respuesta(BaseModel):
    estado: str = Field(pattern=r"^(aceptada|descartada)$")


@router.put("/{mazo_id}/propuestas/{propuesta_id}", dependencies=[Depends(_mazo_propio)])
def responder(mazo_id: int, propuesta_id: int, pedido: Respuesta, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """El dueño acepta o descarta. Un cambio aceptado se aplica al mazo (si el mazo viene de
    Moxfield, volver a importarlo trae la lista de allá: el aviso lo dice el front)."""
    with cache.sesiones() as sesion:
        try:
            propuesta = db_propuestas.obtener_pendiente(sesion, mazo_id, propuesta_id)
            aplica = pedido.estado == db_propuestas.ACEPTADA and propuesta.tipo == db_propuestas.CAMBIO
            if aplica and propuesta.pon:
                # Se revisa de nuevo: el comandante (y su identidad) pudo cambiar desde que se propuso.
                _carta_para_el_mazo(propuesta.pon, db_mazos.entradas_de(sesion, mazo_id))
            # Primero se toma (UPDATE condicional): con dos clics, el segundo ya no la encuentra pendiente.
            db_propuestas.tomar(sesion, propuesta, pedido.estado)
            if aplica:
                aplicar_cambio(sesion, mazo_id, propuesta.saca, propuesta.pon)   # hace el commit
            else:
                sesion.commit()
        except ValueError as e:
            sesion.rollback()
            raise HTTPException(status_code=422, detail=str(e))
        except MazoEnConflicto as e:
            raise HTTPException(status_code=409, detail=str(e))
        respuesta = _propuesta_json(propuesta)
    cache.invalidar()
    return valor_json(respuesta)


@router.patch("/{mazo_id}", dependencies=[Depends(_mazo_propio)])
def pausar(mazo_id: int, pedido: Interruptor, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """Pausa (o reanuda) la búsqueda del mazo: sus cartas salen del carrito sin borrar nada."""
    with cache.sesiones() as sesion:
        try:
            nombre = db_mazos.obtener_mazo(sesion, mazo_id).nombre
            cartas = cambiar_mazo_activo(sesion, nombre, pedido.activo)
        except ValueError as e:
            raise HTTPException(status_code=404, detail=str(e))
    cache.invalidar()
    return {"id": mazo_id, "activo": pedido.activo, "cartas": cartas}


@router.delete("/{mazo_id}", dependencies=[Depends(_mazo_propio)])
def borrar(mazo_id: int, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """Borra el mazo y su lista (no la colección del dueño), como el basurero de *Ajustes*."""
    with cache.sesiones() as sesion:
        try:
            resultado = borrar_mazo(sesion, mazo_id)
        except ValueError as e:
            raise HTTPException(status_code=404, detail=str(e))
    cache.invalidar()
    # A un amigo no le sirve (ni le corresponde ver) qué cartas dejan de seguirse para todos.
    return {"mazo": resultado.get("mazo")}


class LaTengo(BaseModel):
    carta: str = Field(min_length=1, max_length=200)
    la_tiene: bool


@router.put("/{mazo_id}/coleccion", dependencies=[Depends(_mazo_propio)])
def marcar(mazo_id: int, pedido: LaTengo, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """"Ya la tengo" (o "ya no") de una carta del mazo, para su dueño: deja de faltarle en todos sus
    mazos. Es la marca a mano de siempre (`dim_coleccion`), sin impresión: para eso está la colección."""
    with cache.sesiones() as sesion:
        try:
            mazo = db_mazos.obtener_mazo(sesion, mazo_id)
        except ValueError as e:
            raise HTTPException(status_code=404, detail=str(e))
        if pedido.carta not in {e.carta_nombre for e in db_mazos.entradas_de(sesion, mazo_id)}:
            raise HTTPException(status_code=404, detail=f"'{pedido.carta}' no está en este mazo.")
        if es_tierra_basica(pedido.carta):
            raise HTTPException(status_code=422, detail="Las tierras básicas no se rastrean.")
        try:
            cambio = marcar_en_coleccion(sesion, mazo.dueno, pedido.carta, pedido.la_tiene)
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))
    cache.invalidar()
    return {"carta": pedido.carta, "la_tiene": pedido.la_tiene, "cambio": cambio}


class Correccion(BaseModel):
    scryfall_id: str
    acabado: str = Field(pattern="^(nonfoil|foil|etched)$")
    idioma: str = Field("en", min_length=2, max_length=3)
    proxy: bool = False


@router.post("/{mazo_id}/entradas/{entrada_id}", dependencies=[Depends(_mazo_propio)])
def corregir(mazo_id: int, entrada_id: int, pedido: Correccion, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """Corrige la impresión de una carta del mazo; si está armado, también su copia."""
    sesion_catalogo = db_catalogo.sesion_si_hay_catalogo()
    if sesion_catalogo is None:
        raise HTTPException(status_code=409,
                            detail="El catálogo de Scryfall no está cargado: uv run scripts/actualizar_catalogo.py")
    try:
        with cache.sesiones() as sesion:
            resultado = corregir_entrada(sesion, mazo_id, entrada_id, sesion_catalogo, pedido.scryfall_id,
                                         pedido.acabado, pedido.idioma, pedido.proxy)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    finally:
        sesion_catalogo.close()
    cache.invalidar()
    return valor_json(resultado)



def _fichas(sesion_catalogo: Session, jugadas: List[Tuple[str, int, str]]) -> Tuple[Dict[str, Optional[CartaOracle]], List[analisis_mazo.Ficha], Optional[str]]:
    """(cartas del catálogo por nombre, fichas, identidad) de las cartas que se juegan.

    Sin comandante (un mazo pegado sin su sección) no se sabe la identidad: None, no incoloro.
    """
    cartas = {}
    for nombre, _, _ in jugadas:
        carta = db_catalogo.carta_por_nombre(sesion_catalogo, nombre)
        if carta is None and " // " in nombre:
            carta = db_catalogo.carta_por_nombre(sesion_catalogo, nombre.split(" // ")[0])
        cartas[nombre] = carta
    etiquetas = db_catalogo.etiquetas_con_ancestros(sesion_catalogo, {c.oracle_id for c in cartas.values() if c})
    fichas = [analisis_mazo.ficha(n, q, s, cartas[n], etiquetas.get(cartas[n].oracle_id, set()))
              for n, q, s in jugadas if cartas[n] is not None]
    comandantes = [cartas[n] for n, _, s in jugadas if s == "comandante" and cartas[n] is not None]
    identidad = ("".join(c for c in _ORDEN_COLORES if any(c in (k.identidad_color or "") for k in comandantes))
                 if comandantes else None)
    return cartas, fichas, identidad


@router.get("/{mazo_id}/analisis", dependencies=[Depends(_mazo_visible)])
def analisis(mazo_id: int, request: Request, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """El análisis del mazo (F4): roles contra la plantilla, curva, colores y el bracket según
    cada fuente, cada una con sus razones. Aparte del detalle porque consulta Commander
    Spellbook (unos segundos la primera vez; después, de su caché)."""
    with cache.sesiones() as sesion:
        try:
            mazo = db_mazos.obtener_mazo(sesion, mazo_id)
        except ValueError as e:
            raise HTTPException(status_code=404, detail=str(e))
        jugadas = [(e.carta_nombre, e.cantidad, e.seccion) for e in db_mazos.entradas_de(sesion, mazo_id)
                   if e.seccion in SECCIONES_ARMADAS]
        # La fuente es del dueño: a quien mira un mazo público ajeno no se le muestra (Fase 4).
        ajeno = _espectador(request, mazo) is not None
        moxfield = {"estimado": mazo.bracket_moxfield, "declarado": mazo.bracket_declarado,
                    "url": mazo.fuente_url if not ajeno and mazo.fuente_url and "moxfield" in mazo.fuente_url else None}
        moxfield_o_archidekt = (mazo.fuente_url if mazo.fuente_url
                                and ("moxfield" in mazo.fuente_url or "archidekt" in mazo.fuente_url) else None)
    if not jugadas:
        raise HTTPException(status_code=422, detail="El mazo no tiene su lista completa: tráela desde su fuente.")
    sesion_catalogo = db_catalogo.sesion_si_hay_catalogo()
    if sesion_catalogo is None:
        raise HTTPException(status_code=409,
                            detail="El catálogo de Scryfall no está cargado: uv run scripts/actualizar_catalogo.py")
    try:
        cartas, fichas, identidad = _fichas(sesion_catalogo, jugadas)
    finally:
        sesion_catalogo.close()
    comandantes_q = [(n, q) for n, q, s in jugadas if s == "comandante"]
    principal_q = [(n, q) for n, q, s in jugadas if s != "comandante"]
    resumen_spellbook = spellbook.consultar(comandantes_q, principal_q)
    combos = spellbook.combos_de(resumen_spellbook) if resumen_spellbook is not None else None
    sin_ficha = sum(q for n, q, s in jugadas if s != "comandante" and cartas[n] is None)
    consistencia = probabilidades(fichas, analisis_mazo.combos_de_dos(combos, fichas), sin_ficha=sin_ficha)
    propio = analisis_mazo.analizar(fichas, identidad or "", combos, consistencia)
    # Commander Salt: su lectura del mazo (crea o actualiza el mazo en su sitio, decisión del
    # usuario) y lo que llevan los mazos del mismo comandante en el bracket estimado.
    # A quien mira un mazo ajeno (Fase 4), solo lo que ya está guardado: consultar importa el mazo
    # del dueño en Commander Salt desde su enlace, que puede ser privado.
    consultar_salt = commander_salt.mazo_en_cache if ajeno else commander_salt.consultar_mazo
    salt = (consultar_salt(moxfield_o_archidekt, spellbook.clave_mazo(comandantes_q, principal_q))
            if moxfield_o_archidekt else None)
    estadisticas = (commander_salt.consultar_estadisticas(salt["comandante"], propio["bracket"]["bracket"])
                    if salt and salt.get("comandante") else None)
    propio["plantilla"] = analisis_mazo.plantilla(propio, salt, estadisticas,
                                                  comandantes_q[0][0] if comandantes_q else None,
                                                  commander_salt.CATEGORIAS)
    return valor_json({
        **propio,
        "identidad": identidad,
        "sin_catalogo": sorted(n for n, c in cartas.items() if c is None),
        "fuentes": {
            "spellbook": None if resumen_spellbook is None else {
                k: resumen_spellbook[k] for k in ("etiqueta", "nombre", "game_changers", "tierras_masivas", "turnos_extra")
            } | {"combos": len(resumen_spellbook["combos"])},
            "moxfield": moxfield,
            "commander_salt": None if salt is None else {
                k: salt[k] for k in ("bracket", "bracket_continuo", "poder", "salt", "arquetipo", "categoria", "resena",
                                     "criterios", "razones", "subirlo", "bajarlo", "combos", "enlace")
                # Su página en Commander Salt es la del mazo importado desde la fuente del dueño.
                if not (ajeno and k == "enlace")
            },
        },
        "combos": [{"cartas": c.cartas, "produce": c.produce, "dos_cartas": c.dos_cartas, "relevante": c.relevante,
                    "enlace": c.enlace} for c in (combos or [])],
    })


# --- F5: mejorar un mazo -----------------------------------------------------------------------

# Las categorías de Commander Salt que son pisos de roles propios (las mismas que en la F4).
_PISOS_DESDE_SALT = {"ramp": "ramp", "draw": "robo", "spotRemoval": "removal", "boardWipes": "barridas", "tutors": "tutores"}


# Categorías de Commander Salt que dicen que una carta del mazo cumple una función.
_VALOR_CATEGORIA_SALT = {"fastmana": 3.0, "tutor": 1.5, "stax": 1.5, "ramp": 1.0, "cantrip": 1.0, "spotRemoval": 1.0,
                         "boardWipes": 1.0, "counterspell": 1.0, "wincon": 1.5}


class Mejora(BaseModel):
    cambios: int = Field(10, ge=1, le=40)
    # None: solo con lo que el dueño ya tiene; un número: además, comprar hasta ese monto.
    presupuesto_clp: Optional[int] = Field(None, ge=0, le=5_000_000)
    bracket_objetivo: int = Field(3, ge=1, le=5)
    # Las que el usuario quiere mantener: el modelo propone sin tocarlas (botón "Mantener").
    fijas: List[str] = Field(default_factory=list, max_length=100)
    # El arquetipo: None el que más se parece al mazo (entre los más jugados), "ninguno" sin arquetipo.
    arquetipo: Optional[str] = Field(default=None, max_length=60, pattern=r"^[a-z0-9-]+$")


@router.post("/{mazo_id}/mejorar", dependencies=[Depends(_mazo_propio)])
def mejorar(mazo_id: int, pedido: Mejora, request: Request, cache: CacheDatos = Depends(obtener_cache)) -> dict:
    """Hasta N cambios para el mazo, con su porqué y su costo (F5, `constructor.py`). No escribe nada."""
    with cache.sesiones() as sesion:
        try:
            mazo = db_mazos.obtener_mazo(sesion, mazo_id)
        except ValueError as e:
            raise HTTPException(status_code=404, detail=str(e))
        jugadas = [(e.carta_nombre, e.cantidad, e.seccion) for e in db_mazos.entradas_de(sesion, mazo_id)
                   if e.seccion in SECCIONES_ARMADAS]
        dueno, url = mazo.dueno, mazo.fuente_url
        propias = {carta for d, carta in quien_la_tiene(sesion) if d == dueno}
        # Los comandantes de los otros mazos no se proponen: moverlos rompería ese mazo.
        comandantes_ajenos = db_mazos.comandantes_de_otros(sesion, mazo_id, persona_de(usuario_de(request), None))
    if not jugadas:
        raise HTTPException(status_code=422, detail="El mazo no tiene su lista completa: tráela desde su fuente.")
    sesion_catalogo = db_catalogo.sesion_si_hay_catalogo()
    if sesion_catalogo is None:
        raise HTTPException(status_code=409,
                            detail="El catálogo de Scryfall no está cargado: uv run scripts/actualizar_catalogo.py")
    try:
        _, fichas, identidad = _fichas(sesion_catalogo, jugadas)
        if identidad is None:
            raise HTTPException(status_code=422, detail="El mazo no tiene comandante: no se sabe qué cartas caben.")
        catalogo = db_catalogo.candidatas_de(sesion_catalogo, identidad)
        etiquetas = db_catalogo.etiquetas_con_ancestros(sesion_catalogo, {c.oracle_id for c in catalogo})
    finally:
        sesion_catalogo.close()
    # Con el nombre oficial, como las entradas del mazo, la colección y las ofertas (`src/nombres.py`).
    candidatas = [constructor.Candidata(analisis_mazo.ficha(nombre_oficial(c.nombre, c.layout), 1, "mainboard", c,
                                                            etiquetas.get(c.oracle_id, set())),
                                        propia=nombre_oficial(c.nombre, c.layout) in propias) for c in catalogo]

    # Los pisos: los mazos del mismo comandante en el bracket objetivo (Commander Salt, del
    # caché del análisis si ya se abrió) o, si no, la plantilla.
    comandantes_q = [(n, q) for n, q, s in jugadas if s == "comandante"]
    principal_q = [(n, q) for n, q, s in jugadas if s != "comandante"]
    pisos = {r.clave: max(r.objetivo - r.margen, 0) for r in analisis_mazo.PLANTILLA}
    promedios = {r.clave: float(r.objetivo) for r in analisis_mazo.PLANTILLA}
    fuente_pisos = "plantilla de The Command Zone"
    salt = (commander_salt.consultar_mazo(url, spellbook.clave_mazo(comandantes_q, principal_q))
            if url and ("moxfield" in url or "archidekt" in url) else None)
    estadisticas = (commander_salt.consultar_estadisticas(salt["comandante"], pedido.bracket_objetivo)
                    if salt and salt.get("comandante") else None)
    if estadisticas and estadisticas.get("elegible"):
        pisos = {rol: max(estadisticas["promedios"][clave] - analisis_mazo.margen(estadisticas["promedios"][clave]), 0)
                 for clave, rol in _PISOS_DESDE_SALT.items() if clave in estadisticas["promedios"]}
        promedios = {rol: estadisticas["promedios"][clave] for clave, rol in _PISOS_DESDE_SALT.items()
                     if clave in estadisticas["promedios"]}
        fuente_pisos = f"{estadisticas['mazos']} mazos de su comandante en bracket {pedido.bracket_objetivo} (Commander Salt)"

    # Las piezas de todos los combos del mazo quedan fijas (del caché de Spellbook): en k'rrik irl
    # el modelo sacaba Necrotic Ooze y Blood Celebrant, piezas de combos de tres cartas.
    resumen_sb = spellbook.consultar(comandantes_q, principal_q)
    # Spellbook puede nombrar una doble con sus dos caras; el mazo, con la de adelante.
    protegidas = {m for c in (spellbook.combos_de(resumen_sb) if resumen_sb else []) for n in c.cartas
                  for m in (n, frente(n))}
    reglas = VERSIONES[VIGENTE][pedido.bracket_objetivo]
    restricciones = constructor.Restricciones(
        cambios=pedido.cambios, presupuesto_clp=pedido.presupuesto_clp, tope_game_changers=reglas.max_game_changers,
        admite_tierras_masivas=reglas.destruccion_masiva_de_tierras, admite_turnos_extra=reglas.turnos_extra != "ninguno",
        pisos=pisos, promedios=promedios, protegidas=protegidas | set(pedido.fijas))
    # Precios solo si hay presupuesto: "solo mi colección" no compra nada.
    con_plata = pedido.presupuesto_clp is not None
    pedido_de, tasar = _tasadores(cache, con_plata, dueno)

    # Lo que Commander Salt ve en las cartas del mazo y las etiquetas no (maná rápido, stax...).
    extra_mazo: Dict[str, float] = {}
    for categoria, valor in _VALOR_CATEGORIA_SALT.items():
        for nombre in (salt or {}).get("categorias", {}).get(categoria, []):
            extra_mazo[nombre] = max(extra_mazo.get(nombre, 0.0), valor)
    # EDHREC (los mazos de su comandante en el bracket objetivo): las de mayor synergy se aseguran
    # entre las candidatas y cada carta que entra o sale lleva su dato. Nunca entra al puntaje.
    resumen_edhrec = edhrec.consultar([n for n, _ in comandantes_q], pedido.bracket_objetivo)
    juego = _senal_de_juego([n for n, _ in comandantes_q], identidad, pedido.bracket_objetivo, resumen_edhrec)
    # El arquetipo (como al armar): sus cuotas de roles, tipos y tribu y los techos del bracket; la
    # señal del tema en los brackets 3-4. Los pisos de Commander Salt se reemplazan por los del
    # arquetipo cuando lo hay: son del mismo comandante y además de su plan.
    nombres_cmd = [n for n, _ in comandantes_q]
    elegido_arq = _arquetipo(nombres_cmd, pedido.arquetipo, catalogo, etiquetas,
                             mazo={n for n, _, s in jugadas if s != "comandante"})
    juego = _mezclar_senal(juego, elegido_arq["pagina"], pedido.bracket_objetivo, " / ".join(nombres_cmd))
    # El régimen del bracket como al armar: un 4 cuyo comandante se juega en cEDH (EDHTop16).
    entradas_cedh = ((edhtop16.staples(nombres_cmd) or {}).get("entradas", 0) if pedido.bracket_objetivo == 4 else 0)
    del_bracket = desde_cero.restricciones_del_bracket(pedido.bracket_objetivo, entradas_cedh=entradas_cedh)
    es_cedh = del_bracket.regimen in (desde_cero.REGIMEN_CEDH, 5)
    restricciones.techos = dict(del_bracket.techos)
    if elegido_arq["plantilla"]:
        pisos_a, promedios_a, techos_a = arq.cuotas(elegido_arq["plantilla"], restricciones.techos)
        for clave in pisos_a:
            # En cEDH mandan los roles medidos del bracket; del arquetipo, solo tipos y tribu.
            if es_cedh and not clave.startswith(("tipo:", "tribu:")):
                continue
            restricciones.pisos[clave], restricciones.promedios[clave] = pisos_a[clave], promedios_a[clave]
        for clave, techo in techos_a.items():
            if not (es_cedh and not clave.startswith(("tipo:", "tribu:"))):
                restricciones.techos[clave] = techo
        fuente_pisos = f"el mazo promedio de su comandante en «{elegido_arq['elegido']}» (EDHREC)"
    # Un piso o promedio (de Commander Salt o del arquetipo) sobre el techo blando se recorta, y
    # ningún techo queda bajo su piso: si no, el modelo pagaba por los dos lados.
    for clave, (blando, duro) in list(restricciones.techos.items()):
        if clave in restricciones.promedios:
            restricciones.promedios[clave] = min(restricciones.promedios[clave], blando)
        piso = restricciones.pisos.get(clave, 0.0)
        restricciones.techos[clave] = (max(blando, piso), max(duro, piso))
    resultado = constructor.mejorar(fichas, candidatas, restricciones, tasar if con_plata else None,
                                    excluidas=comandantes_ajenos, extra_mazo=extra_mazo,
                                    aseguradas=set(edhrec.mas_sinergicas(resumen_edhrec))
                                    | set(edhrec.mas_sinergicas(elegido_arq["pagina"]))
                                    | {n for n, _ in (elegido_arq["promedio"] or {}).get("cartas", [])},
                                    juego=juego["valores"] if juego else None)
    resultado["arquetipos"] = elegido_arq["lista"][:10]
    resultado["arquetipo"] = ({"slug": elegido_arq["elegido"], "tribu": (elegido_arq["plantilla"] or {}).get("tribu"),
                               "nombre": next((a["nombre"] for a in elegido_arq["lista"] if a["slug"] == elegido_arq["elegido"]),
                                              elegido_arq["elegido"]), "mazos": (elegido_arq["pagina"] or {}).get("mazos", 0)}
                              if elegido_arq["elegido"] else None)
    resultado["juego"] = {"fuente": juego["fuente"], "aviso": juego["aviso"]} if juego else None
    for carta in resultado.get("entran", []) + resultado.get("salen", []):
        carta["edhrec"] = edhrec.dato_de(resumen_edhrec, carta["nombre"])
    resultado["edhrec"] = ({"mazos": resumen_edhrec["mazos"], "bracket": resumen_edhrec["bracket"],
                            "enlace": edhrec.enlace(resumen_edhrec)} if resumen_edhrec else None)
    # Lo que se paga es el pedido: la entrega una vez por tienda (Reglas #7). El modelo usó los
    # unitarios con la entrega prorrateada para la restricción del presupuesto.
    compras = [e["nombre"] for e in resultado.get("entran", []) if not e["propia"]]
    if con_plata and compras:
        costo = pedido_de(compras)
        resultado["costo_clp"], resultado["pedidos"] = costo["total_clp"], costo["pedidos"]
    return valor_json({**resultado, "fuente_pisos": fuente_pisos, "bracket_objetivo": pedido.bracket_objetivo,
                       "modo": "coleccion" if pedido.presupuesto_clp is None else "presupuesto"})

