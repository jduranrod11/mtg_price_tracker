from datetime import datetime, timezone
from sqlalchemy import (
    Boolean,
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import declarative_base, relationship

Base = declarative_base()

class Tienda(Base):
    """Tiendas rastreadas. Dimensión de `fact_precios` y, a la vez, la lista de
    lo que el pipeline sale a recorrer.

    `activa` en False la saca de las próximas corridas sin perder su historial
    de precios: sirve para las que quedan caídas por tiempo indefinido (p. ej.
    huntercardtcg bajó su stock hasta nuevo aviso) sin tener que editar código.
    A diferencia de las cartas, acá no hace falta una tabla aparte: la lista de
    tiendas es chica, estable, y `url_base` ya es la identidad que usa el
    pipeline.

    `comision_pct` es una **condición comercial de la tienda**, no un hecho de
    una corrida: cambia cuando la tienda cambia su política, no cada día, y por
    eso vive acá y no en `fact_precios`. El precio publicado no es lo que termina
    saliendo la carta, así que `src/analytics/dolar_efectivo.py` la usa —junto
    con la entrega— para armar el `Precio_Total_CLP` sobre el que se calcula el
    indicador (ver Reglas de Negocio #7).

    Los costos de **entrega** ya no son columnas de acá: son filas de
    `dim_tienda_entrega`, porque una tienda ofrece varias formas de recibir la
    carta y cada una tiene su precio.

    Ojo con la contracara: al ser configuración y no historial, editarlas
    recalcula también el pasado. Una corrida vieja se re-evalúa con el envío de
    hoy, igual que ya pasa con la tasa de cambio.
    """
    __tablename__ = 'dim_tiendas'
    id = Column(Integer, primary_key=True, autoincrement=True)
    nombre = Column(String, unique=True, nullable=False)
    url_base = Column(String, nullable=False)
    activa = Column(Boolean, nullable=False, default=True, server_default=text("1"))

    # Comisión que el comprador paga SOBRE el precio publicado, en porcentaje
    # (5.0 = 5%). Cero en las tiendas que ya la traen incluida en el precio.
    # Es lo único de costos que queda acá: se aplica al precio y no depende de
    # cómo llegue la carta, a diferencia de la entrega.
    comision_pct = Column(Float, nullable=False, default=0.0, server_default=text("0"))

    # Descuento vigente SOBRE el precio publicado, en porcentaje (15.0 = 15%),
    # con la nota de cómo se obtiene (el código promocional). Es el espejo de la
    # comisión y existe para las promociones puntuales: oasisgames con un 15%
    # por código, el 2026-09-15. Se descuenta primero y la comisión se aplica
    # sobre lo que queda. Cero cuando no hay promoción; hay que volver a ponerlo
    # en cero cuando termina, porque como toda condición re-evalúa el pasado.
    descuento_pct = Column(Float, nullable=False, default=0.0, server_default=text("0"))
    descuento_nota = Column(String, nullable=True)

    entregas = relationship("TiendaEntrega", back_populates="tienda", cascade="all, delete-orphan")

class TiendaEntrega(Base):
    """Cómo se puede recibir la carta de una tienda, y cuánto cuesta cada forma.

    Reemplaza a las columnas `costo_envio` / `envio_gratis_desde` /
    `retiro_en_tienda` / `comuna` de `dim_tiendas`. El problema de aquel diseño
    no era la falta de un flag más: era que la entrega **no es un atributo de la
    tienda, son varias filas**. Una tienda ofrece a la vez "retiro gratis en
    Providencia" y "despacho $3.500, gratis sobre $50.000", y con dos booleanos
    eso no se puede escribir. `retiro_en_tienda` terminó siendo informativo —no
    descontaba nada—, así que una tienda con retiro gratis a la vuelta de la
    esquina perdía en el ranking contra una que despacha por $4.000.

    `preferida` es la que responde "para esta tienda, ¿retiro o envío?": la
    analítica arma el `Precio_Total_CLP` con la modalidad preferida, y a falta
    de una marcada toma la más barata. Es una sola por tienda; los helpers de
    `src/db/entregas.py` mantienen esa invariante.
    """
    __tablename__ = 'dim_tienda_entrega'

    id = Column(Integer, primary_key=True, autoincrement=True)
    tienda_id = Column(Integer, ForeignKey('dim_tiendas.id'), nullable=False, index=True)

    # envio_domicilio | retiro_tienda | punto_despacho (ver src/db/entregas.py)
    modalidad = Column(String, nullable=False)

    # Costo por PEDIDO, no por carta: la analítica lo prorratea sobre la canasta.
    costo = Column(Float, nullable=False, default=0.0, server_default=text("0"))
    # Monto de compra desde el cual la modalidad no se cobra. NULL = nunca.
    gratis_desde = Column(Float, nullable=True)
    plazo_dias = Column(Integer, nullable=True)
    # Dónde se retira o a dónde llega. Es de la modalidad, no de la tienda: el
    # punto de despacho rara vez queda en la comuna del local.
    comuna = Column(String, nullable=True)

    preferida = Column(Boolean, nullable=False, default=False, server_default=text("0"))

    tienda = relationship("Tienda", back_populates="entregas")

    __table_args__ = (
        # Una fila por tienda y modalidad: dos "envío a domicilio" con precios
        # distintos serían dos verdades sobre lo mismo.
        Index('uq_tienda_entrega', 'tienda_id', 'modalidad', unique=True),
    )


class EntregaPersona(Base):
    """Cómo recibe **cada persona** de cada tienda (2026-12-07).

    Con la app abierta a amigos, el usuario decidió que la modalidad es de cada uno: «yo no
    puedo decidir si comprar en una tienda particular es más beneficioso para todos o solo
    para mí». `dim_tienda_entrega` sigue diciendo qué modalidades ofrece la tienda y cuánto
    cuestan (configuración del administrador); acá cada persona elige una. La del
    administrador sigue siendo `dim_tienda_entrega.preferida` (la usan la corrida, las
    alertas, el reporte y el móvil, que son suyos). Sin fila, una persona recibe por envío a
    domicilio, lo que sirve viva donde viva; si la tienda no despacha, su opción más barata
    (`src/db/entregas.py`, `entrega_de`).
    """
    __tablename__ = 'dim_entrega_persona'

    id = Column(Integer, primary_key=True, autoincrement=True)
    persona = Column(String, nullable=False)
    tienda_id = Column(Integer, ForeignKey('dim_tiendas.id'), nullable=False)
    modalidad = Column(String, nullable=False)
    elegida_utc = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))

    __table_args__ = (
        Index('uq_entrega_persona', 'persona', 'tienda_id', unique=True),
    )


