// El plano de un mazo: cada carta en su casilla por valor de maná (eje horizontal) y por cuántos
// símbolos de color pide (eje vertical). La intensidad de la casilla es cuántas cartas tiene
// (un solo tono, de claro a intenso): se ve dónde se carga el mazo. Arriba a la izquierda están
// las baratas que piden mucho color, las difíciles de lanzar temprano con una base de maná
// justa. Idea del usuario (2026-11-16). Cada casilla dice sus cartas al pasar o enfocarla.

import clsx from 'clsx'
import { useMemo, useState } from 'react'

import { urlImagen } from '../api/cliente'

export interface CartaDelPlano {
  nombre: string
  /** Valor de maná, con 7 o más juntos en el 7. */
  valor: number
  /** Símbolos de color que pide (los de 4 o más van juntos arriba). */
  pips: number
  cantidad?: number
  /** Una carta que hay que comprar (armar un mazo). */
  destacada?: boolean
}

const VALORES = [0, 1, 2, 3, 4, 5, 6, 7]
const PIPS = [4, 3, 2, 1, 0]   // de arriba hacia abajo
const MINIATURAS = 4

export function PlanoDeCartas({ cartas }: { cartas: CartaDelPlano[] }) {
  const [elegida, setElegida] = useState<{ valor: number; pips: number } | null>(null)
  const casillas = useMemo(() => {
    const mapa = new Map<string, CartaDelPlano[]>()
    for (const c of cartas) {
      const clave = `${Math.min(c.valor, 7)}|${Math.min(c.pips, 4)}`
      mapa.set(clave, [...(mapa.get(clave) ?? []), c])
    }
    return mapa
  }, [cartas])
  const cuenta = (cs: CartaDelPlano[] | undefined) => (cs ?? []).reduce((s, c) => s + (c.cantidad ?? 1), 0)
  const mayor = Math.max(1, ...[...casillas.values()].map(cuenta))
  const etiquetaValor = (v: number) => (v === 7 ? '7+' : String(v))
  const etiquetaPips = (p: number) => (p === 4 ? '4+' : String(p))
  const seleccion = elegida ? casillas.get(`${elegida.valor}|${elegida.pips}`) ?? [] : []

  return (
    <figure className="space-y-2">
      <div className="grid grid-cols-[auto_repeat(8,minmax(0,1fr))] gap-1" role="grid" aria-label="Plano: valor de maná contra símbolos de color">
        {PIPS.map((p) => (
          <div key={p} role="row" className="contents">
            <span className="cifra self-center pr-1 text-right text-[11px] text-tenue" role="rowheader">{etiquetaPips(p)}</span>
            {VALORES.map((v) => {
              const cs = casillas.get(`${v}|${p}`)
              const n = cuenta(cs)
              const activa = elegida?.valor === v && elegida.pips === p
              return (
                <button
                  key={v} type="button" role="gridcell"
                  aria-label={`${etiquetaValor(v)} de maná, ${etiquetaPips(p)} de color: ${n} carta${n === 1 ? '' : 's'}`}
                  onMouseEnter={() => setElegida({ valor: v, pips: p })} onFocus={() => setElegida({ valor: v, pips: p })}
                  onClick={() => setElegida({ valor: v, pips: p })}
                  className={clsx('casilla-plano relative flex min-h-14 flex-col justify-between rounded-md p-1 text-left',
                                  activa && 'ring-2 ring-acento')}
                  style={{ '--intensidad': n / mayor } as React.CSSProperties}
                >
                  {n > 0 && <span className="cifra self-end text-xs font-semibold">{n}</span>}
                  {n > 0 && (
                    <span className="flex -space-x-3" aria-hidden>
                      {(cs ?? []).slice(0, MINIATURAS).map((c) => (
                        <img key={c.nombre} src={urlImagen(c.nombre, null, 'small')} alt="" loading="lazy"
                             className={clsx('aspect-[488/680] w-[18%] max-w-10 min-w-5 rounded-[3px] shadow', c.destacada && 'ring-1 ring-acento')} />
                      ))}
                    </span>
                  )}
                </button>
              )
            })}
          </div>
        ))}
        <span />
        {VALORES.map((v) => <span key={v} className="cifra text-center text-[11px] text-tenue">{etiquetaValor(v)}</span>)}
      </div>
      <figcaption className="flex flex-wrap items-start justify-between gap-2 text-xs text-suave">
        <span>Horizontal: valor de maná · vertical: símbolos de color · más intensa, más cartas</span>
        <span aria-live="polite" className="max-w-full">
          {elegida && (
            <>
              <strong className="text-texto">{etiquetaValor(elegida.valor)} de maná, {etiquetaPips(elegida.pips)} de color:</strong>{' '}
              {seleccion.length ? seleccion.map((c) => c.nombre).join(', ') : 'ninguna'}
            </>
          )}
        </span>
      </figcaption>
    </figure>
  )
}
