// Hooks de datos. TanStack Query guarda cada respuesta por su clave, así que
// volver a una pantalla ya visitada es instantáneo, y el sondeo del avance
// se activa solo mientras hay algo corriendo.

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef } from 'react'

import { api, construirConsulta } from './cliente'
import type {
  AlcanceWhatsapp,
  AnalisisMazo,
  AvanceCorrida,
  AvanceSondeo,
  Busqueda,
  Carrito,
  Coleccion,
  Comparacion,
  Compra,
  DetalleMazo,
  DetalleSondeo,
  EntradaHistorial,
  Estado,
  Evolucion,
  ImpresionCatalogo,
  ImpresionesOferta,
  MazoArmadoNuevo,
  MejoraMazo,
  OfertasCarta,
  Optimizacion,
  ParametrosCarrito,
  Persona,
  PropuestaMazo,
  PuntoSerie,
  Renovacion,
  ResultadoArmado,
  ResultadoComandante,
  ResultadoImportacion,
  ResultadoReimportacion,
  ResumenCarta,
  ResumenCompras,
  ResumenMazo,
  Salud,
  SetsSondeados,
  Tienda,
  Whatsapp,
} from './tipos'

export const claves = {
  estado: ['estado'] as const,
  carrito: (p: ParametrosCarrito) => ['carrito', p] as const,
  ofertas: (carta: string, canasta: number) => ['ofertas', carta, canasta] as const,
  optimizador: (p: ParametrosCarrito, max: number | null) => ['optimizador', p, max] as const,
  corrida: ['corrida'] as const,
  renovacion: ['renovacion'] as const,
  tiendas: ['tiendas'] as const,
  sondeo: ['sondeo'] as const,
  sondeos: ['sondeos'] as const,
}

function consultaCarrito(p: ParametrosCarrito) {
  return construirConsulta({
    canasta: p.canasta,
    tolerancia: p.tolerancia,
    incluir_inactivas: p.incluir_inactivas || undefined,
    tipo: p.tipo,
    mazo: p.mazos,
    tienda: p.tiendas,
  })
}

export function useEstado() {
  return useQuery({
    queryKey: claves.estado,
    queryFn: () => api.get<Estado>('/api/estado'),
    // Mientras algo corre, el estado cambia cada pocos segundos; si no, apenas.
    refetchInterval: (consulta) => {
      const datos = consulta.state.data
      const activo = datos && (datos.corrida.corriendo || datos.renovacion.corriendo || datos.corrida_externa)
      return activo ? 2000 : 60_000
    },
  })
}

export function useCarrito(parametros: ParametrosCarrito) {
  return useQuery({
    queryKey: claves.carrito(parametros),
    queryFn: () => api.get<Carrito>(`/api/carrito${consultaCarrito(parametros)}`),
    placeholderData: (anterior) => anterior,
  })
}

export function useOfertas(carta: string | null, canasta: number) {
  return useQuery({
    queryKey: claves.ofertas(carta ?? '', canasta),
    queryFn: () =>
      api.get<OfertasCarta>(`/api/cartas/${encodeURIComponent(carta!)}/ofertas${construirConsulta({ canasta })}`),
    enabled: carta !== null,
  })
}

export function useOptimizador(parametros: ParametrosCarrito, maxPedidos: number | null, habilitado: boolean) {
  return useQuery({
    queryKey: claves.optimizador(parametros, maxPedidos),
    queryFn: () =>
      api.get<Optimizacion>(
        `/api/optimizador${consultaCarrito(parametros)}${maxPedidos ? `&max_pedidos=${maxPedidos}` : ''}`,
      ),
    enabled: habilitado,
    placeholderData: (anterior) => anterior,
  })
}

export function useWhatsapp(alcance: AlcanceWhatsapp = 'wishlist', habilitado = true) {
  return useQuery({
    queryKey: ['whatsapp', alcance],
    queryFn: () => api.get<Whatsapp>(`/api/whatsapp${construirConsulta({ alcance })}`),
    // Un amigo no ve los chats (traen nombres y teléfonos de terceros, `cuentas.md`).
    enabled: habilitado,
    // Al cambiar de alcance se sigue viendo lo anterior hasta que llegue lo nuevo.
    placeholderData: (anterior) => anterior,
  })
}

export function useReporte() {
  return useQuery({ queryKey: ['reporte'], queryFn: () => api.get<{ existe: boolean; archivo: string }>('/api/reporte') })
}