class VendedorEntrega(Base):
    """Cómo entrega **un vendedor** del marketplace, cuando se sabe.

    `dim_tienda_entrega` tiene una fila por tienda, y en marketplace.scry.cl
    la tienda no es la unidad de costo: cada vendedor es un pedido suyo, con su
    despacho o su punto de entrega. Se cargó el peor caso ($4.000 por vendedor)
    porque no había dónde guardar el dato fino; esta tabla es ese lugar. Un
    vendedor sin fila sigue con la condición de la tienda, así que el zoom se
    hace de a poco: se anota cada vendedor a medida que se le compra.

    El vendedor es el slug de la URL de la oferta
    (`marketplace.scry.cl/<vendedor>/<carta>`), que es como `vendedor_de_url`
    lo recupera: `fact_precios` no tiene columna de vendedor y no hace falta.

    Una sola modalidad por vendedor, a propósito: acá se anota "cómo entrega
    este vendedor", no un catálogo de opciones.
    """
    __tablename__ = 'dim_vendedor_entrega'

    id = Column(Integer, primary_key=True, autoincrement=True)
    tienda_id = Column(Integer, ForeignKey('dim_tiendas.id'), nullable=False, index=True)
    vendedor = Column(String, nullable=False)

    # envio_domicilio | retiro_tienda | punto_despacho (ver src/db/entregas.py)
    modalidad = Column(String, nullable=False)
    costo = Column(Float, nullable=False, default=0.0, server_default=text("0"))
    gratis_desde = Column(Float, nullable=True)
    plazo_dias = Column(Integer, nullable=True)
    comuna = Column(String, nullable=True)
    # Cómo se coordina: "entrega en PiedraBruja los sábados", "responde por IG".
    nota = Column(String, nullable=True)

    tienda = relationship("Tienda")

    __table_args__ = (
        Index('uq_vendedor_entrega', 'tienda_id', 'vendedor', unique=True),
    )


class Carta(Base):
    """Dimensión de `fact_precios`: todo lo que alguna vez se salió a buscar.

    `tipo` distingue una carta de un token o emblema (`carta` | `token`, ver
    `src/db/wishlist.py`). Viaja desde la wishlist al sincronizar dimensiones
    y existe para que la analítica y el dashboard puedan separarlos sin
    adivinarlo por el nombre: un token no pertenece a ningún mazo.
    """
    __tablename__ = 'dim_cartas'
    id = Column(Integer, primary_key=True, autoincrement=True)
    nombre = Column(String, unique=True, nullable=False)
    mazo = Column(String, nullable=True)
    edicion_preferida = Column(String, nullable=True)
    tipo = Column(String, nullable=False, default="carta", server_default=text("'carta'"))

class Wishlist(Base):
    """Catálogo objetivo: qué cartas se salen a buscar en cada corrida.

    Reemplaza al diccionario `CARTAS_TARGET` que vivía en `main.py`. Es una
    tabla de configuración, no una dimensión de hechos: `dim_cartas` sigue
    siendo la dimensión a la que apunta `fact_precios`, y conserva cartas que
    ya salieron de la wishlist pero tienen historial de precios.

    Bajar `activa` a False saca la carta de las próximas corridas sin perder
    ni su historial ni el mazo al que pertenecía.

    Los **tokens y emblemas** entran por la misma tabla con `tipo = "token"`:
    para el pipeline son una cosa más que buscar en cada tienda. Lo que los
    distingue es que no pertenecen a un mazo —los genera cualquier carta con
    el efecto— y por eso llevan `generado_por` en vez de `mazo`: un texto
    libre con las cartas que los producen ("Swan Song"; "Spawnbed Protector,
    Warping Wail"). Es informativo, para saber por qué está en la lista.

    El nombre de un token se guarda con la marca puesta, como lo escribe Card
    Kingdom (`Bird Token`, `Elephant Token // Zombie Token`, `Ral, Crackling
    Wit Emblem`): `agregar_a_wishlist` lo canoniza, y esa marca es lo que
    hace que los extractores lo comparen como token (`src/utils/tokens.py`).
    """
    __tablename__ = 'dim_wishlist'
    id = Column(Integer, primary_key=True, autoincrement=True)
    carta_nombre = Column(String, unique=True, nullable=False)
    # A qué mazos pertenece ya no vive acá sino en `dim_mazo_carta` (2026-11-08):
    # una carta puede estar en varios mazos, de varias personas.
    # carta | token (los emblemas son tokens). Ver `src/db/wishlist.py`.
    tipo = Column(String, nullable=False, default="carta", server_default=text("'carta'"))
    # Solo para tokens: qué cartas lo generan. Texto libre, informativo… salvo
    # que ahora también es el camino a Scryfall: de la carta generadora sale el
    # token exacto, y de ahí sus impresiones (`dim_token_impresion`).
    generado_por = Column(String, nullable=True)

    # Quién es este token, en una línea: "Plant 0/2 · Token Creature — Plant".
    # El nombre no lo identifica —hay Plants 0/1, 0/2 y 1/1— y sin la ficha no
    # hay forma de mirar el tablero y saber si la oferta que ganó es la buscada.
    ficha = Column(String, nullable=True)
    # `oracle_id` de Scryfall: es lo que agrupa al MISMO token entre sets, y con
    # él se vuelven a pedir sus impresiones sin repetir la identificación.
    scryfall_oracle_id = Column(String, nullable=True)
    # Solo para tokens: si Scryfall tiene una CARTA con el mismo nombre (el
    # Offspring de "Coruscation Mage" es un token "Coruscation Mage"). Como
    # varias tiendas publican los tokens pelados, ahí la edición es lo único
    # que los separa, y el set padre del token es el de la carta: con esto la
    # analítica deja de aceptar el padre fuera de Card Kingdom.
    token_homonimo = Column(Boolean, nullable=False, default=False, server_default=text("0"))
    # Seguir o no la carta, para todos. Desde el 2026-11-08 "ya la compré" de una
    # carta de mazo es de la persona (`dim_coleccion`), no de la carta: comprar tu
    # Sol Ring no apaga el que necesita el mazo de un amigo. Para una carta
    # suelta (sin mazo) o un token, sigue siendo el único interruptor.
    # server_default además del default de Python: así una fila insertada con
    # SQL directo (seed, consola de sqlite) tampoco queda con `activa` en NULL.
    activa = Column(Boolean, nullable=False, default=True, server_default=text("1"))
    # La apagó un mazo borrado (`borrar_mazo`), no una persona (2026-12-07). Volver a
    # importar un mazo que la trae la reactiva sola; la apagada a mano sigue apagada.
    # Cualquier interruptor a mano la limpia: la decisión de la persona manda.
    apagada_por_mazo = Column(Boolean, nullable=False, default=False, server_default=text("0"))


