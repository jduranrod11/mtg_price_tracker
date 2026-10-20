import { fireEvent, screen, within } from '@testing-library/react'

import type { Carrito, CartaCarrito, Optimizacion } from '../api/tipos'
import { carta } from '../pruebas/datos'
import { renderizar } from '../pruebas/render'
import { AppMovil } from './AppMovil'
import { VERSION_FOTO, nombreCorto, resolverImagenes, type Foto, type VistaFoto } from './foto'

function carrito(cartas: CartaCarrito[]): Carrito {
  const total = cartas.reduce((s, c) => s + c.precio_total, 0)
  return {
    tasa: 950,
    parametros: { canasta: 6, tolerancia: 0.15, incluir_inactivas: false, tipo: null, mazos: [], tiendas: [] },
    umbrales: { conveniente: 850, mercado: 1050 },
    dias_historial: 30,
    cartas,
    pedidos: cartas.map((c) => ({ pedido: c.pedido, cartas: 1, subtotal: c.precio_total, entrega: 0, total: c.precio_total })),
    total: { pedido: 'TOTAL', cartas: cartas.length, subtotal: total, entrega: 0, total },
    conteo_evaluacion: { conveniente: 0, mercado: 0, sobreprecio: cartas.length, sin_referencia: 0 },
    cartas_activas: 2,
    vendedores_marketplace: { cartas: 0, vendedores: 0, sueltos: 0 },
    opciones: { mazos: [], tiendas: [] },
    orden_preferencia: [],
  }
}

const sinOptimizar: Optimizacion = {
  factible: true, optimo: true, total: 0, total_ranking: 0, ahorro: 0, cambios: 0,
  pedidos_posibles: 1, sin_oferta: [], pedidos: [], asignacion: [],
}

function vista(id: string, etiqueta: string, cartas: CartaCarrito[]): VistaFoto {
  return { id, etiqueta, carrito: carrito(cartas), optimizador: sinOptimizar }
}

const solRing = carta({ carta: 'Sol Ring', mazo: 'Vivi', pedido: 'paytowin.cl' })
const defile = carta({ carta: 'Defile', mazo: 'Sheoldred', pedido: 'catlotus.cl', dolar_efectivo: 700 })

function foto(parcial: Partial<Foto> = {}): Foto {
  return {
    version: VERSION_FOTO,
    generada: new Date().toISOString(),
    tasa: 950,
    canasta: 6,
    tolerancia: 0.15,
    frescura: {
      tiendas: [{ tienda: 'paytowin.cl', ultima: new Date().toISOString(), horas: 1, benchmark: false, atrasada: false }],
      datos_horas: 1, benchmark_fecha: new Date().toISOString().slice(0, 10), benchmark_dias: 0,
    },
    promociones: [],
    vistas: [vista('todo', 'Todo', [defile, solRing]), vista('mazo:Vivi', 'Vivi', [solRing])],
    ofertas: {},
    imagenes: {},
    ...parcial,
  }
}

function responder(cuerpo: unknown, cabeceras: Record<string, string> = { 'Content-Type': 'application/json' }) {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(
    typeof cuerpo === 'string' ? cuerpo : JSON.stringify(cuerpo), { status: 200, headers: cabeceras },
  )))
}

/** Los nombres de la lista de cartas (la vista angosta del carrito). */
function cartasEnLista(): string[] {
  const lista = screen.getAllByRole('list')[0]
  return within(lista).getAllByRole('listitem').map((li) => li.querySelector('.font-medium')?.textContent ?? '')
}

beforeEach(() => window.localStorage.clear())
afterEach(() => vi.unstubAllGlobals())

describe('AppMovil', () => {
  it('muestra el carrito de la foto y cambia de mazo con su propia vista', async () => {
    responder(foto())
    renderizar(<AppMovil />)

    expect(await screen.findByRole('button', { name: /Vivi/ })).toBeInTheDocument()
    expect(cartasEnLista()).toEqual(['Defile', 'Sol Ring'])

    fireEvent.click(screen.getByRole('button', { name: /Vivi/ }))
    expect(cartasEnLista()).toEqual(['Sol Ring'])
    // La vista elegida se recuerda para la próxima vez.
    expect(window.localStorage.getItem('mtg.movil.vista')).toBe('mazo:Vivi')
  })

  it('avisa cuando lo que se ve es la foto guardada, sin conexión', async () => {
    responder(foto(), { 'Content-Type': 'application/json', 'X-Foto-Guardada': '1' })
    renderizar(<AppMovil />)
    expect(await screen.findByText('Sin conexión')).toBeInTheDocument()
  })

  it('avisa cuando los precios de la foto son de hace días', async () => {
    const haceTresDias = new Date(Date.now() - 72 * 3_600_000).toISOString()
    responder(foto({
      frescura: {
        tiendas: [{ tienda: 'paytowin.cl', ultima: haceTresDias, horas: 72, benchmark: false, atrasada: true }],
        datos_horas: 72, benchmark_fecha: null, benchmark_dias: null,
      },
    }))
    renderizar(<AppMovil />)
    expect(await screen.findByText('Precios viejos')).toBeInTheDocument()
  })

  it('si el navegador olvidó la contraseña, pide recargar para volver a ingresarla', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response('Hace falta la contraseña.', { status: 401 })))
    renderizar(<AppMovil />)
    expect(await screen.findByText(/contraseña de nuevo/)).toBeInTheDocument()
  })
})

describe('resolverImagenes', () => {
  it('deriva la versión chica de la URL normal que trae la foto', () => {
    const resolver = resolverImagenes({ 'Sol Ring|CMM': 'https://cards.scryfall.io/normal/front/a/b/abc.jpg' })
    expect(resolver('Sol Ring', 'CMM', 'small')).toBe('https://cards.scryfall.io/small/front/a/b/abc.jpg')
    expect(resolver('Sol Ring', 'CMM', 'normal')).toBe('https://cards.scryfall.io/normal/front/a/b/abc.jpg')
  })

  it('sin imagen resuelta cae al endpoint de Scryfall por nombre', () => {
    expect(resolverImagenes({})('Defile', null, 'small')).toBe(
      'https://api.scryfall.com/cards/named?exact=Defile&format=image&version=small',
    )
  })
})

describe('nombreCorto', () => {
  it('deja el nombre del comandante hasta la coma', () => {
    expect(nombreCorto('Zhulodok, Void Gorger')).toBe('Zhulodok')
    expect(nombreCorto("K'rrik, Son of Yawgmoth")).toBe("K'rrik")
    expect(nombreCorto('The Unbeatable Squirrel Girl')).toBe('The Unbeatable Squirrel Girl')
  })
})
