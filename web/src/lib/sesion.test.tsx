import { render, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router-dom'

import { Puerta } from '../App'
import { Layout } from '../componentes/Layout'
import { ProveedorSesion } from './sesion'

const FIREBASE = { apiKey: 'clave', authDomain: 'mtg.firebaseapp.com', projectId: 'mtg' }

function servidor(sesion: { estado: number; cuerpo?: unknown }, activo = true) {
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    const responder = (cuerpo: unknown, estado = 200) => new Response(JSON.stringify(cuerpo), { status: estado })
    if (url.includes('/api/auth/config')) return responder(activo ? { activo: true, firebase: FIREBASE } : { activo: false })
    if (url.includes('/api/sesion')) return responder(sesion.cuerpo ?? { detail: 'Entra con tu cuenta de Google.' }, sesion.estado)
    if (url.includes('/api/estado')) {
      return responder({ corrida: { corriendo: false }, corrida_externa: null, renovacion: { corriendo: false }, tasa: 800, whatsapp: [] })
    }
    if (url.includes('/api/personas')) return responder({ personas: [{ nombre: 'Mari', correo: 'mari@ejemplo.cl' }] })
    return responder({})
  }))
}

function montar(ui: React.ReactNode) {
  const cliente = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={cliente}>
      <ProveedorSesion>
        <MemoryRouter>{ui}</MemoryRouter>
      </ProveedorSesion>
    </QueryClientProvider>,
  )
}

describe('Cuentas', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('sin sesión muestra la entrada con Google', async () => {
    servidor({ estado: 401 })
    montar(<Puerta />)
    expect(await screen.findByRole('button', { name: 'Entrar con Google' })).toBeInTheDocument()
  })

  it('un amigo no ve las secciones del administrador', async () => {
    servidor({ estado: 200, cuerpo: { persona: 'Mari', correo: 'mari@ejemplo.cl', admin: false } })
    montar(<Routes><Route path="*" element={<Layout />} /></Routes>)
    // Arriba en pantalla ancha y en las pestañas de abajo en el teléfono (Fase 2).
    expect(await screen.findAllByRole('link', { name: 'Mazos' })).toHaveLength(2)
    expect(screen.getByRole('navigation', { name: 'Secciones' })).toHaveTextContent('Colección')
    await screen.findByText('Mari')
    for (const seccion of ['Actualizar', 'Sondear set', 'Evolución', 'WhatsApp', 'Ajustes']) {
      expect(screen.queryByRole('link', { name: seccion })).not.toBeInTheDocument()
    }
  })

  it('viendo como otra persona, ve lo de ella y un aviso para volver', async () => {
    servidor({ estado: 200, cuerpo: { persona: 'Mari', correo: 'pepe@ejemplo.cl', admin: false, viendo_como: true } })
    montar(<Routes><Route path="*" element={<Layout />} /></Routes>)
    expect(await screen.findByRole('status')).toHaveTextContent('Estás viendo la app como la ve Mari')
    expect(screen.getByRole('button', { name: 'Volver a administrador' })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Ajustes' })).not.toBeInTheDocument()
  })

  it('una pestaña que vuelve con otra vista activa se recarga, para no escribir a nombre ajeno', async () => {
    const reload = vi.fn()
    const original = window.location
    Object.defineProperty(window, 'location', { configurable: true, value: { ...original, reload } })
    try {
      const sesion = { estado: 200, cuerpo: { persona: 'Pepe', correo: 'pepe@ejemplo.cl', admin: true, viendo_como: false } as object }
      servidor(sesion)
      montar(<Routes><Route path="*" element={<Layout />} /></Routes>)
      expect(await screen.findByRole('link', { name: 'Ajustes' })).toBeInTheDocument()
      // Misma identidad al volver: nada.
      window.dispatchEvent(new Event('focus'))
      await new Promise((r) => setTimeout(r, 20))
      expect(reload).not.toHaveBeenCalled()
      // Otra pestaña eligió «ver como Mari».
      sesion.cuerpo = { persona: 'Mari', correo: 'pepe@ejemplo.cl', admin: false, viendo_como: true }
      window.dispatchEvent(new Event('focus'))
      await waitFor(() => expect(reload).toHaveBeenCalled())
    } finally {
      Object.defineProperty(window, 'location', { configurable: true, value: original })
    }
  })

  it('sin login (la app local) es el administrador y lo ve todo', async () => {
    servidor({ estado: 200, cuerpo: { persona: null, correo: null, admin: true } }, false)
    montar(<Routes><Route path="*" element={<Layout />} /></Routes>)
    expect(await screen.findByRole('link', { name: 'Ajustes' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Actualizar' })).toBeInTheDocument()
  })
})