export function useGenerarReporte() {
  const cliente = useQueryClient()
  return useMutation({
    mutationFn: () => api.post<{ existe: boolean; archivo: string }>('/api/reporte'),
    onSuccess: () => cliente.invalidateQueries({ queryKey: ['reporte'] }),
  })
}

export function urlCatalogo(p: ParametrosCarrito): string {
  return `/api/catalogo.csv${construirConsulta({
    incluir_inactivas: p.incluir_inactivas || undefined, tipo: p.tipo, mazo: p.mazos, tienda: p.tiendas,
  })}`
}

export function useTiendas() {
  return useQuery({ queryKey: claves.tiendas, queryFn: () => api.get<Tienda[]>('/api/tiendas') })
}

export function useAvanceCorrida(activo: boolean) {
  return useQuery({
    queryKey: claves.corrida,
    queryFn: () => api.get<AvanceCorrida>('/api/corridas/actual'),
    refetchInterval: (consulta) => (activo || consulta.state.data?.corriendo ? 1500 : false),
  })
}

// El sondeo tarda ~20 min y no escribe en la base: su avance se pide solo mientras corre.
export function useAvanceSondeo() {
  return useQuery({
    queryKey: claves.sondeo,
    queryFn: () => api.get<AvanceSondeo>('/api/sondeos/actual'),
    refetchInterval: (consulta) => (consulta.state.data?.corriendo ? 1500 : false),
  })
}

export function useSetsSondeados() {
  return useQuery({ queryKey: claves.sondeos, queryFn: () => api.get<SetsSondeados>('/api/sondeos') })
}

export function useDetalleSondeo(setCode: string | null, sondeo: string | null) {
  return useQuery({
    queryKey: [...claves.sondeos, setCode, sondeo],
    queryFn: () => api.get<DetalleSondeo>(`/api/sondeos/${setCode}${construirConsulta({ sondeo: sondeo ?? undefined })}`),
    enabled: setCode !== null,
  })
}

/** Al terminar un sondeo hay una carpeta nueva: se vuelve a leer lo guardado. */
export function useRecargarSondeos(corriendo: boolean | undefined) {
  const cliente = useQueryClient()
  const previo = useRef(corriendo)
  useEffect(() => {
    if (previo.current && corriendo === false) cliente.invalidateQueries({ queryKey: claves.sondeos })
    previo.current = corriendo
  }, [corriendo, cliente])
}

export function useIniciarSondeo() {
  const cliente = useQueryClient()
  return useMutation({
    mutationFn: (pedido: { set_code: string; solo_sistema: boolean }) => api.post<AvanceSondeo>('/api/sondeos', pedido),
    onSuccess: (avance) => cliente.setQueryData(claves.sondeo, avance),
  })
}

export function useCancelarSondeo() {
  const cliente = useQueryClient()
  return useMutation({
    mutationFn: () => api.delete<AvanceSondeo>('/api/sondeos/actual'),
    onSuccess: (avance) => cliente.setQueryData(claves.sondeo, avance),
  })
}

export function useRenovacion(activo: boolean) {
  return useQuery({
    queryKey: claves.renovacion,
    queryFn: () => api.get<Renovacion>('/api/pase/renovacion'),
    refetchInterval: (consulta) => (activo || consulta.state.data?.corriendo ? 1500 : false),
  })
}

/** Cuando una corrida termina, los precios cambiaron: se recargan carrito y estado. */
export function useRecargarAlTerminar(corriendo: boolean | undefined) {
  const cliente = useQueryClient()
  const previo = useRef(corriendo)
  useEffect(() => {
    if (previo.current && corriendo === false) {
      cliente.invalidateQueries({ queryKey: ['carrito'] })
      cliente.invalidateQueries({ queryKey: ['ofertas'] })
      cliente.invalidateQueries({ queryKey: ['optimizador'] })
      cliente.invalidateQueries({ queryKey: ['evolucion'] })
      cliente.invalidateQueries({ queryKey: ['series'] })
      cliente.invalidateQueries({ queryKey: ['salud'] })
      cliente.invalidateQueries({ queryKey: claves.estado })
    }
    previo.current = corriendo
  }, [corriendo, cliente])
}

