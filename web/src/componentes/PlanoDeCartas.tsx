// El plano de un mazo: cada carta en su casilla por valor de maná (eje horizontal) y por cuántos
// símbolos de color pide (eje vertical). La intensidad de la casilla es cuántas cartas tiene
// (un solo tono, de claro a intenso): se ve dónde se carga el mazo. Arriba a la izquierda están
// las baratas que piden mucho color, las difíciles de lanzar temprano con una base de maná
// justa. Idea del usuario (2026-11-16).
//
// Con el teclado es **una sola parada** (Tab entra y las flechas recorren las casillas, como las
// pilas); el lector de pantalla oye la casilla al moverse con flechas, no al mover el mouse. Y
// tiene su tabla (*Ver tabla*): los gráficos nunca van sin tabla (`app-web.md`).
// Las cartas de la casilla salen en un globo al pasar, tocar o llegar con las flechas (Fase 3,
// 2026-12-08), como las barras de la curva; antes eran una línea de texto al pie.

import clsx from 'clsx'
import { useMemo, useRef, useState, type CSSProperties, type KeyboardEvent } from 'react'

import { urlImagen } from '../api/cliente'
import { anchoDelConjunto, CartasDelConjunto } from './CartasDelConjunto'
import { Globo, useGlobo } from './ui/globo'

