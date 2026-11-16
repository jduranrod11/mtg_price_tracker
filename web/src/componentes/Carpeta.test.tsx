import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

// jsdom no trae AnimationEvent, y sin él React no escucha 'animationend' (lo decide al cargar):
// se define antes de importar los componentes.
vi.hoisted(() => {
  if (!('AnimationEvent' in globalThis)) {
    class EventoDeAnimacion extends Event {
      animationName: string
      constructor(tipo: string, init: EventInit & { animationName?: string } = {}) {
        super(tipo, init)
        this.animationName = init.animationName ?? ''
      }
    }
    Object.assign(globalThis, { AnimationEvent: EventoDeAnimacion })
  }
})

import type { CopiaColeccion } from '../api/tipos'
import { Carpeta } from './Carpeta'

function copia(id: number): CopiaColeccion {
  return {
    mazos: [], id, dueno: 'Pepe', origen: 'mazo', lista: null, scryfall_id: `id-${id}`, carta_nombre: `Carta ${id}`,
    set_code: 'sld', set_nombre: 'Secret Lair Drop', numero: String(id), acabado: 'nonfoil', idioma: 'en', estado: 'NM',
    cantidad: 1, proxy: false, precio_usd: null, origen_precio: null, valor_clp: 1000 - id,
  }
}

function finDeAnimacion(el: Element, animationName: string) {
  fireEvent(el, new AnimationEvent('animationend', { bubbles: true, animationName }))
}

describe('carpeta', () => {
  it('pasa de página cuando termina el giro de la hoja, no el de su sombra', () => {
    // jsdom no tiene matchMedia: una página por pliego y con giro.
    const { container } = render(<Carpeta copias={Array.from({ length: 12 }, (_, i) => copia(i))} />)
    expect(screen.getByText('Página 1 de 2')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Página siguiente' }))
    const hoja = container.querySelector('.hoja-que-gira')!
    expect(hoja).not.toBeNull()

    finDeAnimacion(hoja, 'sombra-hoja')
    expect(screen.getByText('Página 1 de 2')).toBeInTheDocument()
    finDeAnimacion(hoja, 'hoja-adelante')
    expect(screen.getByText('Página 2 de 2')).toBeInTheDocument()
    expect(container.querySelector('.hoja-que-gira')).toBeNull()
  })

  it('una carta cuya imagen falla muestra su nombre', () => {
    render(<Carpeta copias={[copia(1)]} />)
    fireEvent.error(screen.getByRole('img', { name: 'Carta 1' }))
    expect(screen.getByText('Carta 1')).toBeInTheDocument()
  })
})
