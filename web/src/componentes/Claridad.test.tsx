// Fase 3 (2026-12-08): el globo de las cartas de un conjunto se calibra por cuántas son, los
// conceptos se explican al tocarlos y «Dónde comprarlo» muestra las cartas de cada pedido.
import { fireEvent, render, screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import type { DetalleMazo, EntradaMazo } from '../api/tipos'
import { CartasDelConjunto, formaDelConjunto } from './CartasDelConjunto'
import { Concepto } from './Concepto'
import { DondeComprarlo } from './DondeComprarlo'

const nombres = (n: number) => Array.from({ length: n }, (_, i) => ({ nombre: `Carta ${i + 1}` }))

describe('Las cartas de un conjunto', () => {
  it('pocas se ven como cartas, unas cuantas como miniaturas y muchas como lista', () => {
    expect([1, 6, 7, 12, 13, 40].map(formaDelConjunto)).toEqual(['cartas', 'cartas', 'miniaturas', 'miniaturas', 'lista', 'lista'])
  })

  it('una barra de 25 cartas va como lista con la ilustración, no como 25 cartas grandes', () => {
    render(<CartasDelConjunto cartas={nombres(25)} />)
    expect(screen.getAllByRole('listitem')).toHaveLength(25)
    const imagenes = document.querySelectorAll('img')
    expect([...imagenes].every((i) => i.getAttribute('src')!.includes('version=art_crop'))).toBe(true)
    expect(screen.getByText('Carta 25')).toBeInTheDocument()
  })

  it('el comandante va primero y las copias se cuentan', () => {
    render(<CartasDelConjunto cartas={[{ nombre: 'Zeta', cantidad: 3 }, { nombre: 'Atraxa', comandante: true }]} />)
    const [primera, segunda] = screen.getAllByRole('img')
    expect(primera).toHaveAccessibleName('Atraxa')
    expect(segunda).toHaveAccessibleName('Zeta')
    expect(screen.getByText('×3')).toBeInTheDocument()
  })
})

describe('Concepto', () => {
  it('al tocarlo explica el término, y Escape lo cierra', () => {
    render(<p>El <Concepto termino="costo_real" /> de la carta</p>)
    fireEvent.click(screen.getByRole('button', { name: 'Costo real' }))
    expect(screen.getByRole('dialog', { name: 'Costo real' })).toHaveTextContent('comisión')
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('el Escape que cierra el globo no cierra también el panel que lo contiene', () => {
    let panelCerrado = false
    const alPanel = (e: KeyboardEvent) => { if (e.key === 'Escape') panelCerrado = true }
    window.addEventListener('keydown', alPanel)
    render(<p>El <Concepto termino="costo_real" /> de la carta</p>)
    fireEvent.click(screen.getByRole('button', { name: 'Costo real' }))
    fireEvent.keyDown(document, { key: 'Escape' })
    window.removeEventListener('keydown', alPanel)
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(panelCerrado).toBe(false)
  })

  it('el lector de pantalla oye la explicación sin abrir el globo', () => {
    render(<p>El <Concepto termino="dolar_efectivo" /></p>)
    expect(screen.getByRole('button', { name: 'Dólar Efectivo' })).toHaveAccessibleDescription(/pesos pagas por cada dólar/)
  })
})

describe('Dónde comprarlo', () => {
  const entrada = (id: number, nombre: string, extra: Partial<EntradaMazo>): EntradaMazo => ({
    id, editada: false, otros_mazos: [], otra_impresion_en: [], seccion: 'mainboard', carta_nombre: nombre, cantidad: 1,
    scryfall_id: null, set_code: null, numero: null, acabado: 'nonfoil', idioma: null, proxy: false, basica: false,
    la_tiene: false, marcada: false, precio_clp: 1000, origen_precio: 'local', tienda: null, pedido: null, ...extra,
  })
  const costo: DetalleMazo['costo'] = {
    local_clp: 15000, referencia_clp: 4000, total_clp: 19000,
    pedidos: [
      { Tienda: 'https://www.catlotus.cl', Cartas: 1, Subtotal_CLP: 5000, Entrega_CLP: 0, Total_CLP: 5000 },
      { Tienda: 'https://marketplace.scry.cl · cartas-del-sur', Cartas: 1, Subtotal_CLP: 8000, Entrega_CLP: 2000, Total_CLP: 10000 },
    ],
  }
  const entradas = [
    entrada(1, 'Sol Ring', { tienda: 'https://www.catlotus.cl', pedido: 'https://www.catlotus.cl' }),
    entrada(2, 'Damn', { tienda: 'https://marketplace.scry.cl', pedido: 'https://marketplace.scry.cl · cartas-del-sur' }),
    entrada(3, 'Grave Titan', { origen_precio: 'card_kingdom', precio_clp: 4000 }),
    entrada(4, 'Arcane Signet', { la_tiene: true, tienda: 'https://www.catlotus.cl', pedido: 'https://www.catlotus.cl' }),
  ]

  it('cada pedido es una tarjeta, la más cara primero, y al tocarla muestra solo sus cartas', () => {
    render(<DondeComprarlo costo={costo} entradas={entradas} />)
    const tarjetas = screen.getAllByRole('button', { pressed: false })
    expect(tarjetas[0]).toHaveTextContent('marketplace.scry.cl · cartas-del-sur')
    expect(tarjetas[1]).toHaveTextContent('envío gratis')
    expect(tarjetas[2]).toHaveTextContent('Sin oferta en Chile')
    fireEvent.click(tarjetas[1])
    expect(screen.getByText('Sol Ring')).toBeInTheDocument()
    expect(screen.queryByText('Damn')).not.toBeInTheDocument()
    // La que ya tiene no se compra.
    expect(screen.queryByText('Arcane Signet')).not.toBeInTheDocument()
    fireEvent.click(within(screen.getByRole('region', { name: 'Dónde comprarlo' })).getByRole('button', { name: /Sin oferta en Chile/ }))
    expect(screen.getByText('Grave Titan')).toBeInTheDocument()
  })
})
