import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'

import { Mazos } from './Wishlist'

function renderizar(ui: React.ReactElement) {
  const cliente = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={cliente}>{ui}</QueryClientProvider>)
}

describe('Mazos', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('apagar un mazo manda su nombre, no el de otro', async () => {
    const fetch = vi.fn().mockResolvedValue(new Response(JSON.stringify({}), { status: 200 }))
    vi.stubGlobal('fetch', fetch)
    renderizar(
      <Mazos mazos={[
        { nombre: 'Sheoldred, the Apocalypse', activo: true, cartas: 31, activas: 17 },
        { nombre: 'Vivi Ornitier', activo: false, cartas: 5, activas: 5 },
      ]} />,
    )

    expect(screen.getByText('1 de 2 encendidos')).toBeInTheDocument()
    expect(screen.getByText('17 de 31 cartas activas')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('switch', { name: 'Apagar el mazo Sheoldred, the Apocalypse' }))

    await waitFor(() => expect(fetch).toHaveBeenCalled())
    const [url, opciones] = fetch.mock.calls[0]
    expect(String(url)).toContain('/api/ajustes/wishlist/mazos')
    expect(opciones.method).toBe('PATCH')
    expect(JSON.parse(opciones.body)).toEqual({ mazo: 'Sheoldred, the Apocalypse', activo: false })
  })
})
