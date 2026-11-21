import { fireEvent, screen, waitFor } from '@testing-library/react'

import type { Coleccion as DatosColeccion, ResultadoImportacion } from '../api/tipos'
import { renderizar } from '../pruebas/render'
import { Coleccion } from './Coleccion'

function datos(extra: Partial<DatosColeccion> = {}): DatosColeccion {
  return {
    duenos: ['Pepe', 'Mari'], dueno: 'Pepe', resumen: {}, tasa: 950, pricelist: '2026-11-15 07:06:07',
    valor_clp: 0, copias_sin_precio: 0, listas: [], copias: [], ...extra,
  }
}

const DAMN = {
  id: 1, dueno: 'Mari', origen: 'manabox', lista: 'Todo', scryfall_id: '23b95b26', carta_nombre: 'Damn',
  set_code: 'mh2', set_nombre: 'Modern Horizons 2', numero: '407', acabado: 'etched', idioma: 'en', estado: 'NM',
  cantidad: 1, proxy: false, precio_usd: 3.99, origen_precio: 'impresion' as const, valor_clp: 3791, mazos: [] as string[],
}

function resultado(guardado: boolean): ResultadoImportacion {
  return {
    guardado, catalogo: true, dueno: 'Pepe', lista: 'Todo',
    cambios: { copias: 15, filas: 9, nuevas: 15, quitadas: 0 }, errores: [], sin_catalogo: 0,
    ya_no_le_faltan: ['Damn'], le_vuelven_a_faltar: [], dejan_de_buscarse: [], vuelven_a_buscarse: [],
    siguen_buscandose: ['Damn'],
  }
}

/** Las personas (`/api/personas`, para «quién soy»): el resto lo contesta `fetch`. */
function conPersonas(fetch: (url: string, opciones?: RequestInit) => Promise<Response>) {
  return async (url: string, opciones?: RequestInit) => url.includes('/api/personas')
    ? new Response(JSON.stringify({ personas: [{ nombre: 'Pepe', correo: null }, { nombre: 'Mari', correo: null }] }), { status: 200 })
    : fetch(url, opciones)
}

function servidor() {
  const fetchFalso = vi.fn(async (url: string, opciones?: RequestInit) => {
    const responder = (cuerpo: unknown) => new Response(JSON.stringify(cuerpo), { status: 200 })
    if (opciones?.method === 'POST') return responder(resultado(JSON.parse(String(opciones.body)).guardar))
    if (url.includes('dueno=Mari')) {
      return responder(datos({
        dueno: 'Mari', resumen: { Mari: { copias: 1, cartas: 1, listas: 1 } }, valor_clp: 3791,
        listas: [{ origen: 'manabox', lista: 'Todo', copias: 1, importada: '2026-11-15T18:00:00+00:00' }], copias: [DAMN],
      }))
    }
    return responder(datos())
  })
  vi.stubGlobal('fetch', conPersonas(fetchFalso))
  return fetchFalso
}

