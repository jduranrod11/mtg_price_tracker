import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import type { CartaSondeo } from '../api/tipos'
import { imagenDe } from '../paginas/Buscar'
import { CuadroDelSet, porNumero } from './CuadroDelSet'
import { lleno } from './Deckbox'

function carta(numero: string, rareza: string, ofertas: number): CartaSondeo {
  return {
    numero, carta: `Carta ${numero}`, rareza, reimpresion: false, usd: null, usd_foil: null, referencia: null,
    publicaciones: null, url: null, ofertas, mejor_precio: ofertas ? 4150 : null,
    mejor_fuente: ofertas ? 'https://catlotus.cl' : null, mejor_url: ofertas ? 'https://catlotus.cl/x' : null,
  }
}

describe('deckbox', () => {
  it('se llena con la fracción de cartas que ya tiene (sin básicas)', () => {
    expect(lleno({ sin_lista: false, distintas: 80, faltan: 0 })).toBe(1)
    expect(lleno({ sin_lista: false, distintas: 80, faltan: 20 })).toBe(0.75)
    expect(lleno({ sin_lista: false, distintas: 0, faltan: 0 })).toBe(1)
    expect(lleno({ sin_lista: true, distintas: 0, faltan: 0 })).toBeNull()
  })
})

describe('cuadro del set', () => {
  it('ordena por número de coleccionista como el set (2 antes que 10)', () => {
    const orden = [carta('10', 'rare', 0), carta('2', 'rare', 0), carta('10a', 'rare', 0), carta('1', 'rare', 0)].sort(porNumero)
    expect(orden.map((c) => c.numero)).toEqual(['1', '2', '10', '10a'])
  })

  it('una casilla con oferta lleva a la mejor y dice su precio; sin oferta, lo dice', () => {
    // Como en el sondeo de Mystery Booster Commander: las raras con oferta, las infrecuentes no (datos de ejemplo).
    render(<CuadroDelSet cartas={[carta('1', 'rare', 2), carta('61', 'uncommon', 0)]} />)
    const conOferta = screen.getByRole('link', { name: /#1 Carta 1 · Rara · 2 oferta\(s\), desde \$4\.150 en catlotus\.cl/ })
    expect(conOferta).toHaveAttribute('href', 'https://catlotus.cl/x')
    expect(screen.getByRole('img', { name: '#61 Carta 61 · Infrecuente · sin oferta' })).toBeInTheDocument()
  })
})

describe('buscar carta', () => {
  it('la impresión pedida va por /api/imagen con su set y número (Reglas #5), no directo a Scryfall', () => {
    const url = imagenDe({
      carta: { nombre: 'Heliod, Sun-Crowned', impresion: { set_code: 'sld', numero: '2165', nombre_alterno: 'Dwight Schrute, Hay King', set_nombre: 'Secret Lair Drop' } },
    } as unknown as Parameters<typeof imagenDe>[0])
    expect(url.startsWith('/api/imagen?')).toBe(true)
    const q = new URLSearchParams(url.split('?')[1])
    expect(q.get('carta')).toBe('Heliod, Sun-Crowned')
    expect(q.get('edicion')).toBe('sld')
    expect(q.get('numero')).toBe('2165')
    expect(q.get('version')).toBe('normal')
  })
})
