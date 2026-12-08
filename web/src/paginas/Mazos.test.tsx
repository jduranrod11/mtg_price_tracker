import { fireEvent, within, screen } from '@testing-library/react'
import { Route, Routes } from 'react-router-dom'

import type { AnalisisMazo, DetalleMazo, EntradaMazo, ResumenMazo } from '../api/tipos'
import { renderizar } from '../pruebas/render'
import { Mazo, Mazos } from './Mazos'

// Con las cartas reales del mazo de Moxfield J66hAYatT3yGS_koIQXXEw (fixture de la F3).
const RESUMEN: ResumenMazo = {
  id: 7, nombre: 'Priest of the Haunted Edge', dueno: 'Pepe', activo: true, publico: false,
  fuente_url: 'https://moxfield.com/decks/J66hAYatT3yGS_koIQXXEw', armado: null,
  comandantes: ['Ghost of Ramirez DePietro'],
  imagen_comandante: { id: '0f5a1a4b-7d2e-4c9c-9b5e-3f1c2d4e5a6b', edicion: 'clb', numero: '71', idioma: 'en' }, identidad: 'W', cartas: 35, distintas: 6, faltan: 2, sin_lista: false,
}
const VIEJO: ResumenMazo = {
  ...RESUMEN, id: 3, nombre: 'Sheoldred, the Apocalypse', comandantes: [], identidad: 'B', cartas: 0, distintas: 0,
  faltan: 0, sin_lista: true,
}

let siguiente = 0
function entrada(extra: Partial<EntradaMazo>): EntradaMazo {
  siguiente += 1
  return {
    id: siguiente, editada: false, otros_mazos: [], otra_impresion_en: [], seccion: 'mainboard', carta_nombre: '', cantidad: 1, scryfall_id: null, set_code: null, numero: null,
    acabado: 'nonfoil', idioma: 'en', proxy: false, basica: false, la_tiene: false, marcada: false, precio_clp: null,
    origen_precio: null, tienda: null, ...extra,
  }
}

const DETALLE: DetalleMazo = {
  ...RESUMEN, propio: true, tasa: 950, avisos_comandante: [], posibles_comandantes: [],
  propuestas: [], pide_ofertas: false, puedes_ofrecer: [],
  costo: {
    local_clp: 5490, referencia_clp: 3316, total_clp: 8806,
    pedidos: [{ Tienda: 'La Comarca', Cartas: 1, Subtotal_CLP: 2490, Entrega_CLP: 3000, Total_CLP: 5490 }],
  },
  entradas: [
    entrada({ seccion: 'comandante', carta_nombre: 'Ghost of Ramirez DePietro', set_code: 'clb', numero: '71', la_tiene: true }),
    entrada({ carta_nombre: 'Sol Ring', set_code: '40k', numero: '250', origen_precio: 'local', precio_clp: 2490, tienda: 'La Comarca',
              otros_mazos: ['atraxa irl', 'jin irl'] }),
    entrada({ id: 50, carta_nombre: 'Darksteel Citadel', set_code: 'plst', numero: 'C14-290', scryfall_id: '0b9605b7-5146-4bdc-890a-c23fa1bfebc2',
              la_tiene: true }),
    entrada({ carta_nombre: 'Damn', acabado: 'etched', origen_precio: 'card_kingdom', precio_clp: 3316 }),
    entrada({ carta_nombre: 'Plains', cantidad: 30, basica: true }),
  ],
}

