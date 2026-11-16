// Mano de prueba: robar siete del mazo, en abanico como se tienen en la mano, con mulligan
// de Londres y robo por turno. Lo único con movimiento propio es el reparto, una vez por
// mano (y nada con movimiento reducido); el resto responde al puntero.

import clsx from 'clsx'
import { Hand, Layers, RotateCcw, Shuffle } from 'lucide-react'
import { useMemo, useState, type CSSProperties } from 'react'

import { urlImagen } from '../api/cliente'
import type { EntradaMazo } from '../api/tipos'
import {
  MANO_INICIAL, MULLIGANS_MAXIMO, alFondo, bibliotecaDe, contarTierras, mulligan, repartir, robar,
  type CartaDeMano, type EstadoMano,
} from '../lib/mano'
import { Boton, Tarjeta } from './ui/base'

function Abanico({ cartas, tirada, alElegir }: {
  cartas: CartaDeMano[]; tirada: number; alElegir?: (clave: string) => void
}) {
  const n = cartas.length
  // Más cartas, más apretadas y menos abiertas: con 12 en la mano el abanico sigue cabiendo.
  const paso = Math.min(5, 36 / Math.max(n, 1))
  const extra = Math.max(0, n - MANO_INICIAL) * 9
  return (
    <ol className="flex justify-center px-2 pt-6 pb-2 [--solape:2.6rem] sm:[--solape:3rem]" aria-label="La mano">
      {cartas.map((c, i) => {
        const desvio = i - (n - 1) / 2
        const estilo = {
          transform: `translateY(${desvio * desvio * 1.6}px) rotate(${desvio * paso}deg)`,
          marginLeft: i ? `calc(-1 * (var(--solape) + ${extra}px))` : undefined,
          '--i': i,
        } as CSSProperties
        return (
          <li key={`${tirada}-${c.clave}`} style={estilo} className="relative origin-bottom hover:z-10 focus-within:z-10">
            <button
              type="button" disabled={!alElegir} onClick={() => alElegir?.(c.clave)}
              aria-label={alElegir ? `Dejar ${c.nombre} al fondo` : c.nombre} title={c.nombre}
              className={clsx(
                'carta-repartida block w-20 transition duration-200 sm:w-36 lg:w-40',
                'hover:-translate-y-6 hover:scale-[1.08] focus-visible:-translate-y-6 motion-reduce:transition-none',
                alElegir ? 'cursor-pointer' : 'cursor-default',
              )}
            >
              <img src={urlImagen(c.nombre, c.set_code, 'normal', c.impresion)} alt={c.nombre} loading="lazy"
                   className={clsx('aspect-[488/680] w-full rounded-[4.5%] bg-superficie-2 object-cover shadow-[0_6px_18px_rgba(0,0,0,0.45)]',
                                   alElegir && 'ring-2 ring-medio/70')} />
            </button>
          </li>
        )
      })}
    </ol>
  )
}

export function ManoDePrueba({ entradas, jugables, sinCatalogo }: {
  entradas: EntradaMazo[]; jugables: Set<string> | null; sinCatalogo?: Set<string>
}) {
  const cartas = useMemo(() => bibliotecaDe(entradas, jugables, sinCatalogo), [entradas, jugables, sinCatalogo])
  const [estado, setEstado] = useState<EstadoMano | null>(null)
  if (!cartas.length) return null

  const cuenta = estado && contarTierras(estado.mano)
  const devolviendo = !!estado && estado.porDevolver > 0
  return (
    <Tarjeta className="space-y-3 p-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="flex items-center gap-2 text-lg font-semibold"><Hand className="size-4 text-acento" /> Mano de prueba</h2>
          <p className="text-sm text-suave">Baraja las {cartas.length} cartas y roba siete, como en la mesa.</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Boton tamano="sm" variante={estado ? 'secundario' : 'primario'} icono={<Shuffle className="size-4" />}
                 onClick={() => setEstado(repartir(cartas, 0, estado?.tirada ?? 0))}>
            {estado ? 'Nueva mano' : 'Robar una mano'}
          </Boton>
          {estado && (
            <>
              <Boton tamano="sm" icono={<RotateCcw className="size-4" />} disabled={estado.mulligans >= MULLIGANS_MAXIMO}
                     onClick={() => setEstado(mulligan(estado, cartas))}>Mulligan</Boton>
              <Boton tamano="sm" icono={<Layers className="size-4" />} disabled={devolviendo || !estado.biblioteca.length}
                     onClick={() => setEstado(robar(estado))}>Robar</Boton>
            </>
          )}
        </div>
      </div>

      {estado && (
        <>
          <Abanico cartas={estado.mano} tirada={estado.tirada}
                   alElegir={devolviendo ? (clave) => setEstado(alFondo(estado, clave)) : undefined} />
          <p className="text-center text-sm text-suave" aria-live="polite">
            {devolviendo
              ? <span className="text-medio">Mulligan {estado.mulligans}: elige {estado.porDevolver === 1 ? 'una carta' : `${estado.porDevolver} cartas`} para dejar al fondo.</span>
              : <>
                  {cuenta ? `${cuenta.tierras} ${cuenta.tierras === 1 ? 'tierra' : 'tierras'} y ${cuenta.hechizos} ${cuenta.hechizos === 1 ? 'hechizo' : 'hechizos'}` : `${estado.mano.length} cartas`}
                  {estado.mulligans > 0 && ` · ${estado.mulligans} mulligan${estado.mulligans > 1 ? 's' : ''}${estado.mulligans === 1 ? ' (gratis)' : ''}`}
                  {estado.robadas > 0 && ` · turno ${estado.robadas}`}
                  {` · quedan ${estado.biblioteca.length} en la biblioteca`}
                </>}
          </p>
        </>
      )}
    </Tarjeta>
  )
}
