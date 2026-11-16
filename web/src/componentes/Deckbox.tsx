// Un mazo de la lista como su deckbox, en 3D isométrico (seis caras con CSS): el comandante de
// frente tras una ventana de acrílico (una sola imagen, la de su impresión), la caja en los
// colores de su identidad y, por el costado, la pila de cartas que ya tiene. Al pasar el
// puntero la caja gira hacia uno y la tapa se levanta. Sin lista, la caja vacía.

import type { CSSProperties } from 'react'

import { urlImagen } from '../api/cliente'
import type { ResumenMazo } from '../api/tipos'

/** Los colores de la caja: los del maná, apagados para que el texto de la tarjeta mande. */
const COLOR_CAJA: Record<string, string> = {
  W: '#d9cfae', U: '#2f6aa8', B: '#3b3531', R: '#b8452f', G: '#2f7a4c', C: '#8f8a83',
}

/** Qué fracción del mazo ya tiene (sin básicas); null si no se sabe. */
export function lleno(mazo: Pick<ResumenMazo, 'sin_lista' | 'distintas' | 'faltan'>): number | null {
  if (mazo.sin_lista) return null
  if (!mazo.distintas) return 1
  return Math.max(0, Math.min(1, (mazo.distintas - mazo.faltan) / mazo.distintas))
}

export function Deckbox({ mazo }: { mazo: ResumenMazo }) {
  const fraccion = lleno(mazo)
  const comandante = mazo.comandantes[0]
  if (fraccion === null || !comandante) {
    // Sin lista (o sin comandante): la caja vacía, solo el contorno.
    return <div aria-hidden className="deckbox-vacio h-36 w-28 shrink-0 rounded-md" />
  }
  const colores = (mazo.identidad || 'C').split('').map((c) => COLOR_CAJA[c] ?? COLOR_CAJA.C)
  const tinte = colores.length === 1 ? `${colores[0]}, ${colores[0]}` : colores.join(', ')
  const estilo = { '--caja': `linear-gradient(135deg, ${tinte})`, '--lleno': fraccion } as CSSProperties
  return (
    <div aria-hidden className="deckbox-escena h-36 w-28 shrink-0" style={estilo}>
      <div className="deckbox-3d">
        <div className="cara-caja frente">
          {/* 'normal' y no 'small': la cara mide 88 px, 176 reales en pantallas densas (small trae 146). */}
          <img src={urlImagen(comandante, mazo.imagen_comandante?.edicion, 'normal', mazo.imagen_comandante)} alt=""
               loading="lazy" className="absolute inset-[5px] h-[calc(100%-10px)] w-[calc(100%-10px)] rounded-[5%] object-cover" />
          <span className="acrilico" />
        </div>
        <div className="cara-caja atras" />
        <div className="cara-caja derecha"><span className="ventana"><span className="pila" /></span></div>
        <div className="cara-caja izquierda" />
        <div className="cara-caja tapa" />
        <div className="cara-caja base" />
      </div>
    </div>
  )
}
