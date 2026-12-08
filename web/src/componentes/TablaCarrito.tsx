// La lista de compra: una fila por carta con su mejor oferta, ordenada por
// Dólar Efectivo (cuántos pesos pagas por cada dólar de valor de mercado).

import clsx from 'clsx'
import { ArrowDown, ArrowUp, ExternalLink, Info } from 'lucide-react'
import { useMemo, useState, type ReactNode } from 'react'

import { urlImagen } from '../api/cliente'
import type { CartaCarrito, Evaluacion } from '../api/tipos'
import type { Termino } from '../lib/glosario'
import { clp, entero, porcentaje, tiendaCorta, usd } from '../lib/formato'
import { Concepto } from './Concepto'
import { Precio } from './Precio'
import { Insignia } from './ui/base'

export const ETIQUETA_EVALUACION: Record<Evaluacion, string> = {
  conveniente: 'Conveniente',
  mercado: 'Mercado',
  sobreprecio: 'Sobreprecio',
  sin_referencia: 'Sin ref.',
}

export const TONO_EVALUACION = {
  conveniente: 'bueno',
  mercado: 'medio',
  sobreprecio: 'malo',
  sin_referencia: 'neutro',
} as const

/** La mejor oferta de la carta en los grupos de WhatsApp (ver `componentes/Whatsapp.tsx`). */
export interface MarcaWhatsapp {
  precio: number | null
  ahorro: number | null
}

/**
 * El precio de hoy es el mínimo de los últimos 30 días (con medio punto de holgura por redondeo).
 * Las alertas usan otro margen (`MARGEN_MINIMO` de `src/alertas.py`): deuda en `dolar-efectivo.md`.
 */
export function enSuMinimo(vsMinimo: number | null): boolean {
  return vsMinimo !== null && vsMinimo <= 0.005
}

/** "WhatsApp $X": la carta también está en venta en un grupo, en verde si sale más barata. */
export function InsigniaWhatsapp({ marca }: { marca: MarcaWhatsapp | undefined }) {
  if (!marca) return null
  const masBarata = (marca.ahorro ?? 0) > 0
  return (
    <Insignia
      tono={masBarata ? 'bueno' : 'neutro'} className="cifra"
      title={masBarata ? `En un grupo de WhatsApp sale ${clp(marca.ahorro)} más barata` : 'También en venta en un grupo de WhatsApp'}
    >
      WhatsApp {marca.precio !== null ? clp(marca.precio) : 'a consultar'}
    </Insignia>
  )
}

type Columna = 'dolar_efectivo' | 'precio_total' | 'carta' | 'vs_minimo' | 'ck_usd'

// A quiénes les falta la carta: la API los manda separados por coma ("Yo,Pedro").
export function personas(necesitan: string | null | undefined): string[] {
  return (necesitan ?? '').split(',').map((p) => p.trim()).filter(Boolean)
}

function comparar(a: number | string | null, b: number | string | null, asc: boolean): number {
  // Los vacíos siempre al final, ordene como ordene: una carta sin referencia
  // de Card Kingdom no es "la de peor Dólar Efectivo", es una que no se mide.
  if (a === null && b === null) return 0
  if (a === null) return 1
  if (b === null) return -1
  const resultado = typeof a === 'string' && typeof b === 'string'
    ? a.localeCompare(b, 'es')
    : (a as number) - (b as number)
  return asc ? resultado : -resultado
}

function Encabezado({ columna, orden, alOrdenar, children, className, concepto }: {
  columna: Columna; orden: { columna: Columna; asc: boolean }; alOrdenar: (c: Columna) => void
  children: ReactNode; className?: string
  /** El «?» del glosario, al lado del botón que ordena (un botón no va dentro de otro). */
  concepto?: Termino
}) {
  const activa = orden.columna === columna
  return (
    <th className={clsx('px-3 py-2.5 font-medium whitespace-nowrap', className)}>
      <button
        type="button"
        onClick={() => alOrdenar(columna)}
        className={clsx('inline-flex items-center gap-1 hover:text-texto', activa && 'text-texto')}
      >
        {children}
        {activa && (orden.asc ? <ArrowUp className="size-3" /> : <ArrowDown className="size-3" />)}
      </button>
      {concepto && <Concepto termino={concepto} soloIcono className="ml-0.5 align-middle" />}
    </th>
  )
}

