// Service worker de la foto del móvil: red primero, y si no hay red (o la sesión
// de Cloudflare Access venció y el pedido rebota), la última copia guardada.
// Así la app abre en una tienda sin señal mostrando la foto de la última vez,
// con un aviso de que es la guardada.
//
// Solo se cachea lo del mismo origen: las imágenes de Scryfall las guarda el
// navegador por su cuenta.

const CACHE = 'mtg-movil-v1'
const DATOS = 'datos.json'

self.addEventListener('install', () => self.skipWaiting())

self.addEventListener('activate', (evento) => {
  evento.waitUntil((async () => {
    for (const nombre of await caches.keys()) {
      if (nombre !== CACHE) await caches.delete(nombre)
    }
    await self.clients.claim()
  })())
})

self.addEventListener('fetch', (evento) => {
  const pedido = evento.request
  if (pedido.method !== 'GET' || new URL(pedido.url).origin !== self.location.origin) return
  evento.respondWith(redPrimero(pedido))
})

async function redPrimero(pedido) {
  const cache = await caches.open(CACHE)
  const navegacion = pedido.mode === 'navigate'
  try {
    const respuesta = await fetch(pedido)
    // Una navegación que rebota al login de Access llega como redirección opaca:
    // se entrega tal cual para que el navegador muestre el login, sin guardarla.
    if (respuesta.ok && respuesta.type === 'basic') {
      await cache.put(navegacion ? './' : pedido, respuesta.clone())
    }
    return respuesta
  } catch {
    const guardada = await cache.match(navegacion ? './' : pedido, { ignoreSearch: true })
    if (!guardada) return Response.error()
    if (!new URL(pedido.url).pathname.endsWith(DATOS)) return guardada
    // La app lo lee para avisar que no son los datos recién bajados.
    return new Response(await guardada.blob(), {
      status: 200,
      headers: { 'Content-Type': 'application/json', 'X-Foto-Guardada': '1' },
    })
  }
}
