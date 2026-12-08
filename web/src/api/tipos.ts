// Contrato con la API de Python (`src/api`). Si cambia una clave allá, cambia acá.

export type Evaluacion = 'conveniente' | 'mercado' | 'sobreprecio' | 'sin_referencia'

export interface Ejecucion {
  corriendo: boolean
  hubo: boolean
  inicio: string | null
  fin: string | null
  duracion_s: number
  codigo_salida: number | null
  cancelada: boolean
  exitosa: boolean
  fallida: boolean
}

export interface FrescuraTienda {
  tienda: string
  ultima: string
  horas: number
  benchmark: boolean
  atrasada: boolean
}

export interface Estado {
  ahora: string
  tasa: number | null
  cartas_activas: number
  frescura: {
    tiendas: FrescuraTienda[]
    datos_horas: number | null
    benchmark_fecha: string | null
    benchmark_dias: number | null
  }
  benchmark_viejo: boolean
  dias_benchmark_viejo: number
  datos_viejos: boolean
  horas_datos_viejos: number
  cache_ck: {
    horas: number | null
    fecha_pricelist: string | null
    desactualizada: boolean
    horas_frescura: number
  }
  pase: Pase
  corrida: Ejecucion
  corrida_externa: { ejecucion_id: string; inicio: string; modo: string | null } | null
  renovacion: Ejecucion
  encadenada: { pendiente: boolean }
  promociones: { tienda: string; pct: number; nota: string | null }[]
  tarea: {
    nombre: string
    existe: boolean
    estado: string | null
    hora: string | null
    proxima: string | null
    ultima: string | null
    ultima_fallo: boolean
    ultimo_resultado: number | null
  }
  flujo: {
    pase: 'ok' | 'renovar' | 'renovando'
    corrida: 'ok' | 'recomendada' | 'en_curso'
  }
  /** Grupos de WhatsApp que toca exportar antes de que se borren sus mensajes. */
  whatsapp?: GrupoWhatsapp[]
}

export interface Pase {
  existe: boolean
  archivo: string
  horas: number | null
  util: boolean
  vida_horas: number
}

export interface CartaCarrito {
  carta: string
  tipo: 'carta' | 'token'
  // Los mazos que la piden ("Urtet · Mazo de Pedro").
  mazo: string | null
  // A quiénes les falta, separados por coma ("Yo,Pedro"): con dos o más es compartida.
  necesitan?: string | null
  generado_por: string | null
  activa: number | null
  tienda: string
  pedido: string
  edicion: string | null
  idioma: string
  estado: string
  acabado: string
  precio: number
  descuento: number | null
  comision: number | null
  entrega_prorrateada: number | null
  precio_total: number
  precio_ck_clp: number | null
  ck_usd: number | null
  dolar_efectivo: number | null
  evaluacion: Evaluacion
  vs_minimo: number | null
  minimo_periodo: number | null
  preferencia: 'preferida' | 'más barata'
  comparabilidad: string
  stock: number | null
  url: string | null
  ficha: string | null
}

export interface Pedido {
  pedido: string
  cartas: number
  subtotal: number
  entrega: number
  total: number
}

export interface Carrito {
  tasa: number
  parametros: ParametrosCarrito
  umbrales: { conveniente: number; mercado: number }
  dias_historial: number
  cartas: CartaCarrito[]
  pedidos: Pedido[]
  total: Pedido | null
  conteo_evaluacion: Record<Evaluacion, number>
  cartas_activas: number
  vendedores_marketplace: { cartas: number; vendedores: number; sueltos: number }
  opciones: { mazos: string[]; tiendas: string[] }
  orden_preferencia: string[]
}

export interface ParametrosCarrito {
  canasta: number
  tolerancia: number
  incluir_inactivas: boolean
  tipo: 'carta' | 'token' | null
  mazos: string[]
  tiendas: string[]
}

