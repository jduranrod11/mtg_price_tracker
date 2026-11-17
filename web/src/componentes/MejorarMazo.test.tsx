import { fireEvent, screen } from '@testing-library/react'

import type { MejoraMazo } from '../api/tipos'
import { renderizar } from '../pruebas/render'
import { MejorarMazo } from './MejorarMazo'

// Lo que propuso el modelo para "k'rrik irl" con $30.000 el 2026-11-16 (recortado).
const MEJORA: MejoraMazo = {
  ok: true, modo: 'presupuesto', bracket_objetivo: 3, candidatas: 300, costo_clp: 1424,
  fuente_pisos: '2002 mazos de su comandante en bracket 3 (Commander Salt)',
  temas: [{ clave: 'color:B', nombre: 'hechizos negros', peso: 3 }, { clave: 'contadores', nombre: 'contadores +1/+1', peso: 3 }],
  entran: [{ nombre: "Liliana's Influence", puntaje: 5.5, roles: ['barridas', 'robo'], motivo: 'sinergia: contadores +1/+1, hechizos negros',
             propia: false, precio_clp: 1032, origen_precio: 'card_kingdom', tienda: null }],
  salen: [{ nombre: 'Jet Medallion', puntaje: 0, roles: [], motivo: 'no toca ningún tema del mazo',
            edhrec: { inclusion: 0.8474, synergy: 0.2291, mazos: 1621 } }],
  edhrec: { mazos: 1913, bracket: 4, enlace: 'https://edhrec.com/commanders/krrik-son-of-yawgmoth/optimized' },
  roles: [{ rol: 'robo', piso: 9.1, promedio: 10.2, antes: 9, despues: 10 }],
}

function servidor() {
  const fetchFalso = vi.fn(async () => new Response(JSON.stringify(MEJORA), { status: 200 }))
  vi.stubGlobal('fetch', fetchFalso)
  return fetchFalso
}

const cuerpos = (f: ReturnType<typeof servidor>) =>
  f.mock.calls.map((llamada) => JSON.parse(String((llamada as unknown as [string, RequestInit])[1].body)))

describe('Mejorar un mazo', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('propone con presupuesto y muestra qué entra, qué sale y por qué', async () => {
    const fetchFalso = servidor()
    renderizar(<MejorarMazo mazoId={18} bracketPropio={4} />)
    fireEvent.click(screen.getByRole('radio', { name: 'Con presupuesto' }))
    fireEvent.click(screen.getByRole('button', { name: 'Proponer cambios' }))

    expect(await screen.findByText("Liliana's Influence")).toBeInTheDocument()
    expect(screen.getByText('no toca ningún tema del mazo')).toBeInTheDocument()
    // EDHREC a la vista: la carta que sale va en el 85 % de los mazos de K'rrik en el 4.
    expect(screen.getByText(/EDHREC: en 85% de los mazos · sinergia \+23%/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: '1.913 mazos en bracket 4' }))
      .toHaveAttribute('href', 'https://edhrec.com/commanders/krrik-son-of-yawgmoth/optimized')
    expect(cuerpos(fetchFalso)[0]).toEqual({ cambios: 8, bracket_objetivo: 4, fijas: [], presupuesto_clp: 30000, arquetipo: null })
  })

  it('mantener una carta la fija y vuelve a proponer sin tocarla', async () => {
    const fetchFalso = servidor()
    renderizar(<MejorarMazo mazoId={18} bracketPropio={3} />)
    fireEvent.click(screen.getByRole('button', { name: 'Proponer cambios' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Mantener' }))

    expect(await screen.findByText(/Se mantienen: Jet Medallion/)).toBeInTheDocument()
    await vi.waitFor(() => expect(cuerpos(fetchFalso)).toHaveLength(2))
    expect(cuerpos(fetchFalso)[1]).toMatchObject({ fijas: ['Jet Medallion'], presupuesto_clp: null })
  })
})
