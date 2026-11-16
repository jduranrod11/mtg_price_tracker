// El dorso de una carta (un homenaje dibujado con degradados, no el arte real) y una carta que
// se da vuelta: Buscar carta la muestra boca abajo mientras busca y la da vuelta cuando llegan
// los precios. Con movimiento reducido aparece de frente, sin girar.

import clsx from 'clsx'
import { useEffect, useState } from 'react'

export function Dorso({ className }: { className?: string }) {
  return (
    <div aria-hidden className={clsx('dorso aspect-[488/680] rounded-[4.5%]', className)}>
      <div className="dorso-ovalo" />
    </div>
  )
}

/** Boca abajo al montarse y de frente un instante después: el giro se ve una sola vez. */
export function CartaQueSeDaVuelta({ src, alt, className }: { src: string; alt: string; className?: string }) {
  const [deFrente, setDeFrente] = useState(false)
  useEffect(() => {
    const t = window.setTimeout(() => setDeFrente(true), 60)
    return () => window.clearTimeout(t)
  }, [src])
  return (
    <div className={clsx('carta-giro', className)}>
      <div className={clsx('carta-giro-interior', deFrente && 'de-frente')}>
        <img src={src} alt={alt} className="carta-giro-cara aspect-[488/680] w-full rounded-[4.5%] object-cover shadow" />
        <Dorso className="carta-giro-cara carta-giro-dorso w-full" />
      </div>
    </div>
  )
}