function useInvalidarOperacion() {
  const cliente = useQueryClient()
  return () => {
    cliente.invalidateQueries({ queryKey: claves.estado })
    cliente.invalidateQueries({ queryKey: claves.corrida })
    cliente.invalidateQueries({ queryKey: claves.renovacion })
  }
}

export function useIniciarCorrida() {
  const invalidar = useInvalidarOperacion()
  return useMutation({
    mutationFn: (tiendas: string[] | null) => api.post<AvanceCorrida>('/api/corridas', { tiendas }),
    onSettled: invalidar,
  })
}

export function useCancelarCorrida() {
  const invalidar = useInvalidarOperacion()
  return useMutation({
    mutationFn: () => api.delete<AvanceCorrida>('/api/corridas/actual'),
    onSettled: invalidar,
  })
}

export function useRenovarPase() {
  const invalidar = useInvalidarOperacion()
  return useMutation({
    mutationFn: (luegoCorrer: boolean) => api.post<Renovacion>('/api/pase/renovacion', { luego_correr: luegoCorrer }),
    onSettled: invalidar,
  })
}

export function useCancelarRenovacion() {
  const invalidar = useInvalidarOperacion()
  return useMutation({
    mutationFn: () => api.delete<Renovacion>('/api/pase/renovacion'),
    onSettled: invalidar,
  })
}

export interface DatosRechazo {
  carta: string
  tienda: string
  url: string | null
  edicion: string | null
  idioma: string
  estado: string
  precio: number
}

export function useRechazarOferta() {
  const cliente = useQueryClient()
  return useMutation({
    mutationFn: (datos: DatosRechazo) => api.post<{ ok: boolean; etiqueta: string }>('/api/rechazos', datos),
    onSuccess: () => {
      cliente.invalidateQueries({ queryKey: ['carrito'] })
      cliente.invalidateQueries({ queryKey: ['ofertas'] })
      cliente.invalidateQueries({ queryKey: ['optimizador'] })
      cliente.invalidateQueries({ queryKey: ['mazo'] })   // el costo de completar usa tus rechazos
    },
  })
}

export interface ParametrosEvolucion {
  dias: number
  canasta: number
  tolerancia: number
}

export function useEvolucion(p: ParametrosEvolucion, umbral: number) {
  return useQuery({
    queryKey: ['evolucion', p, umbral],
    queryFn: () => api.get<Evolucion>(`/api/evolucion${construirConsulta({ ...p, umbral })}`),
    placeholderData: (anterior) => anterior,
  })
}

export function useSeries(p: ParametrosEvolucion, cartas: string[]) {
  return useQuery({
    queryKey: ['series', p, cartas],
    queryFn: () =>
      api.get<{ series: Record<string, PuntoSerie[]> }>(`/api/evolucion/series${construirConsulta({ ...p, carta: cartas })}`),
    enabled: cartas.length > 0,
    placeholderData: (anterior) => anterior,
  })
}

export function useDetalleHistorico(p: ParametrosEvolucion, carta: string | null) {
  return useQuery({
    queryKey: ['detalle-historico', p, carta],
    queryFn: () =>
      api.get<{ resumen: ResumenCarta; puntos: PuntoSerie[] }>(
        `/api/evolucion/cartas/${encodeURIComponent(carta!)}${construirConsulta({ ...p })}`,
      ),
    enabled: carta !== null,
  })
}

export function useSalud(dias: number) {
  return useQuery({
    queryKey: ['salud', dias],
    queryFn: () => api.get<Salud>(`/api/salud${construirConsulta({ dias })}`),
    placeholderData: (anterior) => anterior,
  })
}

export function useIniciarBusqueda() {
  const cliente = useQueryClient()
  return useMutation({
    onSuccess: () => cliente.invalidateQueries({ queryKey: ['historial'] }),
    // `actualizar` salta la memoria de búsquedas: solo lo respeta para el administrador.
    mutationFn: (pedido: { nombre: string; tiendas: string[] | null; actualizar?: boolean }) =>
      api.post<{ id: string; carta: Busqueda['carta']; tiendas: number; unida: boolean }>('/api/busquedas', pedido),
  })
}

/** `version`: la versión elegida ("cualquiera", "uw", "ub", "set:número"); null = la pedida.
 *  Cambiarla vuelve a medir en el servidor, sin salir a las tiendas. */
