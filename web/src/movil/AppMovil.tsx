// La app del móvil: la portada *Comprar* de solo lectura, sobre la foto que
// publica la corrida (`src/movil.py`). Mismos componentes que la app del PC;
// lo que cambia es de dónde salen los datos y que no hay nada que escribir:
// ni supuestos, ni rechazos, ni corridas.

import { useQuery } from '@tanstack/react-query'
import clsx from 'clsx'
import { Clock, Info, MessageCircle, Package, RefreshCw, Search, Tag, WifiOff } from 'lucide-react'
import { useDeferredValue, useEffect, useMemo, useRef, useState } from 'react'

import { usarResolverImagen } from '../api/cliente'
import type { CartaCarrito, GrupoWhatsapp } from '../api/tipos'
import { FichaCarta } from '../componentes/DetalleCarta'
import { ResultadoOptimizacion } from '../componentes/Optimizador'
import { Pedidos } from '../componentes/Pedidos'
import { TablaCarrito } from '../componentes/TablaCarrito'
import { AvisoExportar, CartasWhatsapp, MazosWhatsapp } from '../componentes/Whatsapp'
import { Aviso, Cargando, PanelLateral, Tarjeta } from '../componentes/ui/base'
import { clp, fechaCorta, fechaHora, haceHoras, tiendaCorta } from '../lib/formato'
import { Kpi, Mejores, marcasDeWhatsapp } from '../paginas/Comprar'
import { descargarFoto, horasDesde, nombreCorto, resolverImagenes, type Foto, type FotoDescargada } from './foto'

// Desde cuántas horas los precios de la foto se anuncian como viejos. La corrida
// es diaria: más de un día y medio es que el PC no corrió o no pudo publicar.
const HORAS_FOTO_VIEJA = 36
// Mismo criterio que la portada del PC (`HORAS_TIENDA_ATRASADA`, `DIAS_BENCHMARK_VIEJO`).
const HORAS_TIENDA_ATRASADA = 48
const DIAS_BENCHMARK_VIEJO = 3

const CLAVE_VISTA = 'mtg.movil.vista'

function leerVista(): string | null {
  try {
    return window.localStorage.getItem(CLAVE_VISTA)
  } catch {
    return null
  }
}

function guardarVista(id: string) {
  try {
    window.localStorage.setItem(CLAVE_VISTA, id)
  } catch {
    // Sin almacenamiento: la vista se olvida al cerrar, nada más.
  }
}

async function bajarFoto(): Promise<FotoDescargada> {
  const descargada = await descargarFoto()
  // Antes de dibujar: las imágenes salen de la foto, no de `/api/imagen`.
  usarResolverImagen(resolverImagenes(descargada.foto.imagenes))
  return descargada
}

/**
 * El botón «atrás» de Android cierra el panel abierto en vez de salir de la app.
 * Abrir un panel agrega una entrada al historial; cerrarlo a mano la saca.
 */
function useCerrarConAtras(abierto: boolean, cerrar: () => void) {
  const alCerrar = useRef(cerrar)
  useEffect(() => {
    alCerrar.current = cerrar
  })
  useEffect(() => {
    if (!abierto) return
    window.history.pushState({ panel: true }, '')
    const alVolver = () => alCerrar.current()
    window.addEventListener('popstate', alVolver)
    return () => {
      window.removeEventListener('popstate', alVolver)
      if (window.history.state?.panel) window.history.back()
    }
  }, [abierto])
}

/** Cuándo se actualizaron por última vez las tiendas locales y el benchmark, vistos desde ahora. */
function frescura(foto: Foto, ahora: Date) {
  const locales = foto.frescura.tiendas.filter((t) => !t.benchmark && t.ultima)
  const ultima = locales.reduce<string | null>((max, t) => (max === null || t.ultima! > max ? t.ultima : max), null)
  const atrasadas = locales
    .map((t) => ({ tienda: t.tienda, horas: horasDesde(t.ultima!, ahora) }))
    .filter((t) => t.horas > HORAS_TIENDA_ATRASADA)
  const benchmarkDias = foto.frescura.benchmark_fecha
    ? Math.floor(horasDesde(`${foto.frescura.benchmark_fecha}T12:00:00`, ahora) / 24)
    : null
  return { horasDatos: ultima ? horasDesde(ultima, ahora) : null, atrasadas, benchmarkDias }
}