class Mazo(Base):
    """Un mazo: su nombre, su dueño, de dónde se importó y su interruptor.

    Hasta el 2026-11-08 era solo el interruptor de un nombre de `dim_wishlist.mazo`;
    ahora es la entidad, y sus cartas están en `dim_mazo_carta`.

    El interruptor es un flag aparte y no un "desactivar todas sus cartas" en
    lote porque dicen algo distinto: "ya la compré" es de la persona
    (`dim_coleccion`) y apagar el mazo es "este mazo no me importa por ahora".
    Encendido de nuevo, cada carta queda como estaba. Los tokens no tienen mazo
    y no los alcanza.

    Como `dim_tiendas.activa`, es configuración y no historial: apagarlo saca
    sus cartas también del carrito armado con corridas ya cargadas.
    """
    __tablename__ = 'dim_mazo'
    id = Column(Integer, primary_key=True, autoincrement=True)
    nombre = Column(String, unique=True, nullable=False)
    activo = Column(Boolean, nullable=False, default=True, server_default=text("1"))
    # De quién es (2026-11-08). Es una etiqueta, no un usuario: la app no tiene
    # cuentas. Decide de quién es la necesidad: una carta está pendiente para
    # el dueño de cada mazo que la trae, hasta que esté en SU colección.
    # El default es "Pepe" desde el 2026-11-15 (antes "Yo"). El `server_default` de la
    # base sigue en 'Yo' a propósito: cambiarlo en SQLite exige reconstruir la tabla, y
    # `dim_mazo_carta` le apunta con ON DELETE CASCADE. El ORM siempre manda el valor.
    dueno = Column(String, nullable=False, default="Pepe", server_default=text("'Yo'"))
    # De dónde se importó (Moxfield, Archidekt): volver a importar desde la
    # misma URL sincroniza el mazo en vez de crear otro.
    fuente_url = Column(String, nullable=True)
    # Cuándo se marcó como armado (F3, 2026-11-15); None es "en diseño". Al marcarlo, sus
    # cartas pasan a la colección del dueño como una lista de origen `mazo`, y quedan como
    # una foto: si el mazo cambia después, no se tocan hasta volver a marcarlo.
    armado_utc = Column(DateTime(timezone=True), nullable=True)
    # F4: el bracket según Moxfield (`autoBracket`) y el que declaró el dueño allá (`bracket`).
    # Nulos si el mazo no viene de Moxfield o no se ha vuelto a importar desde la F4.
    bracket_moxfield = Column(Integer, nullable=True)
    bracket_declarado = Column(Integer, nullable=True)
    # Fase 4 (2026-12-08): el dueño lo comparte. Cualquiera que entró a la app lo abre (solo
    # lectura) por su enlace o en «Públicos»; nunca se ve sin cuenta. Privado por defecto.
    publico = Column(Boolean, nullable=False, default=False, server_default=text("0"))
    # «Yo la tengo» (2026-12-08): el dueño deja que quien mira el mazo compartido vea cuáles de las
    # cartas que le faltan tiene él, para ofrecérselas. Lo activa al compartir; apagado por defecto.
    pide_ofertas = Column(Boolean, nullable=False, default=False, server_default=text("0"))
    # El comandante elegido a mano (2026-12-07, `src/mazos.py`: `cambiar_comandantes`): una lista
    # JSON de nombres. Volver a importar desde la fuente la respeta; None es "el de la fuente".
    comandantes_elegidos = Column(Text, nullable=True)


class MazoEntrada(Base):
    """La lista completa de un mazo, como la trae la fuente (F3 de `coleccion-mazos.md`).

    `dim_mazo_carta` es el vínculo con la wishlist (qué buscar), por nombre, sin
    cantidades ni básicas, y no se toca. Esto es el mazo como objeto de juego: cada carta
    con su sección, su cantidad (las básicas incluidas) y, cuando la fuente la da, su
    impresión y acabado, que es lo que pasa a la colección al marcarlo como armado.
    Se reemplaza entera cada vez que se importa el mazo, salvo la impresión de lo que el
    usuario corrigió a mano (`editada`), que se respeta.
    """
    __tablename__ = 'dim_mazo_entrada'
    id = Column(Integer, primary_key=True, autoincrement=True)
    mazo_id = Column(Integer, ForeignKey('dim_mazo.id', ondelete='CASCADE'), nullable=False, index=True)
    seccion = Column(String, nullable=False)      # comandante | mainboard | sideboard | considerando
    carta_nombre = Column(String, nullable=False)  # como en Scryfall; sin FK: las básicas no están en la wishlist
    cantidad = Column(Integer, nullable=False)
    scryfall_id = Column(String, nullable=True)   # None si la fuente no da la impresión (Archidekt, texto sin set)
    set_code = Column(String, nullable=True)
    numero = Column(String, nullable=True)
    acabado = Column(String, nullable=False, default="nonfoil")  # nonfoil | foil | etched
    idioma = Column(String, nullable=True)
    proxy = Column(Boolean, nullable=False, default=False)
    # Corregida a mano (otra impresión, acabado o idioma): volver a importar no la pisa.
    editada = Column(Boolean, nullable=False, default=False, server_default=text("0"))


class MazoCarta(Base):
    """Qué cartas trae cada mazo: la relación muchos a muchos con la wishlist.

    Hasta el 2026-11-08 cada carta tenía UN mazo (`dim_wishlist.mazo`), y al
    importar el mazo de un amigo las cartas que ya estaban quedaban con el tuyo:
    se perdía que él también las necesitaba. Con esta tabla una carta está en
    todos los mazos que la traen.

    `en_mazo` en falso es "salió del mazo" al volver a importarlo: deja de
    pedirse por ese mazo, pero la fila queda y, si la carta vuelve, vuelve con
    ella. No se borra porque el mazo de Moxfield cambia seguido y la historia
    de qué se sacó también sirve.
    """
    __tablename__ = 'dim_mazo_carta'
    __table_args__ = (UniqueConstraint('mazo_id', 'carta_nombre', name='uq_mazo_carta'),)
    id = Column(Integer, primary_key=True, autoincrement=True)
    mazo_id = Column(Integer, ForeignKey('dim_mazo.id', ondelete='CASCADE'), nullable=False)
    carta_nombre = Column(String, ForeignKey('dim_wishlist.carta_nombre'), nullable=False, index=True)
    # comandante | mainboard | sideboard | considerando (`src/mazos.py`); None si
    # entró a mano o es de antes de esta tabla.
    seccion = Column(String, nullable=True)
    en_mazo = Column(Boolean, nullable=False, default=True, server_default=text("1"))