export function useBusqueda(id: string | null, canasta: number, tolerancia: number, version: string | null = null) {
  return useQuery({
    queryKey: ['busqueda', id, canasta, tolerancia, version],
    queryFn: () => api.get<Busqueda>(`/api/busquedas/${id}${construirConsulta({ canasta, tolerancia, version })}`),
    enabled: id !== null,
    // Mientras espera turno o sale a las tiendas, se pregunta cada segundo; después, nunca.
    refetchInterval: (consulta) => (['buscando', 'en_cola'].includes(consulta.state.data?.estado ?? '') ? 1000 : false),
    placeholderData: (anterior) => (anterior?.id === id ? anterior : undefined),
    retry: false,
  })
}

export function useVeredicto(id: string | null) {
  const cliente = useQueryClient()
  return useMutation({
    mutationFn: (v: { tienda: string; clave: string; titulo: string | null; es_la_impresion: boolean | null; version?: string | null }) =>
      api.post<{ ok: boolean }>(`/api/busquedas/${id}/veredictos`, v),
    onSuccess: () => cliente.invalidateQueries({ queryKey: ['busqueda', id] }),
  })
}

// --- Ajustes ------------------------------------------------------------------
// Toda escritura de configuración re-evalúa también lo ya cargado (comisión,
// entrega, activa...): después de guardar se recarga todo lo que se lee.

export function useAjuste<T>(seccion: string) {
  return useQuery({ queryKey: ['ajustes', seccion], queryFn: () => api.get<T>(`/api/ajustes/${seccion}`) })
}

type Metodo = 'POST' | 'PATCH' | 'PUT' | 'DELETE'

export function useEscribirAjuste<R = unknown>() {
  const cliente = useQueryClient()
  return useMutation({
    mutationFn: ({ metodo, ruta, cuerpo }: { metodo: Metodo; ruta: string; cuerpo?: unknown }) =>
      api.enviar<R>(metodo, `/api/ajustes/${ruta}`, cuerpo),
    onSuccess: () => cliente.invalidateQueries(),
  })
}

export interface FiltroHistorial {
  carta?: string
  set_code?: string | null
  numero?: string | null
  misma_impresion?: boolean
}

export function useHistorial(filtro: FiltroHistorial = {}, habilitado = true) {
  return useQuery({
    queryKey: ['historial', filtro],
    queryFn: () =>
      api.get<EntradaHistorial[]>(`/api/busquedas/historial${construirConsulta({
        carta: filtro.carta, set_code: filtro.set_code, numero: filtro.numero,
        misma_impresion: filtro.misma_impresion || undefined,
      })}`),
    enabled: habilitado,
  })
}

export function useComparacion(antes: string | null, ahora: string | null, canasta: number, tolerancia: number) {
  return useQuery({
    queryKey: ['comparacion', antes, ahora, canasta, tolerancia],
    queryFn: () =>
      api.get<Comparacion>(`/api/busquedas/${antes}/comparar/${ahora}${construirConsulta({ canasta, tolerancia })}`),
    enabled: antes !== null && ahora !== null,
  })
}

// --- Colección (F2b de `coleccion-mazos.md`) ---------------------------------------

export function useColeccion(dueno: string | null) {
  return useQuery({
    queryKey: ['coleccion', dueno],
    queryFn: () => api.get<Coleccion>(`/api/coleccion${construirConsulta({ dueno })}`),
  })
}

export interface PedidoImportacion {
  texto: string
  dueno: string
  lista: string
  guardar: boolean
}

/** Sin `guardar` es la vista previa: el servidor no escribe nada. */
export function useImportarColeccion() {
  const cliente = useQueryClient()
  return useMutation({
    mutationFn: (pedido: PedidoImportacion) => api.post<ResultadoImportacion>('/api/coleccion/importar', pedido),
    onSuccess: (resultado) => {
      if (resultado.guardado) cliente.invalidateQueries({ queryKey: ['coleccion'] })
    },
  })
}

export function useBorrarLista() {
  const cliente = useQueryClient()
  return useMutation({
    mutationFn: (pedido: { dueno: string; lista: string; origen: string }) =>
      api.post<{ borradas: number }>('/api/coleccion/borrar-lista', pedido),
    // Sacar la lista de un mazo armado lo desarma, y lo que deja de tener vuelve al carrito.
    onSuccess: () => {
      for (const clave of ['coleccion', 'mazos', 'mazo', 'carrito']) cliente.invalidateQueries({ queryKey: [clave] })
    },
  })
}

// --- Mazos y carta suelta (F3 de `coleccion-mazos.md`) -------------------------------

