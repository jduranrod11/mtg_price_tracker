// Portada: qué comprar hoy. Arriba el estado de los datos (y el botón para
// ponerlos al día), después el carrito ordenado por Dólar Efectivo y, al lado,
// cuánto se paga pedido por pedido.

import clsx from 'clsx'
import { Clock, Download, Search, SlidersHorizontal, Tag } from 'lucide-react'
import { useDeferredValue, useMemo, useState, type PointerEvent } from 'react'

import { urlCatalogo, useCarrito, useEntregas, useEstado, useWhatsapp } from '../api/consultas'
import { ErrorApi, urlImagen } from '../api/cliente'
import type { CartaCarrito, CartaWhatsapp } from '../api/tipos'
import { Concepto } from '../componentes/Concepto'
import { DetalleCarta } from '../componentes/DetalleCarta'
import { FlujoDiario } from '../componentes/FlujoDiario'
import { Optimizador } from '../componentes/Optimizador'
import { Pedidos } from '../componentes/Pedidos'
import { TONO_EVALUACION, TablaCarrito, enSuMinimo, type MarcaWhatsapp } from '../componentes/TablaCarrito'
import { AvisoExportar } from '../componentes/Whatsapp'
import { Aviso, Cargando, Insignia, Segmentado, Tarjeta } from '../componentes/ui/base'
import { Desplegable, SeleccionMultiple } from '../componentes/ui/desplegable'
import { clp, entero, haceHoras, tiendaCorta } from '../lib/formato'
import { PARAMETROS_POR_DEFECTO, useParametros } from '../lib/parametros'
import { useEsAdmin } from '../lib/sesion'
import { Link } from 'react-router-dom'

export function Kpi({ etiqueta, valor, detalle, tono }: {
  etiqueta: string; valor: string; detalle?: string; tono?: 'bueno'
}) {
  return (
    <Tarjeta className="px-4 py-3">
      <p className="text-xs text-tenue">{etiqueta}</p>
      <p className={`cifra mt-0.5 text-xl font-semibold ${tono === 'bueno' ? 'text-bueno' : ''}`}>{valor}</p>
      {detalle && <p className="cifra truncate text-xs text-suave">{detalle}</p>}
    </Tarjeta>
  )
}

/**
 * El brillo foil sigue al puntero y la carta se inclina hacia él. Se escribe en variables CSS
 * (sin estado de React): mover el mouse no vuelve a dibujar la portada.
 */
function inclinar(e: PointerEvent<HTMLElement>) {
  if (e.pointerType !== 'mouse') return
  const caja = e.currentTarget.getBoundingClientRect()
  const x = (e.clientX - caja.left) / caja.width
  const y = (e.clientY - caja.top) / caja.height
  e.currentTarget.style.setProperty('--foil-x', `${x * 100}%`)
  e.currentTarget.style.setProperty('--foil-y', `${y * 100}%`)
  e.currentTarget.style.setProperty('--inclina-x', `${(0.5 - y) * 10}deg`)
  e.currentTarget.style.setProperty('--inclina-y', `${(x - 0.5) * 12}deg`)
}

function enderezar(e: PointerEvent<HTMLElement>) {
  for (const v of ['--foil-x', '--foil-y', '--inclina-x', '--inclina-y']) e.currentTarget.style.removeProperty(v)
}

/**
 * Las cinco de mejor Dólar Efectivo, con su carta a la vista: lo primero que se mira.
 * Las que hoy están en su mínimo de 30 días brillan como una carta foil (y lo dicen en texto):
 * el brillo es información, no adorno.
 * En el teléfono van en `carrusel`: en grilla ocupaban una pantalla entera antes de la lista.
 */
