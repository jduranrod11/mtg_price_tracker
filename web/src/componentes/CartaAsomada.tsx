// El nombre de una carta que, al pasar el puntero (o al enfocarlo), deja asomar la carta al
// lado. La imagen se pide recién ahí: una tabla de 150 nombres no carga 150 imágenes.
// Va en un portal con posición fija porque las tablas viven en contenedores con scroll, que
// recortarían una imagen absoluta.

import { useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'

import { urlImagen } from '../api/cliente'

const ANCHO = 176 // w-44
const ALTO = Math.round((ANCHO * 680) / 488)

export function CartaAsomada({ nombre, edicion, enfocable = true, children }: {
  nombre: string; edicion?: string | null; enfocable?: boolean; children?: ReactNode
}) {
  const [lugar, setLugar] = useState<{ left: number; top: number } | null>(null)
  const mostrar = (el: HTMLElement) => {
    const caja = el.getBoundingClientRect()
    // A la derecha del nombre; si no cabe, a la izquierda. Nunca bajo la barra de la app.
    const left = caja.right + 12 + ANCHO < window.innerWidth ? caja.right + 12 : Math.max(8, caja.left - ANCHO - 12)
    const top = Math.min(Math.max(caja.top + caja.height / 2 - ALTO / 2, 64), window.innerHeight - ALTO - 8)
    setLugar({ left, top })
  }
  return (
    <span
      className="cursor-help decoration-dotted underline-offset-4 hover:underline"
      tabIndex={enfocable ? 0 : undefined}
      onMouseEnter={(e) => mostrar(e.currentTarget)} onMouseLeave={() => setLugar(null)}
      onFocus={(e) => mostrar(e.currentTarget)} onBlur={() => setLugar(null)}
    >
      {children ?? nombre}
      {lugar && createPortal(
        <img src={urlImagen(nombre, edicion, 'normal')} alt="" aria-hidden
             className="animate-aparecer pointer-events-none fixed z-50 rounded-[4.5%] shadow-2xl"
             style={{ left: lugar.left, top: lugar.top, width: ANCHO, height: ALTO }} />,
        document.body,
      )}
    </span>
  )
}