// Lo que dio el análisis del mazo real "atraxa irl" el 2026-11-15 (recortado).
// Lo que dio el análisis del mazo real "atraxa irl" el 2026-11-15 (recortado): bracket 3
// propio y de Commander Salt, y su comparación con los 2.535 Atraxa de bracket 3.
const ANALISIS: AnalisisMazo = {
  roles: [],
  plantilla: {
    fuente: 'commander_salt', detalle: "2.535 mazos de Atraxa, Praetors' Voice en bracket 3",
    filas: [
      { clave: 'ramp', nombre: 'Ramp', cuenta: 13, objetivo: 12.2, rango: '9–15', estado: 'ok', cartas: ['Arcane Signet', 'Sol Ring'] },
      { clave: 'spotRemoval', nombre: 'Removal puntual', cuenta: 12, objetivo: 8.2, rango: '6–10', estado: 'alto', cartas: ['Damn'] },
    ],
  },
  tierras: { cuenta: 38, rango: '36–38' },
  curva: {
    barras: [0, 9, 18, 16, 15, 1, 1, 1].map((cartas, valor) => ({ valor, cartas })), promedio: 2.76, tierras: 38,
    cartas: [
      { nombre: 'Sol Ring', cantidad: 1, valor: 1, pips: 0, colores: '', tipo: 'Artefacto', permanente: true, comandante: false },
      { nombre: 'Dramatic Reversal', cantidad: 1, valor: 2, pips: 1, colores: 'U', tipo: 'Instantáneo', permanente: false, comandante: false },
      { nombre: 'Isochron Scepter', cantidad: 1, valor: 2, pips: 0, colores: '', tipo: 'Artefacto', permanente: true, comandante: false },
      { nombre: 'Kitchen Finks', cantidad: 1, valor: 3, pips: 2, colores: 'WG', tipo: 'Criatura', permanente: true, comandante: false },
      { nombre: "Atraxa, Praetors' Voice", cantidad: 1, valor: 4, pips: 4, colores: 'WUBG', tipo: 'Criatura', permanente: true, comandante: true },
    ],
  },
  colores: [{ color: 'W', simbolos: 20, porcentaje: 22, fuentes: 32 }, { color: 'U', simbolos: 36, porcentaje: 40, fuentes: 34 }],
  bracket: {
    bracket: 3, nombre: 'Upgraded', version: '2026-02-09', combos_revisados: true, nota: 'El 1 y el 5 dependen de la intención.',
    razones: [
      { bracket: 3, motivo: '3 Game Changers (Fierce Guardianship, Narset, Parter of Veils, The One Ring). Máximo por bracket: 3: 3.' },
      { bracket: 3, motivo: 'Combos de dos cartas (Dramatic Reversal + Isochron Scepter): en el 3% de las partidas simuladas tiene uno armado y lanzable al turno 6 (2% al 4), no es consistente (umbral: 25%). El 3 los admite.' },
    ],
    game_changers: ['Fierce Guardianship', 'Narset, Parter of Veils', 'The One Ring'],
    consistencia: { 4: 0.02, 6: 0.03 },
  },
  identidad: 'WUBG',
  sin_catalogo: [],
  fuentes: {
    spellbook: { etiqueta: 'S', nombre: 'Spicy', game_changers: ['Fierce Guardianship', 'Narset, Parter of Veils', 'The One Ring'],
                 tierras_masivas: [], turnos_extra: [], combos: 4 },
    moxfield: { estimado: 3, declarado: 3, url: 'https://moxfield.com/decks/nqahAZ-ED3KYHIZEf_azhQ' },
    commander_salt: {
      bracket: 3, bracket_continuo: 3.4363, poder: 6.2, salt: 167.8, arquetipo: 'Control / Combo', categoria: 'CASUAL/UPGRADED',
      resena: '6.2 power — upgraded-casual range.', criterios: { twoCardCombos: false, gameChangers: true },
      razones: [{ id: 'comboRedundancy', titulo: 'Redundant combo lines', por_que: 'With 3 independent combo lines...', sentido: 'up' }],
      subirlo: [{ id: 'addTutors', titulo: 'Add tutors', por_que: 'Tutor support is currently light...', sentido: null }],
      bajarlo: [], combos: 4, enlace: 'https://commandersalt.com/details/deck/734026566fb06967a8db122ec53039a7',
    },
  },
  combos: [{ cartas: ['Dramatic Reversal', 'Isochron Scepter'], produce: ['Infinite storm count'], dos_cartas: true, relevante: true,
             enlace: 'https://commanderspellbook.com/combo/4821-5261/' }],
}