export function useMazos() {
  return useQuery({ queryKey: ['mazos'], queryFn: () => api.get<{ mazos: ResumenMazo[] }>('/api/mazos') })
}

/** Los mazos que compartieron los demás (Fase 4). Bajo la clave `mazos`: se refresca con ellos. */
export function useMazosPublicos(activo: boolean) {
  return useQuery({
    queryKey: ['mazos', 'publicos'],
    queryFn: () => api.get<{ mazos: ResumenMazo[] }>('/api/mazos/publicos'),
    enabled: activo,
  })
}

export function useCompartirMazo(id: number) {
  const invalidar = useInvalidarMazos()
  return useMutation({
    mutationFn: (pedido: { publico: boolean; pide_ofertas?: boolean }) =>
      api.enviar<{ publico: boolean; pide_ofertas: boolean }>('PUT', `/api/mazos/${id}/publico`, pedido),
    onSuccess: invalidar,
  })
}

/** Proponerle algo al dueño de un mazo compartido: «yo la tengo» o un cambio (2026-12-08). */
export function useProponer(mazoId: number) {
  const invalidar = useInvalidarMazos()
  return useMutation({
    mutationFn: (pedido: { tipo: 'tengo' | 'cambio'; pon?: string | null; saca?: string | null; nota?: string | null }) =>
      api.post<PropuestaMazo>(`/api/mazos/${mazoId}/propuestas`, pedido),
    onSuccess: invalidar,
  })
}

/** El dueño acepta (un cambio aceptado se aplica al mazo) o descarta. */
export function useResponderPropuesta(mazoId: number) {
  const invalidar = useInvalidarMazos()
  return useMutation({
    mutationFn: ({ id, estado }: { id: number; estado: 'aceptada' | 'descartada' }) =>
      api.enviar<PropuestaMazo>('PUT', `/api/mazos/${mazoId}/propuestas/${id}`, { estado }),
    onSuccess: invalidar,
  })
}

/** Copiar un mazo compartido a los propios (2026-12-08): devuelve el nuevo, para abrirlo. */
export function useCopiarMazo(id: number) {
  const invalidar = useInvalidarMazos()
  return useMutation({
    mutationFn: () => api.enviar<{ id: number; nombre: string }>('POST', `/api/mazos/${id}/copiar`, {}),
    onSuccess: invalidar,
  })
}

export function useMazo(id: number | null) {
  return useQuery({
    queryKey: ['mazo', id],
    queryFn: () => api.get<DetalleMazo>(`/api/mazos/${id}`),
    enabled: id !== null,
  })
}

/** Lo que cambia cuando cambia un mazo o lo que su dueño tiene: el carrito, su optimización y las
 *  ofertas de cada carta (qué mazos la piden), y la wishlist de *Ajustes*. */
const CLAVES_DE_MAZOS = ['mazos', 'mazo', 'coleccion', 'carrito', 'optimizador', 'ofertas', 'ajustes']

interface OpcionesInvalidar {
  /** No refrescar el análisis del mazo (curva, roles, bracket): no depende de quién tiene qué. */
  sinAnalisis?: boolean
  /** Un mazo que ya no existe: no se refresca (daría 404). Tampoco se saca del caché: su página
   *  sigue montada hasta que navega a la lista, y sacarlo la haría pedirlo de nuevo. */
  borrado?: number
}

function invalidarMazos(cliente: ReturnType<typeof useQueryClient>, opciones: OpcionesInvalidar = {}) {
  for (const clave of CLAVES_DE_MAZOS) {
    cliente.invalidateQueries({
      queryKey: [clave],
      predicate: clave !== 'mazo' ? undefined : (q) =>
        !(opciones.sinAnalisis && q.queryKey[2] === 'analisis') && q.queryKey[1] !== opciones.borrado,
    })
  }
}

function useInvalidarMazos() {
  const cliente = useQueryClient()
  return () => invalidarMazos(cliente)
}

/** Con `armado` y sin `guardar` es la vista previa: no escribe nada. */
export function useArmarMazo(id: number) {
  const invalidar = useInvalidarMazos()
  return useMutation({
    mutationFn: (pedido: { armado: boolean; guardar: boolean }) =>
      api.post<ResultadoArmado>(`/api/mazos/${id}/armado`, pedido),
    onSuccess: (_r, pedido) => {
      if (pedido.guardar || !pedido.armado) invalidar()
    },
  })
}

