import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'

import { Entregas } from './Entregas'

const datos = [{
  tienda_id: 4, tienda: 'catlotus', url: 'https://www.catlotus.cl', elegida: 'envio_domicilio', por_defecto: true,
  opciones: [
    { modalidad: 'retiro_tienda', etiqueta: 'Retiro en tienda', costo: 0, gratis_desde: null, plazo_dias: 0, comuna: 'Las Condes' },
    { modalidad: 'envio_domicilio', etiqueta: 'Envío a domicilio', costo: 3000, gratis_desde: 50000, plazo_dias: 3, comuna: '' },
  ],
}]

describe('Cómo recibo de cada tienda', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('muestra lo supuesto y elegir retiro lo guarda para esa tienda', async () => {
    const fetch = vi.fn((_url: string, opciones?: RequestInit) =>
      Promise.resolve(new Response(JSON.stringify(opciones?.method === 'PUT' ? { ok: true } : datos), { status: 200 })),
    )
    vi.stubGlobal('fetch', fetch)
    const cliente = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<QueryClientProvider client={cliente}><Entregas /></QueryClientProvider>)

    expect(await screen.findByText('sin elegir')).toBeInTheDocument()
    expect(screen.getByText(/gratis desde/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('radio', { name: 'Retiro en tienda' }))

    await waitFor(() => expect(fetch.mock.calls.some(([, o]) => o?.method === 'PUT')).toBe(true))
    const [url, opciones] = fetch.mock.calls.find(([, o]) => o?.method === 'PUT')!
    expect(String(url)).toContain('/api/entregas/4')
    expect(JSON.parse(String(opciones!.body))).toEqual({ modalidad: 'retiro_tienda' })
  })
})