export function Mejores({ cartas, alElegir, carrusel = false }: {
  cartas: CartaCarrito[]; alElegir: (c: CartaCarrito) => void; carrusel?: boolean
}) {
  const top = cartas.filter((c) => c.dolar_efectivo !== null).slice(0, 5)
  if (!top.length) return null
  return (
    <section
      aria-label="Mejores oportunidades"
      className={carrusel
        ? '-mx-4 flex snap-x gap-3 overflow-x-auto px-4 pb-1 [scrollbar-width:none]'
        : 'grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5'}
    >
      {top.map((c, i) => {
        const foil = enSuMinimo(c.vs_minimo)
        return (
        <button
          key={c.carta} type="button" onClick={() => alElegir(c)}
          onPointerMove={foil ? inclinar : undefined} onPointerLeave={foil ? enderezar : undefined}
          className={clsx(
            'group overflow-hidden rounded-xl border border-borde bg-superficie text-left transition hover:border-acento/50 hover:shadow-md',
            foil && 'carta-foil',
            carrusel && 'w-36 shrink-0 snap-start',
          )}
        >
          <div className="relative aspect-[5/4] overflow-hidden bg-superficie-2">
            <img src={urlImagen(c.carta, c.edicion, 'normal')} alt="" loading="lazy" className="w-full object-cover object-top transition group-hover:scale-[1.03]" />
            {foil && <span aria-hidden className="brillo-foil" />}
            {/* Abajo: arriba tapaba el nombre impreso en la carta. */}
            <span className="absolute bottom-2 left-2 rounded-md bg-black/60 px-1.5 text-xs font-semibold text-white">#{i + 1}</span>
            {foil && (
              <span className="absolute right-2 bottom-2 rounded-md bg-black/60 px-1.5 text-xs font-medium text-white"
                    title="El precio de hoy es el más bajo de los últimos 30 días">{carrusel ? 'mínimo' : 'mínimo 30 días'}</span>
            )}
          </div>
          <div className="space-y-0.5 p-3">
            <p className="truncate text-sm font-medium">{c.carta}</p>
            <p className="truncate text-xs text-tenue">{tiendaCorta(c.pedido)}</p>
            <div className="flex items-center justify-between pt-1">
              {/* El precio de la tienda arriba y el costo real al lado (Fase 3), como en la tabla. */}
              <span className="cifra min-w-0 truncate text-sm">
                {clp(c.precio)}
                {Math.round(c.precio_total) !== Math.round(c.precio) && <span className="text-xs text-tenue"> · real {clp(c.precio_total)}</span>}
              </span>
              <Insignia tono={TONO_EVALUACION[c.evaluacion]} className="cifra">{entero(c.dolar_efectivo)}</Insignia>
            </div>
          </div>
        </button>
        )
      })}
    </section>
  )
}

/** Carta → su mejor oferta en WhatsApp, para marcarla en el carrito. */
export function marcasDeWhatsapp(cartas: CartaWhatsapp[] | undefined): Record<string, MarcaWhatsapp> {
  const marcas: Record<string, MarcaWhatsapp> = {}
  for (const c of cartas ?? []) marcas[c.carta] = { precio: c.mejor.precio, ahorro: c.ahorro }
  return marcas
}

function Parametros() {
  const { parametros, cambiar, restablecer, modificados } = useParametros()
  return (
    <Desplegable
      alineacion="derecha"
      ancho="w-80"
      boton={(abierto, alternar) => (
        <button
          type="button" onClick={alternar} aria-expanded={abierto}
          className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-borde bg-superficie px-3 text-sm text-suave hover:text-texto"
        >
          <SlidersHorizontal className="size-4" /> Supuestos
          {modificados && <span className="size-1.5 rounded-full bg-acento" />}
        </button>
      )}
    >
      {() => (
        <div className="space-y-4 p-2 text-sm">
          <div>
            <span className="flex justify-between">
              <span><label htmlFor="supuesto-canasta">Cartas por pedido</label> <Concepto termino="canasta" soloIcono className="align-middle" /></span>
              <span className="cifra font-medium">{parametros.canasta}</span>
            </span>
            <input
              id="supuesto-canasta" type="range" min={1} max={20} value={parametros.canasta}
              onChange={(e) => cambiar({ canasta: Number(e.target.value) })}
              className="mt-1 w-full accent-[var(--acento)]"
            />
            <span className="text-xs text-tenue">El despacho se reparte entre las cartas de un pedido. Con 1 se ve el peor caso.</span>
          </div>
          <label className="block">
            <span className="flex justify-between">
              <span>Pagar de más por la preferida</span>
              <span className="cifra font-medium">{Math.round(parametros.tolerancia * 100)}%</span>
            </span>
            <input
              type="range" min={0} max={100} step={5} value={Math.round(parametros.tolerancia * 100)}
              onChange={(e) => cambiar({ tolerancia: Number(e.target.value) / 100 })}
              className="mt-1 w-full accent-[var(--acento)]"
            />
            <span className="text-xs text-tenue">Se prefiere EN/NM → EN/LP → ES/NM → ES/LP si no cuesta más que esto sobre la más barata.</span>
          </label>
          <label className="flex items-center gap-2">
            <input
              type="checkbox" checked={parametros.incluir_inactivas}
              onChange={(e) => cambiar({ incluir_inactivas: e.target.checked })}
              className="accent-[var(--acento)]"
            />
            Incluir cartas inactivas (ya compradas)
          </label>
          {modificados && (
            <button type="button" onClick={restablecer} className="text-xs text-acento hover:underline">
              Volver a los valores por defecto
            </button>
          )}
        </div>
      )}
    </Desplegable>
  )
}