function servidor(detalle: DetalleMazo = DETALLE) {
  const fetchFalso = vi.fn(async (url: string, opciones?: RequestInit) => {
    const responder = (cuerpo: unknown) => new Response(JSON.stringify(cuerpo), { status: 200 })
    if (url.includes('/impresiones')) {
      return responder({ impresiones: [
        { scryfall_id: '0b9605b7-5146-4bdc-890a-c23fa1bfebc2', set_code: 'plst', set_nombre: 'The List', numero: 'C14-290',
          acabados: ['nonfoil'], idioma: 'en', lanzada: '2024-12-02' },
        { scryfall_id: 'b379ba64-adf5-4a64-9f28-ace36f1b887b', set_code: 'fdc', set_nombre: 'Foundations Commander', numero: '300',
          acabados: ['nonfoil'], idioma: 'en', lanzada: '2024-11-15' },
      ] })
    }
    if (opciones?.method === 'POST' && url.includes('/entradas/')) return responder({ carta_nombre: 'Darksteel Citadel', copia_movida: null })
    if (opciones?.method === 'POST' && url.includes('/comandante')) {
      const pedido = JSON.parse(String(opciones.body))
      return responder({
        comandantes: pedido.comandantes, anteriores: [], guardado: pedido.guardar,
        avisos: [{ codigo: 'identidad', gravedad: 'aviso', mensaje: '1 carta queda fuera de la identidad del comandante (W): Damn.', cartas: ['Damn'] }],
      })
    }
    if (opciones?.method === 'POST') {
      const pedido = JSON.parse(String(opciones.body))
      return responder({
        armado: true, guardado: pedido.guardar, dueno: 'Pepe', lista: 'Priest of the Haunted Edge',
        cambios: { copias: 33, filas: 4, nuevas: 33, quitadas: 0 }, errores: [], sin_catalogo: 0,
        ya_no_le_faltan: ['Sol Ring', 'Damn'],
      })
    }
    if (url.includes('/api/personas')) return responder({ personas: [{ nombre: 'Pepe', correo: null }] })
    if (url.includes('/api/mazos/publicos')) return responder({ mazos: [RESUMEN] })
    if (url.includes('/api/mazos/7/analisis')) return responder(ANALISIS)
    if (url.includes('/api/mazos/7')) return responder(detalle)
    return responder({ mazos: [RESUMEN, VIEJO] })
  })
  vi.stubGlobal('fetch', fetchFalso)
  return fetchFalso
}

const enMazo = (): ReturnType<typeof renderizar> => renderizar(<Routes><Route path="/mazos/:id" element={<Mazo />} /></Routes>, '/mazos/7')

