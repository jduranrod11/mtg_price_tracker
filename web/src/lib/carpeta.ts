// La carpeta de la colección: nueve bolsillos por página, las más valiosas primero.

import type { CopiaColeccion } from '../api/tipos'

export const BOLSILLOS = 9

/** Por valor (las sin precio y los proxies al final), y a igual valor por nombre. */
export function ordenarParaCarpeta(copias: CopiaColeccion[]): CopiaColeccion[] {
  const valor = (c: CopiaColeccion) => (c.proxy || c.valor_clp === null ? -1 : c.valor_clp)
  return [...copias].sort((a, b) => valor(b) - valor(a) || a.carta_nombre.localeCompare(b.carta_nombre))
}

/** Páginas de nueve; la última se completa con bolsillos vacíos (undefined). */
export function paginasDe(copias: CopiaColeccion[]): (CopiaColeccion | undefined)[][] {
  const paginas: (CopiaColeccion | undefined)[][] = []
  for (let i = 0; i < copias.length; i += BOLSILLOS) {
    const pagina: (CopiaColeccion | undefined)[] = copias.slice(i, i + BOLSILLOS)
    while (pagina.length < BOLSILLOS) pagina.push(undefined)
    paginas.push(pagina)
  }
  return paginas
}

/**
 * Qué páginas se ven al pasar de un pliego a otro: las de abajo (en su lugar: izquierda y
 * derecha, o una sola) y las dos caras de la hoja que gira. `primera` es la primera página del
 * pliego actual y `destino` el pliego al que se va; los índices pueden pasar del final (página
 * vacía). Con dos páginas, adelante gira la derecha (su reverso es la nueva izquierda) y atrás
 * la izquierda (su reverso es la nueva derecha). Con una, la hoja no tiene reverso: adelante se
 * va la actual y deja ver la siguiente; atrás la anterior llega encima de la actual.
 */
export function carasDeVuelta(primera: number, destino: number, sentido: 'adelante' | 'atras', porPliego: 1 | 2): {
  abajo: number[]; frente: number; reverso: number | null
} {
  const adelante = sentido === 'adelante'
  if (porPliego === 1) {
    return adelante ? { abajo: [destino], frente: primera, reverso: null } : { abajo: [primera], frente: destino, reverso: null }
  }
  const [vi, vd, ni, nd] = [primera, primera + 1, destino * 2, destino * 2 + 1]
  return adelante ? { abajo: [vi, nd], frente: vd, reverso: ni } : { abajo: [ni, vd], frente: vi, reverso: nd }
}