describe('Colección', () => {
  afterEach(() => { vi.unstubAllGlobals(); localStorage.clear() })

  it('parte vacía para Pepe y muestra lo de Mari al cambiar de dueño', async () => {
    servidor()
    renderizar(<Coleccion />)
    expect(await screen.findByText('La colección de Pepe está vacía')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('radio', { name: 'Mari' }))
    // Primero la carpeta: la carta en su bolsillo, con su acabado y su valor debajo.
    expect(await screen.findByRole('img', { name: 'Damn' })).toBeInTheDocument()
    expect(screen.getByText('etched')).toBeInTheDocument()
    expect(screen.getByText('Página 1 de 1')).toBeInTheDocument()
    expect(screen.getByRole('region', { name: /Carpeta: cartas 1 a 1 de 1/ })).toBeInTheDocument()
    expect(screen.getAllByText('$3.791').length).toBeGreaterThan(0)

    // Y la tabla, que se recuerda para la próxima visita.
    fireEvent.click(screen.getByRole('radio', { name: 'Tabla' }))
    expect(screen.getByText('Damn')).toBeInTheDocument()
    expect(screen.getByText('Etched')).toBeInTheDocument()
    expect(localStorage.getItem('coleccion.vista')).toBe('tabla')
  })

  it('importa en dos pasos: la vista previa no guarda y después se guarda', async () => {
    const fetchFalso = servidor()
    renderizar(<Coleccion />)
    await screen.findByText('La colección de Pepe está vacía')

    const archivo = new File(['Name,Set code\nDamn,MH2\n'], 'Todo.csv', { type: 'text/csv' })
    fireEvent.change(screen.getByLabelText('Archivo CSV de ManaBox'), { target: { files: [archivo] } })
    await waitFor(() => expect(screen.getByLabelText('Nombre de la lista')).toHaveValue('Todo'))

    fireEvent.click(screen.getByRole('button', { name: 'Vista previa' }))
    expect(await screen.findByText('Vista previa: todavía no se guardó nada')).toBeInTheDocument()
    expect(screen.getByText(/porque otra persona las pide/)).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Guardar en la colección de Pepe' }))
    expect(await screen.findByText('Importada')).toBeInTheDocument()
    const posts = fetchFalso.mock.calls.filter(([, o]) => o?.method === 'POST').map(([, o]) => JSON.parse(String(o?.body)))
    expect(posts.map((p) => p.guardar)).toEqual([false, true])
    expect(posts[1]).toMatchObject({ dueno: 'Pepe', lista: 'Todo' })
  })

  it('cambiar la lista después de la vista previa la descarta: no se guarda con otro nombre', async () => {
    const fetchFalso = servidor()
    renderizar(<Coleccion />)
    await screen.findByText('La colección de Pepe está vacía')
    const archivo = new File(['Name,Set code\nDamn,MH2\n'], 'Todo.csv', { type: 'text/csv' })
    fireEvent.change(screen.getByLabelText('Archivo CSV de ManaBox'), { target: { files: [archivo] } })
    await waitFor(() => expect(screen.getByLabelText('Nombre de la lista')).toHaveValue('Todo'))
    fireEvent.click(screen.getByRole('button', { name: 'Vista previa' }))
    await screen.findByText('Vista previa: todavía no se guardó nada')

    fireEvent.change(screen.getByLabelText('Nombre de la lista'), { target: { value: 'Todo 2' } })

    expect(screen.queryByText('Vista previa: todavía no se guardó nada')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Guardar en la colección de Pepe' })).not.toBeInTheDocument()
    const guardados = fetchFalso.mock.calls.filter(([, o]) => o?.method === 'POST' && JSON.parse(String(o?.body)).guardar)
    expect(guardados).toEqual([])
  })

  it('agrega una carta suelta eligiendo la impresión y un acabado que exista', async () => {
    // Dos impresiones reales de Damn en el catálogo de Scryfall: la de DSC existe solo en foil.
    const impresiones = [
      { scryfall_id: '2624fbf2-3a81-40f7-b3a0-9483cd4bf782', set_code: 'dsc', set_nombre: 'Duskmourn: House of Horror Commander',
        numero: '369', acabados: ['foil'], idioma: 'en', lanzada: '2024-09-27' },
      { scryfall_id: '23b95b26-0bbf-4fa1-80c1-f621f1a1b947', set_code: 'mh2', set_nombre: 'Modern Horizons 2', numero: '396',
        acabados: ['nonfoil', 'foil', 'etched'], idioma: 'en', lanzada: '2021-06-18' },
    ]
    const fetchFalso = vi.fn(async (url: string, opciones?: RequestInit) => {
      const responder = (cuerpo: unknown) => new Response(JSON.stringify(cuerpo), { status: 200 })
      if (opciones?.method === 'POST') return responder({ carta: 'Damn', lista: 'Sueltas', cantidad: 2 })
      if (url.includes('/buscar')) return responder({ cartas: ['Damn', 'Damnation'] })
      if (url.includes('/impresiones')) return responder({ impresiones })
      return responder(datos())
    })
    vi.stubGlobal('fetch', conPersonas(fetchFalso))
    renderizar(<Coleccion />)
    await screen.findByText('La colección de Pepe está vacía')

    fireEvent.change(screen.getByLabelText('Nombre de la carta a agregar'), { target: { value: 'dam' } })
    fireEvent.click(await screen.findByRole('button', { name: 'Damn' }))
    await waitFor(() => expect(screen.getByLabelText('Impresión')).toHaveValue(impresiones[0].scryfall_id))
    // La de DSC no existe en normal: el acabado parte en el primero que sí tiene.
    expect(screen.getByLabelText('Acabado')).toHaveValue('foil')
    fireEvent.change(screen.getByLabelText('Impresión'), { target: { value: impresiones[1].scryfall_id } })
    fireEvent.change(screen.getByLabelText('Acabado'), { target: { value: 'etched' } })
    fireEvent.change(screen.getByLabelText('Idioma'), { target: { value: 'es' } })
    fireEvent.change(screen.getByLabelText('Cantidad'), { target: { value: '2' } })
    fireEvent.click(screen.getByRole('button', { name: 'Agregar a la colección de Pepe' }))

    expect(await screen.findByText('Damn: 2 en la lista «Sueltas» de Pepe.')).toBeInTheDocument()
    const [post] = fetchFalso.mock.calls.filter(([, o]) => o?.method === 'POST').map(([, o]) => JSON.parse(String(o?.body)))
    expect(post).toEqual({ dueno: 'Pepe', scryfall_id: impresiones[1].scryfall_id, acabado: 'etched', idioma: 'es', estado: 'NM', cantidad: 2 })
  })

  it('la carpeta marca el valor de otra impresión y la copia que se mueve entre mazos', async () => {
    const tomb = { ...DAMN, id: 9, dueno: 'Pepe', origen: 'mazo', lista: '', carta_nombre: 'Ancient Tomb', set_code: 'uma',
                   set_nombre: 'Ultimate Masters', numero: '236', acabado: 'nonfoil', origen_precio: 'nombre' as const,
                   valor_clp: 111992, mazos: ['jin irl', "k'rrik irl", 'zhulodok irl'] }
    vi.stubGlobal('fetch', conPersonas(vi.fn(async () => new Response(JSON.stringify(datos({ copias: [tomb] })), { status: 200 }))))
    renderizar(<Coleccion />)
    const valor = await screen.findByText('≈ $111.992')
    expect(valor).toHaveAttribute('title', expect.stringContaining('más barata con ese nombre'))
    expect(screen.getByText('3 mazos')).toHaveAttribute('title', "Se mueve entre jin irl, k'rrik irl, zhulodok irl")
  })

  it('una copia que se mueve entre mazos armados aparece una vez, con sus mazos', async () => {
    // Ancient Tomb UMA #236 en tres de los mazos reales del usuario: es la misma carta.
    const tomb = { ...DAMN, id: 9, dueno: 'Pepe', origen: 'mazo', lista: '', carta_nombre: 'Ancient Tomb', set_code: 'uma',
                   set_nombre: 'Ultimate Masters', numero: '236', acabado: 'nonfoil', mazos: ['jin irl', "k'rrik irl", 'zhulodok irl'] }
    vi.stubGlobal('fetch', conPersonas(vi.fn(async () => new Response(JSON.stringify(datos({ copias: [tomb] })), { status: 200 }))))
    renderizar(<Coleccion />)
    fireEvent.click(await screen.findByRole('radio', { name: 'Tabla' }))
    const donde = await screen.findByText('se mueve entre 3 mazos')
    expect(donde).toHaveAttribute('title', "jin irl, k'rrik irl, zhulodok irl")
    expect(screen.getAllByText('Ancient Tomb')).toHaveLength(1)
  })
})