describe('Mazos', () => {
  afterEach(() => vi.unstubAllGlobals())
  it('un mazo sin comandante lo dice, y elegirlo pasa por la vista previa con sus avisos', async () => {
    // Como el de Matías (2026-12-07): pegado sin la línea «Commander».
    const fetchFalso = servidor({
      ...DETALLE, comandantes: [], posibles_comandantes: ['Ekthi, Contaminator Priest'],
      avisos_comandante: [{ codigo: 'sin_comandante', gravedad: 'error', mensaje: 'El mazo no tiene comandante.', cartas: [] }],
    })
    enMazo()
    expect(await screen.findByText('Este mazo no tiene comandante')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Elegir comandante' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Ekthi, Contaminator Priest' }))
    fireEvent.click(screen.getByRole('button', { name: 'Revisar' }))
    expect(await screen.findByText(/fuera de la identidad del comandante/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Cambiar igual' }))
    await vi.waitFor(() => expect(screen.queryByRole('button', { name: 'Cambiar igual' })).not.toBeInTheDocument())
    const posts = fetchFalso.mock.calls.filter(([u, o]) => o?.method === 'POST' && String(u).includes('/comandante'))
      .map(([, o]) => JSON.parse(String(o?.body)))
    expect(posts).toEqual([
      { comandantes: ['Ekthi, Contaminator Priest'], quitar_anteriores: false, guardar: false },
      { comandantes: ['Ekthi, Contaminator Priest'], quitar_anteriores: false, guardar: true, aceptar_avisos: true },
    ])
  })


  it('un mazo público de otro se ve sin poder cambiarlo y con lo que te falta a ti (Fase 4)', async () => {
    // Sin pesos (2026-12-08): el servidor no manda el costo ni los precios a quien mira.
    servidor({ ...DETALLE, propio: false, publico: true, dueno: 'Mari', fuente_url: null, costo: null,
               entradas: DETALLE.entradas.map((e) => ({ ...e, precio_clp: null, origen_precio: null, tienda: null })) })
    enMazo()
    expect(await screen.findByText('El mazo de Mari')).toBeInTheDocument()
    expect(screen.getByText('Te faltan')).toBeInTheDocument()
    expect(screen.getAllByText('te falta').length).toBeGreaterThan(0)
    expect(screen.getByRole('columnheader', { name: '¿La tienes?' })).toBeInTheDocument()
    for (const accion of ['Pausar búsqueda', 'Borrar mazo', 'Cambiar comandante', 'Compartir', 'ya la tengo']) {
      expect(screen.queryByRole('button', { name: accion })).not.toBeInTheDocument()
    }
    expect(screen.queryByRole('button', { name: /Corregir la impresión/ })).not.toBeInTheDocument()
    expect(screen.queryByText('fuente')).not.toBeInTheDocument()
    expect(screen.queryByText('Para completarlo')).not.toBeInTheDocument()
    expect(screen.queryByRole('columnheader', { name: 'Para completar' })).not.toBeInTheDocument()
    expect(screen.queryByText('Dónde comprarlo')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Copiar a mis mazos' })).toBeInTheDocument()
  })

  it('quien mira ofrece una carta que le falta al dueño y le sugiere un cambio', async () => {
    const fetchFalso = servidor({ ...DETALLE, propio: false, publico: true, dueno: 'Mari', fuente_url: null, costo: null,
                                  pide_ofertas: true, puedes_ofrecer: ['Damn'] })
    enMazo()
    expect(await screen.findByText('Ayúdale con su mazo')).toBeInTheDocument()
    fireEvent.change(screen.getByPlaceholderText('Te la presto el sábado'), { target: { value: 'te la presto' } })
    fireEvent.click(screen.getByRole('button', { name: 'Ofrecer' }))
    await vi.waitFor(() => expect(fetchFalso.mock.calls.some(([u, o]) => o?.method === 'POST' && String(u).includes('/propuestas'))).toBe(true))
    const [, opciones] = fetchFalso.mock.calls.find(([u, o]) => o?.method === 'POST' && String(u).includes('/propuestas'))!
    expect(JSON.parse(String(opciones?.body))).toEqual({ tipo: 'tengo', pon: 'Damn', nota: 'te la presto' })
    // Sugerir: sin nada elegido no se puede enviar.
    expect(screen.getByRole('button', { name: 'Enviar sugerencia' })).toBeDisabled()
  })

  it('el dueño ve lo que le proponen y aplica un cambio', async () => {
    const fetchFalso = servidor({ ...DETALLE, propuestas: [
      { id: 4, autor: 'Mari', tipo: 'cambio', saca: 'Damn', pon: 'Swords to Plowshares', nota: 'más barata',
        estado: 'pendiente', creada_utc: '2026-12-08T12:00:00Z', resuelta_utc: null },
      { id: 3, autor: 'Adriano', tipo: 'tengo', saca: null, pon: 'Sol Ring', nota: null,
        estado: 'aceptada', creada_utc: '2026-12-07T12:00:00Z', resuelta_utc: '2026-12-07T13:00:00Z' },
    ] })
    enMazo()
    expect(await screen.findByText('Lo que te proponen')).toBeInTheDocument()
    expect(screen.getByText('«más barata»')).toBeInTheDocument()
    expect(screen.getByText(/anótalo también en tu fuente/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Aplicar el cambio' }))
    await vi.waitFor(() => expect(fetchFalso.mock.calls.some(([u, o]) => o?.method === 'PUT' && String(u).includes('/propuestas/4'))).toBe(true))
    const [, opciones] = fetchFalso.mock.calls.find(([u, o]) => o?.method === 'PUT' && String(u).includes('/propuestas/4'))!
    expect(JSON.parse(String(opciones?.body))).toEqual({ estado: 'aceptada' })
  })

  it('compartir un mazo lo hace público y copia su enlace', async () => {
    const copiar = vi.fn(async () => undefined)
    vi.stubGlobal('navigator', { ...navigator, clipboard: { writeText: copiar } })
    const fetchFalso = servidor()
    enMazo()
    fireEvent.click(await screen.findByRole('button', { name: 'Compartir' }))
    await vi.waitFor(() => expect(copiar).toHaveBeenCalledWith(`${window.location.origin}/mazos/7`))
    const [url, opciones] = fetchFalso.mock.calls.find(([u, o]) => o?.method === 'PUT' && String(u).includes('/publico'))!
    expect(String(url)).toContain('/api/mazos/7/publico')
    expect(JSON.parse(String(opciones?.body))).toEqual({ publico: true })
  })

  it('«Públicos» muestra los mazos de los demás, y se buscan por comandante', async () => {
    servidor()
    renderizar(<Mazos />)
    fireEvent.click(await screen.findByRole('radio', { name: 'Públicos' }))
    expect(await screen.findAllByText('de Pepe')).toHaveLength(1)
    // Sin sesión de amigo es el administrador: lo que falta es del dueño, no «te faltan».
    expect(screen.getByText('35 cartas · faltan 2')).toBeInTheDocument()
    fireEvent.change(screen.getByRole('textbox', { name: 'Buscar entre los mazos públicos' }), { target: { value: 'ramirez' } })
    expect(screen.getByText('Priest of the Haunted Edge')).toBeInTheDocument()
    fireEvent.change(screen.getByRole('textbox', { name: 'Buscar entre los mazos públicos' }), { target: { value: 'atraxa' } })
    expect(screen.getByText('Ningún mazo público calza con «atraxa».')).toBeInTheDocument()
  })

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
    expect(screen.getByText('Mazo principal · 33')).toBeInTheDocument()
    expect(screen.getByText('también en 2 mazos')).toHaveAttribute('title', 'La misma copia está en: atraxa irl, jin irl')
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

  it('corrige la impresión de una carta del mazo', async () => {
    const fetchFalso = servidor()
    enMazo()
    fireEvent.click(await screen.findByRole('button', { name: 'Corregir la impresión de Darksteel Citadel' }))
    const impresion = await screen.findByLabelText('Impresión de Darksteel Citadel')
    await vi.waitFor(() => expect(impresion).toHaveValue('0b9605b7-5146-4bdc-890a-c23fa1bfebc2'))
    fireEvent.change(impresion, { target: { value: 'b379ba64-adf5-4a64-9f28-ace36f1b887b' } })
    fireEvent.click(screen.getByRole('button', { name: 'Guardar' }))

    await vi.waitFor(() => expect(screen.queryByLabelText('Impresión de Darksteel Citadel')).not.toBeInTheDocument())
    const [url, opciones] = fetchFalso.mock.calls.find(([u, o]) => o?.method === 'POST' && String(u).includes('/entradas/'))!
    expect(String(url)).toContain('/api/mazos/7/entradas/50')
    expect(JSON.parse(String(opciones?.body))).toEqual(
      { scryfall_id: 'b379ba64-adf5-4a64-9f28-ace36f1b887b', acabado: 'nonfoil', idioma: 'en', proxy: false })
  })

  it('marca «ya la tengo» una carta que falta, y pausa la búsqueda del mazo', async () => {
    const fetchFalso = servidor()
    enMazo()
    fireEvent.click((await screen.findAllByRole('button', { name: 'ya la tengo' }))[0])
    await vi.waitFor(() => expect(fetchFalso.mock.calls.some(([, o]) => o?.method === 'PUT')).toBe(true))
    const [url, opciones] = fetchFalso.mock.calls.find(([, o]) => o?.method === 'PUT')!
    expect(String(url)).toContain('/api/mazos/7/coleccion')
    expect(JSON.parse(String(opciones?.body))).toEqual({ carta: 'Sol Ring', la_tiene: true })

    fireEvent.click(screen.getByRole('button', { name: 'Pausar búsqueda' }))
    await vi.waitFor(() => expect(fetchFalso.mock.calls.some(([, o]) => o?.method === 'PATCH')).toBe(true))
    const [, pausa] = fetchFalso.mock.calls.find(([, o]) => o?.method === 'PATCH')!
    expect(JSON.parse(String(pausa?.body))).toEqual({ activo: false })
  })

  it('un mazo en pausa lo dice, y borrar pide confirmación', async () => {
    const fetchFalso = servidor({ ...DETALLE, activo: false })
    enMazo()
    expect(await screen.findByText('Este mazo está en pausa')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Reanudar búsqueda' })).toBeInTheDocument()
    vi.stubGlobal('confirm', vi.fn(() => false))
    fireEvent.click(screen.getByRole('button', { name: 'Borrar mazo' }))
    expect(fetchFalso.mock.calls.some(([, o]) => o?.method === 'DELETE')).toBe(false)
  })

  it('borrar, confirmado, manda el DELETE y vuelve a la lista', async () => {
    const fetchFalso = servidor()
    renderizar(<Routes>
      <Route path="/mazos" element={<p>la lista</p>} />
      <Route path="/mazos/:id" element={<Mazo />} />
    </Routes>, '/mazos/7')
    vi.stubGlobal('confirm', vi.fn(() => true))
    fireEvent.click(await screen.findByRole('button', { name: 'Borrar mazo' }))
    expect(await screen.findByText('la lista')).toBeInTheDocument()
    const [url] = fetchFalso.mock.calls.find(([, o]) => o?.method === 'DELETE')!
    expect(String(url)).toContain('/api/mazos/7')
  })

  it('«deshacer» quita la marca de una carta marcada a mano', async () => {
    const marcada = entrada({ carta_nombre: 'Damn', la_tiene: true, marcada: true })
    const fetchFalso = servidor({ ...DETALLE, entradas: [...DETALLE.entradas, marcada] })
    enMazo()
    fireEvent.click(await screen.findByRole('button', { name: 'deshacer' }))
    await vi.waitFor(() => expect(fetchFalso.mock.calls.some(([, o]) => o?.method === 'PUT')).toBe(true))
    const [, opciones] = fetchFalso.mock.calls.find(([, o]) => o?.method === 'PUT')!
    expect(JSON.parse(String(opciones?.body))).toEqual({ carta: 'Damn', la_tiene: false })
  })

  it('el bracket muestra cada fuente con sus razones, aunque no coincidan', async () => {
    servidor()
    enMazo()
    expect(await screen.findByRole('tab', { name: /3 Upgraded/ })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('tab', { name: /Estimado propio/ }))
    expect(screen.getByText(/en el 3% de las partidas simuladas/)).toBeInTheDocument()
    expect(screen.getByText('Spicy')).toBeInTheDocument()
    expect(screen.getByText('declarado 3')).toBeInTheDocument()
    // Cada fuente muestra su detalle al elegir su ficha, de a una.
    expect(screen.queryByText('Add tutors:')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('tab', { name: /Commander Salt/ }))
    expect(screen.getByText(/3,44 en su escala continua\) · poder 6,2 de 10 · Control \/ Combo/)).toBeInTheDocument()
    expect(screen.getByText('Add tutors:')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('tab', { name: /Moxfield/ }))
    expect(screen.getByText(/el dueño lo declaró 3/)).toBeInTheDocument()
    // La escala pone cada fuente en su lugar, Commander Salt en su valor continuo.
    expect(screen.getByRole('img', { name: 'Propio 3, Salt 3,44, Moxfield 3' })).toBeInTheDocument()
    // Los roles contra los Atraxa de su bracket, y los combos con qué tan seguido se arman.
    expect(screen.getByText(/2.535 mazos de Atraxa/)).toBeInTheDocument()
    expect(screen.getByText('alto')).toBeInTheDocument()
    expect(screen.getByText(/al turno 6 en el 3%/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Ramp' }))
    expect(screen.getByText('Arcane Signet, Sol Ring')).toBeInTheDocument()
  })

  it('la curva se separa por color, tipo o permanentes y muestra las cartas de cada segmento', async () => {
    servidor()
    enMazo()
    await screen.findByRole('tab', { name: /3 Upgraded/ })
    // Por color: Sol Ring e Isochron son incoloros, Kitchen Finks y Atraxa multicolores.
    // Fase 3: las cartas de la barra salen en un globo, con su imagen.
    fireEvent.mouseEnter(screen.getByRole('button', { name: '2 · Incoloro: 1' }))
    expect(within(screen.getByRole('dialog', { name: '2 de maná · Incoloro: 1' })).getByRole('img', { name: 'Isochron Scepter' })).toBeInTheDocument()
    fireEvent.mouseEnter(screen.getByRole('button', { name: '4 · Multicolor: 1' }))
    const globo = screen.getByRole('dialog', { name: '4 de maná · Multicolor: 1' })
    expect(within(globo).getByRole('img', { name: "Atraxa, Praetors' Voice" })).toBeInTheDocument()
    expect(globo).toHaveTextContent('comandante')
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('radio', { name: 'Permanentes' }))
    expect(screen.getByRole('button', { name: '2 · No permanentes: 1' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('radio', { name: 'Tipo' }))
    expect(screen.getByRole('button', { name: '3 · Criatura: 1' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Ver tabla' }))
    expect(screen.getByRole('columnheader', { name: 'Artefacto' })).toBeInTheDocument()
  })

  it('la imagen del comandante pide su impresión exacta', async () => {
    servidor()
    renderizar(<Mazos />)
    await screen.findByText('Priest of the Haunted Edge')
    const imagen = document.querySelector('img[src*="Ghost"]')!
    expect(imagen.getAttribute('src')).toContain('id=0f5a1a4b-7d2e-4c9c-9b5e-3f1c2d4e5a6b')
    expect(imagen.getAttribute('src')).toContain('numero=71')
  })
})
