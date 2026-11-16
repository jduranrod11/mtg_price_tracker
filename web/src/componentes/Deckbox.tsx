// Un mazo de la lista como su deckbox: la caja lleva los colores de su identidad y la
// ilustración del comandante como etiqueta; por la ventana se ve cuán lleno está (las cartas
// que ya tiene). Al pasar el puntero (o al enfocarlo) la tapa se abre y el comandante asoma.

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
  const colores = (mazo.identidad || 'C').split('').map((c) => COLOR_CAJA[c] ?? COLOR_CAJA.C)
  const tinte = colores.length === 1 ? `${colores[0]}, ${colores[0]}` : colores.join(', ')
  const comandante = mazo.comandantes[0]
  const estilo = { '--caja': `linear-gradient(135deg, ${tinte})`, '--lleno': fraccion ?? 0 } as CSSProperties

  if (fraccion === null || !comandante) {
    // Sin lista: la caja vacía, solo el contorno.
    return <div aria-hidden className="deckbox-vacio h-32 w-24 shrink-0 rounded-md" />
  }
  return (
    <div aria-hidden className="deckbox relative h-32 w-24 shrink-0" style={estilo}>
      <img src={urlImagen(comandante, mazo.imagen_comandante?.edicion, 'small', mazo.imagen_comandante)} alt=""
           loading="lazy" className="deckbox-carta absolute top-1 left-2 w-20 rounded-[5%]" />
      <div className="deckbox-tapa absolute inset-x-0 top-0 h-7 rounded-t-md" />
      <div className="deckbox-frente absolute inset-x-0 bottom-0 h-[78%] rounded-b-md">
        <img src={urlImagen(comandante, mazo.imagen_comandante?.edicion, 'art_crop', mazo.imagen_comandante)} alt=""
             loading="lazy" className="absolute inset-x-2 top-2 h-[46%] w-[calc(100%-1rem)] rounded-sm object-cover shadow" />
        <div className="deckbox-ventana absolute inset-x-2 bottom-2 h-[34%] overflow-hidden rounded-sm">
          <div className="deckbox-pila absolute inset-x-0 bottom-0" />
        </div>
      </div>
    </div>
  )
}