export interface Oferta {
  tienda: string
  pedido: string
  edicion: string | null
  idioma: string
  estado: string
  acabado: string
  precio: number
  precio_total: number
  stock: number | null
  url: string | null
  elegible: boolean
  motivo_descarte: string
  es_benchmark: boolean
}

export interface OfertasCarta {
  carta: string
  tipo: string
  mazo: string | null
  generado_por: string | null
  ficha: string | null
  tasa: number | null
  ofertas: Oferta[]
}

export interface ProgresoTienda {
  nombre: string
  estado: 'en_espera' | 'buscando' | 'terminada'
  buscadas: number
  total: number
  fraccion: number
  cartas_con_stock: number
  ofertas: number
  bloqueos: number
  ultima_carta: string | null
}

export interface AvanceCorrida extends Ejecucion {
  origen: 'interfaz' | 'externa' | null
  externa: { ejecucion_id: string; inicio: string; modo: string | null } | null
  tiendas: ProgresoTienda[]
  resumen: { terminadas: number; total: number; cartas_con_stock: number; ofertas: number }
  avance: string | null
  log: string[]
  lineas_log: number
}

export interface AvanceSondeo extends Ejecucion {
  set_code: string | null
  tiendas: ProgresoTienda[]
  resumen: { terminadas: number; total: number; cartas_con_stock: number; ofertas: number }
  log: string[]
  lineas_log: number
}

export interface OfertaSondeo {
  fuente: string
  en_sistema: boolean | null
  numero: string | null
  carta: string
  titulo: string
  edicion: string | null
  acabado: string | null
  idioma: string | null
  estado: string | null
  precio: number | null
  stock: number | null
  url: string | null
  motivo: string | null
}

export interface CartaSondeo {
  numero: string
  carta: string
  rareza: string | null
  reimpresion: boolean
  usd: number | null
  usd_foil: number | null
  referencia: number | null
  publicaciones: number | null
  url: string | null
  ofertas: number
  mejor_precio: number | null
  mejor_fuente: string | null
  mejor_url: string | null
}

export interface CambioReferencia {
  numero: string
  carta: string
  antes: number
  ahora: number
  cambio_pct: number
}

export interface ComparacionSondeo {
  contra: string
  nuevas: OfertaSondeo[]
  idas: OfertaSondeo[]
  mediana_pct: number | null
  referencias: CambioReferencia[]
}

export interface DetalleSondeo {
  set_code: string
  set_nombre: string | null
  sondeo: string
  parcial: boolean
  guardados: string[]
  carpeta: string
  cartas: number
  cartas_con_oferta: number
  fichas: number
  fichas_con_publicaciones: number
  del_set: OfertaSondeo[]
  dudosas: OfertaSondeo[]
  referencia: CartaSondeo[]
  avisos: string[]
  comparacion: ComparacionSondeo | null
}

export interface SetsSondeados {
  sets: { set_code: string; ultimo: string }[]
}

export interface Renovacion extends Ejecucion {
  luego_correr: boolean
  log: string[]
  pase: Pase
}

export interface Tienda {
  nombre: string
  url: string
  activa: boolean
}

export interface Optimizacion {
  factible: boolean
  optimo: boolean
  total: number | null
  total_ranking: number | null
  ahorro: number | null
  cambios: number
  pedidos_posibles: number
  sin_oferta: string[]
  pedidos: Pedido[]
  asignacion: {
    pedido: string
    pedido_ranking: string | null
    carta: string
    edicion: string | null
    idioma: string
    estado: string
    acabado: string
    precio_efectivo: number
    sobreprecio: number | null
    cambio: boolean
    url: string | null
  }[]
}

export interface ResumenCarta {
  carta: string
  mazo: string | null
  tipo: string
  tienda: string
  fecha: string
  vigente: boolean
  precio_total: number
  dolar_efectivo: number | null
  evaluacion: Evaluacion
  minimo: number
  fecha_minimo: string
  tienda_minimo: string
  mediana: number
  maximo: number
  vs_minimo: number | null
  variacion_7d: number | null
  mejor_dolar_efectivo: number | null
  dias: number
}

