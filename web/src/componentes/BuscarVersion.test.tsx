import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { useState } from 'react'

import type { VersionCarta } from '../api/tipos'
import { BuscadorDeCarta } from './BuscadorDeCarta'
import { SelectorVersion } from './SelectorVersion'

// Impresiones reales de Mystic Confluence en Scryfall (2026-12-07), recortadas.
const MYSTIC: VersionCarta[] = [
  { set_code: 'mar', set_nombre: 'Marvel Universe', numero: '12', ub: true, nombre: null, lanzada: '2026-09-26' },
  { set_code: 'cmm', set_nombre: 'Commander Masters', numero: '108', ub: false, nombre: null, lanzada: '2023-08-04' },
  { set_code: 'ltc', set_nombre: 'Tales of Middle-earth Commander', numero: '193', ub: true, nombre: null, lanzada: '2023-06-23' },
]

describe('Elegir la versión de la carta', () => {
  it('ofrece Universes Within y Beyond solo si la carta tiene de las dos', () => {
    const alCambiar = vi.fn()
    const { rerender } = render(<SelectorVersion versiones={MYSTIC} version="cualquiera" alCambiar={alCambiar} />)
    fireEvent.click(screen.getByRole('radio', { name: 'Universes Beyond' }))
    expect(alCambiar).toHaveBeenCalledWith('ub')
    fireEvent.change(screen.getByLabelText('Una impresión en particular'), { target: { value: 'cmm:108' } })
    expect(alCambiar).toHaveBeenLastCalledWith('cmm:108')

    rerender(<SelectorVersion versiones={MYSTIC.filter((v) => !v.ub)} version="cualquiera" alCambiar={alCambiar} />)
    expect(screen.queryByRole('radio', { name: 'Universes Beyond' })).not.toBeInTheDocument()
  })
})

describe('Sugerencias al escribir una carta', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('sugiere del catálogo y elegir una la busca de inmediato', async () => {
    const fetch = vi.fn((_url: string) => Promise.resolve(new Response(JSON.stringify({ cartas: ['Mystic Confluence', 'Mystic Remora'] }), { status: 200 })))
    vi.stubGlobal('fetch', fetch)
    const alElegir = vi.fn()
    function Campo() {
      const [texto, setTexto] = useState('')
      return <BuscadorDeCarta valor={texto} alCambiar={setTexto} alElegir={alElegir} />
    }
    const cliente = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<QueryClientProvider client={cliente}><Campo /></QueryClientProvider>)

    const campo = screen.getByRole('combobox', { name: 'Nombre de la carta' })
    fireEvent.change(campo, { target: { value: 'mystic' } })
    expect(await screen.findByRole('option', { name: 'Mystic Remora' })).toBeInTheDocument()
    expect(String(fetch.mock.calls[0][0])).toContain('/api/coleccion/buscar?q=mystic')

    fireEvent.keyDown(campo, { key: 'ArrowDown' })
    fireEvent.keyDown(campo, { key: 'ArrowDown' })
    fireEvent.keyDown(campo, { key: 'Enter' })
    await waitFor(() => expect(alElegir).toHaveBeenCalledWith('Mystic Remora'))
    expect(campo).toHaveValue('Mystic Remora')
  })
})