/** Sin `guardar` es la vista previa con los avisos; con avisos, guardar pide `aceptar_avisos`. */
export function useCambiarComandante(id: number) {
  const invalidar = useInvalidarMazos()
  return useMutation({
    mutationFn: (pedido: { comandantes: string[]; quitar_anteriores: boolean; guardar: boolean; aceptar_avisos?: boolean }) =>
      api.post<ResultadoComandante>(`/api/mazos/${id}/comandante`, pedido),
    onSuccess: (r) => { if (r.guardado) invalidar() },
  })
}

/** Olvidar el comandante elegido a mano y traer de nuevo el de la fuente (2026-12-08). */
export function useVolverAlComandanteDeLaFuente(id: number) {
  const invalidar = useInvalidarMazos()
  return useMutation({
    mutationFn: () => api.post<ResultadoReimportacion>(`/api/mazos/${id}/comandante/fuente`),
    onSuccess: invalidar,
  })
}

export function useReimportarMazo(id: number) {
  const invalidar = useInvalidarMazos()
  return useMutation({
    mutationFn: () => api.post<ResultadoReimportacion>(`/api/mazos/${id}/reimportar`),
    onSuccess: invalidar,
  })
}

export function useBuscarCartas(texto: string) {
  return useQuery({
    queryKey: ['buscar-cartas', texto],
    queryFn: () => api.get<{ cartas: string[] }>(`/api/coleccion/buscar${construirConsulta({ q: texto })}`),
    enabled: texto.trim().length >= 2,
  })
}

export function useImpresiones(nombre: string | null) {
  return useQuery({
    queryKey: ['impresiones', nombre],
    queryFn: () => api.get<{ impresiones: ImpresionCatalogo[] }>(`/api/coleccion/impresiones${construirConsulta({ nombre })}`),
    enabled: !!nombre,
  })
}

export interface PedidoCartaSuelta {
  dueno: string
  scryfall_id: string
  acabado: string
  idioma: string
  estado: string
  cantidad: number
}

export function useAgregarCarta() {
  const invalidar = useInvalidarMazos()
  return useMutation({
    mutationFn: (pedido: PedidoCartaSuelta) =>
      api.post<{ carta: string; lista: string; cantidad: number }>('/api/coleccion/carta', pedido),
    onSuccess: invalidar,
  })
}

export interface PedidoCorreccion {
  entrada: number
  scryfall_id: string
  acabado: string
  idioma: string
  proxy: boolean
}

/** Pausar o reanudar la búsqueda de un mazo (sus cartas salen del carrito sin borrar nada). */
export function usePausarMazo(id: number) {
  const invalidar = useInvalidarMazos()
  return useMutation({
    mutationFn: (activo: boolean) => api.enviar<{ activo: boolean }>('PATCH', `/api/mazos/${id}`, { activo }),
    onSuccess: invalidar,
  })
}

export function useBorrarMazo(id: number) {
  const cliente = useQueryClient()
  return useMutation({
    mutationFn: () => api.delete<{ mazo: string }>(`/api/mazos/${id}`),
    onSuccess: () => invalidarMazos(cliente, { borrado: id }),
  })
}

/** «Ya la tengo» (o «ya no») de una carta del mazo, para su dueño. */
export function useMarcarLaTengo(mazoId: number) {
  const cliente = useQueryClient()
  return useMutation({
    mutationFn: (pedido: { carta: string; la_tiene: boolean }) =>
      api.enviar<{ cambio: boolean }>('PUT', `/api/mazos/${mazoId}/coleccion`, pedido),
    onSuccess: () => invalidarMazos(cliente, { sinAnalisis: true }),
  })
}

/** Corrige la impresión de una carta del mazo (y su copia, si el mazo está armado). */
export function useCorregirEntrada(mazoId: number) {
  const invalidar = useInvalidarMazos()
  return useMutation({
    mutationFn: ({ entrada, ...cuerpo }: PedidoCorreccion) =>
      api.post<{ carta_nombre: string; copia_movida: boolean | null }>(`/api/mazos/${mazoId}/entradas/${entrada}`, cuerpo),
    onSuccess: invalidar,
  })
}

export function useQuitarSuelta() {
  const invalidar = useInvalidarMazos()
  return useMutation({
    mutationFn: (pedido: { id: number; cantidad: number }) => api.post<{ quedan: number }>('/api/coleccion/carta/quitar', pedido),
    onSuccess: invalidar,
  })
}

