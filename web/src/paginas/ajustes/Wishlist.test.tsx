import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'

import { Mazos, Wishlist } from './Wishlist'

function renderizar(ui: React.ReactElement) {
  const cliente = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={cliente}>{ui}</QueryClientProvider>)
}

let siguienteId = 1
const mazo = (nombre: string, dueno: string, extra = {}) => ({
  id: siguienteId++, nombre, dueno, activo: true, fuente_url: null, cartas: 31, pendientes: 31, salieron: 0, ...extra,
})

describe('Mazos', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('apagar un mazo manda su nombre, no el de otro', async () => {
    const fetch = vi.fn().mockResolvedValue(new Response(JSON.stringify({}), { status: 200 }))
    vi.stubGlobal('fetch', fetch)
    renderizar(
      <Mazos mazos={[
        mazo('Sheoldred, the Apocalypse', 'Yo', { pendientes: 17, salieron: 2 }),
        mazo('Vivi Ornitier', 'Pedro', { activo: false, cartas: 5, pendientes: 5 }),
      ]} />,
    )

    expect(screen.getByText('1 de 2 encendidos')).toBeInTheDocument()
    expect(screen.getByText('le faltan 17 de 31 · 2 salieron')).toBeInTheDocument()
    expect(screen.getByText('· Pedro')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('switch', { name: 'Apagar el mazo Sheoldred, the Apocalypse' }))

    await waitFor(() => expect(fetch).toHaveBeenCalled())
    const [url, opciones] = fetch.mock.calls[0]
    expect(String(url)).toContain('/api/ajustes/wishlist/mazos')
    expect(opciones.method).toBe('PATCH')
    expect(JSON.parse(opciones.body)).toEqual({ mazo: 'Sheoldred, the Apocalypse', activo: false })
  })
})

describe('Corregir un mazo mal importado', () => {
  afterEach(() => vi.unstubAllGlobals())
  const ok = () => vi.fn().mockResolvedValue(new Response(JSON.stringify({ mazo: 'Urtet', cartas: 3, sin_mazo: [] }), { status: 200 }))

  it('cambiar el dueño manda el nombre del mazo y el dueño nuevo', async () => {
    const fetch = ok()
    vi.stubGlobal('fetch', fetch)
    renderizar(<Mazos mazos={[mazo('Urtet', 'Pedro')]} duenos={['Yo', 'Pedro']} />)

    fireEvent.click(screen.getByRole('button', { name: 'Cambiar el dueño del mazo Urtet' }))
    const entrada = screen.getByRole('combobox', { name: 'Dueño del mazo Urtet' })
    fireEvent.change(entrada, { target: { value: 'Yo' } })
    fireEvent.click(screen.getByRole('button', { name: 'Guardar dueño' }))

    await waitFor(() => expect(fetch).toHaveBeenCalled())
    const [url, opciones] = fetch.mock.calls[0]
    expect(String(url)).toContain('/api/ajustes/wishlist/mazos')
    expect(JSON.parse(opciones.body)).toEqual({ mazo: 'Urtet', dueno: 'Yo' })
  })

  it('borrar pide confirmación y borra ese mazo por su id', async () => {
    const fetch = ok()
    vi.stubGlobal('fetch', fetch)
    const urtet = mazo('Urtet', 'Pedro')
    renderizar(<Mazos mazos={[mazo('Otro', 'Yo'), urtet]} />)

    fireEvent.click(screen.getByRole('button', { name: 'Borrar el mazo Urtet' }))
    expect(fetch).not.toHaveBeenCalled()  // primero confirma
    fireEvent.click(screen.getByRole('button', { name: 'Borrar el mazo' }))

    await waitFor(() => expect(fetch).toHaveBeenCalled())
    const [url, opciones] = fetch.mock.calls[0]
    expect(String(url)).toContain(`/api/ajustes/wishlist/mazos/${urtet.id}`)
    expect(opciones.method).toBe('DELETE')
  })
})

describe('Wishlist con mazos de varias personas', () => {
  afterEach(() => vi.unstubAllGlobals())

  // Sol Ring en mi mazo (ya la tengo) y en el de Pedro (le falta).
  const datos = {
    cartas: [{
      id: 7, carta_nombre: 'Sol Ring', tipo: 'carta', mazo: 'Mazo de Pedro', generado_por: '', activa: true,
      buscada: true, ficha: null, la_tienen: ['Yo'],
      mazos: [
        { mazo: 'Mazo de Pedro', dueno: 'Pedro', en_mazo: true, mazo_activo: true, pendiente: true },
        { mazo: 'Urtet', dueno: 'Yo', en_mazo: true, mazo_activo: true, pendiente: false },
      ],
    }],
    mazos: ['Mazo de Pedro', 'Urtet'], estado_mazos: [], duenos: ['Yo', 'Pedro'], activas: 1, compartidas: 0,
  }

  it('marca "la tiene" para esa persona y no para la otra', async () => {
    const fetch = vi.fn((_url: string, opciones?: RequestInit) =>
      Promise.resolve(new Response(JSON.stringify(opciones?.method ? {} : datos), { status: 200 })),
    )
    vi.stubGlobal('fetch', fetch)
    renderizar(<Wishlist />)

    expect(await screen.findByRole('button', { name: 'Yo: la tiene' })).toHaveAttribute('aria-pressed', 'true')
    fireEvent.click(screen.getByRole('button', { name: 'Pedro: le falta' }))

    await waitFor(() => expect(fetch.mock.calls.some(([, o]) => o?.method === 'PUT')).toBe(true))
    const [url, opciones] = fetch.mock.calls.find(([, o]) => o?.method === 'PUT')!
    expect(String(url)).toContain('/api/ajustes/wishlist/7/coleccion')
    expect(JSON.parse(String(opciones!.body))).toEqual({ dueno: 'Pedro', la_tiene: true })
  })

  it('una carta que le falta a dos personas se marca compartida', async () => {
    const compartida = structuredClone(datos)
    compartida.cartas[0].la_tienen = []
    compartida.cartas[0].mazos[1].pendiente = true
    vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(new Response(JSON.stringify(compartida), { status: 200 }))))
    renderizar(<Wishlist />)

    expect(await screen.findByText('compartida')).toBeInTheDocument()
  })

  it('una carta de mazo no tiene interruptor y una suelta sí (2026-12-07)', async () => {
    const conSuelta = structuredClone(datos) as typeof datos & { cartas: Array<Record<string, unknown>> }
    conSuelta.cartas.push({
      id: 8, carta_nombre: 'Brainstorm', tipo: 'carta', mazo: '', generado_por: '', activa: true,
      buscada: true, ficha: null, la_tienen: [], mazos: [],
    })
    vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(new Response(JSON.stringify(conSuelta), { status: 200 }))))
    renderizar(<Wishlist />)

    expect(await screen.findByText('por sus mazos')).toBeInTheDocument()
    expect(screen.getAllByRole('switch', { name: 'Dejar de seguir' })).toHaveLength(1)
  })
})
