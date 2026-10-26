import { fireEvent, screen, within } from '@testing-library/react'

import type { CartaWhatsapp, GrupoWhatsapp, OfertaWhatsapp } from '../api/tipos'
import { carta } from '../pruebas/datos'
import { renderizar } from '../pruebas/render'
import { TablaCarrito } from './TablaCarrito'
import { AvisoExportar, CartasWhatsapp, MazosWhatsapp } from './Whatsapp'

const hace = (dias: number) => new Date(Date.now() - dias * 86_400_000).toISOString()

function oferta(extra: Partial<OfertaWhatsapp> = {}): OfertaWhatsapp {
  return {
    precio: 11_992, factor: 750, ck_usd: 15.99, set_code: 'mm2', numero: '151', foil: false, cantidad: 1,
    publicada: hace(2), lista: 'Stock', url: 'https://manabox.app/decks/A', grupo: 'PiedraBruja', ahorro: 2_008,
    ...extra,
  }
}

function cartaWhatsapp(extra: Partial<CartaWhatsapp> = {}): CartaWhatsapp {
  const mejor = extra.mejor ?? oferta()
  return {
    carta: 'Noble Hierarch', en_wishlist: true, mazo: 'Ezuri',
    tienda: { tienda: 'https://paytowin.cl', precio_total: 14_000, dolar_efectivo: 1078, url: null },
    mejor, ahorro: mejor.ahorro, ofertas: [mejor], ...extra,
  }
}

function grupo(extra: Partial<GrupoWhatsapp> = {}): GrupoWhatsapp {
  return { grupo: 'Magic Chile', importado: hace(1), dias: 1, vence: hace(-6), exportar: false, perdiendo: false, ...extra }
}

describe('CartasWhatsapp', () => {
  it('muestra el precio, cómo se vende y cuánto se ahorra contra la tienda', () => {
    renderizar(<CartasWhatsapp cartas={[cartaWhatsapp()]} />)
    expect(screen.getByText('$11.992')).toBeInTheDocument()
    expect(screen.getByText(/CK750 · MM2 #151/)).toBeInTheDocument()
    expect(screen.getByText('ahorras $2.008')).toBeInTheDocument()
    expect(screen.getByText(/tienda \$14\.000 en paytowin\.cl/)).toBeInTheDocument()
  })

  it('el botón para escribir aparece solo si hay contacto (en el móvil no viaja)', () => {
    const { unmount } = renderizar(<CartasWhatsapp cartas={[cartaWhatsapp()]} />)
    expect(screen.queryByTitle('Escribirle por WhatsApp')).not.toBeInTheDocument()
    unmount()
    const conContacto = oferta({ autor: '+56 9 1234 5678', contacto: 'https://wa.me/56912345678' })
    renderizar(<CartasWhatsapp cartas={[cartaWhatsapp({ mejor: conContacto, ofertas: [conContacto] })]} />)
    expect(screen.getByTitle('Escribirle por WhatsApp')).toHaveAttribute('href', 'https://wa.me/56912345678')
  })

  it('las otras ofertas de la misma carta se despliegan', () => {
    const otra = oferta({ precio: 12_792, factor: 800, url: 'https://manabox.app/decks/B', ahorro: 1_208 })
    renderizar(<CartasWhatsapp cartas={[cartaWhatsapp({ ofertas: [oferta(), otra] })]} />)
    expect(screen.queryByText('$12.792')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /1 oferta más/ }))
    expect(screen.getByText('$12.792')).toBeInTheDocument()
  })

  it('sin factor no hay precio, pero la carta igual está en venta', () => {
    const sinPrecio = oferta({ precio: null, factor: null, ahorro: null })
    renderizar(<CartasWhatsapp cartas={[cartaWhatsapp({ mejor: sinPrecio, ofertas: [sinPrecio], ahorro: null })]} />)
    expect(screen.getAllByText(/precio a consultar/).length).toBeGreaterThan(0)
  })
})

describe('CartasWhatsapp con todas las cartas', () => {
  it('marca las de la wishlist y no compara con tiendas las que no lo son', () => {
    const ajena = cartaWhatsapp({ carta: 'Cyclonic Rift', en_wishlist: false, mazo: null, tienda: null })
    renderizar(<CartasWhatsapp cartas={[cartaWhatsapp(), ajena]} marcarWishlist />)
    expect(screen.getAllByText('en tu wishlist')).toHaveLength(1)
    // Sin tienda pero fuera de la wishlist: no se dice "ninguna tienda la tiene", porque no se busca.
    expect(screen.queryByText('ninguna tienda la tiene')).not.toBeInTheDocument()
  })
})

describe('MazosWhatsapp', () => {
  it('dice si el precio es por el lote o un factor sobre su valor', () => {
    renderizar(
      <MazosWhatsapp
        mazos={[
          { nombre: 'Base Chulane', url: 'u1', fuente: 'moxfield', grupo: 'g', publicada: hace(1), primera_vez: hace(3),
            factor: 650, precio_lote: null, precio: 114_342, valor_ck_usd: 175.9, cartas: 99, error: null },
          { nombre: 'Precon Urza', url: 'u2', fuente: 'moxfield', grupo: 'g', publicada: hace(1), primera_vez: hace(3),
            factor: null, precio_lote: 70_000, precio: 70_000, valor_ck_usd: 120, cartas: 100, error: null },
        ]}
      />,
    )
    expect(screen.getByText(/CK650 sobre su valor · 99 cartas/)).toBeInTheDocument()
    expect(screen.getByText(/precio por el lote · 100 cartas/)).toBeInTheDocument()
  })
})

describe('AvisoExportar', () => {
  it('no dice nada si todos los grupos están al día', () => {
    const { container } = renderizar(<AvisoExportar grupos={[grupo()]} />)
    expect(container).toBeEmptyDOMElement()
  })

  it('pide exportar el grupo atrasado y avisa cuando ya se están perdiendo mensajes', () => {
    renderizar(<AvisoExportar grupos={[grupo({ importado: hace(8), dias: 8, exportar: true, perdiendo: true })]} />)
    expect(screen.getByText('Exporta el chat de «Magic Chile»')).toBeInTheDocument()
    expect(screen.getByText(/ya se están perdiendo ofertas/)).toBeInTheDocument()
  })
})

describe('TablaCarrito con WhatsApp', () => {
  it('marca la carta que está más barata en un grupo', () => {
    renderizar(
      <TablaCarrito
        cartas={[carta({ carta: 'Noble Hierarch' }), carta({ carta: 'Sol Ring' })]} tasa={950}
        alElegir={() => {}} seleccionada={null} whatsapp={{ 'Noble Hierarch': { precio: 11_992, ahorro: 2_008 } }}
      />,
    )
    const tabla = within(screen.getByRole('table'))
    expect(tabla.getByText('WhatsApp $11.992')).toBeInTheDocument()
    expect(tabla.getAllByText(/WhatsApp/)).toHaveLength(1)
  })
})
