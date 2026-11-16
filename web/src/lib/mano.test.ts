import { describe, expect, it } from 'vitest'

import type { EntradaMazo } from '../api/tipos'
import { alFondo, barajar, bibliotecaDe, contarTierras, mulligan, repartir, robar } from './mano'

function entrada(id: number, carta_nombre: string, seccion = 'mainboard', cantidad = 1, basica = false): EntradaMazo {
  return {
    id, editada: false, otros_mazos: [], otra_impresion_en: [], seccion, carta_nombre, cantidad,
    scryfall_id: null, set_code: null, numero: null, acabado: 'nonfoil', idioma: null, proxy: false, basica,
    la_tiene: true, precio_clp: null, origen_precio: null, tienda: null,
  }
}

// Las cartas de k'rrik irl: el comandante va aparte y los 30 Swamp son 30 copias.
const ENTRADAS = [
  entrada(1, "K'rrik, Son of Yawgmoth", 'comandante'),
  entrada(2, 'Swamp', 'mainboard', 30, true),
  entrada(3, 'Ancient Tomb'),
  entrada(4, 'Necropotence'),
  entrada(5, 'Sol Ring'),
  entrada(6, 'Vilis, Broker of Blood'),
  entrada(7, 'Peer into the Abyss'),
  entrada(8, 'Orcish Bowmasters'),
  entrada(9, 'Sheoldred, the Apocalypse'),
  entrada(10, 'Rogue Card', 'sideboard'),
]
const JUGABLES = new Set(["K'rrik, Son of Yawgmoth", 'Necropotence', 'Sol Ring', 'Vilis, Broker of Blood',
  'Peer into the Abyss', 'Orcish Bowmasters', 'Sheoldred, the Apocalypse'])

/** Un generador fijo: las pruebas no dependen de la suerte. */
function semilla(n: number): () => number {
  let x = n
  return () => { x = (x * 16807) % 2147483647; return (x - 1) / 2147483646 }
}

describe('mano de prueba', () => {
  it('la biblioteca es el principal, una carta por copia, sin el comandante ni el sideboard', () => {
    const cartas = bibliotecaDe(ENTRADAS, JUGABLES)
    expect(cartas).toHaveLength(37)
    expect(cartas.some((c) => c.nombre.startsWith("K'rrik") || c.nombre === 'Rogue Card')).toBe(false)
    expect(new Set(cartas.map((c) => c.clave)).size).toBe(37)
    expect(cartas.find((c) => c.nombre === 'Ancient Tomb')?.tierra).toBe(true)
    expect(cartas.find((c) => c.nombre === 'Sol Ring')?.tierra).toBe(false)
  })

  it('sin análisis solo las básicas se saben tierras, y no se cuentan', () => {
    const cartas = bibliotecaDe(ENTRADAS, null)
    expect(cartas.find((c) => c.nombre === 'Swamp')?.tierra).toBe(true)
    expect(cartas.find((c) => c.nombre === 'Sol Ring')?.tierra).toBeNull()
    expect(contarTierras(cartas.filter((c) => c.nombre !== 'Swamp').slice(0, 2))).toBeNull()
  })

  it('barajar no pierde ni repite cartas', () => {
    const cartas = bibliotecaDe(ENTRADAS, JUGABLES)
    const barajadas = barajar(cartas, semilla(7))
    expect(barajadas.map((c) => c.clave).sort()).toEqual(cartas.map((c) => c.clave).sort())
  })

  it('reparte siete y el resto queda en la biblioteca', () => {
    const e = repartir(bibliotecaDe(ENTRADAS, JUGABLES), 0, 0, semilla(3))
    expect(e.mano).toHaveLength(7)
    expect(e.biblioteca).toHaveLength(30)
    expect(e.porDevolver).toBe(0)
    const cuenta = contarTierras(e.mano)!
    expect(cuenta.tierras + cuenta.hechizos).toBe(7)
  })

  it('una carta sin catálogo no se cuenta como tierra (la curva no la trae)', () => {
    const cartas = bibliotecaDe([...ENTRADAS, entrada(11, 'Carta Nueva De 2027')], JUGABLES, new Set(['Carta Nueva De 2027']))
    expect(cartas.find((c) => c.nombre === 'Carta Nueva De 2027')?.tierra).toBeNull()
    expect(contarTierras(cartas.filter((c) => c.nombre === 'Carta Nueva De 2027'))).toBeNull()
  })

  it('el primer mulligan es gratis (multijugador); el segundo deja una al fondo', () => {
    const cartas = bibliotecaDe(ENTRADAS, JUGABLES)
    const uno = mulligan(repartir(cartas, 0, 0, semilla(5)), cartas, semilla(6))
    expect(uno.mulligans).toBe(1)
    expect(uno.porDevolver).toBe(0)
  })

  it('mulligan de Londres: siete otra vez y se dejan tantas al fondo como mulligans pagados', () => {
    const cartas = bibliotecaDe(ENTRADAS, JUGABLES)
    let e = mulligan(mulligan(mulligan(repartir(cartas, 0, 0, semilla(5)), cartas, semilla(6)), cartas, semilla(8)), cartas, semilla(4))
    expect(e.mulligans).toBe(3)
    expect(e.mano).toHaveLength(7)
    expect(e.porDevolver).toBe(2)
    expect(robar(e)).toBe(e)  // no se roba con cartas por devolver
    const primera = e.mano[0]
    e = alFondo(alFondo(e, primera.clave), e.mano[1].clave)
    expect(e.mano).toHaveLength(5)
    expect(e.porDevolver).toBe(0)
    expect(e.biblioteca[e.biblioteca.length - 2].clave).toBe(primera.clave)
    expect(alFondo(e, e.mano[0].clave)).toBe(e)  // ya no quedan por devolver
  })

  it('robar saca la de arriba y cuenta el turno', () => {
    const e = repartir(bibliotecaDe(ENTRADAS, JUGABLES), 0, 0, semilla(9))
    const arriba = e.biblioteca[0]
    const r = robar(robar(e))
    expect(r.mano).toHaveLength(9)
    expect(r.mano[7].clave).toBe(arriba.clave)
    expect(r.robadas).toBe(2)
    expect(r.biblioteca).toHaveLength(28)
  })
})
