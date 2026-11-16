import { describe, expect, it } from 'vitest'

import { moverEn, repartirEnColumnas } from './pila'

describe('pila de cartas', () => {
  it('reparte en columnas parejas de a lo más 16', () => {
    const cuarentaYCuatro = Array.from({ length: 44 }, (_, i) => i)
    expect(repartirEnColumnas(cuarentaYCuatro).map((c) => c.length)).toEqual([15, 15, 14])
    expect(repartirEnColumnas([1, 2, 3]).map((c) => c.length)).toEqual([3])
    expect(repartirEnColumnas(Array.from({ length: 16 }, (_, i) => i)).length).toBe(1)
    expect(repartirEnColumnas(Array.from({ length: 17 }, (_, i) => i)).map((c) => c.length)).toEqual([9, 8])
    expect(repartirEnColumnas([])).toEqual([])
  })

  it('las flechas recorren la pila sin salirse', () => {
    expect(moverEn(0, 5, 'ArrowDown')).toBe(1)
    expect(moverEn(4, 5, 'ArrowDown')).toBe(4)
    expect(moverEn(0, 5, 'ArrowUp')).toBe(0)
    expect(moverEn(2, 5, 'End')).toBe(4)
    expect(moverEn(2, 5, 'Home')).toBe(0)
    expect(moverEn(2, 5, 'Enter')).toBeNull()
  })
})