export interface Movimiento {
  carta: string
  tipo: 'baja' | 'alza' | 'nueva' | 'sin oferta'
  tienda_anterior: string | null
  tienda: string | null
  precio_anterior: number | null
  precio_total: number | null
  variacion: number | null
  dolar_efectivo: number | null
  evaluacion: Evaluacion | null
  url: string | null
}

export interface Evolucion {
  fechas: string[]
  movimientos: Movimiento[]
  resumen: ResumenCarta[]
  por_defecto: string[]
  umbral: number
  umbral_conveniente: number
}

export interface PuntoSerie {
  fecha: string
  tienda: string
  edicion: string | null
  idioma: string
  estado: string
  acabado: string
  precio: number
  precio_total: number
  precio_ck_clp: number | null
  ck_usd: number | null
  dolar_efectivo: number | null
  evaluacion: Evaluacion
  comparabilidad: string
  url: string | null
}

export interface SaludTienda {
  tienda: string
  ultima_corrida: string
  cobertura_actual: number | null
  mejor_cobertura: number | null
  mediana_cobertura: number | null
  referencia_cobertura: number | null
  margen: number | null
  tendencia: number | null
  corridas: number
  descartadas: number
  diagnostico: string
}

export interface Salud {
  tiendas: SaludTienda[]
  por_dia: ({ fecha: string } & Record<string, number | string | null>)[]
  tiendas_grafico?: string[]
  umbral_cobertura: number
  ventana_cobertura?: number
  diagnosticos?: { caida: string; en_baja: string }
}

export type Situacion = 'compite' | 'confirmada' | 'sin_confirmar' | 'no_es_segun_tu' | 'otra_impresion' | 'sin_edicion' | 'rechazada' | 'descartada'

export interface CartaBuscada {
  nombre: string
  consultas: string[]
  impresion: { set_code: string; set_nombre: string; numero: string; nombre_alterno: string | null } | null
  // Solo una de las dos familias compite: 'ub' Universes Beyond, 'uw' Universes Within (lo que no es UB).
  grupo?: 'ub' | 'uw' | null
}

/** Una impresión de papel de la carta, para elegir la versión (la más reciente primero). */
export interface VersionCarta {
  set_code: string
  set_nombre: string
  numero: string
  ub: boolean
  // El nombre impreso cuando no es el de Oracle ("Rick, Steadfast Leader").
  nombre: string | null
  lanzada: string | null
}

export interface OfertaBuscada {
  tienda: string
  edicion: string | null
  idioma: string
  estado: string
  acabado: string
  precio: number
  precio_total: number | null
  ck_usd: number | null
  dolar_efectivo: number | null
  evaluacion: Evaluacion | null
  stock: number | null
  url: string | null
  clave: string
  titulo: string | null
  situacion: Situacion
  veredicto: boolean | null
  // Contra qué se midió, o por qué quedó sin referencia ("Showcase sin precio en Card Kingdom").
  comparabilidad?: string | null
  // Showcase, Borderless, Extended Art o Retro, si la tienda lo declara; "" si no.
  marco?: string
}

export interface Busqueda {
  id: string
  carta: CartaBuscada
  tiendas: number
  inicio: string
  error: string | null
  origen?: 'web' | 'telegram' | null
  pedido?: string | null
  tasa?: number
  // `en_cola`: espera turno hacia las tiendas (`FilaTiendas`); `posicion` = cuántas tiene adelante.
  estado: 'en_cola' | 'buscando' | 'lista' | 'fallida'
  posicion?: number
  fin?: string
  // De cuándo son los precios y cuántas tiendas salieron de la memoria de búsquedas (6 h).
  consultada?: string
  tiendas_en_memoria?: number
  mejor?: {
    tienda: string; precio_total: number; precio: number; idioma: string; estado: string; acabado: string
    edicion: string | null; dolar_efectivo: number | null; ck_usd: number | null; evaluacion: Evaluacion | null; url: string | null
  } | null
  ofertas?: OfertaBuscada[]
  // `aproximada`: del set elegido, pero Card Kingdom no publica el número de esa impresión.
  referencia?: { acabado: string; estado: string; marco?: string; aproximada?: boolean; usd: number; precio: number; stock: number | null; url: string | null }[]
  errores?: string[]
  benchmark_fecha?: string | null
  benchmark_viejo?: boolean
  descartadas_idioma_estado?: number
  editable?: boolean
  // La versión que se está midiendo ("cualquiera", "uw", "ub" o "set:número") y la que se pidió.
  versiones?: VersionCarta[]
  version?: string
  version_pedida?: string
}

