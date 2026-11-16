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
