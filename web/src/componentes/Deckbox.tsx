// Un mazo de la lista como su deckbox, en 3D (caras con CSS), como las cajas de Commander reales:
// casi cúbica, con el comandante tras una ventana de acrílico en el frente, que **mira hacia el
// nombre** (a la derecha), la caja en los colores de su identidad y, por la ventana del costado,
// la pila de cartas que ya tiene (de atrás hacia adelante). La tapa es abatible, con la bisagra
// en el borde trasero de arriba: al pasar el puntero se levanta hacia atrás, deja ver su forro
// y, adentro, el mazo enfundado. Sin lista, la caja vacía.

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
    return <div aria-hidden className="deckbox-vacio h-48 w-36 shrink-0 rounded-md" />
  }
  const colores = (mazo.identidad || 'C').split('').map((c) => COLOR_CAJA[c] ?? COLOR_CAJA.C)
  const tinte = colores.length === 1 ? `${colores[0]}, ${colores[0]}` : colores.join(', ')
  const estilo = { '--caja': `linear-gradient(135deg, ${tinte})`, '--lleno': fraccion } as CSSProperties
  return (
    <div aria-hidden className="deckbox-escena h-48 w-36 shrink-0" style={estilo}>
      <div className="deckbox-3d">
        {/* El cuerpo: de la línea de la tapa hacia abajo. */}
        <div className="cara-caja cuerpo frente">
          {/* 'normal' y no 'small': la imagen mide 74 px, 148 reales en pantallas densas (small trae 146, justo). */}
          <img src={urlImagen(comandante, mazo.imagen_comandante?.edicion, 'normal', mazo.imagen_comandante)} alt=""
               loading="lazy" className="absolute inset-[5px] h-[calc(100%-10px)] w-[calc(100%-10px)] rounded-[5%] object-cover object-top" />
          <span className="acrilico" />
        </div>
        {/* La pared de atrás llega hasta arriba: ahí va la bisagra de la tapa. */}
        <div className="cara-caja atras-entera" />
        <div className="cara-caja cuerpo izquierda"><span className="ventana"><span className="pila" /></span></div>
        <div className="cara-caja cuerpo derecha" />
        <div className="cara-caja base" />
        {/* El forro de adentro: se ve por arriba con la tapa abierta (las caras ocultan su reverso). */}
        <div className="deckbox-forro pared-atras" />
        <div className="deckbox-forro pared-izquierda" />
        <div className="deckbox-forro pared-derecha" />
        <div className="deckbox-interior" />
        {/* La tapa abatible (techo, solapa delantera y solapas laterales): gira sobre el borde de
            arriba de la pared trasera. */}
        <div className="tapa-3d">
          <div className="cara-caja tapa frente" />
          <div className="cara-caja tapa izquierda" />
          <div className="cara-caja tapa derecha" />
          <div className="cara-caja tapa arriba" />
          <div className="deckbox-forro arriba" />
          <div className="deckbox-forro frente" />
        </div>
      </div>
    </div>
  )
}