class Coleccion(Base):
    """Qué cartas ya tiene cada persona: el "ya la compré" de una carta de mazo.

    Es de la persona y no del mazo porque una copia alcanza para todos sus
    mazos (decisión del usuario, 2026-11-08: la carta se mueve entre mazos). Y no
    es de la carta porque eso era lo que fallaba: comprar tu copia apagaba la
    necesidad del mazo de un amigo.
    """
    __tablename__ = 'dim_coleccion'
    __table_args__ = (UniqueConstraint('dueno', 'carta_nombre', name='uq_coleccion'),)
    id = Column(Integer, primary_key=True, autoincrement=True)
    dueno = Column(String, nullable=False)
    carta_nombre = Column(String, ForeignKey('dim_wishlist.carta_nombre'), nullable=False)
    desde_utc = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class Copia(Base):
    """Una copia (o varias iguales) de la colección de una persona: F2 de `coleccion-mazos.md`.

    `dim_coleccion` dice solo "esta persona tiene esta carta", marcado a mano por
    nombre; esto es lo que de verdad tiene: qué impresión, cuántas, en qué acabado,
    idioma y estado, y de dónde vino (una exportación de ManaBox, un mazo armado o una
    carta suelta). Las dos cuentan como "ya la tiene" para la wishlist (`src/db/wishlist.py`).

    Una lista de ManaBox o de un mazo armado (`origen`, `lista`) se **reemplaza entera**
    al volver a importarla o armarla: es una foto, no un cambio. Por eso la fila no tiene
    historia propia. La lista «Sueltas» (`origen` manual) no se reemplaza: suma.

    `scryfall_id` no es clave foránea: el catálogo vive en otro archivo
    (`catalogo_scryfall.db`). Lo necesario para mostrar la copia sin el catálogo
    (nombre, set, número) va copiado acá.
    """
    __tablename__ = 'dim_copia'
    __table_args__ = (
        UniqueConstraint('dueno', 'origen', 'lista', 'scryfall_id', 'acabado', 'idioma', 'estado',
                         'proxy', 'firmada', 'alterada', 'mal_impresa', name='uq_copia'),
    )
    id = Column(Integer, primary_key=True, autoincrement=True)
    dueno = Column(String, nullable=False, index=True)
    origen = Column(String, nullable=False)      # manabox | mazo (un mazo armado) | manual (carta suelta)
    lista = Column(String, nullable=False)       # el archivo de ManaBox, el nombre del mazo o «Sueltas»
    scryfall_id = Column(String, nullable=False)
    oracle_id = Column(String, nullable=True)    # None si el catálogo no la conocía al importar
    carta_nombre = Column(String, nullable=False, index=True)  # como en Scryfall y la wishlist
    set_code = Column(String, nullable=False)
    set_nombre = Column(String, nullable=False, default="")
    numero = Column(String, nullable=False)
    acabado = Column(String, nullable=False)     # nonfoil | foil | etched (como Scryfall)
    idioma = Column(String, nullable=False)      # en, es... (como Scryfall)
    estado = Column(String, nullable=False)      # NM | LP | MP | HP | DM (`ESTADOS_TITULO`)
    cantidad = Column(Integer, nullable=False)
    # Un proxy no es "ya la tengo": no cuenta para la wishlist.
    proxy = Column(Boolean, nullable=False, default=False)
    firmada = Column(Boolean, nullable=False, default=False)
    alterada = Column(Boolean, nullable=False, default=False)
    mal_impresa = Column(Boolean, nullable=False, default=False)
    precio_compra = Column(Float, nullable=True)
    moneda_compra = Column(String, nullable=True)
    agregada_utc = Column(DateTime(timezone=True), nullable=True)   # cuándo la agregó a ManaBox
    importada_utc = Column(DateTime(timezone=True), nullable=False,
                           default=lambda: datetime.now(timezone.utc))


class Persona(Base):
    """Una persona del sistema: dueña de mazos, de una colección y de sus compras.

    Hasta el 2026-11-21 el dueño era solo una etiqueta de texto (`dim_mazo.dueno`,
    `dim_copia.dueno`...), y esas columnas siguen siéndolo: apuntarles con una clave foránea
    obligaba a reconstruir `dim_wishlist` y `dim_mazo`, que chocan con las FK que les apuntan
    (`catalogo.md`). Esta tabla es la lista de personas que la app ofrece (el "quién soy" de la
    barra y el "¿quién la compró?") y guarda el **correo**, que es la llave con que una cuenta
    de verdad (la etapa en la nube) se reconocerá con su persona.
    """
    __tablename__ = 'dim_persona'
    id = Column(Integer, primary_key=True, autoincrement=True)
    nombre = Column(String, nullable=False, unique=True)   # el mismo texto que `dueno` en las otras tablas
    correo = Column(String, nullable=True, unique=True)
    creada_utc = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class SolicitudAcceso(Base):
    """Alguien entró con una cuenta de Google que no está registrada (2026-12-07).

    Pedido del usuario al compartir la app: que los amigos no tengan que darle su correo antes.
    Cualquiera entra con su Gmail y queda aquí **pendiente**; el administrador la aprueba
    (eligiendo con qué nombre queda en `dim_persona`) o la rechaza. Una rechazada no vuelve a
    avisar: si se equivocó, la aprueba igual desde la lista. Ver `cuentas.md`.
    """
    __tablename__ = 'dim_solicitud_acceso'
    id = Column(Integer, primary_key=True, autoincrement=True)
    correo = Column(String, nullable=False, unique=True)
    # El nombre que Google trae en la cuenta: una sugerencia, el nombre lo elige el administrador.
    nombre_google = Column(String, nullable=True)
    estado = Column(String, nullable=False, default="pendiente")   # pendiente | aprobada | rechazada
    creada_utc = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    # Cada vez que vuelve a intentar entrar: el administrador ve si sigue esperando.
    ultimo_intento_utc = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    resuelta_utc = Column(DateTime(timezone=True), nullable=True)
    persona = Column(String, nullable=True)   # con qué nombre quedó, si se aprobó