/**
 * Los grupos por exportar, medidos contra la hora del teléfono y no contra la de
 * la foto: la foto puede tener un día y el plazo de los mensajes sigue corriendo.
 */
function gruposAlDia(grupos: GrupoWhatsapp[], diasAviso: number, diasMensajes: number, ahora: Date): GrupoWhatsapp[] {
  return grupos.map((g) => {
    const dias = horasDesde(g.importado, ahora) / 24
    return { ...g, dias, exportar: dias >= diasAviso, perdiendo: dias >= diasMensajes }
  })
}

export function AppMovil() {
  const consulta = useQuery({
    queryKey: ['foto'],
    queryFn: bajarFoto,
    // La foto cambia una vez al día: volver a la app la revisa, pero sin insistir.
    staleTime: 5 * 60_000,
    refetchOnWindowFocus: true,
    // Reintentar no arregla una sesión vencida ni la falta de señal: para eso está el botón.
    retry: false,
  })
  const [vistaId, setVistaId] = useState<string | null>(leerVista)
  const [busqueda, setBusqueda] = useState('')
  const [soloConvenientes, setSoloConvenientes] = useState(false)
  const [elegida, setElegida] = useState<CartaCarrito | null>(null)
  const [optimizando, setOptimizando] = useState(false)
  const busquedaDiferida = useDeferredValue(busqueda)

  useCerrarConAtras(elegida !== null, () => setElegida(null))
  useCerrarConAtras(optimizando, () => setOptimizando(false))

  const foto = consulta.data?.foto
  const vista = foto?.vistas.find((v) => v.id === vistaId) ?? foto?.vistas[0]
  const datos = vista?.carrito

  const visibles = useMemo(() => {
    const texto = busquedaDiferida.trim().toLowerCase()
    return (datos?.cartas ?? []).filter(
      (c) =>
        (!soloConvenientes || c.evaluacion === 'conveniente') &&
        (!texto || c.carta.toLowerCase().includes(texto)),
    )
  }, [datos, busquedaDiferida, soloConvenientes])

  const elegirVista = (id: string) => {
    setVistaId(id)
    guardarVista(id)
    window.scrollTo({ top: 0 })
  }

  // "Hace cuánto" se mide desde la última descarga: volver a la app la repite y lo pone al día.
  const ahora = useMemo(() => new Date(consulta.dataUpdatedAt), [consulta.dataUpdatedAt])
  const fresca = foto ? frescura(foto, ahora) : null

  const whatsapp = foto?.whatsapp ?? null
  const marcasWhatsapp = useMemo(() => marcasDeWhatsapp(whatsapp?.cartas), [whatsapp])
  // En la vista de un mazo, solo las cartas de ese mazo; los tokens no están en las listas.
  const cartasWhatsapp = useMemo(() => {
    const cartas = whatsapp?.cartas ?? []
    if (!vista || vista.id === 'todo') return cartas
    const delMazo = new Set(vista.carrito.cartas.map((c) => c.carta))
    return cartas.filter((c) => delMazo.has(c.carta) || c.mazo === vista.etiqueta)
  }, [whatsapp, vista])
  const masBaratas = cartasWhatsapp.filter((c) => (c.ahorro ?? 0) > 0).length

  return (
    <div className="min-h-screen pb-[env(safe-area-inset-bottom)]">
      <header className="sticky top-0 z-20 border-b border-borde bg-superficie/95 pt-[env(safe-area-inset-top)] backdrop-blur">
        <div className="flex h-14 items-center gap-2.5 px-4">
          <img src="./sello.svg" alt="" className="size-8 shrink-0" />
          <div className="min-w-0 flex-1">
            <p className="font-marca text-[13px] font-bold tracking-[0.08em] uppercase">
              MTG <span className="text-marca">Price</span> Tracker
            </p>
            {foto && (
              <p className="truncate text-xs text-tenue">
                Foto {haceHoras(horasDesde(foto.generada, ahora))} · {fechaHora(foto.generada)}
              </p>
            )}
          </div>
          <button
            type="button" onClick={() => consulta.refetch()} aria-label="Buscar una foto más nueva"
            className="rounded-lg p-2 text-suave active:bg-superficie-2"
          >
            <RefreshCw className={clsx('size-5', consulta.isFetching && 'animate-spin text-acento')} />
          </button>
        </div>
        {foto && foto.vistas.length > 1 && (
          <nav aria-label="Mazo" className="flex gap-2 overflow-x-auto px-4 pb-2.5 [scrollbar-width:none]">
            {foto.vistas.map((v) => (
              <button
                key={v.id} type="button" onClick={() => elegirVista(v.id)} aria-pressed={v.id === vista?.id}
                title={v.etiqueta}
                className={clsx(
                  'shrink-0 rounded-full border px-3 py-1 text-sm whitespace-nowrap transition',
                  v.id === vista?.id
                    ? 'border-acento bg-acento text-acento-texto'
                    : 'border-borde bg-superficie text-suave',
                )}
              >
                {nombreCorto(v.etiqueta)} <span className="cifra opacity-70">{v.carrito.cartas.length}</span>
              </button>
            ))}
          </nav>
        )}
      </header>

      <main className="space-y-4 px-4 py-4">
        {consulta.isLoading && <Cargando texto="Bajando la foto…" />}
        {consulta.error && !foto && (
          <Aviso tono="malo" titulo="No hay foto">{consulta.error.message}</Aviso>
        )}

        {foto && fresca && datos && vista && (
          <>
            {consulta.data?.guardada && (
              <Aviso tono="medio" icono={<WifiOff className="size-4" />} titulo="Sin conexión">
                Es la última foto guardada en el teléfono.
              </Aviso>
            )}
            {fresca.horasDatos !== null && fresca.horasDatos > HORAS_FOTO_VIEJA && (
              <Aviso tono="medio" icono={<Clock className="size-4" />} titulo="Precios viejos">
                La última corrida es de {haceHoras(fresca.horasDatos)}: el PC no ha corrido o no pudo publicar.
              </Aviso>
            )}
            {fresca.benchmarkDias !== null && fresca.benchmarkDias > DIAS_BENCHMARK_VIEJO && (
              <p className="flex items-center gap-2 text-sm text-medio">
                <Clock className="size-4 shrink-0" />
                Card Kingdom es del {fechaCorta(foto.frescura.benchmark_fecha)}: el Dólar Efectivo mide contra un pricelist viejo.
              </p>
            )}
            {fresca.atrasadas.length > 0 && (
              <p className="flex items-start gap-2 text-sm text-medio">
                <Clock className="mt-0.5 size-4 shrink-0" />
                <span>Sin actualizarse hace más de 48 h: {fresca.atrasadas.map((t) => `${tiendaCorta(t.tienda)} (${haceHoras(t.horas)})`).join(', ')}.</span>
              </p>
            )}
            {whatsapp && (
              <AvisoExportar
                grupos={gruposAlDia(whatsapp.grupos, whatsapp.dias_aviso, whatsapp.dias_mensajes, ahora)}
                diasMensajes={whatsapp.dias_mensajes}
              />
            )}
            {foto.promociones.map((p) => (
              <p key={p.tienda} className="flex items-start gap-2 text-sm text-suave">
                <Tag className="mt-0.5 size-4 shrink-0 text-acento" />
                <span><strong className="text-texto">{tiendaCorta(p.tienda)}</strong> tiene {p.pct}% de descuento{p.nota ? ` (${p.nota})` : ''}: ya está descontado.</span>
              </p>
            ))}

            <div className="grid grid-cols-2 gap-3">
              <Kpi
                etiqueta="Total del carrito" valor={clp(datos.total?.total)}
                detalle={`${datos.total?.cartas ?? 0} cartas · ${datos.pedidos.length} pedidos`}
              />
              <Kpi
                etiqueta="Convenientes" valor={String(datos.conteo_evaluacion.conveniente)} tono="bueno"
                detalle={`bajo $${datos.umbrales.conveniente} por dólar`}
              />
              <Kpi
                etiqueta="Con oferta" valor={vista.id === 'todo' ? `${datos.cartas.length} / ${datos.cartas_activas}` : String(datos.cartas.length)}
                detalle={vista.id === 'todo' ? 'de las cartas activas' : vista.etiqueta}
              />
              {/* El umbral de conveniente ya lo dice la tarjeta de al lado; los dos juntos no cabían. */}
              <Kpi etiqueta="Tasa" valor={clp(datos.tasa)} detalle="pesos por dólar" />
            </div>

            <Mejores cartas={datos.cartas} alElegir={setElegida} carrusel />

            {masBaratas > 0 && (
              <a href="#whatsapp" className="flex items-center gap-2 text-sm text-bueno">
                <MessageCircle className="size-4 shrink-0" />
                {masBaratas} carta{masBaratas > 1 ? 's' : ''} más barata{masBaratas > 1 ? 's' : ''} en WhatsApp ↓
              </a>
            )}

            <div className="flex items-center gap-2">
              <div className="relative min-w-0 flex-1">
                <Search className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-tenue" />
                <input
                  value={busqueda} onChange={(e) => setBusqueda(e.target.value)} type="search"
                  placeholder="Buscar carta…" aria-label="Buscar carta"
                  className="h-10 w-full rounded-lg border border-borde bg-superficie pr-3 pl-9 text-base outline-none focus:border-acento"
                />
              </div>
              <label className="inline-flex h-10 shrink-0 items-center gap-2 rounded-lg border border-borde bg-superficie px-3 text-sm text-suave">
                <input
                  type="checkbox" checked={soloConvenientes} onChange={(e) => setSoloConvenientes(e.target.checked)}
                  className="accent-[var(--acento)]"
                />
                Convenientes
              </label>
            </div>

            <Tarjeta className="overflow-hidden">
              <TablaCarrito
                cartas={visibles} tasa={datos.tasa} alElegir={setElegida} seleccionada={elegida?.carta ?? null}
                whatsapp={marcasWhatsapp}
              />
            </Tarjeta>

            <Pedidos carrito={datos} alOptimizar={() => setOptimizando(true)} />

            {whatsapp && (cartasWhatsapp.length > 0 || whatsapp.mazos.length > 0) && (
              <section id="whatsapp" className="scroll-mt-28 space-y-3">
                <Tarjeta className="overflow-hidden">
                  <header className="border-b border-borde px-3 py-2.5">
                    <h2 className="flex items-center gap-2 font-semibold">
                      <MessageCircle className="size-4" /> En venta en WhatsApp
                    </h2>
                    <p className="text-xs text-tenue">
                      Factor × Card Kingdom de esa impresión. Idioma y estado, con el vendedor.
                    </p>
                  </header>
                  <CartasWhatsapp cartas={cartasWhatsapp} />
                </Tarjeta>
                {vista.id === 'todo' && whatsapp.mazos.length > 0 && (
                  <details className="overflow-hidden rounded-xl border border-borde bg-superficie">
                    <summary className="flex cursor-pointer items-center gap-2 px-3 py-2.5 font-semibold">
                      <Package className="size-4" /> Mazos y lotes completos
                      <span className="cifra text-sm font-normal text-tenue">{whatsapp.mazos.length}</span>
                    </summary>
                    <div className="border-t border-borde"><MazosWhatsapp mazos={whatsapp.mazos} /></div>
                  </details>
                )}
              </section>
            )}

            <p className="flex items-start gap-2 pb-2 text-xs text-tenue">
              <Info className="mt-0.5 size-3.5 shrink-0" />
              Supuestos por defecto: entrega repartida entre {foto.canasta} cartas y hasta {Math.round(foto.tolerancia * 100)}% de más por la copia preferida.
              Para moverlos, rechazar ofertas o actualizar, usa la app del PC.
            </p>
          </>
        )}
      </main>

      {elegida && foto && (
        <FichaCarta
          carta={elegida} canasta={foto.canasta} datos={foto.ofertas[elegida.carta]} cargando={false}
          alCerrar={() => setElegida(null)} rechazable={false}
        />
      )}
      {vista && (
        <PanelLateral
          abierto={optimizando} alCerrar={() => setOptimizando(false)}
          titulo={
            <div>
              <h2 className="text-lg font-semibold">Optimizador de pedido</h2>
              <p className="text-sm text-suave">{vista.etiqueta}: en qué pedidos comprar qué, despachos incluidos.</p>
            </div>
          }
        >
          <ResultadoOptimizacion data={vista.optimizador} tope={null} />
        </PanelLateral>
      )}
    </div>
  )
}
