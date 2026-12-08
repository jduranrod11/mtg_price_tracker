// «Dónde comprarlo» (Fase 3, 2026-12-08): lo que falta del mazo, pedido por pedido. Antes era
// una línea de texto («Pedidos: catlotus.cl $28.400 · …») que a un amigo no le decía qué hacer.
// Cada pedido es una tarjeta con sus cartas, su envío y cuánto pesa en el total; al tocarla se
// ven sus cartas. En el teléfono las tarjetas se deslizan de lado. Los números son los mismos
// del costo para completar (`costo_de_completar`, Reglas #7: la entrega va una vez por pedido).

import clsx from 'clsx'
import { Globe, Truck } from 'lucide-react'
import { useState } from 'react'

import { urlImagen } from '../api/cliente'
import type { DetalleMazo, EntradaMazo } from '../api/tipos'
import { clp, entero, tiendaCorta } from '../lib/formato'
import { Concepto } from './Concepto'

const REFERENCIA = '__card_kingdom__'

function cartasDe(entradas: EntradaMazo[], pedido: string): EntradaMazo[] {
  return entradas.filter((e) => !e.la_tiene && (pedido === REFERENCIA
    ? e.origen_precio === 'card_kingdom'
    // `pedido` llega desde el 2026-12-08; antes, la tienda era la clave fuera del marketplace.
    : e.origen_precio === 'local' && (e.pedido ?? e.tienda) === pedido))
}

function TarjetaPedido({ activa, alElegir, children, fraccion, referencia = false }: {
  activa: boolean; alElegir: () => void; children: React.ReactNode; fraccion: number; referencia?: boolean
}) {
  return (
    <button type="button" aria-pressed={activa} onClick={alElegir}
            className={clsx('flex w-44 shrink-0 snap-start flex-col gap-1 rounded-xl border p-3 text-left transition',
                            'hover:-translate-y-0.5 hover:shadow-sm motion-reduce:transition-none motion-reduce:hover:translate-y-0',
                            activa ? 'border-acento bg-acento-suave' : 'border-borde bg-superficie',
                            referencia && !activa && 'border-dashed')}>
      {children}
      {/* Cuánto se lleva este pedido del total: se ve de un vistazo dónde va la plata. */}
      <span className="mt-1 h-1 w-full overflow-hidden rounded-full bg-superficie-2" aria-hidden>
        <span className={clsx('block h-full rounded-full', referencia ? 'bg-tenue' : 'bg-acento')}
              style={{ width: `${Math.max(4, Math.round(fraccion * 100))}%` }} />
      </span>
    </button>
  )
}

export function DondeComprarlo({ costo, entradas }: { costo: NonNullable<DetalleMazo['costo']>; entradas: EntradaMazo[] }) {
  const [elegido, setElegido] = useState<string | null>(null)
  const pedidos = [...costo.pedidos].sort((a, b) => b.Total_CLP - a.Total_CLP)
  const copiasSinOferta = cartasDe(entradas, REFERENCIA).reduce((s, e) => s + e.cantidad, 0)
  const sinPrecio = entradas.filter((e) => !e.la_tiene && e.origen_precio === 'sin_precio').length
  if (pedidos.length === 0 && costo.referencia_clp === 0) return null
  const total = Math.max(1, costo.total_clp)
  const cartas = elegido ? cartasDe(entradas, elegido) : []
  const alternar = (clave: string) => setElegido((actual) => (actual === clave ? null : clave))

  return (
    <section aria-labelledby="donde-comprarlo" className="space-y-2">
      <div className="flex flex-wrap items-baseline justify-between gap-x-3">
        <h2 id="donde-comprarlo" className="font-medium">Dónde comprarlo</h2>
        <p className="cifra text-xs text-suave">
          {pedidos.length} pedido{pedidos.length === 1 ? '' : 's'} · {clp(costo.local_clp)} con envío
          {sinPrecio > 0 && ` · ${sinPrecio} sin precio`}
        </p>
      </div>
      <div className="-mx-1 flex snap-x gap-2 overflow-x-auto px-1 pb-1">
        {pedidos.map((p) => (
          <TarjetaPedido key={p.Tienda} activa={elegido === p.Tienda} alElegir={() => alternar(p.Tienda)} fraccion={p.Total_CLP / total}>
            <span className="truncate text-sm font-medium" title={tiendaCorta(p.Tienda)}>{tiendaCorta(p.Tienda)}</span>
            <span className="cifra text-lg font-semibold">{clp(p.Total_CLP)}</span>
            <span className="flex items-center gap-1 text-xs text-suave">
              {entero(p.Cartas)} carta{p.Cartas === 1 ? '' : 's'}
              <Truck className="ml-1 size-3" aria-hidden />
              {p.Entrega_CLP > 0 ? clp(p.Entrega_CLP) : <span className="text-bueno">envío gratis</span>}
            </span>
          </TarjetaPedido>
        ))}
        {costo.referencia_clp > 0 && (
          <TarjetaPedido referencia activa={elegido === REFERENCIA} alElegir={() => alternar(REFERENCIA)}
                         fraccion={costo.referencia_clp / total}>
            <span className="flex items-center gap-1 text-sm font-medium"><Globe className="size-3.5 text-tenue" aria-hidden /> Sin oferta en Chile</span>
            <span className="cifra text-lg font-semibold text-suave">≈ {clp(costo.referencia_clp)}</span>
            <span className="text-xs text-suave">{entero(copiasSinOferta)} carta{copiasSinOferta === 1 ? '' : 's'} · precio de Card Kingdom</span>
          </TarjetaPedido>
        )}
      </div>
      {elegido && (
        <div className="animate-aparecer rounded-xl border border-borde bg-superficie p-3">
          <p className="mb-2 text-xs text-suave">
            {elegido === REFERENCIA
              ? <>Ninguna tienda chilena las tiene hoy: <Concepto termino="referencia_ck">referencia de Card Kingdom</Concepto>.</>
              : <>En <strong className="text-texto">{tiendaCorta(elegido)}</strong>, con descuento y comisión; el envío va una vez, en el pedido:</>}
          </p>
          {cartas.length === 0 ? (
            <p className="text-sm text-suave">No se encontraron sus cartas en el mazo.</p>
          ) : (
            <ul className="grid gap-x-4 gap-y-1.5 sm:grid-cols-2">
              {cartas.map((e) => (
                <li key={e.id} className="flex min-w-0 items-center gap-2 text-sm">
                  <img src={urlImagen(e.carta_nombre, null, 'small', { id: e.scryfall_id })} alt="" loading="lazy"
                       className="h-10 w-7 shrink-0 rounded-[3px] bg-superficie-2 object-cover object-top" />
                  <span className="min-w-0 flex-1 truncate" title={e.carta_nombre}>
                    {e.carta_nombre}{e.cantidad > 1 && <span className="cifra text-tenue"> ×{e.cantidad}</span>}
                  </span>
                  {/* Fuera de Card Kingdom, la parte del subtotal (sin el envío prorrateado): las
                      cartas suman lo del pedido y el envío no se cuenta dos veces (Reglas #7). */}
                  <span className="cifra shrink-0 text-suave">
                    {(() => { const monto = elegido === REFERENCIA ? e.precio_clp : (e.subtotal_clp ?? e.precio_clp); return monto != null ? clp(monto) : '—' })()}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </section>
  )
}
