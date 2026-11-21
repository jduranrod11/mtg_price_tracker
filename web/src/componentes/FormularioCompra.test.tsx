import { fireEvent, screen, waitFor } from '@testing-library/react'

import type { Compra, ImpresionOferta, Oferta } from '../api/tipos'
import { elegirPersona } from '../lib/persona'
import { VistaCompras } from '../paginas/Compras'
import { renderizar } from '../pruebas/render'
import { FormularioCompra, impresionPropuesta } from './FormularioCompra'

// La oferta de la captura del usuario (2026-11-21): Cloudsteel Kirin en gamequest, NEO EN/NM.
const OFERTA: Oferta = {
  tienda: 'gamequest.cl', pedido: 'gamequest.cl', edicion: 'NEO', idioma: 'EN', estado: 'NM', acabado: 'Normal',
  precio: 540, precio_total: 540, stock: null, url: 'https://gamequest.cl/kirin', elegible: true, motivo_descarte: '',
  es_benchmark: false,
}

function impresion(set_code: string, numero: string, acabados: string[]): ImpresionOferta {
  return { scryfall_id: `${set_code}-${numero}`, carta: 'Cloudsteel Kirin', set_code, set_nombre: 'Kamigawa: Neon Dynasty',
           numero, idioma: 'en', acabados, lanzada: '2022-02-18' }
}

const COMPRA: Compra = {
  id: 7, comprada: '2026-11-21T03:00:00+00:00', persona: 'Mari', carta: 'Cloudsteel Kirin', tienda: 'gamequest.cl',
  pedido: 'gamequest.cl', url: null, edicion: 'NEO', idioma: 'EN', acabado: 'Normal', estado: 'NM', cantidad: 1,
  precio_publicado: 540, costo_real: 540, pagado: 500, precio_ck_clp: 392, ck_usd: 0.49, tasa: 800,
  dolar_efectivo: 1020, comparabilidad: 'exacta', destino: 'copia', set_code: 'neo', numero: '244', anulada: null,
}

function servidor() {
  const fetchFalso = vi.fn(async (url: string, opciones?: RequestInit) => {
    const responder = (cuerpo: unknown) => new Response(JSON.stringify(cuerpo), { status: opciones?.method === 'POST' ? 201 : 200 })
    if (url.includes('/api/personas')) return responder({ personas: [{ nombre: 'Pepe', correo: null }, { nombre: 'Mari', correo: null }] })
    if (url.includes('/api/compras/impresiones')) {
      // La showcase solo existe en foil: se propone la normal, que existe en el acabado de la oferta.
      return responder({ impresiones: [impresion('neo', '432', ['foil']), impresion('neo', '244', ['nonfoil', 'foil']),
                                       impresion('pneo', '244p', ['foil'])], calzan: 2, catalogo: true })
    }
    if (url.endsWith('/anular')) return responder({ ...COMPRA, anulada: '2026-11-21T03:05:00+00:00' })
    if (url.includes('/api/compras') && opciones?.method === 'POST') return responder(COMPRA)
    return responder({})
  })
  vi.stubGlobal('fetch', fetchFalso)
  return fetchFalso
}

