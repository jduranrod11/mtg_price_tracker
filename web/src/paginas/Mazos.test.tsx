import { fireEvent, screen } from '@testing-library/react'
import { Route, Routes } from 'react-router-dom'

import type { DetalleMazo, EntradaMazo, ResumenMazo } from '../api/tipos'
import { renderizar } from '../pruebas/render'
import { Mazo, Mazos } from './Mazos'

// Con las cartas reales del mazo de Moxfield J66hAYatT3yGS_koIQXXEw (fixture de la F3).
const RESUMEN: ResumenMazo = {
  id: 7, nombre: 'Priest of the Haunted Edge', dueno: 'Pepe', activo: true,
  fuente_url: 'https://moxfield.com/decks/J66hAYatT3yGS_koIQXXEw', armado: null,
  comandantes: ['Ghost of Ramirez DePietro'], identidad: 'W', cartas: 35, distintas: 6, faltan: 2, sin_lista: false,
}
const VIEJO: ResumenMazo = {
  ...RESUMEN, id: 3, nombre: 'Sheoldred, the Apocalypse', comandantes: [], identidad: 'B', cartas: 0, distintas: 0,
  faltan: 0, sin_lista: true,
}

function entrada(extra: Partial<EntradaMazo>): EntradaMazo {
  return {
    seccion: 'mainboard', carta_nombre: '', cantidad: 1, scryfall_id: null, set_code: null, numero: null,
    acabado: 'nonfoil', idioma: 'en', proxy: false, basica: false, la_tiene: false, precio_clp: null,
    origen_precio: null, tienda: null, ...extra,
  }
}

const DETALLE: DetalleMazo = {
  ...RESUMEN, tasa: 950,
  costo: {
    local_clp: 5490, referencia_clp: 3316, total_clp: 8806,
    pedidos: [{ Tienda: 'La Comarca', Cartas: 1, Subtotal_CLP: 2490, Entrega_CLP: 3000, Total_CLP: 5490 }],
  },
  entradas: [
    entrada({ seccion: 'comandante', carta_nombre: 'Ghost of Ramirez DePietro', set_code: 'clb', numero: '71', la_tiene: true }),
    entrada({ carta_nombre: 'Sol Ring', set_code: '40k', numero: '250', origen_precio: 'local', precio_clp: 2490, tienda: 'La Comarca' }),
    entrada({ carta_nombre: 'Damn', acabado: 'etched', origen_precio: 'card_kingdom', precio_clp: 3316 }),
    entrada({ carta_nombre: 'Plains', cantidad: 30, basica: true }),
  ],
}

function servidor(detalle: DetalleMazo = DETALLE) {
  const fetchFalso = vi.fn(async (url: string, opciones?: RequestInit) => {
    const responder = (cuerpo: unknown) => new Response(JSON.stringify(cuerpo), { status: 200 })
    if (opciones?.method === 'POST') {
      const pedido = JSON.parse(String(opciones.body))
      return responder({
        armado: true, guardado: pedido.guardar, dueno: 'Pepe', lista: 'Priest of the Haunted Edge',
        cambios: { copias: 33, filas: 4, nuevas: 33, quitadas: 0 }, errores: [], sin_catalogo: 0,
        ya_no_le_faltan: ['Sol Ring', 'Damn'],
      })
    }
    if (url.includes('/api/mazos/7')) return responder(detalle)
    return responder({ mazos: [RESUMEN, VIEJO] })
  })
  vi.stubGlobal('fetch', fetchFalso)
  return fetchFalso
}

const enMazo = (): ReturnType<typeof renderizar> => renderizar(<Routes><Route path="/mazos/:id" element={<Mazo />} /></Routes>, '/mazos/7')

describe('Mazos', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('lista los mazos y avisa de los que no tienen su lista completa', async () => {
    servidor()
    renderizar(<Mazos />)
    expect(await screen.findByText('Priest of the Haunted Edge')).toBeInTheDocument()
    expect(screen.getByText('35 cartas · faltan 2')).toBeInTheDocument()
    expect(screen.getByText('1 mazo(s) sin su lista completa')).toBeInTheDocument()
    expect(screen.getByText('sin lista completa')).toBeInTheDocument()
  })

  it('el detalle separa lo de las tiendas de la referencia de Card Kingdom', async () => {
    servidor()
    enMazo()
    expect(await screen.findByText('$8.806')).toBeInTheDocument()
    expect(screen.getByText('$5.490 en tiendas · $3.316 referencia CK')).toBeInTheDocument()
    expect(screen.getByText('CK')).toBeInTheDocument()
    expect(screen.getByText('40K #250')).toBeInTheDocument()
    expect(screen.getByText('básica')).toBeInTheDocument()
    expect(screen.getByText('Mazo principal · 32')).toBeInTheDocument()
  })

  it('armar es en dos pasos: la vista previa no guarda', async () => {
    const fetchFalso = servidor()
    enMazo()
    fireEvent.click(await screen.findByRole('button', { name: 'Lo tengo armado' }))
    expect(await screen.findByText('Vista previa: todavía no se guardó nada')).toBeInTheDocument()
    expect(screen.getByText('Sol Ring, Damn')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Pasar a la colección de Pepe' }))
    await vi.waitFor(() => expect(screen.queryByText('Vista previa: todavía no se guardó nada')).not.toBeInTheDocument())
    const posts = fetchFalso.mock.calls.filter(([, o]) => o?.method === 'POST').map(([, o]) => JSON.parse(String(o?.body)))
    expect(posts).toEqual([{ armado: true, guardar: false }, { armado: true, guardar: true }])
  })

  it('actualizar las copias de un mazo armado también pasa por la vista previa', async () => {
    const fetchFalso = servidor({ ...DETALLE, armado: '2026-11-15T20:00:00+00:00' })
    enMazo()
    fireEvent.click(await screen.findByRole('button', { name: 'Actualizar copias' }))
    expect(await screen.findByText('Vista previa: todavía no se guardó nada')).toBeInTheDocument()
    const posts = fetchFalso.mock.calls.filter(([, o]) => o?.method === 'POST').map(([, o]) => JSON.parse(String(o?.body)))
    expect(posts).toEqual([{ armado: true, guardar: false }])
    expect(screen.getByRole('button', { name: 'Actualizar sus copias' })).toBeInTheDocument()
  })

  it('sin tasa no inventa un costo de $0', async () => {
    servidor({ ...DETALLE, tasa: null, costo: { local_clp: 0, referencia_clp: 0, total_clp: 0, pedidos: [] } })
    enMazo()
    expect(await screen.findByText('sin tasa de cambio registrada')).toBeInTheDocument()
    expect(screen.queryByText('$0')).not.toBeInTheDocument()
  })
})
