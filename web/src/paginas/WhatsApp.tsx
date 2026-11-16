// WhatsApp: lo que se vende en los grupos de compra y venta, al lado de las
// tiendas pero sin competir con ellas en el carrito. Las cartas salen de las
// listas de ManaBox y Moxfield que publican los vendedores, con el precio que
// dice el mensaje ("CK750" = $750 por dólar de Card Kingdom).

import { Info, Layers, MessageCircle, Package, Search } from 'lucide-react'
import { useDeferredValue, useMemo, useState } from 'react'

import { useWhatsapp } from '../api/consultas'
import type { AlcanceWhatsapp, GrupoWhatsapp } from '../api/tipos'
import { AvisoExportar, CartasWhatsapp, MazosWhatsapp } from '../componentes/Whatsapp'
import { Aviso, Boton, Cargando, Segmentado, Tarjeta } from '../componentes/ui/base'
import { entero, fechaHora, hace } from '../lib/formato'
import { Kpi } from './Comprar'

// Con todas las cartas son miles: se dibujan de a tanto.
const POR_PAGINA = 50

// Clases completas: Tailwind no ve las que se arman con plantillas.
const COLOR_TONO = { bueno: 'text-bueno', medio: 'text-medio', malo: 'text-malo' } as const
const ROMANOS = ['I', 'II', 'III', 'IV', 'V', 'VI', 'VII', 'VIII', 'IX', 'X']

/**
 * Cada grupo como una **saga**: un capítulo por día desde la importación, hasta los días en que
 * WhatsApp borra los mensajes. Los capítulos ya pasados se marcan (en ámbar desde el aviso de
 * exportar y en rojo al llegar al último: ya se están perdiendo ofertas).
 */
function Saga({ grupo, capitulos, aviso }: { grupo: GrupoWhatsapp; capitulos: number; aviso: number }) {
  const tono = grupo.perdiendo ? 'malo' : grupo.exportar ? 'medio' : 'bueno'
  const dia = Math.max(0, Math.floor(grupo.dias))
  return (
    <li className="flex flex-wrap items-center gap-x-3 gap-y-1.5 text-sm"
        title={`Exportar antes del ${fechaHora(grupo.vence)} para no perder mensajes`}>
      <ol className="flex items-center gap-1"
          aria-label={dia > capitulos ? `Pasaron los ${capitulos} días: ya se borran mensajes` : `Día ${dia} de ${capitulos}`}>
        {ROMANOS.slice(0, capitulos).map((r, i) => (
          <li key={r} className={`capitulo-saga ${i < dia ? `pasado tono-${tono}` : ''} ${i + 1 === aviso ? 'aviso' : ''}`}>{r}</li>
        ))}
      </ol>
      <span className="text-suave">
        <MessageCircle className={`mr-1 inline size-3.5 ${COLOR_TONO[tono]}`} />
        <span className="text-texto">{grupo.grupo}</span>: importado {hace(grupo.importado)}
        {grupo.perdiendo ? ' · ya se borran mensajes' : grupo.exportar ? ' · conviene exportarlo' : ''}
      </span>
    </li>
  )
}

function Grupos({ grupos, capitulos, aviso }: { grupos: GrupoWhatsapp[]; capitulos: number; aviso: number }) {
  return (
    <ul className="space-y-2">
      {grupos.map((g) => <Saga key={g.grupo} grupo={g} capitulos={Math.min(capitulos, ROMANOS.length)} aviso={aviso} />)}
    </ul>
  )
}

function ComoImportar({ diasMensajes }: { diasMensajes: number }) {
  return (
    <details className="rounded-xl border border-borde bg-superficie px-4 py-3 text-sm">
      <summary className="flex cursor-pointer items-center gap-2 font-medium">
        <Info className="size-4 text-acento" /> Cómo importar un chat
      </summary>
      <ol className="mt-2 list-decimal space-y-1 pl-5 text-suave">
        <li>En WhatsApp, abre el grupo → ⋮ → Más → <strong>Exportar chat</strong> → <strong>Sin archivos</strong>.</li>
        <li>Elige <strong>Gmail</strong> y sal sin enviar: queda como borrador.</li>
        <li>
          En unos minutos el bot lo toma de tus borradores, lo importa, lo manda a la papelera y te avisa por
          Telegram con tus cartas en venta. El PC tiene que estar prendido; si no, lo toma al despertar.
        </li>
        <li>
          También puedes mandárselo al bot con 📎 → <strong>Archivo</strong> (si Telegram ofrece «Importar chat», no
          lo uses: copia los mensajes a otro chat y al bot no le llega nada).
        </li>
      </ol>
      <p className="mt-2 text-tenue">
        Los grupos borran los mensajes a los {diasMensajes} días: hay que exportar al menos una vez por semana.
        Desde la consola también se puede: <code>uv run scripts/importar_whatsapp.py</code> lee la carpeta{' '}
        <code>chats_whatsapp/</code>.
      </p>
    </details>
  )
}

