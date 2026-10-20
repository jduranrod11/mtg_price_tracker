// Service worker de la foto del móvil: red primero, y si no hay red, la última
// copia guardada. Así la app abre en una tienda sin señal mostrando la foto de
// la última vez, con un aviso de que es la guardada.
//
// El sitio pide contraseña (HTTP Basic Auth, `movil/worker.js`). Con conexión,
// la navegación la resuelve el navegador y no este script: es el navegador el
// que muestra el cuadro de la contraseña ante un 401, y una respuesta que pasa
// por acá podría llegar como una página de error sin cuadro. Solo sin conexión
// se sirve la página guardada.
//
// Solo se cachea lo del mismo origen: las imágenes de Scryfall las guarda el
// navegador por su cuenta.

const CACHE = 'mtg-movil-v2'
const DATOS = 'datos.json'
const PAGINA = './'

async function guardarPagina() {
  try {
    await (await caches.open(CACHE)).add(PAGINA)
  } catch {
    // Sin red o sin contraseña todavía: se intenta de nuevo con la próxima foto.
  }
}

self.addEventListener('install', (evento) => {
  evento.waitUntil(guardarPagina().then(() => self.skipWaiting()))
})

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
  if (pedido.mode === 'navigate') {
    if (self.navigator.onLine) return
    evento.respondWith(caches.match(PAGINA).then((guardada) => guardada ?? Response.error()))
    return
  }
  evento.respondWith(redPrimero(pedido, evento))
})

async function redPrimero(pedido, evento) {
  const cache = await caches.open(CACHE)
  try {
    const respuesta = await fetch(pedido)
    if (respuesta.ok) {
      await cache.put(pedido, respuesta.clone())
      // Con cada foto nueva se refresca también la página guardada para abrir sin señal.
      if (new URL(pedido.url).pathname.endsWith(DATOS)) evento.waitUntil(guardarPagina())
    }
    return respuesta
  } catch {
    const guardada = await cache.match(pedido, { ignoreSearch: true })
    if (!guardada) return Response.error()
    if (!new URL(pedido.url).pathname.endsWith(DATOS)) return guardada
    // La app lo lee para avisar que no son los datos recién bajados.
    return new Response(await guardada.blob(), {
      status: 200,
      headers: { 'Content-Type': 'application/json', 'X-Foto-Guardada': '1' },
    })
  }
}
