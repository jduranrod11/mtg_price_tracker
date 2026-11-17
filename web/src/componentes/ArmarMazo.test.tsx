import { fireEvent, screen, waitFor } from '@testing-library/react'

import type { MazoArmadoNuevo } from '../api/tipos'
import { renderizar } from '../pruebas/render'
import { ArmarMazo } from './ArmarMazo'

// Lo que armó para K'rrik con la colección de Pepe el 2026-11-16 (recortado).
const MAZO: MazoArmadoNuevo = {
  ok: true, modo: 'coleccion', dueno: 'Pepe', identidad: 'B', bracket_objetivo: 4,
  arquetipos: [{ slug: 'reanimator', nombre: 'Reanimator', mazos: 512 }, { slug: 'zombies', nombre: 'Zombies', mazos: 140 }],
  arquetipo: { slug: 'reanimator', nombre: 'Reanimator', mazos: 512, tribu: null },
  comandantes: ["K'rrik, Son of Yawgmoth"], temas: [{ clave: 'color:B', nombre: 'hechizos negros', peso: 3 }],
  hechizos: [
    { nombre: 'Necropotence', valor_mana: 3, valor: 3, tipo: 'Enchantment', pips: 3, puntaje: 5.5, roles: ['robo'], motivo: 'sinergia: hechizos negros',
      propia: true, precio_clp: null, origen_precio: 'sin_precio', tienda: null, game_changer: true,
      edhrec: { inclusion: 0.6357, synergy: 0.498, mazos: 1216 } },
    { nombre: 'Blood Pet', valor_mana: 1, valor: 1, tipo: 'Creature', pips: 1, puntaje: 3.5, roles: ['ramp'], motivo: 'rol: ramp',
      propia: true, precio_clp: null, origen_precio: 'sin_precio', tienda: null, game_changer: false, edhrec: null },
  ],
  tierras: [{ nombre: 'Cabal Coffers', cantidad: 1, propia: true, basica: false, da: 'B', motivo: 'da B', edhrec: null },
            { nombre: 'Swamp', cantidad: 22, propia: true, basica: true, da: 'B', motivo: 'básica', edhrec: null }],
  cartas: 100, costo_clp: 0, roles: [{ rol: 'ramp', piso: 8, promedio: 10, cuenta: 11 }], curva: [3, 11, 16, 11, 10, 6, 2, 4],
  curva_promedio: 3.09, sin_curva: false, game_changers_fuera: [], fijas_fuera: [], candidatas: 230, texto: "Commander\n1 K'rrik, Son of Yawgmoth\n\nDeck\n1 Necropotence",
  edhrec: { mazos: 1913, bracket: 4, enlace: 'https://edhrec.com/commanders/krrik-son-of-yawgmoth/optimized' },
}

function servidor() {
  const fetchFalso = vi.fn(async (url: string) => {
    const responder = (cuerpo: unknown) => new Response(JSON.stringify(cuerpo), { status: 200 })
    if (url.includes('/api/mazos/comandantes')) return responder({ comandantes: ["K'rrik, Son of Yawgmoth"] })
    if (url.endsWith('/api/mazos/armar')) return responder(MAZO)
    if (url.endsWith('/api/ajustes/mazos')) return responder({ id: 'abc123' })
    return responder({ mazo: "K'rrik (armado)" })
  })
  vi.stubGlobal('fetch', fetchFalso)
  return fetchFalso
}

const llamadas = (f: ReturnType<typeof servidor>) =>
  f.mock.calls.map((c) => {
    const [url, opciones] = c as unknown as [string, RequestInit | undefined]
    return { url, cuerpo: opciones?.body ? JSON.parse(String(opciones.body)) : null }
  })