export function Impresion({ edicion, idioma, estado, acabado }: {
  edicion: string | null; idioma: string; estado: string; acabado: string
}) {
  return (
    <span className="text-xs text-suave">
      {/* Sin nowrap: un nombre de edición largo ensanchaba la tabla del detalle más que la
          pantalla del teléfono. Donde hace falta una sola línea, la recorta el contenedor. */}
      <span>{edicion || 'Edición sin declarar'}</span>
      {' · '}
      <span className={clsx(idioma !== 'EN' && 'text-medio')}>{idioma}</span>/{estado}
      {acabado && acabado !== 'Normal' && <> · <span className="text-info">{acabado}</span></>}
    </span>
  )
}

export function TablaCarrito({ cartas, tasa, alElegir, seleccionada, whatsapp }: {
  cartas: CartaCarrito[]
  tasa: number
  alElegir: (carta: CartaCarrito) => void
  seleccionada: string | null
  /** Carta → su mejor oferta en WhatsApp, si está en venta en algún grupo. */
  whatsapp?: Record<string, MarcaWhatsapp>
}) {
  const [orden, setOrden] = useState<{ columna: Columna; asc: boolean }>({ columna: 'dolar_efectivo', asc: true })
  const [vista, setVista] = useState<{ carta: CartaCarrito; x: number; y: number } | null>(null)

  const ordenadas = useMemo(() => {
    const copia = [...cartas]
    copia.sort((a, b) => comparar(a[orden.columna], b[orden.columna], orden.asc))
    return copia
  }, [cartas, orden])

  const alOrdenar = (columna: Columna) =>
    setOrden((actual) => (actual.columna === columna ? { columna, asc: !actual.asc } : { columna, asc: true }))

  return (
    <div className="relative">
      <ul className="divide-y divide-borde/70 md:hidden">
        {ordenadas.map((c) => (
          <li key={c.carta}>
            <button type="button" onClick={() => alElegir(c)} className="flex w-full items-center gap-3 px-3 py-2.5 text-left">
              <img
                src={urlImagen(c.carta, c.edicion, 'small')} alt="" loading="lazy"
                className="h-14 w-10 shrink-0 rounded-[3px] bg-superficie-2 object-cover object-top"
              />
              <div className="min-w-0 flex-1">
                <p className="truncate font-medium">{c.carta}</p>
                <p className="truncate text-xs text-suave">{tiendaCorta(c.pedido)} · {c.idioma}/{c.estado}</p>
                <p className="cifra text-sm">
                  {clp(c.precio)}
                  {Math.round(c.precio_total) !== Math.round(c.precio) && <span className="text-xs text-tenue"> · real {clp(c.precio_total)}</span>}
                </p>
                {whatsapp?.[c.carta] && <InsigniaWhatsapp marca={whatsapp[c.carta]} />}
              </div>
              <Insignia tono={TONO_EVALUACION[c.evaluacion]} className="cifra shrink-0 text-sm">
                {c.dolar_efectivo !== null ? entero(c.dolar_efectivo) : ETIQUETA_EVALUACION[c.evaluacion]}
              </Insignia>
            </button>
          </li>
        ))}
      </ul>
      <div className="hidden overflow-x-auto md:block">
      <table className="w-full min-w-[720px] text-sm">
        <thead className="sticky top-0 z-10 bg-superficie text-left text-xs text-tenue">
          <tr className="border-b border-borde">
            <th className="w-14 px-3 py-2.5" aria-label="Imagen" />
            <Encabezado columna="carta" orden={orden} alOrdenar={alOrdenar}>Carta</Encabezado>
            <th className="px-3 py-2.5 font-medium">Dónde</th>
            {/* Se ordena por el costo real (Reglas #7), aunque arriba vaya el precio de la tienda. */}
            <Encabezado columna="precio_total" orden={orden} alOrdenar={alOrdenar} className="text-right" concepto="costo_real">Precio</Encabezado>
            <Encabezado columna="ck_usd" orden={orden} alOrdenar={alOrdenar} className="hidden text-right lg:table-cell" concepto="card_kingdom">Card Kingdom</Encabezado>
            <Encabezado columna="dolar_efectivo" orden={orden} alOrdenar={alOrdenar} className="text-right" concepto="dolar_efectivo">Dólar efectivo</Encabezado>
            <Encabezado columna="vs_minimo" orden={orden} alOrdenar={alOrdenar} className="hidden text-right md:table-cell" concepto="minimo_30">vs. mín. 30d</Encabezado>
            <th className="w-12 px-3 py-2.5" aria-label="Comprar" />
          </tr>
        </thead>
        <tbody>
          {ordenadas.map((c) => (
            <tr
              key={c.carta}
              onClick={() => alElegir(c)}
              className={clsx(
                'cursor-pointer border-b border-borde/70 transition last:border-0 hover:bg-superficie-2',
                seleccionada === c.carta && 'bg-acento-suave/60',
              )}
            >
              <td className="px-3 py-2">
                <img
                  src={urlImagen(c.carta, c.edicion, 'small')}
                  alt=""
                  loading="lazy"
                  onMouseEnter={(e) => setVista({ carta: c, x: e.clientX, y: e.clientY })}
                  onMouseMove={(e) => setVista({ carta: c, x: e.clientX, y: e.clientY })}
                  onMouseLeave={() => setVista(null)}
                  className="h-12 w-[34px] rounded-[3px] bg-superficie-2 object-cover object-top shadow-sm"
                />
              </td>
              <td className="max-w-[260px] px-3 py-2">
                <div className="flex items-center gap-1.5">
                  <span className="truncate font-medium">{c.carta}</span>
                  {c.tipo === 'token' && <Insignia tono="info">token</Insignia>}
                  {!c.activa && <Insignia>inactiva</Insignia>}
                  {personas(c.necesitan).length > 1 && (
                    <Insignia tono="medio" title={`Le falta a ${personas(c.necesitan).join(' y ')}: hay que comprar una por persona, o avisar.`}>
                      compartida
                    </Insignia>
                  )}
                </div>
                <p className="truncate text-xs text-tenue">{c.ficha || c.mazo || c.generado_por || '—'}</p>
              </td>
              <td className="max-w-[280px] px-3 py-2">
                <p className="truncate">{tiendaCorta(c.pedido)}</p>
                <p className="truncate">
                  <Impresion edicion={c.edicion} idioma={c.idioma} estado={c.estado} acabado={c.acabado} />
                </p>
                {whatsapp?.[c.carta] && <InsigniaWhatsapp marca={whatsapp[c.carta]} />}
              </td>
              <td className="px-3 py-2 text-right">
                <Precio precio={c.precio} total={c.precio_total} />
              </td>
              <td className="cifra hidden px-3 py-2 text-right text-suave lg:table-cell">
                <p>{usd(c.ck_usd)}</p>
                {c.comparabilidad !== 'exacta' && c.ck_usd !== null && (
                  <p className="text-xs text-medio">
                    <Concepto termino="aprox">{c.comparabilidad === 'idioma distinto' ? 'otro idioma' : 'aprox.'}</Concepto>
                  </p>
                )}
              </td>
              <td className="px-3 py-2 text-right">
                <span title={c.dolar_efectivo !== null ? `Pagas ${clp(c.dolar_efectivo)} por cada dólar de valor de mercado (tasa ${clp(tasa)})` : 'Card Kingdom no tiene precio de referencia'}>
                  <Insignia tono={TONO_EVALUACION[c.evaluacion]} className="cifra text-sm">
                    {c.dolar_efectivo !== null ? entero(c.dolar_efectivo) : ETIQUETA_EVALUACION[c.evaluacion]}
                  </Insignia>
                </span>
                {c.preferencia === 'más barata' && (
                  <p className="mt-0.5 text-xs text-tenue" title="Había una copia preferida (inglés/NM) pero costaba más que la tolerancia">más barata</p>
                )}
              </td>
              <td className="cifra hidden px-3 py-2 text-right md:table-cell">
                {c.vs_minimo === null ? (
                  <span className="text-tenue">—</span>
                ) : enSuMinimo(c.vs_minimo) ? (
                  <Insignia tono="bueno">mínimo</Insignia>
                ) : (
                  <span className="text-suave">{porcentaje(c.vs_minimo)}</span>
                )}
              </td>
              <td className="px-3 py-2 text-right">
                {c.url && (
                  <a
                    href={c.url} target="_blank" rel="noreferrer" onClick={(e) => e.stopPropagation()}
                    title="Ir a la oferta"
                    className="inline-flex rounded-md p-1.5 text-suave hover:bg-acento-suave hover:text-acento"
                  >
                    <ExternalLink className="size-4" />
                  </a>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      </div>
      {ordenadas.length === 0 && (
        <p className="flex items-center justify-center gap-2 py-12 text-sm text-suave">
          <Info className="size-4" /> Ninguna carta coincide con los filtros.
        </p>
      )}
      {vista && (
        <img
          src={urlImagen(vista.carta.carta, vista.carta.edicion, 'normal')}
          alt=""
          className="pointer-events-none fixed z-50 w-56 rounded-[10px] shadow-2xl"
          style={{
            left: Math.min(vista.x + 20, window.innerWidth - 240),
            top: Math.max(8, Math.min(vista.y - 150, window.innerHeight - 320)),
          }}
        />
      )}
    </div>
  )
}