/** El análisis de un mazo (F4). Bajo la clave del mazo: armarlo o corregirlo lo refresca. */
export function useAnalisisMazo(id: number, habilitado: boolean) {
  return useQuery({
    queryKey: ['mazo', id, 'analisis'],
    queryFn: () => api.get<AnalisisMazo>(`/api/mazos/${id}/analisis`),
    enabled: habilitado,
    staleTime: 5 * 60 * 1000,
  })
}

/** Cartas que pueden ser comandante con ese texto (el buscador de armar un mazo). */
/** Con `companero`, también los Background (el segundo comandante de un mazo). */
export function useComandantes(texto: string, companero = false) {
  const q = texto.trim()
  return useQuery({
    queryKey: ['comandantes', q, companero],
    queryFn: () => api.get<{ comandantes: string[] }>(
      `/api/mazos/comandantes?q=${encodeURIComponent(q)}${companero ? '&companero=true' : ''}`),
    enabled: q.length >= 2,
    staleTime: 60 * 60 * 1000,
  })
}

export interface PedidoArmar {
  /** El arquetipo de EDHREC (slug); sin él, el de más mazos del comandante; 'ninguno', sin arquetipo. */
  arquetipo?: string | null
  comandante: string
  dueno: string
  bracket_objetivo: number
  presupuesto_clp: number | null
  fijas: string[]
}

/** Arma un mazo desde cero (F5). No escribe nada. */
export function useArmarDesdeCero() {
  return useMutation({ mutationFn: (pedido: PedidoArmar) => api.post<MazoArmadoNuevo>('/api/mazos/armar', pedido) })
}

/**
 * Guarda el mazo armado como un mazo más, en diseño: su lista pasa por el mismo importador que
 * una lista pegada en Ajustes (comandante y principal), y lo que falta queda en la wishlist.
 */
export function useGuardarMazoArmado() {
  const cliente = useQueryClient()
  return useMutation({
    mutationFn: async ({ texto, nombre, dueno }: { texto: string; nombre: string; dueno: string }) => {
      const cargado = await api.post<{ id: string }>('/api/ajustes/mazos', { texto, nombre })
      return api.post<{ mazo: string }>(`/api/ajustes/mazos/${cargado.id}/importar`,
                                        { secciones: ['comandante', 'mainboard'], nombre_mazo: nombre, dueno })
    },
    onSuccess: () => cliente.invalidateQueries(),
  })
}

export interface PedidoMejora {
  cambios: number
  bracket_objetivo: number
  presupuesto_clp: number | null
  fijas: string[]
  /** El arquetipo de EDHREC (slug); sin él, el que más se parece al mazo; 'ninguno', sin arquetipo. */
  arquetipo?: string | null
}

/** Propone cambios para el mazo (F5). No escribe nada: no invalida nada. */
export function useMejorarMazo(id: number) {
  return useMutation({
    mutationFn: (pedido: PedidoMejora) => api.post<MejoraMazo>(`/api/mazos/${id}/mejorar`, pedido),
  })
}

// --- Personas y compras («La compré», `compras.md`) ---

export function usePersonas() {
  return useQuery({
    queryKey: ['personas'],
    queryFn: () => api.get<{ personas: Persona[] }>('/api/personas'),
    staleTime: 60_000,
  })
}

export function useCrearPersona() {
  const cliente = useQueryClient()
  return useMutation({
    mutationFn: (pedido: { nombre: string; correo?: string | null }) => api.post<Persona>('/api/personas', pedido),
    onSuccess: () => {
      cliente.invalidateQueries({ queryKey: ['personas'] })
      cliente.invalidateQueries({ queryKey: ['coleccion'] })
    },
  })
}

export function useImpresionesOferta(carta: string, edicion: string | null, habilitado: boolean) {
  return useQuery({
    queryKey: ['impresiones-oferta', carta, edicion],
    queryFn: () => api.get<ImpresionesOferta>(`/api/compras/impresiones${construirConsulta({ carta, edicion })}`),
    enabled: habilitado,
    staleTime: 5 * 60_000,
  })
}

export interface PedidoCompra {
  persona: string
  carta: string
  tienda: string
  url: string | null
  edicion: string | null
  idioma: string
  estado: string
  acabado: string
  precio: number
  canasta: number
  cantidad: number
  pagado: number | null
  scryfall_id: string | null
}