export interface EntradaHistorial {
  id: string
  creada: string
  origen: 'web' | 'telegram'
  pedido: string
  carta: string
  set_code: string | null
  numero: string | null
  nombre_alterno: string | null
  estado: 'ok' | 'fallida'
  tiendas: number
  mejor_tienda: string | null
  mejor_precio_total: number | null
  mejor_dolar_efectivo: number | null
  ofertas: number | null
}

export interface MejorComparada {
  tienda: string
  /** El precio de la tienda (el que se muestra grande); `precio_total` es el costo real. */
  precio: number | null
  precio_total: number | null
  dolar_efectivo: number | null
  idioma: string
  estado: string
  acabado: string
  evaluacion: Evaluacion | null
}

export interface Comparacion {
  antes: { id: string; fecha: string; mejor: MejorComparada | null }
  ahora: { id: string; fecha: string; mejor: MejorComparada | null }
  ofertas: {
    tienda: string
    idioma: string
    estado: string
    acabado: string
    edicion: string | null
    titulo: string | null
    url: string | null
    precio_antes: number | null
    precio_ahora: number | null
    /** Lo publicado por la tienda; `precio_antes`/`precio_ahora` son el costo real, con el que se mide el cambio. */
    publicado_antes: number | null
    publicado_ahora: number | null
    variacion: number | null
    cambio: 'baja' | 'alza' | 'nueva' | 'ya_no_esta' | 'igual'
  }[]
}

// --- Ofertas de WhatsApp (`/api/whatsapp`) ------------------------------------

export interface GrupoWhatsapp {
  grupo: string
  importado: string
  dias: number
  /** Hasta cuándo alcanza: lo publicado después de la importación se borra a los 7 días. */
  vence: string
  exportar: boolean
  perdiendo: boolean
}

export interface OfertaWhatsapp {
  /** Factor × precio de CK de la impresión; null si el mensaje no dijo el factor. */
  precio: number | null
  factor: number | null
  ck_usd: number | null
  set_code: string | null
  numero: string | null
  foil: boolean
  cantidad: number
  publicada: string
  lista: string | null
  url: string
  grupo: string
  ahorro: number | null
  /** Solo en la app del PC: en la foto del móvil no viajan datos de terceros. */
  autor?: string
  contacto?: string | null
}

export interface CartaWhatsapp {
  carta: string
  /** Solo las de la wishlist se comparan con las tiendas: son las únicas que se buscan ahí. */
  en_wishlist: boolean
  mazo: string | null
  tienda: { tienda: string; precio_total: number | null; dolar_efectivo: number | null; url: string | null } | null
  mejor: OfertaWhatsapp
  ahorro: number | null
  ofertas: OfertaWhatsapp[]
}

export interface MazoWhatsapp {
  nombre: string | null
  url: string
  fuente: string
  grupo: string
  publicada: string
  primera_vez: string
  factor: number | null
  precio_lote: number | null
  precio: number | null
  valor_ck_usd: number | null
  cartas: number
  error: string | null
  autor?: string
  contacto?: string | null
  texto?: string | null
}

export type AlcanceWhatsapp = 'wishlist' | 'todas'