describe('Armar un mazo', () => {
  afterEach(() => { vi.unstubAllGlobals(); localStorage.clear() })

  it('arma con la colección, muestra el mazo por tipo y lo guarda con el importador', async () => {
    const fetchFalso = servidor()
    renderizar(<ArmarMazo duenos={['Mari', 'Pepe']} alCerrar={() => {}} />)
    fireEvent.change(screen.getByLabelText('Comandante'), { target: { value: "K'rrik, Son of Yawgmoth" } })
    fireEvent.change(screen.getByLabelText('Bracket objetivo'), { target: { value: '4' } })
    fireEvent.click(screen.getByRole('button', { name: 'Armar' }))

    // Primero las pilas, por tipo, con la carta y su marca (✓ la tiene, o el precio).
    expect(await screen.findByRole('heading', { name: 'Encantamientos (1)' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Tierras (23)' })).toBeInTheDocument()
    // Las tierras por el color que dan: Cabal Coffers en las negras, las básicas aparte.
    expect(screen.getByRole('heading', { name: /Negras \(1\)/ })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Básicas (22)' })).toBeInTheDocument()
    expect(screen.getByRole('img', { name: /^Necropotence · la tiene Pepe · EDHREC 64%/ })).toBeInTheDocument()
    expect(screen.getByText('Ya las tiene Pepe')).toBeInTheDocument()
    expect(screen.getByRole('img', { name: '2 de 2 hechizos propios' })).toBeInTheDocument()
    // La lista, con el dato de EDHREC a la vista; se recuerda para la próxima.
    fireEvent.click(screen.getByRole('radio', { name: 'Lista' }))
    expect(screen.getByText(/EDHREC 64%/)).toBeInTheDocument()
    expect(localStorage.getItem('armar.vista')).toBe('lista')
    // El plano: cada carta por valor de maná y símbolos de color.
    fireEvent.click(screen.getByRole('radio', { name: 'Plano' }))
    // Una sola parada: las flechas recorren y el lector oye la casilla; y tiene su tabla.
    const plano = screen.getByRole('group', { name: /Plano: valor de maná/ })
    fireEvent.focus(plano)
    fireEvent.keyDown(plano, { key: 'ArrowRight' })
    expect(await screen.findByText(/de maná, \d\+? de color: \d+ carta/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Ver tabla' }))
    expect(screen.getByRole('table', { name: /Cartas por valor de maná/ })).toBeInTheDocument()
    const armado = llamadas(fetchFalso).find((l) => l.url.endsWith('/api/mazos/armar'))!
    expect(armado.cuerpo).toEqual({ comandante: "K'rrik, Son of Yawgmoth", dueno: 'Pepe', bracket_objetivo: 4,
                                    presupuesto_clp: null, fijas: [], arquetipo: null })

    fireEvent.click(screen.getByRole('button', { name: 'Guardar como mazo de Pepe' }))
    expect(await screen.findByText(/Guardado en diseño/)).toBeInTheDocument()
    const guardado = llamadas(fetchFalso).filter((l) => l.url.includes('/api/ajustes/mazos'))
    expect(guardado[0].cuerpo).toEqual({ texto: MAZO.texto, nombre: "K'rrik, Son of Yawgmoth (armado)" })
    expect(guardado[1].url).toContain('/api/ajustes/mazos/abc123/importar')
    expect(guardado[1].cuerpo).toEqual({ secciones: ['comandante', 'mainboard'], nombre_mazo: "K'rrik, Son of Yawgmoth (armado)", dueno: 'Pepe' })
  })

  it('una carta pedida vuelve a armar con ella', async () => {
    const fetchFalso = servidor()
    renderizar(<ArmarMazo duenos={['Pepe']} alCerrar={() => {}} />)
    fireEvent.change(screen.getByLabelText('Comandante'), { target: { value: "K'rrik, Son of Yawgmoth" } })
    fireEvent.click(screen.getByRole('button', { name: 'Armar' }))
    await screen.findByRole('heading', { name: 'Encantamientos (1)' })
    fireEvent.change(screen.getByLabelText('Carta que quieres en el mazo'), { target: { value: 'Zulaport Cutthroat' } })
    fireEvent.click(screen.getByRole('button', { name: 'Agregarla y volver a armar' }))
    await screen.findByText(/Pedidas: Zulaport Cutthroat/)
    const armados = llamadas(fetchFalso).filter((l) => l.url.endsWith('/api/mazos/armar'))
    expect(armados.at(-1)!.cuerpo.fijas).toEqual(['Zulaport Cutthroat'])
  })

  it('elegir otro arquetipo vuelve a armar con él', async () => {
    const fetchFalso = servidor()
    renderizar(<ArmarMazo duenos={['Pepe']} alCerrar={() => {}} />)
    fireEvent.change(screen.getByLabelText('Comandante'), { target: { value: "K'rrik, Son of Yawgmoth" } })
    fireEvent.click(screen.getByRole('button', { name: 'Armar' }))
    const selector = await screen.findByLabelText('Arquetipo')
    expect(selector).toHaveValue('reanimator')
    expect(screen.getByRole('option', { name: 'Zombies · 140 mazos' })).toBeInTheDocument()
    fireEvent.change(selector, { target: { value: 'zombies' } })
    await waitFor(() => {
      const armados = llamadas(fetchFalso).filter((l) => l.url.endsWith('/api/mazos/armar'))
      expect(armados.at(-1)!.cuerpo.arquetipo).toBe('zombies')
    })
  })
})