function useInvalidarCompras() {
  const cliente = useQueryClient()
  return () => {
    for (const clave of ['compras', 'coleccion', 'carrito', 'ofertas', 'optimizador', 'mazos', 'mazo']) {
      cliente.invalidateQueries({ queryKey: [clave] })
    }
  }
}

export function useRegistrarCompra() {
  const invalidar = useInvalidarCompras()
  return useMutation({
    mutationFn: (pedido: PedidoCompra) => api.post<Compra>('/api/compras', pedido),
    onSuccess: invalidar,
  })
}

export function useAnularCompra() {
  const invalidar = useInvalidarCompras()
  return useMutation({
    mutationFn: (id: number) => api.post<Compra>(`/api/compras/${id}/anular`, {}),
    onSuccess: invalidar,
  })
}

export function useCompras(persona: string | null) {
  return useQuery({
    queryKey: ['compras', persona],
    queryFn: () => api.get<ResumenCompras>(`/api/compras${construirConsulta({ persona })}`),
  })
}

// --- Cómo recibe cada persona de cada tienda (2026-12-07) --------------------------------

export interface OpcionEntrega {
  modalidad: string
  etiqueta: string
  costo: number
  gratis_desde: number | null
  plazo_dias: number | null
  comuna: string
}

export interface EntregaTienda {
  tienda_id: number
  tienda: string
  url: string
  elegida: string | null
  // Sin elegir: se supone envío a domicilio.
  por_defecto: boolean
  opciones: OpcionEntrega[]
}

export function useEntregas() {
  return useQuery({ queryKey: ['entregas'], queryFn: () => api.get<EntregaTienda[]>('/api/entregas') })
}

export function useElegirEntrega() {
  const cliente = useQueryClient()
  return useMutation({
    mutationFn: ({ tienda_id, modalidad }: { tienda_id: number; modalidad: string }) =>
      api.enviar<{ ok: boolean }>('PUT', `/api/entregas/${tienda_id}`, { modalidad }),
    // Cambia los totales de todo lo que se compra: el carrito, las ofertas y el costo de los mazos.
    onSuccess: () => {
      for (const clave of ['entregas', 'carrito', 'ofertas', 'optimizador', 'mazo', 'mazos']) {
        cliente.invalidateQueries({ queryKey: [clave] })
      }
    },
  })
}

export function useDeshacerRechazo() {
  const cliente = useQueryClient()
  return useMutation({
    mutationFn: (datos: Pick<DatosRechazo, 'carta' | 'tienda' | 'url' | 'edicion'>) =>
      api.post<{ ok: boolean }>('/api/rechazos/deshacer', datos),
    onSuccess: () => {
      cliente.invalidateQueries({ queryKey: ['carrito'] })
      cliente.invalidateQueries({ queryKey: ['ofertas'] })
      cliente.invalidateQueries({ queryKey: ['optimizador'] })
      cliente.invalidateQueries({ queryKey: ['mazo'] })   // el costo de completar usa tus rechazos
    },
  })
}

// --- Solicitudes de acceso (2026-12-07): quien entra con Google sin cuenta espera la aprobación ---

export interface SolicitudAcceso {
  id: number
  correo: string
  nombre_google: string | null
  estado: 'pendiente' | 'rechazada'
  creada: string | null
  ultimo_intento: string | null
}

/** Solo del administrador con login: se vuelve a mirar cada minuto, para que el número del menú avise. */
export function useSolicitudes(activo: boolean) {
  return useQuery({
    queryKey: ['solicitudes'],
    queryFn: () => api.get<{ solicitudes: SolicitudAcceso[] }>('/api/solicitudes'),
    enabled: activo,
    refetchInterval: 60_000,
  })
}

export function useResolverSolicitud() {
  const cliente = useQueryClient()
  return useMutation({
    mutationFn: ({ id, nombre }: { id: number; nombre: string | null }) =>
      nombre === null
        ? api.post<{ ok: boolean }>(`/api/solicitudes/${id}/rechazar`)
        : api.post<{ ok: boolean; persona: string }>(`/api/solicitudes/${id}/aprobar`, { nombre }),
    onSuccess: () => {
      cliente.invalidateQueries({ queryKey: ['solicitudes'] })
      cliente.invalidateQueries({ queryKey: ['personas'] })
    },
  })
}