class TokenImpresion(Base):
    """Qué impresiones **son** el token que busca la wishlist.

    El nombre no identifica a un token: identifica a una familia. "Plant Token"
    agrupa al 0/1 de Zendikar, al 0/2 de Ixalan y al 1/1 de Karlov Manor, y el
    filtro de nombre —que es correcto— los acepta a los tres. Como el ranking se
    queda con el más barato, terminabas comprando el Plant equivocado: medido el
    2026-09-17, ganaba un `TBFZ` a $300 mientras el que servía (el 0/2 de
    Dowsing Dagger) estaba a $500 en oasisgames.

    Lo que sí lo identifica es su **impresión**, y eso las tiendas sí lo
    publican: `TXLN`, "Ixalan Tokens", "Ixalan". Cada fila es una impresión
    aceptada, con los alias con los que la nombra cada tienda:

    * `set_code` / `set_nombre`: el set de tokens de Scryfall (`TXLN`,
      "Ixalan Tokens"), que es como lo escriben el marketplace, catlotus y
      magic4ever.
    * `padre_code` / `padre_nombre`: el set principal (`XLN`, "Ixalan"), que es
      como lo escribe Card Kingdom.

    Se siembran desde Scryfall (`src/identidad_tokens.py`) a partir de
    `generado_por`, y `aceptada` deja apagar una a mano sin borrarla: es
    configuración, así que apagarla re-evalúa también las corridas ya cargadas.

    Un token **sin ninguna fila** se comporta como antes: gana el más barato.
    La tabla es una restricción que se agrega token por token, no un requisito.
    """
    __tablename__ = 'dim_token_impresion'

    id = Column(Integer, primary_key=True, autoincrement=True)
    # El nombre canónico de la wishlist ("Plant Token"), no un id: la wishlist
    # ya se identifica así en toda la app y el token puede volver a darse de
    # alta sin que su identidad se pierda.
    carta_nombre = Column(String, nullable=False, index=True)

    set_code = Column(String, nullable=False)
    set_nombre = Column(String, nullable=True)
    padre_code = Column(String, nullable=True)
    padre_nombre = Column(String, nullable=True)
    # Número de coleccionista, informativo: es lo que distingue dos tokens del
    # mismo set ("Plant" #6 y #7 de Ixalan Tokens serían dos oracle_id).
    numero = Column(String, nullable=True)

    aceptada = Column(Boolean, nullable=False, default=True, server_default=text("1"))

    __table_args__ = (
        Index('uq_token_impresion', 'carta_nombre', 'set_code', unique=True),
    )


class OfertaExcluida(Base):
    """Ofertas rechazadas a mano: "esta no es la que busco".

    Es la válvula de escape de lo que ninguna regla cubre: un título que el
    parser leyó mal, un vendedor que publica cualquier cosa, una impresión que
    la tienda etiquetó con el set equivocado. El filtro de impresiones
    (`dim_token_impresion`) resuelve el caso general de los tokens; esto
    resuelve el caso suelto, y sirve igual para cartas.

    La **clave** es la URL de la oferta cuando la tienda la publica, y la
    edición cuando no (catlotus no publica enlace). No se usa el precio: cambia
    solo y el rechazo se perdería en la corrida siguiente, que es justo cuando
    hace falta que siga puesto.

    `activa` en vez de borrar, como en la wishlist: un rechazo que se deshace
    deja constancia de que alguna vez se rechazó.
    """
    __tablename__ = 'dim_oferta_excluida'

    id = Column(Integer, primary_key=True, autoincrement=True)
    carta_nombre = Column(String, nullable=False, index=True)
    # El nombre de la tienda como lo muestra la analítica (`dim_tiendas.nombre`).
    tienda = Column(String, nullable=False)
    clave = Column(String, nullable=False)
    # Cómo se veía la oferta cuando se rechazó, para poder revisar la lista
    # después sin tener que ir a mirar la URL.
    etiqueta = Column(String, nullable=True)
    motivo = Column(String, nullable=True)
    creada_utc = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    activa = Column(Boolean, nullable=False, default=True, server_default=text("1"))
    # De quién es el rechazo (2026-12-07): cada persona decide qué ofertas no le sirven, y el
    # de una no saca la oferta del ranking de las demás. Los anteriores son del administrador.
    persona = Column(String, nullable=False, default="Pepe", server_default=text("'Pepe'"))   # = DUENO_POR_DEFECTO (src/db/wishlist.py)

    __table_args__ = (
        Index('uq_oferta_excluida', 'persona', 'carta_nombre', 'tienda', 'clave', unique=True),
    )


class OfertaImpresion(Base):
    """Tu veredicto sobre si una publicación es una impresión concreta.

    Lo usa la búsqueda puntual (`src/busqueda.py`) cuando se pide una impresión
    por su nombre alternativo ("Dwight Schrute, Hay King" = Heliod SLD #2165).
    La clasificación automática no puede decidir cuando la tienda publica la
    edición sin el número: paytowin y cardnexus venden "Heliod [Secret Lair
    Drop]" y Heliod tiene dos Secret Lair, la #214 y la #2165. Abrir el enlace
    lo resuelve, y esta tabla guarda la respuesta para la próxima búsqueda.

    No es `dim_oferta_excluida` porque esa es por carta: rechazar el SLD #214 de
    paytowin ahí lo sacaría también buscando "cualquier Heliod", donde sí vale.
    Y porque acá hace falta decir también que **sí** es (`es_la_impresion`).

    La **clave** es la URL sin query: en Shopify cada variante (NM, foil) es un
    `?variant=` del mismo producto, que es una sola impresión. Sin URL, el
    título (catlotus): la edición sola no alcanza, que es justo el problema.
    """
    __tablename__ = 'dim_oferta_impresion'

    id = Column(Integer, primary_key=True, autoincrement=True)
    carta_nombre = Column(String, nullable=False)
    set_code = Column(String, nullable=False)
    numero = Column(String, nullable=False)
    tienda = Column(String, nullable=False)
    clave = Column(String, nullable=False)
    es_la_impresion = Column(Boolean, nullable=False)
    # De quién es el veredicto (2026-12-07), como los rechazos: cada persona decide por la suya.
    persona = Column(String, nullable=False, default="Pepe", server_default=text("'Pepe'"))   # = DUENO_POR_DEFECTO (src/db/wishlist.py)
    # Cómo se veía la oferta, para revisar la lista sin abrir la URL.
    etiqueta = Column(String, nullable=True)
    creada_utc = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))

    __table_args__ = (
        Index(
            'uq_oferta_impresion',
            'persona', 'carta_nombre', 'set_code', 'numero', 'tienda', 'clave', unique=True,
        ),
    )


class TasaCambio(Base):
    """Historial de la tasa CLP/USD de referencia (SCD por fecha de vigencia).

    La tasa dejó de ser una constante en `src/config.py` porque el benchmark de
    Card Kingdom se convierte a CLP en el momento de extraer: cada corrida debe
    quedar convertida con la tasa que regía ESE día, y una constante estática
    reescribía implícitamente la historia cada vez que se editaba.

    Vigencia abierta hacia adelante: la tasa aplicable a una fecha es la de la
    fila más reciente con `fecha_vigencia <= fecha`. Registrar una tasa nueva
    es insertar una fila, nunca actualizar la anterior.
    """
    __tablename__ = 'dim_tasa_cambio'
    id = Column(Integer, primary_key=True, autoincrement=True)
    fecha_vigencia = Column(Date, unique=True, index=True, nullable=False)
    valor_clp = Column(Float, nullable=False)