export function Comprar() {
  const { parametros, cambiar } = useParametros()
  const estado = useEstado()
  const carrito = useCarrito(parametros)
  const [busqueda, setBusqueda] = useState('')
  const [soloConvenientes, setSoloConvenientes] = useState(false)
  const [elegida, setElegida] = useState<CartaCarrito | null>(null)
  const [optimizando, setOptimizando] = useState(false)
  const busquedaDiferida = useDeferredValue(busqueda)
  const admin = useEsAdmin()
  const whatsapp = useWhatsapp('wishlist', admin)
  const marcasWhatsapp = useMemo(() => marcasDeWhatsapp(whatsapp.data?.cartas), [whatsapp.data])

  const visibles = useMemo(() => {
    const texto = busquedaDiferida.trim().toLowerCase()
    return (carrito.data?.cartas ?? []).filter(
      (c) =>
        (!soloConvenientes || c.evaluacion === 'conveniente') &&
        (!texto || c.carta.toLowerCase().includes(texto) || (c.mazo ?? '').toLowerCase().includes(texto)),
    )
  }, [carrito.data, busquedaDiferida, soloConvenientes])

  const datos = carrito.data
  const sinTasa = carrito.error instanceof ErrorApi && carrito.error.estado === 409

  return (
    <div className="space-y-5">
      {/* Correr y renovar el pase es del administrador (`cuentas.md`). */}
      {admin && estado.data && <FlujoDiario estado={estado.data} />}
      {estado.data?.whatsapp && <AvisoExportar grupos={estado.data.whatsapp} compacto />}

      {estado.data?.promociones.map((p) => (
        <p key={p.tienda} className="flex items-center gap-2 text-sm text-suave">
          <Tag className="size-4 text-acento" />
          <span><strong className="text-texto">{tiendaCorta(p.tienda)}</strong> tiene {p.pct}% de descuento{p.nota ? ` (${p.nota})` : ''}: ya está descontado en el costo real.</span>
        </p>
      ))}

      {(() => {
        // Una tienda que no corre hace días queda en el ranking con precios viejos.
        // Es operación del administrador (`cuentas.md`): un amigo no puede hacer nada con eso.
        const atrasadas = admin ? estado.data?.frescura.tiendas.filter((t) => t.atrasada && !t.benchmark) ?? [] : []
        return atrasadas.length > 0 && (
          <p className="flex items-center gap-2 text-sm text-medio">
            <Clock className="size-4" />
            Llevan más de 48 h sin actualizarse: {atrasadas.map((t) => `${tiendaCorta(t.tienda)} (${haceHoras(t.horas)})`).join(', ')}.
          </p>
        )
      })()}

      {sinTasa && <Aviso tono="malo" titulo="Falta la tasa CLP/USD">{carrito.error?.message}</Aviso>}
      {carrito.error && !sinTasa && <Aviso tono="malo" titulo="No se pudo cargar el carrito">{carrito.error.message}</Aviso>}
      {!admin && datos && datos.cartas_activas === 0 && (
        <Aviso tono="info" titulo="Todavía no hay cartas que te falten">
          Importa tus mazos en <Link to="/mazos" className="text-acento underline">Mazos</Link> (de Moxfield o
          Archidekt): acá verás lo que te falta, dónde está más barato y en qué pedidos conviene comprarlo.
          Los precios se actualizan cada día.
        </Aviso>
      )}
      {!admin && <AvisoEntrega />}
      {carrito.isLoading && <Cargando texto="Calculando el carrito…" />}

      {datos && (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <Kpi
              etiqueta="Total del carrito" valor={clp(datos.total?.total)}
              detalle={`${datos.total?.cartas ?? 0} cartas · ${datos.pedidos.length} pedidos`}
            />
            <Kpi
              etiqueta="Convenientes" valor={String(datos.conteo_evaluacion.conveniente)} tono="bueno"
              detalle={`bajo $${datos.umbrales.conveniente} por dólar`}
            />
            <Kpi
              etiqueta="Con oferta" valor={`${datos.cartas.length} / ${datos.cartas_activas}`}
              detalle={datos.cartas_activas > datos.cartas.length ? `${datos.cartas_activas - datos.cartas.length} sin stock en ninguna tienda` : 'todas las activas'}
            />
            <Kpi
              etiqueta="Tasa de referencia" valor={clp(datos.tasa)}
              detalle={`semáforo: < $${datos.umbrales.conveniente} · ≤ $${datos.umbrales.mercado}`}
            />
          </div>

          <Mejores cartas={datos.cartas} alElegir={setElegida} />

          <div className="flex flex-wrap items-center gap-2">
            <div className="relative min-w-[200px] flex-1">
              <Search className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-tenue" />
              <input
                value={busqueda} onChange={(e) => setBusqueda(e.target.value)}
                placeholder="Buscar carta o mazo…"
                className="h-9 w-full rounded-lg border border-borde bg-superficie pr-3 pl-9 text-sm outline-none focus:border-acento"
              />
            </div>
            <Segmentado
              etiqueta="Tipo"
              valor={parametros.tipo ?? 'todo'}
              alCambiar={(v) => cambiar({ tipo: v === 'todo' ? null : v })}
              opciones={[
                { valor: 'todo', etiqueta: 'Todo' },
                { valor: 'carta', etiqueta: 'Cartas' },
                { valor: 'token', etiqueta: 'Tokens' },
              ]}
            />
            <SeleccionMultiple
              etiqueta="Mazo" opciones={datos.opciones.mazos} seleccion={parametros.mazos}
              alCambiar={(mazos) => cambiar({ mazos })}
            />
            <SeleccionMultiple
              etiqueta="Tienda" opciones={datos.opciones.tiendas} seleccion={parametros.tiendas}
              alCambiar={(tiendas) => cambiar({ tiendas })} formatear={tiendaCorta}
            />
            <label className="inline-flex h-9 items-center gap-2 rounded-lg border border-borde bg-superficie px-3 text-sm text-suave">
              <input
                type="checkbox" checked={soloConvenientes} onChange={(e) => setSoloConvenientes(e.target.checked)}
                className="accent-[var(--acento)]"
              />
              Solo convenientes
            </label>
            <Parametros />
            {admin && <a
              href={urlCatalogo(parametros)} title="Todas las ofertas vigentes con estos filtros, no solo las ganadoras"
              className="inline-flex h-9 items-center gap-1.5 rounded-lg border border-borde bg-superficie px-3 text-sm text-suave hover:text-texto"
            >
              <Download className="size-4" /> Catálogo CSV
            </a>}
            {(parametros.mazos.length > 0 || parametros.tiendas.length > 0 || parametros.tipo) && (
              <button
                type="button"
                onClick={() => cambiar({ mazos: PARAMETROS_POR_DEFECTO.mazos, tiendas: [], tipo: null })}
                className="text-sm text-acento hover:underline"
              >
                Limpiar filtros
              </button>
            )}
          </div>

          <div className="grid grid-cols-[minmax(0,1fr)] items-start gap-5 xl:grid-cols-[minmax(0,1fr)_320px]">
            <Tarjeta className={carrito.isFetching ? 'min-w-0 opacity-70 transition' : 'min-w-0 transition'}>
              <TablaCarrito
                cartas={visibles} tasa={datos.tasa} alElegir={setElegida} seleccionada={elegida?.carta ?? null}
                whatsapp={marcasWhatsapp}
              />
            </Tarjeta>
            <div className="xl:sticky xl:top-20">
              <Pedidos carrito={datos} alOptimizar={() => setOptimizando(true)} />
            </div>
          </div>
        </>
      )}

      <DetalleCarta carta={elegida} canasta={parametros.canasta} alCerrar={() => setElegida(null)} />
      <Optimizador abierto={optimizando} alCerrar={() => setOptimizando(false)} parametros={parametros} />
    </div>
  )
}

/** Para un amigo que todavía no eligió cómo recibe (2026-12-07): sus totales suponen envío a domicilio. */
function AvisoEntrega() {
  const { data } = useEntregas()
  // Solo las que hoy te miden con envío y además ofrecen retiro: ahí elegir puede bajar el total.
  const sinElegir = data?.filter((t) => t.por_defecto && t.elegida === 'envio_domicilio'
    && t.opciones.some((o) => o.modalidad === 'retiro_tienda')).length ?? 0
  if (sinElegir === 0) return null
  return (
    <p className="text-sm text-suave">
      Tus totales suponen envío a domicilio en {sinElegir === 1 ? '1 tienda' : `${sinElegir} tiendas`} donde también
      se puede retirar. <Link to="/entregas" className="text-acento underline">Elige cómo recibes</Link>.
    </p>
  )
}
