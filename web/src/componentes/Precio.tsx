// El precio de una oferta como lo pidieron los amigos (Fase 3, 2026-12-08): arriba el que
// publica la tienda, que es el que reconocen al entrar a ella, y debajo el costo real, con su
// explicación. Las ofertas se siguen ordenando y comparando por el costo real (Reglas #7);
// cambia solo qué número va grande.

import clsx from 'clsx'

import { clp } from '../lib/formato'
import { Concepto } from './Concepto'

export function Precio({ precio, total, className, grande = false, explicar = grande }: {
  /** Lo que publica la tienda. */
  precio: number
  /** El costo real; null si no se pudo calcular (sin configuración de la tienda). */
  total: number | null | undefined
  className?: string
  grande?: boolean
  /** «real» como botón que se explica. En las filas de una tabla no: serían cien paradas de Tab
   *  con el mismo globo; lo explica el «?» del encabezado. */
  explicar?: boolean
}) {
  const distinto = total !== null && total !== undefined && Math.round(total) !== Math.round(precio)
  return (
    <div className={clsx('cifra', className)}>
      <p className={clsx(grande ? 'text-xl font-semibold' : 'font-medium')}>{clp(precio)}</p>
      {distinto && (
        <p className="text-xs whitespace-nowrap text-suave">
          {explicar ? <Concepto termino="costo_real">real</Concepto> : 'real'} {clp(total)}
        </p>
      )}
    </div>
  )
}