class Ejecucion(Base):
    """Una corrida del pipeline: el contexto con el que se cargaron sus hechos.

    `ejecucion_id` ya existía como **dimensión degenerada** —un string suelto
    dentro de `fact_precios`— y eso dejaba sin lugar dos datos que solo tienen
    sentido a nivel de corrida:

    * **`tasa_usd_clp`**: la tasa con la que se convirtió el benchmark de Card
      Kingdom ESE día. `fact_precios` guarda el precio ya convertido a CLP, así
      que sin este campo no hay forma de saber con qué vara se midió una corrida
      vieja, y el dashboard termina comparándola contra la tasa de hoy (el
      *pendiente conocido* de las Reglas de Negocio #3).
    * **`estado`**: si la corrida se completó o quedó a medias. Una tienda que
      responde parcialmente igual avanza su snapshot vigente, y las cartas que
      faltaron desaparecen del dashboard sin aviso; registrar el estado es el
      primer paso para poder descartar esas corridas.

    El orden lexicográfico de `ejecucion_id` (`YYYYMMDD_HHMMSS`, UTC) sigue
    siendo el criterio cronológico de las consultas analíticas: por eso es la
    clave primaria y no hay un id subrogado que invite a ordenar por otra cosa.
    """
    __tablename__ = 'dim_ejecucion'

    ejecucion_id = Column(String, primary_key=True)
    inicio_utc = Column(DateTime(timezone=True), nullable=False)
    fin_utc = Column(DateTime(timezone=True), nullable=True)

    # NULL solo en las corridas anteriores a esta tabla: no se registró con qué
    # tasa se convirtieron y no se puede inventar hacia atrás.
    tasa_usd_clp = Column(Float, nullable=True)

    # en_curso | ok | parcial | fallida | historica (backfill previo a la tabla)
    estado = Column(String, nullable=False, default="en_curso", server_default=text("'en_curso'"))

    tiendas_pedidas = Column(Integer, nullable=True)
    tiendas_con_datos = Column(Integer, nullable=True)
    filas_cargadas = Column(Integer, nullable=True)

    # completa | seleccion: si la corrida recorrió las tiendas activas o un
    # subconjunto elegido a mano (`--tienda`, o el selector del dashboard).
    modo = Column(String, nullable=True)

    # Fecha del pricelist de Card Kingdom con el que se midió ESTA corrida (el
    # `meta.created_at` del archivo). Existe porque `fecha_extraccion` de las
    # filas de CK dice cuándo corrió el pipeline, no de cuándo son los precios:
    # con el pase de Cloudflare vencido la corrida sigue con el caché viejo
    # (Reglas #1) y el benchmark parecía fresco cuando tenía dos semanas. Solo
    # el día: la hora del pricelist va en una zona que CK no declara.
    benchmark_fecha = Column(Date, nullable=True)

    # El proceso que corre esta corrida: el cerrojo entre procesos pregunta si
    # sigue vivo en vez de adivinarlo por la edad (Reglas #8). NULL en las
    # corridas anteriores a la columna, que siguen con la regla de la edad.
    pid = Column(Integer, nullable=True)


class CorridaTienda(Base):
    """Cómo le fue a cada tienda en cada corrida: la salud, no los precios.

    `dim_ejecucion.estado` dice si la corrida completa quedó a medias, pero el
    daño real es por tienda: una que responde **parcialmente** —trae 30 de 130
    cartas porque la bloquearon a mitad de camino— se convierte igual en "lo
    vigente" de esa tienda, y las 100 que faltaron desaparecen del dashboard sin
    aviso (Reglas de Negocio #2).

    Con `cartas_buscadas` y `cartas_con_oferta` la analítica puede comparar la
    cobertura de una corrida contra la mejor que esa misma tienda logró, y
    descartar la degradada en favor del último snapshot sano. La razón entre
    ambas se normaliza sola cuando la wishlist crece, que es justo lo que hace
    inútil comparar cantidades absolutas entre corridas lejanas.

    Ojo con lo que **no** es: una tienda sin stock real de nada tiene cobertura
    baja legítimamente. Por eso la comparación es contra su propia historia y no
    contra las demás tiendas.
    """
    __tablename__ = 'fact_corrida_tienda'

    ejecucion_id = Column(
        String, ForeignKey('dim_ejecucion.ejecucion_id'), primary_key=True
    )
    tienda_id = Column(Integer, ForeignKey('dim_tiendas.id'), primary_key=True)

    cartas_buscadas = Column(Integer, nullable=False)
    cartas_con_oferta = Column(Integer, nullable=False)
    ofertas = Column(Integer, nullable=False)

    ejecucion = relationship("Ejecucion")
    tienda = relationship("Tienda")


class HistorialPrecio(Base):
    """Grano: **una oferta por corrida, tienda, impresión y precio.**

    Explícito porque antes no lo era, y sin declararlo no había forma de
    distinguir dos copias en stock de una fila duplicada por la extracción: la
    base traía 607 filas idénticas en todos sus campos, precio incluido. El
    índice único de más abajo es lo que fija el grano; `stock` lleva ahora la
    multiplicidad que esas filas repetidas insinuaban.

    **El precio forma parte del grano a propósito.** La tentación es agregar por
    impresión y quedarse con el mínimo —que es lo que la analítica termina
    haciendo—, pero eso borraría la dispersión real del mercado: catlotus lista
    10 copias de `Defile [Dominaria United] NM` entre $750 y $4.150, y en el
    marketplace cada vendedor pone su precio para la misma carta. Con el precio
    dentro de la clave se colapsa solo lo que es literalmente indistinguible
    (2.595 filas del histórico se habrían perdido; así se pierden 607).
    """
    __tablename__ = 'fact_precios'
    id = Column(Integer, primary_key=True, autoincrement=True)
    ejecucion_id = Column(
        String, ForeignKey('dim_ejecucion.ejecucion_id'), index=True, nullable=False
    )
    carta_id = Column(Integer, ForeignKey('dim_cartas.id'), nullable=False)
    tienda_id = Column(Integer, ForeignKey('dim_tiendas.id'), nullable=False)
    
    # Columnas normalizadas
    edicion = Column(String)
    idioma = Column(String(2))
    acabado = Column(String(10))
    estado = Column(String(10))
    variantes = Column(String)
    
    precio_clp = Column(Float, nullable=False)

    # Copias disponibles de esta oferta. NULL cuando la tienda no publica la
    # cantidad (solo dice "disponible"): NULL es "no lo sabemos", 0 nunca se
    # carga porque las ofertas sin stock se descartan en el extractor.
    stock = Column(Integer, nullable=True)

    # Enlace directo a la oferta. Sin esto el reporte dice a qué precio está la
    # carta pero no dónde comprarla, y en el marketplace —donde cada fila es de
    # un vendedor distinto— era imposible llegar a la publicación.
    url_oferta = Column(String, nullable=True)

    # UTC con zona explícita: `utcnow()` está deprecado y devolvía un naive que
    # el dashboard restaba contra hora local, inventando 4 h de antigüedad.
    fecha_extraccion = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

    __table_args__ = (
        # El grano, hecho cumplir por la base. Va como índice único y no como
        # UNIQUE de tabla porque en SQLite agregar una restricción a una tabla
        # existente obliga a reconstruirla, y un índice se crea en el lugar.
        Index(
            'uq_fact_precios_grano',
            'ejecucion_id', 'tienda_id', 'carta_id',
            'edicion', 'idioma', 'acabado', 'estado', 'variantes', 'precio_clp',
            unique=True,
        ),
        # La consulta analítica arranca con un MAX(ejecucion_id) agrupado por
        # tienda sobre la tabla completa. Con ~3.200 filas por corrida diaria
        # eso es un scan que crece todos los días.
        Index('ix_fact_precios_tienda_ejecucion', 'tienda_id', 'ejecucion_id'),
        Index('ix_fact_precios_carta', 'carta_id'),
    )

    # Relaciones ORM
    carta = relationship("Carta")
    tienda = relationship("Tienda")
    ejecucion = relationship("Ejecucion")