export interface Whatsapp {
  cartas: CartaWhatsapp[]
  mazos: MazoWhatsapp[]
  listas: {
    en_venta: number; sueltas: number; mazos: number; sin_bajar: number; cartas: number
    /** Cartas distintas en venta, y cuántas de ellas están en la wishlist. */
    distintas: number; de_wishlist: number
  }
  grupos: GrupoWhatsapp[]
  dias_vigencia: number
  dias_aviso: number
  dias_mensajes: number
}

// --- Colección (F2b de `coleccion-mazos.md`) ---------------------------------------

export interface CopiaColeccion {
  /** Los mazos armados que usan esta copia física (comparten por impresión); vacío si no es de un mazo. */
  mazos: string[]
  id: number
  dueno: string
  origen: string
  /** null: una copia compartida por varios mazos (ver `mazos`). */
  lista: string | null
  scryfall_id: string
  carta_nombre: string
  set_code: string
  set_nombre: string
  numero: string
  /** nonfoil | foil | etched, como Scryfall. */
  acabado: string
  idioma: string
  /** NM | LP | MP | HP | DM */
  estado: string
  cantidad: number
  proxy: boolean
  precio_usd: number | null
  /** impresion: la misma impresión y acabado; nombre: la más barata con ese nombre; null: sin precio. */
  origen_precio: 'impresion' | 'nombre' | null
  valor_clp: number | null
}

export interface ListaColeccion {
  origen: string
  lista: string
  copias: number
  importada: string | null
}

export interface Coleccion {
  duenos: string[]
  dueno: string
  resumen: Record<string, { copias: number; cartas: number; listas: number }>
  tasa: number | null
  pricelist: string | null
  valor_clp: number
  copias_sin_precio: number
  listas: ListaColeccion[]
  copias: CopiaColeccion[]
}

export interface ResultadoImportacion {
  guardado: boolean
  catalogo: boolean
  dueno: string
  lista: string
  cambios: { copias: number; filas: number; nuevas: number; quitadas: number }
  errores: { linea: number; motivo: string }[]
  sin_catalogo: number
  ya_no_le_faltan: string[]
  le_vuelven_a_faltar: string[]
  dejan_de_buscarse: string[]
  vuelven_a_buscarse: string[]
  siguen_buscandose: string[]
}

// --- Mazos (F3 de `coleccion-mazos.md`) ---------------------------------------------

export interface ResumenMazo {
  id: number
  nombre: string
  dueno: string
  activo: boolean
  /** Compartido (Fase 4): lo abre, sin poder cambiarlo, cualquiera que entró a la app. */
  publico: boolean
  /** null también en un mazo ajeno: la fuente es de su dueño. */
  fuente_url: string | null
  /** Cuándo se marcó como armado; null es "en diseño". */
  armado: string | null
  comandantes: string[]
  /** La impresión exacta del primer comandante, para su imagen. */
  imagen_comandante: { id: string | null; edicion: string | null; numero: string | null; idioma: string | null } | null
  /** WUBRG de los comandantes, según el catálogo; null es "no se sabe" (sin catálogo o sin comandante). */
  identidad: string | null
  cartas: number
  distintas: number
  faltan: number
  /** Un mazo de antes de la F3: hay que volver a importarlo para tener su lista. */
  sin_lista: boolean
  /** El comandante se eligió a mano: se puede volver al de la fuente (2026-12-08). */
  comandante_elegido?: boolean
  /** En «Mis mazos»: lo que le propusieron sus amigos y espera respuesta (2026-12-08). */
  propuestas_pendientes?: number
}

/** Lo que un amigo le propone al dueño de un mazo compartido (2026-12-08). */
export interface PropuestaMazo {
  id: number
  autor: string
  /** tengo: le ofrece una carta que le falta; cambio: saca esta, pon esta. */
  tipo: 'tengo' | 'cambio'
  pon: string | null
  saca: string | null
  nota: string | null
  estado: 'pendiente' | 'aceptada' | 'descartada'
  creada_utc: string
  resuelta_utc: string | null
}

