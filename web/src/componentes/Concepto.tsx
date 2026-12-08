// Un término de la app con su explicación a mano (Fase 3): subrayado punteado y, al pasar o
// tocar, un globo con lo que significa. `solo-icono` deja solo el «?» para donde el texto ya
// es un botón (el encabezado que ordena el carrito: un botón no puede ir dentro de otro).

import clsx from 'clsx'
import { CircleHelp } from 'lucide-react'
import { useId, type ReactNode } from 'react'

import { GLOSARIO, type Termino } from '../lib/glosario'
import { Globo, useGlobo } from './ui/globo'

export function Concepto({ termino, children, soloIcono = false, className }: {
  termino: Termino; children?: ReactNode; soloIcono?: boolean; className?: string
}) {
  const globo = useGlobo()
  const { titulo, texto } = GLOSARIO[termino]
  const descripcion = useId()
  return (
    <>
      {/* El lector de pantalla oye la explicación al llegar al botón, sin abrir el globo. */}
      <span id={descripcion} className="sr-only">{texto}</span>
      <button type="button" {...globo.disparador} aria-describedby={descripcion}
              aria-label={soloIcono ? `Qué es: ${titulo}` : undefined}
              className={clsx('inline-flex cursor-help items-center gap-0.5 align-baseline',
                              soloIcono
                                ? 'rounded-full p-0.5 text-tenue hover:text-acento'
                                : 'underline decoration-tenue decoration-dotted underline-offset-[3px] hover:decoration-acento',
                              className)}>
        {!soloIcono && (children ?? titulo)}
        {soloIcono && <CircleHelp className="size-3.5" aria-hidden />}
      </button>
      <Globo control={globo} titulo={titulo}>
        <p className="font-medium text-texto">{titulo}</p>
        <p className="mt-1 text-suave">{texto}</p>
      </Globo>
    </>
  )
}