class Busqueda(Base):
    """Una búsqueda puntual de una carta, con lo que trajeron las tiendas.

    Es la memoria de "¿cuánto salía esta carta cuando la busqué?": la búsqueda
    puntual (`src/busqueda.py`) no escribe precios en `fact_precios` —no es una
    corrida ni toca la wishlist—, así que sin esta tabla cada consulta se perdía
    al reiniciar el servidor y no había con qué comparar.

    Se guarda la extracción **cruda** (`registros_json`, lo que devolvieron los
    extractores) y no solo el resultado: medirla de nuevo con la configuración
    de hoy (veredictos, comisión, entrega) compara el mercado de entonces con el
    de ahora con la misma vara. El resumen (`mejor_*`) es el de ese momento, para
    listar el historial sin volver a medir cada fila.

    La carta buscada se identifica por nombre de Oracle **más impresión** pedida
    (`set_code`, `numero`): "Dwight Schrute, Hay King" y "cualquier Heliod" son
    búsquedas distintas aunque compartan `carta_nombre`.
    """
    __tablename__ = 'fact_busqueda'

    id = Column(String, primary_key=True)
    creada_utc = Column(DateTime(timezone=True), nullable=False)
    terminada_utc = Column(DateTime(timezone=True), nullable=True)
    # web | telegram: de dónde vino el pedido.
    origen = Column(String, nullable=False)
    # Lo que se escribió, tal cual ("dwight schrute"): Scryfall acepta tipeos.
    pedido = Column(String, nullable=False)
    carta_nombre = Column(String, nullable=False, index=True)
    set_code = Column(String, nullable=True)
    numero = Column(String, nullable=True)
    # `CartaResuelta` serializada: nombres alternos, impresión, otros números.
    carta_json = Column(Text, nullable=False)
    tiendas = Column(Integer, nullable=False)
    tasa_usd_clp = Column(Float, nullable=False)
    benchmark_fecha = Column(Date, nullable=True)
    # ok | fallida
    estado = Column(String, nullable=False)
    error = Column(String, nullable=True)
    registros_json = Column(Text, nullable=True)
    errores_json = Column(Text, nullable=True)
    mejor_tienda = Column(String, nullable=True)
    mejor_precio_total = Column(Float, nullable=True)
    mejor_dolar_efectivo = Column(Float, nullable=True)
    ofertas = Column(Integer, nullable=True)

    __table_args__ = (
        Index('ix_fact_busqueda_creada', 'creada_utc'),
    )


class ConsultaTienda(Base):
    """Lo que trajo **una tienda** para **una carta** en una búsqueda puntual (2026-12-06).

    Es una memoria de corto plazo, no historia: con la app abierta a amigos, varios pueden buscar
    la misma carta en la misma hora, y cada búsqueda salía a todas las tiendas (Arquitectura #5:
    para no cargar las tiendas se pide menos). Mientras la fila esté vigente
    (`HORAS_VIGENCIA_CONSULTA`, `src/busqueda.py`) la búsqueda la reusa en vez de volver a
    preguntar. Una fila por carta y tienda: se reemplaza, no se acumula (el historial de
    búsquedas es `fact_busqueda`).

    `consultas` son los nombres con que se le preguntó a la tienda: si Scryfall suma un nombre
    alterno, la fila ya no responde la misma pregunta y no se usa. Solo se guarda la tienda que
    respondió **completa** (sin fallos ni abandono): una tienda bloqueada no se recuerda como
    "sin stock".
    """
    __tablename__ = 'cache_consulta_tienda'

    carta_nombre = Column(String, primary_key=True)
    tienda_url = Column(String, primary_key=True)   # normalizada (`normalizar_url`)
    consultas = Column(Text, nullable=False)        # JSON: lista de nombres consultados
    registros_json = Column(Text, nullable=False)   # lo que devolvió el extractor, crudo
    consultada_utc = Column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        Index('ix_cache_consulta_tienda_fecha', 'consultada_utc'),
    )


class Compra(Base):
    """Una compra registrada con "La compré" desde una oferta (2026-11-21, `compras.md`).

    Es historia, como `fact_precios`: guarda lo que valía todo **ese día** (el costo real de la
    oferta, la referencia de Card Kingdom, la tasa y el Dólar Efectivo medido por
    `dolar_efectivo.medir_oferta`), porque la oferta se va y la tasa cambia. No se edita ni se
    borra: una compra registrada por error se **anula** (`anulada_utc`), y al anularla sale de
    la colección lo que había sumado.

    Los importes son **por unidad**; `cantidad` multiplica. `pagado` es lo que la persona dice
    que pagó (por defecto, el costo real): un descuento o un regateo cambia lo que gastó, no lo
    que valía la oferta.
    """
    __tablename__ = 'fact_compra'
    id = Column(Integer, primary_key=True, autoincrement=True)
    comprada_utc = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    persona = Column(String, nullable=False, index=True)       # `dim_persona.nombre`, como `dueno`
    carta_nombre = Column(String, nullable=False, index=True)
    tienda_id = Column(Integer, ForeignKey('dim_tiendas.id'), nullable=False, index=True)
    pedido = Column(String, nullable=False)                     # la tienda, o "marketplace · vendedor"
    url_oferta = Column(String, nullable=True)
    edicion = Column(String, nullable=True)                     # como la publicó la tienda
    idioma = Column(String(3), nullable=True)
    acabado = Column(String(10), nullable=True)
    estado = Column(String(10), nullable=True)
    cantidad = Column(Integer, nullable=False, default=1)
    precio_publicado = Column(Float, nullable=False)
    costo_real = Column(Float, nullable=False)                  # Precio_Total_CLP de la oferta ese día
    pagado = Column(Float, nullable=False)
    precio_ck_clp = Column(Float, nullable=True)                # la referencia de Card Kingdom, en CLP
    ck_usd = Column(Float, nullable=True)
    tasa = Column(Float, nullable=True)
    dolar_efectivo = Column(Float, nullable=True)               # de lo pagado
    comparabilidad = Column(String, nullable=True)
    canasta = Column(Integer, nullable=True)                    # el supuesto con que se prorrateó la entrega
    # Qué entró a la colección: una copia (con la impresión del catálogo) o la marca "ya la tengo"
    # (`dim_coleccion`, para lo que el catálogo no conoce, como un token).
    destino = Column(String, nullable=False)                    # copia | marca
    scryfall_id = Column(String, nullable=True)
    set_code = Column(String, nullable=True)
    numero = Column(String, nullable=True)
    acabado_copia = Column(String(10), nullable=True)           # nonfoil | foil | etched (como Scryfall)
    anulada_utc = Column(DateTime(timezone=True), nullable=True)

    tienda = relationship("Tienda")