export interface CartaDelPlano {
  nombre: string
  /** Valor de maná, con 7 o más juntos en el 7 (lo manda el servidor). */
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
const etiquetaValor = (v: number) => (v === 7 ? '7+' : String(v))
const etiquetaPips = (p: number) => (p === 4 ? '4+' : String(p))

export function PlanoDeCartas({ cartas }: { cartas: CartaDelPlano[] }) {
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
  // Se parte en la casilla más cargada: es la que importa.
  const inicial = useMemo(() => {
    let mejor = { valor: 2, pips: 1, n: -1 }
    for (const [clave, cs] of casillas) {
      const [valor, pips] = clave.split('|').map(Number)
      const n = cs.reduce((s, c) => s + (c.cantidad ?? 1), 0)
      if (n > mejor.n) mejor = { valor, pips, n }
    }
    return { valor: mejor.valor, pips: mejor.pips }
  }, [casillas])
  const [elegida, setElegida] = useState<{ valor: number; pips: number } | null>(null)
  const [anuncio, setAnuncio] = useState('')
  const [tabla, setTabla] = useState(false)
  const globo = useGlobo()
  const grilla = useRef<HTMLDivElement>(null)
  const hayDestacadas = cartas.some((c) => c.destacada)
  const describir = (v: number, p: number) => {
    const cs = casillas.get(`${v}|${p}`) ?? []
    return `${etiquetaValor(v)} de maná, ${etiquetaPips(p)} de color: ${cuenta(cs)} carta${cuenta(cs) === 1 ? '' : 's'}`
      + (cs.length ? ` (${cs.map((c) => c.nombre + (c.destacada ? ', por comprar' : '')).join('; ')})` : '')
  }
  const alTeclear = (e: KeyboardEvent) => {
    const actual = elegida ?? inicial
    const mover: Record<string, [number, number]> = { ArrowRight: [1, 0], ArrowLeft: [-1, 0], ArrowUp: [0, 1], ArrowDown: [0, -1] }
    if (!(e.key in mover)) return
    e.preventDefault()
    const [dv, dp] = mover[e.key]
    const siguiente = { valor: Math.max(0, Math.min(7, actual.valor + dv)), pips: Math.max(0, Math.min(4, actual.pips + dp)) }
    setElegida(siguiente)
    setAnuncio(describir(siguiente.valor, siguiente.pips))
    // Con las flechas el globo sigue a la casilla; una vacía lo cierra.
    const celda = grilla.current?.querySelector<HTMLElement>(`[data-casilla="${siguiente.valor}|${siguiente.pips}"]`)
    if (celda && casillas.get(`${siguiente.valor}|${siguiente.pips}`)?.length) globo.abrir(celda)
    else globo.cerrar()
  }
  const seleccion = elegida ? casillas.get(`${elegida.valor}|${elegida.pips}`) ?? [] : []

  return (
    <figure className="space-y-2">
      {tabla ? (
        <table className="cifra w-full text-xs">
          <caption className="sr-only">Cartas por valor de maná (columnas) y símbolos de color (filas)</caption>
          <thead className="text-tenue">
            <tr><th scope="col" className="py-1 text-left font-normal">Color \\ maná</th>
              {VALORES.map((v) => <th key={v} scope="col" className="py-1 text-right font-normal">{etiquetaValor(v)}</th>)}</tr>
          </thead>
          <tbody>
            {PIPS.map((p) => (
              <tr key={p} className="border-t border-borde">
                <th scope="row" className="py-1 text-left font-normal text-tenue">{etiquetaPips(p)}</th>
                {VALORES.map((v) => <td key={v} className="py-1 text-right">{cuenta(casillas.get(`${v}|${p}`)) || ''}</td>)}
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <div ref={grilla} tabIndex={0} role="group" onKeyDown={alTeclear} onFocus={() => { if (!elegida) setElegida(inicial) }}
             onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) globo.cerrar() }}
             aria-label="Plano: valor de maná contra símbolos de color. Flechas para recorrer las casillas; Ver tabla para la tabla."
             className="rounded-md outline-none focus-visible:ring-2 focus-visible:ring-acento">
          <div className="grid grid-cols-[auto_repeat(8,minmax(0,1fr))] gap-1" aria-hidden>
            {PIPS.map((p) => (
              <div key={p} className="contents">
                <span className="cifra self-center pr-1 text-right text-[11px] text-tenue">{etiquetaPips(p)}</span>
                {VALORES.map((v) => {
                  const cs = casillas.get(`${v}|${p}`)
                  const n = cuenta(cs)
                  const activa = elegida?.valor === v && elegida.pips === p
                  return (
                    <div key={v} data-casilla={`${v}|${p}`}
                         onMouseEnter={(e) => { setElegida({ valor: v, pips: p }); if (n > 0) globo.disparador.onMouseEnter(e); else globo.cerrar() }}
                         onMouseLeave={globo.disparador.onMouseLeave}
                         onClick={(e) => { setElegida({ valor: v, pips: p }); if (n > 0) globo.disparador.onClick(e); else globo.cerrar() }}
                         className={clsx('casilla-plano relative flex min-h-14 flex-col justify-between overflow-hidden rounded-md p-1',
                                         n > 0 && 'cursor-pointer', activa && 'ring-2 ring-acento')}
                         style={{ '--intensidad': n / mayor } as CSSProperties}>
                      {n > 0 && <span className="cifra self-end text-xs font-semibold">{n}</span>}
                      {n > 0 && (
                        <span className="flex -space-x-3">
                          {(cs ?? []).slice(0, MINIATURAS).map((c) => (
                            <img key={c.nombre} src={urlImagen(c.nombre, null, 'small')} alt="" loading="lazy"
                                 className={clsx('aspect-[488/680] w-[18%] max-w-10 min-w-4 rounded-[3px] shadow',
                                                 c.destacada && 'ring-1 ring-acento')} />
                          ))}
                        </span>
                      )}
                    </div>
                  )
                })}
              </div>
            ))}
            <span />
            {VALORES.map((v) => <span key={v} className="cifra text-center text-[11px] text-tenue">{etiquetaValor(v)}</span>)}
          </div>
        </div>
      )}
      <span className="sr-only" aria-live="polite">{anuncio}</span>
      <figcaption className="flex flex-wrap items-start justify-between gap-2 text-xs text-suave">
        <span>
          Horizontal: valor de maná · vertical: símbolos de color · más intensa, más cartas
          {hayDestacadas && ' · con filete: hay que comprarla'}
        </span>
        <button type="button" onClick={() => setTabla((t) => !t)} className="text-acento hover:underline">
          {tabla ? 'Ver el plano' : 'Ver tabla'}
        </button>
        {!tabla && <span className="w-full">Pasa sobre una casilla, o tócala, para ver sus cartas.</span>}
      </figcaption>
      {elegida && !tabla && (
        <Globo control={globo} hoja ancho={anchoDelConjunto(seleccion.length)}
               titulo={`${etiquetaValor(elegida.valor)} de maná, ${etiquetaPips(elegida.pips)} de color: ${cuenta(seleccion)}`}>
          <p className="mb-2 font-medium text-texto max-sm:hidden">
            {etiquetaValor(elegida.valor)} de maná, {etiquetaPips(elegida.pips)} de color
            <span className="cifra font-normal text-tenue"> · {cuenta(seleccion)} carta{cuenta(seleccion) === 1 ? '' : 's'}</span>
          </p>
          <CartasDelConjunto cartas={seleccion} />
        </Globo>
      )}
    </figure>
  )
}