export function WhatsApp() {
  const [alcance, setAlcance] = useState<AlcanceWhatsapp>('wishlist')
  const [busqueda, setBusqueda] = useState('')
  const [visibles, setVisibles] = useState(POR_PAGINA)
  const busquedaDiferida = useDeferredValue(busqueda)
  const { data, isLoading, isFetching, error } = useWhatsapp(alcance)

  const filtradas = useMemo(() => {
    const texto = busquedaDiferida.trim().toLowerCase()
    const cartas = data?.cartas ?? []
    return texto ? cartas.filter((c) => c.carta.toLowerCase().includes(texto)) : cartas
  }, [data, busquedaDiferida])

  if (isLoading) return <Cargando texto="Cargando las listas de WhatsApp…" />
  if (error) return <Aviso tono="malo" titulo="No se pudieron cargar las ofertas de WhatsApp">{error.message}</Aviso>
  if (!data) return null

  const sinGrupos = data.grupos.length === 0
  const masBaratas = data.cartas.filter((c) => c.en_wishlist && ((c.ahorro ?? 0) > 0 || (!c.tienda && c.mejor.precio !== null))).length
  const cambiarAlcance = (nuevo: AlcanceWhatsapp) => {
    setAlcance(nuevo)
    setVisibles(POR_PAGINA)
  }

  return (
    <div className="space-y-5">
      <AvisoExportar grupos={data.grupos} diasMensajes={data.dias_mensajes} />

      {sinGrupos ? (
        <Aviso tono="info" icono={<MessageCircle className="size-5" />} titulo="Todavía no hay chats importados">
          Exporta un grupo de compra y venta y mándaselo al bot de Telegram como archivo.
        </Aviso>
      ) : (
        <Grupos grupos={data.grupos} capitulos={data.dias_mensajes} aviso={data.dias_aviso} />
      )}

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Kpi etiqueta="Tu wishlist en venta" valor={String(data.listas.de_wishlist)} detalle={`de ${entero(data.listas.distintas)} cartas distintas en venta`} />
        <Kpi etiqueta="Más baratas que las tiendas" valor={String(masBaratas)} tono="bueno" detalle="contra la mejor tienda, con entrega" />
        <Kpi
          etiqueta="Listas en venta" valor={String(data.listas.en_venta)}
          detalle={`${entero(data.listas.cartas)} cartas sueltas · ${data.listas.mazos} mazos`}
        />
        <Kpi etiqueta="Vigencia" valor={`${data.dias_vigencia} días`} detalle="una lista no republicada se descarta" />
      </div>

      <div className="grid items-start gap-5 xl:grid-cols-[1fr_420px]">
        <Tarjeta className="min-w-0">
          <header className="space-y-3 border-b border-borde px-4 py-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="flex items-center gap-2 font-semibold">
                <Layers className="size-4" /> {alcance === 'wishlist' ? 'Tu wishlist en venta' : 'Todas las cartas en venta'}
              </h2>
              <Segmentado
                etiqueta="Qué cartas ver" valor={alcance} alCambiar={cambiarAlcance}
                opciones={[
                  { valor: 'wishlist', etiqueta: `Mi wishlist (${entero(data.listas.de_wishlist)})` },
                  { valor: 'todas', etiqueta: `Todas (${entero(data.listas.distintas)})` },
                ]}
              />
            </div>
            {alcance === 'todas' && (
              <div className="relative">
                <Search className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-tenue" />
                <input
                  value={busqueda} onChange={(e) => { setBusqueda(e.target.value); setVisibles(POR_PAGINA) }}
                  placeholder="Buscar carta…" aria-label="Buscar carta"
                  className="h-9 w-full rounded-lg border border-borde bg-superficie pr-3 pl-9 text-sm outline-none focus:border-acento"
                />
              </div>
            )}
            <p className="text-xs text-tenue">
              precio = factor × Card Kingdom de esa impresión
              {alcance === 'todas' && ' · las más caras primero · solo las de tu wishlist se comparan con las tiendas'}
            </p>
          </header>
          <div className={isFetching ? 'opacity-70 transition' : 'transition'}>
            <CartasWhatsapp
              cartas={alcance === 'todas' ? filtradas.slice(0, visibles) : data.cartas}
              marcarWishlist={alcance === 'todas'}
              vacio={alcance === 'todas' ? 'Ninguna carta en venta coincide con la búsqueda.' : undefined}
            />
          </div>
          {alcance === 'todas' && filtradas.length > visibles && (
            <div className="flex items-center justify-center gap-3 border-t border-borde px-4 py-3 text-sm text-suave">
              <span className="cifra">{entero(visibles)} de {entero(filtradas.length)}</span>
              <Boton tamano="sm" onClick={() => setVisibles(visibles + POR_PAGINA)}>Mostrar {POR_PAGINA} más</Boton>
            </div>
          )}
          <p className="border-t border-borde px-4 py-2.5 text-xs text-tenue">
            Las copias no declaran idioma ni estado: confírmalo con el vendedor. La comparación es contra el costo real
            de la mejor tienda (con comisión y entrega); en WhatsApp la entrega suele ser en el metro.
          </p>
        </Tarjeta>
        <Tarjeta className="min-w-0">
          <header className="flex items-center justify-between gap-2 border-b border-borde px-4 py-3">
            <h2 className="flex items-center gap-2 font-semibold"><Package className="size-4" /> Mazos y lotes completos</h2>
            <span className="text-xs text-tenue">se venden enteros</span>
          </header>
          <MazosWhatsapp mazos={data.mazos} />
        </Tarjeta>
      </div>

      {data.listas.sin_bajar > 0 && (
        <p className="text-sm text-tenue">
          {data.listas.sin_bajar} lista(s) no se pudieron bajar (privadas o borradas); se muestran las cartas de la última
          vez que respondieron.
        </p>
      )}

      <ComoImportar diasMensajes={data.dias_mensajes} />
    </div>
  )
}
