// @vitest-environment node
// El Worker que protege la foto (`movil/worker.js`): sin la contraseña no sale nada.

import worker, { claveDe } from '../../movil/worker.js'

const URL_SITIO = 'https://palta.mtg-price-tracker.workers.dev/datos.json'

/** `Authorization: Basic` con texto UTF-8, como lo manda el navegador. */
function basica(usuario: string, clave: string): string {
  const bytes = new TextEncoder().encode(`${usuario}:${clave}`)
  return `Basic ${btoa(String.fromCharCode(...bytes))}`
}

function entorno(clave?: string) {
  const ASSETS = { fetch: vi.fn(async () => new Response('{"version":1}', { headers: { 'Cache-Control': 'public, max-age=0' } })) }
  return { ASSETS, CLAVE: clave }
}

describe('worker de la foto', () => {
  it('sin la cabecera pide la contraseña y no toca los archivos', async () => {
    const env = entorno('palta-segura')
    const respuesta = await worker.fetch(new Request(URL_SITIO), env)

    expect(respuesta.status).toBe(401)
    expect(respuesta.headers.get('WWW-Authenticate')).toMatch(/^Basic realm=/)
    expect(env.ASSETS.fetch).not.toHaveBeenCalled()
  })

  it('con la contraseña equivocada tampoco', async () => {
    const env = entorno('palta-segura')
    const pedido = new Request(URL_SITIO, { headers: { Authorization: basica('yo', 'palta-segur') } })
    expect((await worker.fetch(pedido, env)).status).toBe(401)
    expect(env.ASSETS.fetch).not.toHaveBeenCalled()
  })

  it('con la contraseña entrega el archivo, sin que lo guarde un caché compartido', async () => {
    const env = entorno('palta-segura')
    const pedido = new Request(URL_SITIO, { headers: { Authorization: basica('cualquiera', 'palta-segura') } })
    const respuesta = await worker.fetch(pedido, env)

    expect(respuesta.status).toBe(200)
    expect(await respuesta.text()).toBe('{"version":1}')
    expect(respuesta.headers.get('Cache-Control')).toBe('private, no-cache')
  })

  it('sin secret configurado no sirve nada, ni siquiera con una contraseña vacía', async () => {
    const env = entorno(undefined)
    const pedido = new Request(URL_SITIO, { headers: { Authorization: basica('yo', '') } })
    expect((await worker.fetch(pedido, env)).status).toBe(503)
    expect(env.ASSETS.fetch).not.toHaveBeenCalled()
  })

  it('lee contraseñas con dos puntos y acentos', () => {
    const pedido = new Request(URL_SITIO, { headers: { Authorization: basica('yo', 'ñandú:dos:puntos') } })
    expect(claveDe(pedido)).toBe('ñandú:dos:puntos')
  })

  it('una cabecera que no es Basic o está mal formada no es una contraseña', () => {
    expect(claveDe(new Request(URL_SITIO, { headers: { Authorization: 'Bearer abc' } }))).toBeNull()
    expect(claveDe(new Request(URL_SITIO, { headers: { Authorization: 'Basic %%%' } }))).toBeNull()
    expect(claveDe(new Request(URL_SITIO, { headers: { Authorization: `Basic ${btoa('sin-separador')}` } }))).toBeNull()
  })
})