export interface EntradaMazo {
  id: number
  /** Corregida a mano: volver a importar el mazo respeta su impresión. */
  editada: boolean
  /** Los otros mazos armados con esta misma copia (impresión y acabado): la va moviendo. */
  otros_mazos: string[]
  /** Los que tienen la misma carta en otra impresión: otra copia, salvo que se corrija. */
  otra_impresion_en: string[]
  seccion: string
  carta_nombre: string
  cantidad: number
  scryfall_id: string | null
  set_code: string | null
  numero: string | null
  acabado: string
  idioma: string | null
  proxy: boolean
  basica: boolean
  la_tiene: boolean
  /** La tiene por una marca a mano (no por una copia): «ya no la tengo» la puede quitar. */
  marcada: boolean
  precio_clp: number | null
  /** local: oferta de una tienda chilena; card_kingdom: referencia CK × tasa. */
  origen_precio: 'local' | 'card_kingdom' | 'sin_precio' | null
  tienda: string | null
  /** El pedido donde cae (`costo.pedidos[].Tienda`; en el marketplace, el vendedor). */
  pedido?: string | null
  /** Su parte del subtotal del pedido (sin envío), por las copias que faltan. */
  subtotal_clp?: number | null
}

export interface AvisoComandante {
  codigo: string
  gravedad: 'error' | 'aviso'
  mensaje: string
  cartas: string[]
}

export interface ResultadoComandante {
  comandantes: string[]
  anteriores: string[]
  avisos: AvisoComandante[]
  guardado: boolean
}

export interface DetalleMazo extends ResumenMazo {
  /** false: un mazo público de otro, solo lectura y medido con la colección de quien lo mira. */
  propio: boolean
  // null sin el catálogo de Scryfall: no se pudo revisar.
  avisos_comandante: AvisoComandante[] | null
  posibles_comandantes: string[]
  tasa: number | null
  /** El dueño ve todas; quien mira un mazo ajeno, solo las suyas. */
  propuestas: PropuestaMazo[]
  /** El dueño deja que quien mira vea cuáles de las que le faltan tiene («yo la tengo»). */
  pide_ofertas: boolean
  /** A quien mira: las cartas que le faltan al dueño y él tiene (si el dueño lo pidió). */
  puedes_ofrecer: string[]
  /** null en un mazo ajeno: se comparte para mostrarlo, no para cotizarlo (2026-12-08). */
  costo: {
    local_clp: number
    referencia_clp: number
    total_clp: number
    pedidos: { Tienda: string; Cartas: number; Subtotal_CLP: number; Entrega_CLP: number; Total_CLP: number }[]
  } | null
  entradas: EntradaMazo[]
}

export interface ResultadoArmado extends Partial<ResultadoImportacion> {
  armado: boolean
  sacadas?: number
}

export interface ImpresionCatalogo {
  scryfall_id: string
  set_code: string
  set_nombre: string
  numero: string
  acabados: string[]
  idioma: string
  lanzada: string | null
}

/** Lo que cambió al volver a importar un mazo desde su fuente (`importar_a_wishlist`). */
export interface ResultadoReimportacion {
  mazo: string
  dueno: string
  agregadas: string[]
  salieron: string[]
  volvieron: string[]
  compartidas: string[]
  entradas: number
}

// --- Análisis de un mazo (F4) ---------------------------------------------------------

export interface RolMazo {
  clave: string
  nombre: string
  cuenta: number
  objetivo: number | null
  rango: string | null
  estado: 'bajo' | 'ok' | 'alto' | null
  cartas: string[]
}

export interface CartaCurva {
  nombre: string
  cantidad: number
  /** Valor de maná, con 7 o más juntos en el 7. */
  valor: number
  /** Símbolos de color que pide su coste (el plano del mazo). */
  pips: number
  /** Los colores de la carta en WUBRG; "" es incolora. */
  colores: string
  tipo: string
  permanente: boolean
  comandante: boolean
}

export interface TextoSalt {
  id: string | null
  titulo: string | null
  por_que: string | null
  sentido: string | null
}