describe('La compré', () => {
  afterEach(() => { vi.unstubAllGlobals(); localStorage.clear() })

  it('propone la impresión que calza y existe en el acabado de la oferta', () => {
    const lista = [impresion('neo', '432', ['foil']), impresion('neo', '244', ['nonfoil']), impresion('mom', '1', ['nonfoil'])]
    expect(impresionPropuesta(lista, 2, 'Normal')?.numero).toBe('244')
    expect(impresionPropuesta(lista, 2, 'Foil')?.numero).toBe('432')
    // Sin calce, entre todas.
    expect(impresionPropuesta(lista, 0, 'Normal')?.numero).toBe('244')
  })

  it('registra para «quién soy» con la impresión propuesta y lo pagado, y se puede deshacer', async () => {
    const fetchFalso = servidor()
    elegirPersona('Mari')
    renderizar(<FormularioCompra oferta={OFERTA} carta="Cloudsteel Kirin" canasta={6} alCerrar={() => {}} />)

    await waitFor(() => expect(screen.getByRole('combobox', { name: /Quién la compró/ })).toHaveValue('Mari'))
    await waitFor(() => expect(screen.getByRole('combobox', { name: /Impresión/ })).toHaveValue('neo-244'))
    // La carta se ve en la impresión elegida, y cambia con ella (validación visual).
    expect(screen.getByRole('img', { name: 'Cloudsteel Kirin, NEO #244' }).getAttribute('src')).toContain('id=neo-244')
    fireEvent.change(screen.getByRole('combobox', { name: /Impresión/ }), { target: { value: 'neo-432' } })
    expect(screen.getByRole('img', { name: 'Cloudsteel Kirin, NEO #432' }).getAttribute('src')).toContain('id=neo-432')
    fireEvent.change(screen.getByRole('combobox', { name: /Impresión/ }), { target: { value: 'neo-244' } })
    fireEvent.change(screen.getByRole('textbox', { name: /Pagué/ }), { target: { value: '500' } })
    fireEvent.click(screen.getByRole('button', { name: 'Registrar compra' }))

    expect(await screen.findByText(/Entra a la lista «Compras» de Mari \(NEO #244\)/)).toBeInTheDocument()
    const [, opciones] = fetchFalso.mock.calls.find(([u, o]) => String(u).endsWith('/api/compras') && o?.method === 'POST')!
    expect(JSON.parse(String(opciones?.body))).toMatchObject({
      persona: 'Mari', carta: 'Cloudsteel Kirin', tienda: 'gamequest.cl', precio: 540, canasta: 6, cantidad: 1,
      pagado: 500, scryfall_id: 'neo-244',
    })

    fireEvent.click(screen.getByRole('button', { name: 'Deshacer' }))
    expect(await screen.findByText(/Anulada: salió de la colección/)).toBeInTheDocument()
  })

  it('sin cambiar lo pagado manda null: el servidor usa el costo real que midió', async () => {
    const fetchFalso = servidor()
    elegirPersona('Pepe')   // «quién soy» vive en el módulo: el caso anterior eligió a Mari
    renderizar(<FormularioCompra oferta={OFERTA} carta="Cloudsteel Kirin" canasta={6} alCerrar={() => {}} />)
    await waitFor(() => expect(screen.getByRole('combobox', { name: /Impresión/ })).toHaveValue('neo-244'))
    fireEvent.click(screen.getByRole('button', { name: 'Registrar compra' }))
    await screen.findByText(/Compra registrada/)
    const [, opciones] = fetchFalso.mock.calls.find(([u, o]) => String(u).endsWith('/api/compras') && o?.method === 'POST')!
    expect(JSON.parse(String(opciones?.body))).toMatchObject({ persona: 'Pepe', pagado: null })
  })

  it('la vista de compras muestra lo gastado, el ahorro y la mejor tienda que manda el servidor', async () => {
    const metricas = { compras: 3, cartas: 3, gastado: 1500, valor_ck: 2400, ahorro: 900, sin_referencia: 0, dolar_efectivo: 500 }
    vi.stubGlobal('fetch', vi.fn(async (url: string) => new Response(JSON.stringify(
      url.includes('/api/personas')
        ? { personas: [{ nombre: 'Pepe', correo: null }] }
        : { compras: [COMPRA], totales: metricas, por_persona: [{ clave: 'Mari', ...metricas }],
            por_tienda: [{ clave: 'gamequest.cl', ...metricas }], por_mes: [{ clave: '2026-11', ...metricas }],
            mejor_tienda: 'gamequest.cl' },
    ), { status: 200 })))
    renderizar(<VistaCompras />)
    expect(await screen.findByText('la que mejor te vende')).toBeInTheDocument()
    expect(screen.getByText('nov 2026')).toBeInTheDocument()
    expect(screen.getAllByText('$900').length).toBeGreaterThan(0)
    expect(screen.getByText('Cloudsteel Kirin')).toBeInTheDocument()
  })
})