class GrupoWhatsapp(Base):
    """Un grupo de WhatsApp de compra y venta, y cuándo se importó por última vez.

    Los grupos no tienen API: se exporta el chat a mano desde el teléfono
    ("Exportar chat", sin archivos) y se importa el `.txt` (`src/whatsapp.py`).
    El grupo se reconoce por el nombre que WhatsApp pone en el archivo exportado.

    `importado_utc` es la base del recordatorio de exportar: los grupos medidos
    tienen **mensajes temporales de 7 días**, así que un mensaje publicado justo
    después de una importación se pierde para siempre si la siguiente llega más
    de una semana después (ver `src/analytics/whatsapp.py`).
    """
    __tablename__ = 'dim_grupo_whatsapp'

    id = Column(Integer, primary_key=True, autoincrement=True)
    nombre = Column(String, unique=True, nullable=False)
    importado_utc = Column(DateTime(timezone=True), nullable=False)
    # El mensaje más reciente del archivo: dice hasta cuándo llega lo importado.
    ultimo_mensaje_utc = Column(DateTime(timezone=True), nullable=True)
    mensajes = Column(Integer, nullable=False, default=0)


class ListaVenta(Base):
    """Una lista de cartas en venta publicada en un grupo (ManaBox o Moxfield).

    Es una oferta de **otra forma** que las de las tiendas, y por eso no va a
    `fact_precios`: el precio no viene por carta sino como un factor sobre Card
    Kingdom ("CK750" = $750 por cada dólar de CK) o, en un mazo completo, como un
    monto por el lote. Se identifica por su URL, que el vendedor republica casi a
    diario: cada republicación actualiza `ultima_vez_utc`, que es la frescura de
    la oferta, y el factor (el vendedor puede cambiarlo).

    `tipo` separa las listas de cartas sueltas (`cartas`) de los mazos y lotes
    que se venden enteros (`mazo`): una carta de un mazo completo no se puede
    comprar sola, así que no compite con las tiendas.

    `autor` es como WhatsApp nombra a quien publicó: un teléfono o un nombre de
    contacto. Es un dato personal de un tercero: se muestra en la app del PC para
    poder escribirle y **no** viaja a la foto del móvil.
    """
    __tablename__ = 'dim_lista_venta'

    id = Column(Integer, primary_key=True, autoincrement=True)
    url = Column(String, unique=True, nullable=False)
    # manabox | moxfield
    fuente = Column(String, nullable=False)
    grupo_id = Column(Integer, ForeignKey('dim_grupo_whatsapp.id'), nullable=False)
    autor = Column(String, nullable=False)
    # cartas | mazo
    tipo = Column(String, nullable=False)
    # Pesos por dólar de Card Kingdom ("CK750"). NULL = el mensaje no lo dice.
    factor_ck = Column(Float, nullable=True)
    # Monto por el lote completo ("Precon Urza 70k"), solo en los mazos.
    precio_clp = Column(Float, nullable=True)
    # El texto del mensaje que la publicó, para entender la oferta sin abrir WhatsApp.
    texto = Column(Text, nullable=True)
    primera_vez_utc = Column(DateTime(timezone=True), nullable=False)
    ultima_vez_utc = Column(DateTime(timezone=True), nullable=False)
    # Lo que se supo al bajar la lista: su nombre, cuándo y si falló.
    nombre = Column(String, nullable=True)
    descargada_utc = Column(DateTime(timezone=True), nullable=True)
    error = Column(String, nullable=True)

    grupo = relationship("GrupoWhatsapp")


class CartaListaVenta(Base):
    """Las cartas de una lista en venta, tal como estaban en su última descarga.

    Se reemplazan enteras en cada descarga: una carta que el vendedor sacó de la
    lista es, casi siempre, una carta que ya vendió. `ck_usd` es el precio de
    Card Kingdom de **esa** impresión y acabado que trae la propia lista
    (ManaBox y Moxfield lo publican): es el que mira el vendedor al cobrar su
    factor, así que es la mejor estimación de lo que se va a pagar.
    """
    __tablename__ = 'fact_carta_lista_venta'

    id = Column(Integer, primary_key=True, autoincrement=True)
    lista_id = Column(Integer, ForeignKey('dim_lista_venta.id', ondelete='CASCADE'), nullable=False)
    carta_nombre = Column(String, nullable=False)
    set_code = Column(String, nullable=True)
    numero = Column(String, nullable=True)
    foil = Column(Boolean, nullable=False, default=False)
    cantidad = Column(Integer, nullable=False, default=1)
    ck_usd = Column(Float, nullable=True)

    __table_args__ = (
        Index('ix_fact_carta_lista_venta_lista', 'lista_id'),
    )


class PropuestaMazo(Base):
    """Lo que un amigo le propone al dueño de un mazo compartido (2026-12-08): «yo la tengo» (una
    carta que le falta y él tiene, para prestarla, cambiarla o venderla) o un cambio («saca esta,
    pon esta»). El dueño la acepta (un cambio aceptado se aplica al mazo) o la descarta; no se
    borra, para que el amigo vea qué pasó con lo que propuso. Se va con el mazo (CASCADE)."""
    __tablename__ = 'dim_propuesta_mazo'

    id = Column(Integer, primary_key=True, autoincrement=True)
    mazo_id = Column(Integer, ForeignKey('dim_mazo.id', ondelete='CASCADE'), nullable=False, index=True)
    autor = Column(String, nullable=False)                # `dim_persona.nombre`, como `dueno`
    tipo = Column(String(10), nullable=False)             # tengo | cambio
    pon = Column(String, nullable=True)                   # la carta que ofrece, o la que propone agregar
    saca = Column(String, nullable=True)                  # la que propone sacar (solo en un cambio)
    nota = Column(String, nullable=True)
    estado = Column(String(12), nullable=False, default="pendiente", server_default=text("'pendiente'"))
    creada_utc = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    resuelta_utc = Column(DateTime(timezone=True), nullable=True)