export interface AnalisisMazo {
  roles: RolMazo[]
  tierras: { cuenta: number; rango: string }
  curva: { barras: { valor: number; cartas: number }[]; promedio: number; tierras: number; cartas: CartaCurva[] }
  /** Contra qué se comparan los roles: los mazos del mismo comandante en su bracket (Commander Salt) o la plantilla. */
  plantilla: { fuente: 'commander_salt' | 'command_zone'; detalle: string; filas: RolMazo[] }
  colores: { color: string; simbolos: number; porcentaje: number; fuentes: number }[]
  bracket: {
    bracket: number
    nombre: string
    version: string
    combos_revisados: boolean
    razones: { bracket: number; motivo: string }[]
    nota: string | null
    game_changers: string[]
    /** Probabilidad de tener un combo de dos cartas armado al turno 4 y al 6 (simulación). */
    consistencia: Record<string, number>
  }
  /** null: el mazo no tiene comandante y no se sabe su identidad. */
  identidad: string | null
  sin_catalogo: string[]
  fuentes: {
    /** null: Commander Spellbook no respondió. */
    spellbook: null | {
      etiqueta: string
      nombre: string
      game_changers: string[]
      tierras_masivas: string[]
      turnos_extra: string[]
      combos: number
    }
    moxfield: { estimado: number | null; declarado: number | null; url: string | null }
    /** null: el mazo no tiene URL de Moxfield o Archidekt, o Commander Salt no respondió. */
    commander_salt: null | {
      bracket: number | null
      bracket_continuo: number | null
      poder: number | null
      salt: number | null
      arquetipo: string | null
      categoria: string | null
      resena: string | null
      criterios: Record<string, boolean>
      razones: TextoSalt[]
      subirlo: TextoSalt[]
      bajarlo: TextoSalt[]
      combos: number
      enlace: string | null
    }
  }
  combos: { cartas: string[]; produce: string[]; dos_cartas: boolean; relevante: boolean; enlace: string | null }[]
}

// --- Mejorar un mazo (F5) -------------------------------------------------------------------

/** Una carta en EDHREC: en qué fracción de los mazos de su comandante va y su synergy. */
export interface DatoEdhrec { inclusion: number | null; synergy: number; mazos: number }

/** Un mazo armado desde cero (F5, `armar_mazo.py`): no se guarda hasta que el usuario lo pide. */
export interface MazoArmadoNuevo {
  ok: boolean
  motivo?: string
  modo: 'coleccion' | 'presupuesto'
  dueno: string
  identidad: string
  bracket_objetivo: number
  comandantes: string[]
  temas: { clave: string; nombre: string; peso: number }[]
  hechizos: { nombre: string; valor_mana: number; valor: number; tipo: string; pips: number; puntaje: number; roles: string[]; motivo: string;
              propia: boolean; precio_clp: number | null; origen_precio: string; tienda: string | null;
              game_changer: boolean; edhrec?: DatoEdhrec | null }[]
  tierras: { nombre: string; cantidad: number; propia: boolean; basica: boolean; da: string; motivo: string;
             precio_clp?: number | null; origen_precio?: string; tienda?: string | null; game_changer?: boolean;
             edhrec?: DatoEdhrec | null }[]
  cartas: number
  costo_clp: number
  roles: { rol: string; piso: number; promedio: number; techo?: number | null; techo_duro?: number | null; cuenta: number }[]
  /** 'cedh' si un bracket 4 se armó con la plantilla casi cEDH (su comandante se juega en torneos). */
  regimen?: 'cedh' | null
  /** Los arquetipos y tribus del comandante en EDHREC, de más a menos mazos. */
  arquetipos?: { slug: string; nombre: string; mazos: number }[]
  /** El arquetipo con que se armó (su plantilla sale del mazo promedio de ese comandante en él). */
  arquetipo?: { slug: string; nombre: string; mazos: number; tribu: string | null; plantilla?: Record<string, unknown> | null } | null
  /** Si se eligió un arquetipo pero no se pudo leer su mazo promedio (se armó con la del bracket). */
  aviso_arquetipo?: string | null
  /** Los combos completos (Commander Spellbook) y cuántos se evitaron por el bracket. */
  combos?: { cartas: string[]; produce: string[]; enlace: string | null }[]
  combos_evitados?: number
  aviso_combos?: string | null
  entradas_cedh?: number
  /** Si EDHTop16 no respondió en un bracket 4 (se armó casual sin saberlo). */
  aviso_regimen?: string | null
  curva: number[]
  curva_promedio: number
  sin_curva: boolean
  game_changers_fuera: string[]
  /** Las que pidió el usuario y no entraron, con su motivo. */
  fijas_fuera: { nombre: string; motivo: string }[]
  bracket_estimado?: { bracket: number; nombre: string }
  candidatas: number
  texto: string
  edhrec?: { mazos: number; bracket: number | null; enlace: string } | null
  /** La señal de juego del bracket objetivo (3-5): de dónde sale y su aviso, o null. */
  juego?: SenalDeJuego | null
}

