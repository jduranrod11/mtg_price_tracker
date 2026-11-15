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
  cantidad: 1, proxy: false, precio_usd: 3.99, origen_precio: 'impresion' as const, valor_clp: 3791,
}

function resultado(guardado: boolean): ResultadoImportacion {
  return {
    guardado, catalogo: true, dueno: 'Pepe', lista: 'Todo',
    cambios: { copias: 15, filas: 9, nuevas: 15, quitadas: 0 }, errores: [], sin_catalogo: 0,
    ya_no_le_faltan: ['Damn'], le_vuelven_a_faltar: [], dejan_de_buscarse: [], vuelven_a_buscarse: [],
    siguen_buscandose: ['Damn'],
  }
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
  vi.stubGlobal('fetch', fetchFalso)
  return fetchFalso
}

describe('Colección', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('parte vacía para Pepe y muestra lo de Mari al cambiar de dueño', async () => {
    servidor()
    renderizar(<Coleccion />)
    expect(await screen.findByText('La colección de Pepe está vacía')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('radio', { name: 'Mari' }))
    expect(await screen.findByText('Damn')).toBeInTheDocument()
    expect(screen.getByText('Etched')).toBeInTheDocument()
    expect(screen.getAllByText('$3.791').length).toBeGreaterThan(0)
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
})
