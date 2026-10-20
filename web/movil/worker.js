// El Worker que sirve la foto del móvil: pide la contraseña (HTTP Basic Auth)
// antes de entregar cualquier archivo, incluido `datos.json`.
//
// Es la alternativa a Cloudflare Access, que pide registrar una tarjeta aunque
// el plan sea gratis (2026-10-19). La contraseña es el secret `CLAVE` del
// Worker (la sube `src/movil.py` desde `cloudflare.env`) y nunca está en el
// código. El usuario del cuadro de login da igual: solo se mira la contraseña.
//
// Corre ANTES que los archivos estáticos (`run_worker_first`): si no, los
// archivos se servirían directo y esto no protegería nada.

const REINO = 'MTG Price Tracker'

/** SHA-256 de un texto, para comparar sin depender del largo de cada uno. */
async function resumen(texto) {
  return new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(texto)))
}

/** Compara en tiempo constante: el tiempo de respuesta no dice cuántos caracteres acertaste. */
async function iguales(a, b) {
  const [x, y] = await Promise.all([resumen(a), resumen(b)])
  let diferencia = 0
  for (let i = 0; i < x.length; i++) diferencia |= x[i] ^ y[i]
  return diferencia === 0
}

/** La contraseña de la cabecera `Authorization: Basic ...`, o null. */
export function claveDe(peticion) {
  const cabecera = peticion.headers.get('Authorization') ?? ''
  const [esquema, codificado] = cabecera.split(' ')
  if (esquema !== 'Basic' || !codificado) return null
  try {
    const bytes = Uint8Array.from(atob(codificado), (c) => c.charCodeAt(0))
    const credenciales = new TextDecoder().decode(bytes)
    const separador = credenciales.indexOf(':')
    return separador === -1 ? null : credenciales.slice(separador + 1)
  } catch {
    return null
  }
}

function pedirClave() {
  return new Response('Hace falta la contraseña.', {
    status: 401,
    headers: {
      'WWW-Authenticate': `Basic realm="${REINO}", charset="UTF-8"`,
      'Cache-Control': 'no-store',
    },
  })
}

export default {
  async fetch(peticion, env) {
    // Sin secret configurado no se sirve nada: mejor cerrado que abierto por olvido.
    if (!env.CLAVE) {
      return new Response('Falta configurar la contraseña del sitio (secret CLAVE).', {
        status: 503,
        headers: { 'Cache-Control': 'no-store' },
      })
    }
    const clave = claveDe(peticion)
    if (clave === null || !(await iguales(clave, env.CLAVE))) return pedirClave()

    const respuesta = await env.ASSETS.fetch(peticion)
    // Contenido de una sola persona: que ningún caché intermedio lo guarde.
    const protegida = new Response(respuesta.body, respuesta)
    protegida.headers.set('Cache-Control', 'private, no-cache')
    return protegida
  },
}