export interface MejoraMazo {
  /** Los arquetipos del comandante y el usado, como al armar. */
  arquetipos?: { slug: string; nombre: string; mazos: number }[]
  arquetipo?: { slug: string; nombre: string; mazos: number; tribu: string | null } | null
  ok: boolean
  motivo?: string
  modo: 'coleccion' | 'presupuesto'
  bracket_objetivo: number
  fuente_pisos: string
  temas: { clave: string; nombre: string; peso: number }[]
  entran: { nombre: string; puntaje: number; roles: string[]; motivo: string; propia: boolean;
            precio_clp: number | null; origen_precio: string; tienda: string | null; edhrec?: DatoEdhrec | null }[]
  salen: { nombre: string; puntaje: number; roles: string[]; motivo: string; edhrec?: DatoEdhrec | null }[]
  /** Los mazos de su comandante en EDHREC (en los brackets 3-5 también es la señal de juego). */
  edhrec?: { mazos: number; bracket: number | null; enlace: string } | null
  /** La señal de juego del bracket objetivo (3-5): de dónde sale y su aviso, o null. */
  juego?: SenalDeJuego | null
  costo_clp: number
  roles: { rol: string; piso: number; promedio: number; antes: number; despues: number }[]
  candidatas: number
}

/** De dónde sale la señal de juego del constructor y, si aplica, por qué no es la del comandante. */
export interface SenalDeJuego { fuente: string | null; aviso: string | null }

// --- Personas y compras («La compré», `compras.md`) ---

export interface Persona {
  nombre: string
  correo: string | null
}

export interface ImpresionOferta {
  scryfall_id: string
  carta: string
  set_code: string
  set_nombre: string
  numero: string
  idioma: string
  acabados: string[]
  lanzada: string | null
}

export interface ImpresionesOferta {
  impresiones: ImpresionOferta[]
  calzan: number
  catalogo: boolean
}

export interface Compra {
  id: number
  comprada: string
  persona: string
  carta: string
  tienda: string | null
  pedido: string
  url: string | null
  edicion: string | null
  idioma: string | null
  acabado: string | null
  estado: string | null
  cantidad: number
  precio_publicado: number
  costo_real: number
  pagado: number
  precio_ck_clp: number | null
  ck_usd: number | null
  tasa: number | null
  dolar_efectivo: number | null
  comparabilidad: string | null
  destino: 'copia' | 'marca' | 'ya_la_tenia'
  set_code: string | null
  numero: string | null
  anulada: string | null
}

export interface MetricasCompras {
  compras: number
  cartas: number
  gastado: number
  valor_ck: number
  ahorro: number
  sin_referencia: number
  dolar_efectivo: number | null
}

export interface GrupoCompras extends MetricasCompras {
  clave: string
}

export interface ResumenCompras {
  compras: Compra[]
  totales: MetricasCompras
  por_persona: GrupoCompras[]
  por_tienda: GrupoCompras[]
  por_mes: GrupoCompras[]
  mejor_tienda: string | null
}
