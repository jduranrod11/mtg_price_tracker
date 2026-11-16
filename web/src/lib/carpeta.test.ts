import { describe, expect, it } from 'vitest'

import type { CopiaColeccion } from '../api/tipos'
import { BOLSILLOS, ordenarParaCarpeta, paginasDe } from './carpeta'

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
