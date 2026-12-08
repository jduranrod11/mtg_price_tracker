// El historial de búsquedas puntuales (`fact_busqueda`): cada una con su fecha
// y hora, para volver a abrirla o compararla con una más reciente. Incluye las
// que se hicieron desde el bot de Telegram.

import clsx from 'clsx'
import { ArrowDownRight, ArrowRight, ArrowUpRight, ExternalLink, GitCompare, MessageCircle, X } from 'lucide-react'

import { useComparacion, useHistorial } from '../api/consultas'
import type { Comparacion, EntradaHistorial } from '../api/tipos'
import { clp, entero, porcentaje, tiendaCorta } from '../lib/formato'
import { Concepto } from './Concepto'
import { Impresion, TONO_EVALUACION } from './TablaCarrito'
import { Aviso, Cargando, Insignia, Tarjeta } from './ui/base'

/** "04-10 14:32" en hora local: el timestamp es lo que permite comparar. */
export function fechaHoraBusqueda(iso: string): string {
  return new Date(iso).toLocaleString('es-CL', {
    day: '2-digit', month: '2-digit', year: '2-digit', hour: '2-digit', minute: '2-digit',
  })
}

function NombreBuscado({ entrada }: { entrada: EntradaHistorial }) {
  return (
    <>
      <span className="font-medium">{entrada.nombre_alterno ?? entrada.carta}</span>
      {entrada.nombre_alterno && <span className="block truncate text-xs text-tenue">{entrada.carta} · {entrada.set_code?.toUpperCase()} #{entrada.numero}</span>}
    </>
  )
}

/** La columna lateral: las últimas búsquedas, de cualquier carta. */
export function Historial({ actual, alElegir }: { actual: string | null; alElegir: (id: string) => void }) {
  const { data, isLoading } = useHistorial()
  return (
    <Tarjeta className="flex max-h-[calc(100vh-7rem)] flex-col">
      <header className="border-b border-borde px-4 py-3">
        <h2 className="font-semibold">Historial</h2>
        <p className="text-xs text-tenue">Tus búsquedas, también las del bot de Telegram.</p>
      </header>
      {isLoading && <Cargando />}
      {data && data.length === 0 && <p className="px-4 py-6 text-sm text-tenue">Todavía no hay búsquedas guardadas.</p>}
      <ul className="flex-1 divide-y divide-borde/70 overflow-y-auto">
        {data?.map((h) => (
          <li key={h.id}>
            <button
              type="button" onClick={() => alElegir(h.id)}
              className={clsx('w-full px-4 py-2 text-left text-sm transition hover:bg-superficie-2', h.id === actual && 'bg-acento-suave/60')}
            >
              <span className="flex items-center justify-between gap-2 text-xs text-tenue">
                <span className="cifra">{fechaHoraBusqueda(h.creada)}</span>
                {h.origen === 'telegram' && <span className="flex items-center gap-1"><MessageCircle className="size-3" /> bot</span>}
              </span>
              <span className="block truncate"><NombreBuscado entrada={h} /></span>
              <span className="cifra block text-xs text-suave">
                {h.estado === 'fallida' ? <span className="text-malo">falló</span>
                  : h.mejor_precio_total !== null ? `${clp(h.mejor_precio_total)} costo real en ${tiendaCorta(h.mejor_tienda ?? '')}`
                    : 'sin stock'}
              </span>
            </button>
          </li>
        ))}
      </ul>
    </Tarjeta>
  )
}

/** Las búsquedas anteriores de la misma carta e impresión, para elegir con cuál comparar. */
export function Anteriores({ id, carta, setCode, numero, comparandoCon, alComparar }: {
  id: string; carta: string; setCode: string | null; numero: string | null
  comparandoCon: string | null; alComparar: (otra: string | null) => void
}) {
  const { data } = useHistorial({ carta, set_code: setCode, numero, misma_impresion: true })
  const otras = (data ?? []).filter((h) => h.id !== id && h.estado === 'ok')
  const actual = data?.find((h) => h.id === id)
  if (!otras.length) return null

  return (
    <Tarjeta className="p-4">
      <h3 className="mb-1 font-semibold">Búsquedas anteriores de esta carta</h3>
      <p className="mb-2 text-xs text-tenue">
        El <Concepto termino="costo_real">costo real</Concepto> de la mejor compra de ese momento. Compara para ver oferta por oferta qué cambió.
      </p>
      <ul className="divide-y divide-borde/70 text-sm">
        {otras.map((h) => {
          const delta = actual?.mejor_precio_total && h.mejor_precio_total
            ? (actual.mejor_precio_total - h.mejor_precio_total) / h.mejor_precio_total : null
          const elegida = comparandoCon === h.id
          return (
            <li key={h.id} className="flex items-center justify-between gap-3 py-1.5">
              <span className="cifra text-suave">{fechaHoraBusqueda(h.creada)}{h.origen === 'telegram' && ' · bot'}</span>
              <span className="cifra flex-1 text-right">
                {h.mejor_precio_total !== null ? clp(h.mejor_precio_total) : 'sin stock'}
                {delta !== null && Math.abs(delta) >= 0.005 && (
                  <span className={clsx('ml-2 text-xs', delta < 0 ? 'text-bueno' : 'text-malo')} title="Hoy contra esa búsqueda">
                    hoy {porcentaje(delta)}
                  </span>
                )}
              </span>
              <button
                type="button" onClick={() => alComparar(elegida ? null : h.id)}
                className={clsx(
                  'inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs transition',
                  elegida ? 'bg-acento text-acento-texto' : 'text-acento hover:bg-acento-suave',
                )}
              >
                <GitCompare className="size-3.5" /> {elegida ? 'Comparando' : 'Comparar'}
              </button>
            </li>
          )
        })}
      </ul>
    </Tarjeta>
  )
}

const CAMBIO = {
  baja: { texto: 'bajó', tono: 'bueno', icono: <ArrowDownRight className="size-3.5" /> },
  alza: { texto: 'subió', tono: 'malo', icono: <ArrowUpRight className="size-3.5" /> },
  nueva: { texto: 'nueva', tono: 'info', icono: null },
  ya_no_esta: { texto: 'ya no está', tono: 'medio', icono: null },
  igual: { texto: 'igual', tono: 'neutro', icono: null },
} as const

function Mejor({ titulo, fecha, mejor }: { titulo: string; fecha: string; mejor: Comparacion['antes']['mejor'] }) {
  return (
    <div>
      <p className="text-xs text-tenue">{titulo} · {fechaHoraBusqueda(fecha)}</p>
      {mejor ? (
        <>
          {/* El precio de la tienda grande y el costo real abajo, como en el resto de la app (Fase 3). */}
          <p className="cifra text-lg font-semibold">{clp(mejor.precio ?? mejor.precio_total)}</p>
          {mejor.precio !== null && mejor.precio_total !== null && mejor.precio_total !== mejor.precio && (
            <p className="cifra text-xs text-suave"><Concepto termino="costo_real">costo real</Concepto> {clp(mejor.precio_total)}</p>
          )}
          <p className="text-xs text-suave">
            {tiendaCorta(mejor.tienda)} · {mejor.idioma}/{mejor.estado}
            {mejor.dolar_efectivo !== null && mejor.evaluacion && (
              <Insignia tono={TONO_EVALUACION[mejor.evaluacion]} className="cifra ml-1.5">{entero(mejor.dolar_efectivo)}</Insignia>
            )}
          </p>
        </>
      ) : <p className="text-sm text-tenue">sin stock</p>}
    </div>
  )
}

/** El precio de la tienda y, debajo y más chico, el costo real (con el que se mide el cambio). */
function Precios({ publicado, real }: { publicado: number | null; real: number | null }) {
  if (real === null) return <>{clp(null)}</>
  return (
    <>
      {clp(publicado ?? real)}
      {publicado !== null && publicado !== real && <span className="block text-xs text-tenue">real {clp(real)}</span>}
    </>
  )
}

/** Oferta por oferta: qué bajó, qué subió, qué apareció y qué se agotó entre dos búsquedas. */
export function ComparacionBusquedas({ antes, ahora, canasta, tolerancia, alCerrar }: {
  antes: string; ahora: string; canasta: number; tolerancia: number; alCerrar: () => void
}) {
  // La más vieja siempre a la izquierda, sin importar desde cuál se pidió.
  const { data, error, isLoading } = useComparacion(antes, ahora, canasta, tolerancia)
  const invertida = data && new Date(data.antes.fecha) > new Date(data.ahora.fecha)
  const izquierda = data && (invertida ? data.ahora : data.antes)
  const derecha = data && (invertida ? data.antes : data.ahora)
  const filas = data?.ofertas.map((o) => invertida ? {
    ...o, precio_antes: o.precio_ahora, precio_ahora: o.precio_antes, publicado_antes: o.publicado_ahora, publicado_ahora: o.publicado_antes,
    variacion: o.precio_antes && o.precio_ahora ? (o.precio_antes - o.precio_ahora) / o.precio_ahora : null,
    cambio: ({ baja: 'alza', alza: 'baja', nueva: 'ya_no_esta', ya_no_esta: 'nueva', igual: 'igual' } as const)[o.cambio],
  } : o)
  const delta = izquierda?.mejor?.precio_total && derecha?.mejor?.precio_total
    ? (derecha.mejor.precio_total - izquierda.mejor.precio_total) / izquierda.mejor.precio_total : null

  return (
    <Tarjeta className="p-4">
      <div className="mb-3 flex items-start justify-between gap-3">
        <div>
          <h3 className="font-semibold">Qué cambió entre las dos búsquedas</h3>
          <p className="text-xs text-tenue">Las dos medidas con tu configuración de hoy (veredictos, comisión, entrega, canasta): la diferencia es del mercado.</p>
        </div>
        <button type="button" onClick={alCerrar} aria-label="Cerrar la comparación" className="rounded-md p-1 text-suave hover:bg-superficie-2">
          <X className="size-4" />
        </button>
      </div>
      {error && <Aviso tono="malo">{error.message}</Aviso>}
      {isLoading && <Cargando />}
      {izquierda && derecha && filas && (
        <>
          <div className="mb-4 flex flex-wrap items-center gap-6">
            <Mejor titulo="Antes" fecha={izquierda.fecha} mejor={izquierda.mejor} />
            <ArrowRight className="size-5 text-tenue" />
            <Mejor titulo="Después" fecha={derecha.fecha} mejor={derecha.mejor} />
            {delta !== null && (
              <span className={clsx('cifra text-lg font-semibold', delta < -0.004 ? 'text-bueno' : delta > 0.004 ? 'text-malo' : 'text-suave')}>
                {porcentaje(delta)}
              </span>
            )}
          </div>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[640px] text-sm">
              <thead className="text-left text-xs text-tenue">
                <tr className="border-b border-borde">
                  <th className="py-2 pr-2 font-medium">Tienda e impresión</th>
                  <th className="py-2 pr-2 text-right font-medium">Antes</th>
                  <th className="py-2 pr-2 text-right font-medium">Después</th>
                  <th className="py-2 pr-2 font-medium">Cambio</th>
                  <th className="py-2" />
                </tr>
              </thead>
              <tbody>
                {filas.map((o, i) => (
                  <tr key={i} className="border-b border-borde/70 last:border-0">
                    <td className="py-1.5 pr-2">
                      <p>{tiendaCorta(o.tienda)}</p>
                      <Impresion edicion={o.edicion} idioma={o.idioma} estado={o.estado} acabado={o.acabado} />
                    </td>
                    <td className="cifra py-1.5 pr-2 text-right text-suave"><Precios publicado={o.publicado_antes} real={o.precio_antes} /></td>
                    <td className="cifra py-1.5 pr-2 text-right"><Precios publicado={o.publicado_ahora} real={o.precio_ahora} /></td>
                    <td className="py-1.5 pr-2">
                      <Insignia tono={CAMBIO[o.cambio].tono}>
                        {CAMBIO[o.cambio].icono}{CAMBIO[o.cambio].texto}
                        {o.variacion !== null && o.cambio !== 'igual' && ` ${porcentaje(o.variacion)}`}
                      </Insignia>
                    </td>
                    <td className="py-1.5 text-right">
                      {o.url && <a href={o.url} target="_blank" rel="noreferrer" className="text-suave hover:text-acento"><ExternalLink className="inline size-4" /></a>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {filas.length === 0 && <p className="py-4 text-center text-sm text-tenue">Ninguna oferta compite en ninguna de las dos.</p>}
          </div>
        </>
      )}
    </Tarjeta>
  )
}
