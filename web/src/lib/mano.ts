// Mano de prueba: barajar el mazo y robar siete, como en la mesa, con el mulligan de Londres
// (se roban siete otra vez y se dejan tantas al fondo como mulligans se hayan hecho). Commander
// es multijugador: el primer mulligan es gratis (regla 103.5c) y se roba en el primer turno.
// Todo en el navegador: no toca la base ni la red, salvo las imágenes.

import type { EntradaMazo } from '../api/tipos'

export const MANO_INICIAL = 7
/** El mulligan más allá del cual no queda mano: el primero es gratis (regla 103.5c, multijugador). */
export const MULLIGANS_MAXIMO = MANO_INICIAL + 1

export interface CartaDeMano {
  /** Única por copia: un mazo con 30 Swamp tiene 30 claves distintas. */
  clave: string
  nombre: string
  /** null si no se sabe (sin análisis todavía). */
  tierra: boolean | null
  set_code: string | null
  impresion: { id: string | null; numero: string | null; idioma: string | null }
}

export interface EstadoMano {
  biblioteca: CartaDeMano[]
  mano: CartaDeMano[]
  mulligans: number
  /** Cuántas quedan por dejar al fondo antes de jugar (mulligan de Londres). */
  porDevolver: number
  /** Las robadas después de quedarse con la mano. En Commander (multijugador) se roba también
   *  en el primer turno, así que es el turno en que se va. */
  robadas: number
  /** Sube en cada reparto: la animación de repartir se repite solo cuando cambia. */
  tirada: number
}

/**
 * La biblioteca: el principal (el comandante está en la zona de mando), una carta por copia.
 * `jugables` son los nombres que no son tierra según el análisis (la curva); sin él, solo las
 * básicas se saben tierras. `sinCatalogo` son las que el análisis no pudo leer: la curva no
 * las trae, pero no por eso son tierras, así que quedan sin saberse.
 */
export function bibliotecaDe(entradas: EntradaMazo[], jugables: Set<string> | null,
                             sinCatalogo: Set<string> = new Set()): CartaDeMano[] {
  const cartas: CartaDeMano[] = []
  for (const e of entradas) {
    if (e.seccion !== 'mainboard') continue
    const tierra = e.basica ? true
      : !jugables || sinCatalogo.has(e.carta_nombre) ? null
      : !jugables.has(e.carta_nombre)
    for (let i = 0; i < e.cantidad; i++) {
      cartas.push({
        clave: `${e.id}-${i}`, nombre: e.carta_nombre, tierra, set_code: e.set_code,
        impresion: { id: e.scryfall_id, numero: e.numero, idioma: e.idioma },
      })
    }
  }
  return cartas
}

/** Fisher-Yates; `aleatorio` se reemplaza en las pruebas. */
export function barajar<T>(cartas: T[], aleatorio: () => number = Math.random): T[] {
  const copia = [...cartas]
  for (let i = copia.length - 1; i > 0; i--) {
    const j = Math.floor(aleatorio() * (i + 1))
    ;[copia[i], copia[j]] = [copia[j], copia[i]]
  }
  return copia
}

export function repartir(cartas: CartaDeMano[], mulligans = 0, tirada = 0,
                         aleatorio: () => number = Math.random): EstadoMano {
  const biblioteca = barajar(cartas, aleatorio)
  const n = Math.min(MANO_INICIAL, biblioteca.length)
  return {
    biblioteca: biblioteca.slice(n), mano: biblioteca.slice(0, n), mulligans,
    porDevolver: Math.min(Math.max(mulligans - 1, 0), n), robadas: 0, tirada: tirada + 1,
  }
}

/** Mulligan: todo vuelve a la biblioteca, se baraja y se roban siete de nuevo. */
export function mulligan(estado: EstadoMano, cartas: CartaDeMano[], aleatorio: () => number = Math.random): EstadoMano {
  return repartir(cartas, Math.min(estado.mulligans + 1, MULLIGANS_MAXIMO), estado.tirada, aleatorio)
}

/** Deja una carta de la mano al fondo de la biblioteca (lo que pide el mulligan). */
export function alFondo(estado: EstadoMano, clave: string): EstadoMano {
  const carta = estado.mano.find((c) => c.clave === clave)
  if (!carta || estado.porDevolver === 0) return estado
  return {
    ...estado, mano: estado.mano.filter((c) => c.clave !== clave),
    biblioteca: [...estado.biblioteca, carta], porDevolver: estado.porDevolver - 1,
  }
}

export function robar(estado: EstadoMano): EstadoMano {
  if (estado.porDevolver > 0 || !estado.biblioteca.length) return estado
  const [carta, ...resto] = estado.biblioteca
  return { ...estado, biblioteca: resto, mano: [...estado.mano, carta], robadas: estado.robadas + 1 }
}

/** Tierras y hechizos en la mano; null si no se sabe qué es tierra. */
export function contarTierras(mano: CartaDeMano[]): { tierras: number; hechizos: number } | null {
  if (mano.some((c) => c.tierra === null)) return null
  const tierras = mano.filter((c) => c.tierra).length
  return { tierras, hechizos: mano.length - tierras }
}
