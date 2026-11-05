import { fireEvent, screen, waitFor } from '@testing-library/react'

import type { AvanceSondeo, DetalleSondeo } from '../api/tipos'
import { renderizar } from '../pruebas/render'
import { fechaSondeo, Sondeos } from './Sondeos'

function avance(extra: Partial<AvanceSondeo> = {}): AvanceSondeo {
  return {
    corriendo: false, hubo: false, inicio: null, fin: null, duracion_s: 0, codigo_salida: null, cancelada: false,
    exitosa: false, fallida: false, set_code: null, tiendas: [],
    resumen: { terminadas: 0, total: 0, cartas_con_stock: 0, ofertas: 0 }, log: [], lineas_log: 0, ...extra,
  }
}

function detalle(extra: Partial<DetalleSondeo> = {}): DetalleSondeo {
  return {
    set_code: 'mbc', set_nombre: 'Mystery Booster Commander Edition', sondeo: '2026-11-05_2000', parcial: false,
    guardados: ['2026-11-05_2000', '2026-11-02_1320'], carpeta: 'reportes/sondeo_mbc/2026-11-05_2000',
    cartas: 80, cartas_con_oferta: 1, fichas: 80, fichas_con_publicaciones: 0,
    del_set: [{
      fuente: 'catlotus.cl', en_sistema: true, numero: '1', carta: 'Ekthi, Contaminator Priest',
      titulo: 'Ekthi, Contaminator Priest [MBC] - Inglés NM No Foil', edicion: 'MBC', acabado: 'Normal',
      idioma: 'EN', estado: 'NM', precio: 35_000, stock: 1, url: 'https://www.catlotus.cl/ekthi', motivo: null,
    }],
    dudosas: [],
    referencia: [],
    avisos: [],
    comparacion: {
      contra: '2026-11-02_1320', nuevas: [], idas: [], mediana_pct: -8.8,
      referencias: [{ numero: '1', carta: 'Ekthi, Contaminator Priest', antes: 39_033, ahora: 38_034, cambio_pct: -2.6 }],
    },
    ...extra,
  }
}

function servidor(rutas: { avance?: AvanceSondeo; post?: Response } = {}) {
  const fetchFalso = vi.fn(async (url: string, opciones?: RequestInit) => {
    const responder = (cuerpo: unknown) => new Response(JSON.stringify(cuerpo), { status: 200 })
    if (opciones?.method === 'POST') return rutas.post ?? responder(avance({ corriendo: true, set_code: 'mbc' }))
    if (url.startsWith('/api/sondeos/actual')) return responder(rutas.avance ?? avance())
    if (url.startsWith('/api/sondeos/mbc')) return responder(detalle())
    return responder({ sets: [{ set_code: 'mbc', ultimo: '2026-11-05_2000' }] })
  })
  vi.stubGlobal('fetch', fetchFalso)
  return fetchFalso
}

describe('Sondeos', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('la fecha sale del nombre de la carpeta', () => {
    expect(fechaSondeo('2026-11-05_2000')).toBe('05-11-2026 20:00')
    expect(fechaSondeo('2026-11-02_1432_parcial')).toBe('02-11-2026 14:32 (parcial)')
  })

  it('abre con el último sondeo guardado: qué se encontró y qué cambió', async () => {
    servidor()
    renderizar(<Sondeos />)
    expect(await screen.findByText('Mystery Booster Commander Edition')).toBeInTheDocument()
    expect(screen.getByText('1 de 80')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /Inglés NM No Foil/ })).toHaveAttribute('href', 'https://www.catlotus.cl/ekthi')
    expect(screen.getByText(/Desde el 02-11-2026 13:20/)).toBeInTheDocument()
    expect(screen.getByText(/\$39\.033 → \$38\.034/)).toBeInTheDocument()
  })

  it('sin escribir un código vuelve a sondear el set que está mirando', async () => {
    const fetchFalso = servidor()
    renderizar(<Sondeos />)
    await screen.findByText('Mystery Booster Commander Edition')
    fireEvent.click(screen.getByRole('button', { name: 'Sondear' }))
    await waitFor(() => {
      const post = fetchFalso.mock.calls.find(([, o]) => o?.method === 'POST')
      expect(post).toBeDefined()
      expect(JSON.parse(post![1]!.body as string)).toEqual({ set_code: 'mbc', solo_sistema: false })
    })
  })

  it('mientras corre muestra el tablero y no deja lanzar otro', async () => {
    servidor({
      avance: avance({
        corriendo: true, hubo: true, set_code: 'mbc', duracion_s: 65,
        tiendas: [{
          nombre: 'zendicard.cl', estado: 'buscando', buscadas: 3, total: 80, fraccion: 0.03,
          cartas_con_stock: 0, ofertas: 0, bloqueos: 0, ultima_carta: 'Arzakon',
        }],
        resumen: { terminadas: 0, total: 1, cartas_con_stock: 0, ofertas: 0 },
      }),
    })
    renderizar(<Sondeos />)
    expect(await screen.findByText('Sondeando MBC')).toBeInTheDocument()
    expect(screen.getByText('3 de 80 cartas')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Sondear' })).toBeDisabled()
  })

  it('si la API lo rechaza, dice por qué', async () => {
    servidor({ post: new Response(JSON.stringify({ detail: 'Hay una corrida en curso' }), { status: 409 }) })
    renderizar(<Sondeos />)
    await screen.findByText('Mystery Booster Commander Edition')
    fireEvent.click(screen.getByRole('button', { name: 'Sondear' }))
    expect(await screen.findByText(/Hay una corrida en curso/)).toBeInTheDocument()
  })
})
