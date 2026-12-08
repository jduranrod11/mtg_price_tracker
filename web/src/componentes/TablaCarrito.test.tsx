import { fireEvent, screen, within } from '@testing-library/react'

import { carta } from '../pruebas/datos'
import { renderizar } from '../pruebas/render'
import { TablaCarrito } from './TablaCarrito'

const cartas = [
  carta({ carta: 'Cara', dolar_efectivo: 1200, evaluacion: 'sobreprecio', precio_total: 500 }),
  carta({ carta: 'Huérfana', dolar_efectivo: null, ck_usd: null, evaluacion: 'sin_referencia', precio_total: 100 }),
  carta({ carta: 'Barata', dolar_efectivo: 600, evaluacion: 'conveniente', precio_total: 900 }),
]

/** El nombre de cada fila de la tabla, en el orden en que se ve. */
function nombresEnOrden(): string[] {
  const filas = within(screen.getByRole('table')).getAllByRole('row').slice(1)
  return filas.map((fila) => {
    const celda = within(fila).getAllByRole('cell')[1]
    return celda.querySelector('.font-medium')?.textContent ?? ''
  })
}

describe('TablaCarrito', () => {
  it('ordena por Dólar Efectivo y deja las sin referencia al final', () => {
    renderizar(<TablaCarrito cartas={cartas} tasa={950} alElegir={() => {}} seleccionada={null} />)
    expect(nombresEnOrden()).toEqual(['Barata', 'Cara', 'Huérfana'])
  })

  it('las sin referencia quedan al final también en orden descendente', () => {
    renderizar(<TablaCarrito cartas={cartas} tasa={950} alElegir={() => {}} seleccionada={null} />)
    fireEvent.click(within(screen.getByRole('table')).getByRole('button', { name: /Dólar efectivo/ }))
    expect(nombresEnOrden()).toEqual(['Cara', 'Barata', 'Huérfana'])
  })

  it('ordenar por costo real usa el costo con entrega, no el precio publicado', () => {
    renderizar(<TablaCarrito cartas={cartas} tasa={950} alElegir={() => {}} seleccionada={null} />)
    // Fase 3: la columna muestra arriba el precio de la tienda, pero ordena por el costo real (Reglas #7).
    fireEvent.click(within(screen.getByRole('table')).getByRole('button', { name: /^Precio/ }))
    expect(nombresEnOrden()).toEqual(['Huérfana', 'Cara', 'Barata'])
    expect(screen.getByRole('button', { name: 'Qué es: Costo real' })).toBeInTheDocument()
  })

  it('elegir una fila avisa qué carta se eligió', () => {
    const alElegir = vi.fn()
    renderizar(<TablaCarrito cartas={cartas} tasa={950} alElegir={alElegir} seleccionada={null} />)
    fireEvent.click(within(screen.getByRole('table')).getByText('Barata'))
    expect(alElegir).toHaveBeenCalledWith(expect.objectContaining({ carta: 'Barata' }))
  })
})
