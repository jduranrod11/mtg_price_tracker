import { describe, expect, it } from 'vitest'

import type { CopiaColeccion } from '../api/tipos'
import { BOLSILLOS, carasDeVuelta, ordenarParaCarpeta, paginasDe } from './carpeta'

function copia(id: number, carta_nombre: string, valor_clp: number | null, proxy = false): CopiaColeccion {
  return {
    mazos: [], id, dueno: 'Pepe', origen: 'mazo', lista: null, scryfall_id: `id-${id}`, carta_nombre,
    set_code: 'sld', set_nombre: 'Secret Lair Drop', numero: '1', acabado: 'nonfoil', idioma: 'en', estado: 'NM',
    cantidad: 1, proxy, precio_usd: null, origen_precio: null, valor_clp,
  }
}

describe('carpeta de la colección', () => {
  it('las más valiosas primero; sin precio y proxies al final, por nombre', () => {
    const orden = ordenarParaCarpeta([
      copia(1, 'Sol Ring', 632), copia(2, 'Ancient Tomb', 143992), copia(3, 'Zzz Sin Precio', null),
      copia(4, 'Mana Crypt', 999999, true), copia(5, 'Arcane Signet', 632), copia(6, 'Aaa Sin Precio', null),
    ])
    expect(orden.map((c) => c.carta_nombre)).toEqual([
      'Ancient Tomb', 'Arcane Signet', 'Sol Ring', 'Aaa Sin Precio', 'Mana Crypt', 'Zzz Sin Precio',
    ])
  })

  it('páginas de nueve y la última completa con bolsillos vacíos', () => {
    const copias = Array.from({ length: 20 }, (_, i) => copia(i, `Carta ${i}`, 100))
    const paginas = paginasDe(copias)
    expect(paginas).toHaveLength(3)
    expect(paginas.every((p) => p.length === BOLSILLOS)).toBe(true)
    expect(paginas[2].filter(Boolean)).toHaveLength(2)
    expect(paginasDe([])).toEqual([])
  })
})

describe('la hoja que gira', () => {
  it('dos páginas, adelante: gira la derecha y su reverso es la nueva izquierda', () => {
    // Pliego 0 (páginas 0-1) al pliego 1 (páginas 2-3).
    expect(carasDeVuelta(0, 1, 'adelante', 2)).toEqual({ abajo: [0, 3], frente: 1, reverso: 2 })
  })

  it('dos páginas, atrás: gira la izquierda y su reverso es la nueva derecha', () => {
    expect(carasDeVuelta(2, 0, 'atras', 2)).toEqual({ abajo: [0, 3], frente: 2, reverso: 1 })
  })

  it('al final impar la derecha nueva no existe (página vacía)', () => {
    // 3 páginas: el pliego 1 tiene la página 2 y una vacía (índice 3).
    const caras = carasDeVuelta(0, 1, 'adelante', 2)
    expect(caras.abajo[1]).toBe(3)
    expect(paginasDe(Array.from({ length: 27 }, (_, i) => copia(i, `C${i}`, 1)))[3]).toBeUndefined()
  })

  it('una página: adelante se va la actual; atrás la anterior llega encima', () => {
    expect(carasDeVuelta(4, 5, 'adelante', 1)).toEqual({ abajo: [5], frente: 4, reverso: null })
    expect(carasDeVuelta(4, 3, 'atras', 1)).toEqual({ abajo: [4], frente: 3, reverso: null })
  })
})
