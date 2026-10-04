import { fireEvent, screen, waitFor } from '@testing-library/react'

import { estado } from '../pruebas/datos'
import { renderizar } from '../pruebas/render'
import { FlujoDiario } from './FlujoDiario'

function respuesta(cuerpo: unknown, status = 202) {
  return new Response(JSON.stringify(cuerpo), { status })
}

describe('FlujoDiario', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('con todo al día no ofrece acciones', () => {
    renderizar(<FlujoDiario estado={estado()} />)
    expect(screen.getByText('Datos al día')).toBeInTheDocument()
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })

  it('con el pase vencido ofrece renovarlo y actualizar todo en un clic', async () => {
    const fetch = vi.fn().mockResolvedValue(respuesta({}))
    vi.stubGlobal('fetch', fetch)
    renderizar(
      <FlujoDiario
        estado={estado({
          flujo: { pase: 'renovar', corrida: 'recomendada' },
          pase: { existe: true, archivo: 'ck_clearance.txt', horas: 30, util: false, vida_horas: 14 },
        })}
      />,
    )
    fireEvent.click(screen.getByRole('button', { name: 'Renovar pase y actualizar todo' }))
    await waitFor(() => expect(fetch).toHaveBeenCalled())
    const [ruta, opciones] = fetch.mock.calls[0]
    expect(ruta).toBe('/api/pase/renovacion')
    expect(JSON.parse(opciones.body)).toEqual({ luego_correr: true })
  })

  it('con datos viejos y el pase al día propone correr todas las tiendas', async () => {
    const fetch = vi.fn().mockResolvedValue(respuesta({}))
    vi.stubGlobal('fetch', fetch)
    renderizar(<FlujoDiario estado={estado({ flujo: { pase: 'ok', corrida: 'recomendada' }, datos_viejos: true })} />)
    fireEvent.click(screen.getByRole('button', { name: 'Actualizar todas las tiendas' }))
    await waitFor(() => expect(fetch).toHaveBeenCalled())
    expect(fetch.mock.calls[0][0]).toBe('/api/corridas')
    expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({ tiendas: null })
  })

  it('un error de la API se muestra con su motivo', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(respuesta({ detail: 'Ya hay una corrida en curso.' }, 409)))
    renderizar(<FlujoDiario estado={estado({ flujo: { pase: 'ok', corrida: 'recomendada' } })} />)
    fireEvent.click(screen.getByRole('button', { name: 'Actualizar todas las tiendas' }))
    expect(await screen.findByText('Ya hay una corrida en curso.')).toBeInTheDocument()
  })
})
