import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'

import { Ajustes } from './Ajustes'

function Ubicacion() {
  return <p data-testid="ubicacion">{useLocation().pathname}</p>
}

function renderizarEn(ruta: string) {
  // Sin red: cada sección recibe una respuesta vacía.
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify([]), { status: 200 })))
  const cliente = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={cliente}>
      <MemoryRouter initialEntries={[ruta]}>
        <Routes><Route path="/ajustes/*" element={<><Ajustes /><Ubicacion /></>} /></Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('Ajustes', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('entrar a /ajustes lleva a la wishlist', () => {
    renderizarEn('/ajustes')
    expect(screen.getByTestId('ubicacion')).toHaveTextContent('/ajustes/wishlist')
  })

  // Dentro de una ruta comodín, un enlace relativo se resuelve contra la URL
  // completa: "tokens" desde /ajustes/wishlist iba a /ajustes/wishlist/tokens.
  it('el menú navega entre secciones sin anidar las rutas', () => {
    renderizarEn('/ajustes/wishlist')
    fireEvent.click(screen.getByRole('link', { name: 'Tokens' }))
    expect(screen.getByTestId('ubicacion')).toHaveTextContent(/^\/ajustes\/tokens$/)
    fireEvent.click(screen.getByRole('link', { name: 'Tasa de cambio' }))
    expect(screen.getByTestId('ubicacion')).toHaveTextContent(/^\/ajustes\/tasa$/)
    expect(screen.getByRole('link', { name: 'Tasa de cambio' })).toHaveAttribute('aria-current', 'page')
  })
})
