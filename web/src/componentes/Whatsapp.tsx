// Las ofertas de los grupos de WhatsApp: tus cartas en venta, los mazos que se
// venden completos y el recordatorio de exportar los chats. Es una vista aparte
// del carrito (no compite en el ranking) y la comparten la app del PC y la del
// móvil; en el móvil no vienen ni quién publicó ni su contacto.

import clsx from 'clsx'
import { ChevronDown, ExternalLink, Info, MessageCircle } from 'lucide-react'
import { useState } from 'react'

import { urlImagen } from '../api/cliente'
import type { CartaWhatsapp, GrupoWhatsapp, MazoWhatsapp, OfertaWhatsapp } from '../api/tipos'
import { clp, hace, tiendaCorta, usd } from '../lib/formato'
import { Aviso, Insignia } from './ui/base'

/** "CK750 · MM2 #151 · Foil · x2": cómo se vende y qué impresión es. */
function detalleOferta(o: OfertaWhatsapp): string {
  const partes = [o.factor ? `CK${Math.round(o.factor)}` : 'precio a consultar']
  if (o.set_code) partes.push(`${o.set_code.toUpperCase()}${o.numero ? ` #${o.numero}` : ''}`)
  if (o.foil) partes.push('Foil')
  if (o.cantidad > 1) partes.push(`x${o.cantidad}`)
  return partes.join(' · ')
}

function Ahorro({ carta }: { carta: CartaWhatsapp }) {
  if (carta.mejor.precio === null) return <Insignia>precio a consultar</Insignia>
  // Fuera de la wishlist no hay con qué comparar: el pipeline no busca esa carta en las tiendas.
  if (!carta.en_wishlist) return null
  if (!carta.tienda) return <Insignia tono="bueno">ninguna tienda la tiene</Insignia>
  if (carta.ahorro === null) return null
  return carta.ahorro > 0
    ? <Insignia tono="bueno" className="cifra">ahorras {clp(carta.ahorro)}</Insignia>
    : <Insignia tono="malo" className="cifra">{clp(-carta.ahorro)} más cara</Insignia>
}

function Acciones({ url, contacto }: { url: string; contacto?: string | null }) {
  return (
    <div className="flex shrink-0 items-center gap-1">
      <a
        href={url} target="_blank" rel="noreferrer" title="Ver la lista"
        className="inline-flex rounded-md p-1.5 text-suave hover:bg-acento-suave hover:text-acento"
      >
        <ExternalLink className="size-4" />
      </a>
      {contacto && (
        <a
          href={contacto} target="_blank" rel="noreferrer" title="Escribirle por WhatsApp"
          className="inline-flex rounded-md p-1.5 text-suave hover:bg-bueno-suave hover:text-bueno"
        >
          <MessageCircle className="size-4" />
        </a>
      )}
    </div>
  )
}

function LineaOferta({ o }: { o: OfertaWhatsapp }) {
  return (
    <li className="flex items-center gap-3 py-1.5 text-sm">
      <span className="cifra w-20 shrink-0 text-right font-medium">{clp(o.precio)}</span>
      <span className="min-w-0 flex-1 truncate text-xs text-suave">
        {detalleOferta(o)} · publicada {hace(o.publicada)}{o.autor ? ` · ${o.autor}` : ''}
      </span>
      <Acciones url={o.url} contacto={o.contacto} />
    </li>
  )
}

function FilaCarta({ carta, marcarWishlist }: { carta: CartaWhatsapp; marcarWishlist: boolean }) {
  const [abierta, setAbierta] = useState(false)
  const { mejor } = carta
  const otras = carta.ofertas.length - 1
  return (
    <li className="px-3 py-2.5">
      <div className="flex items-start gap-3">
        <img
          src={urlImagen(carta.carta, mejor.set_code, 'small')} alt="" loading="lazy"
          className="h-14 w-10 shrink-0 rounded-[3px] bg-superficie-2 object-cover object-top"
        />
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-baseline justify-between gap-x-3">
            <p className="flex min-w-0 items-center gap-1.5">
              <span className="truncate font-medium">{carta.carta}</span>
              {marcarWishlist && carta.en_wishlist && <Insignia tono="acento">en tu wishlist</Insignia>}
            </p>
            <p className="cifra text-base font-semibold">{clp(mejor.precio)}</p>
          </div>
          <p className="truncate text-xs text-suave">
            {detalleOferta(mejor)} · publicada {hace(mejor.publicada)}
          </p>
          <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-tenue">
            <Ahorro carta={carta} />
            {carta.tienda && (
              <span className="cifra">
                tienda {clp(carta.tienda.precio_total)} en {tiendaCorta(carta.tienda.tienda)}
              </span>
            )}
            {carta.mazo && <span className="truncate">{carta.mazo}</span>}
            {otras > 0 && (
              <button
                type="button" onClick={() => setAbierta(!abierta)} aria-expanded={abierta}
                className="inline-flex items-center gap-0.5 text-acento hover:underline"
              >
                {otras} oferta{otras > 1 ? 's' : ''} más
                <ChevronDown className={clsx('size-3 transition', abierta && 'rotate-180')} />
              </button>
            )}
          </div>
        </div>
        <Acciones url={mejor.url} contacto={mejor.contacto} />
      </div>
      {abierta && (
        <ul className="mt-2 ml-[52px] divide-y divide-borde/60 border-t border-borde/60">
          {carta.ofertas.slice(1).map((o) => <LineaOferta key={`${o.url}|${o.set_code}|${o.numero}|${o.foil}`} o={o} />)}
        </ul>
      )}
    </li>
  )
}

export function CartasWhatsapp({ cartas, marcarWishlist = false, vacio }: {
  cartas: CartaWhatsapp[]
  /** Con todas las cartas a la vista, marca las de la wishlist. */
  marcarWishlist?: boolean
  vacio?: string
}) {
  if (!cartas.length) {
    return (
      <p className="flex items-center justify-center gap-2 py-10 text-sm text-suave">
        <Info className="size-4" /> {vacio ?? 'Ninguna carta de tu wishlist está en las listas vigentes.'}
      </p>
    )
  }
  return (
    <ul className="divide-y divide-borde/70">
      {cartas.map((c) => <FilaCarta key={c.carta} carta={c} marcarWishlist={marcarWishlist} />)}
    </ul>
  )
}

export function MazosWhatsapp({ mazos }: { mazos: MazoWhatsapp[] }) {
  if (!mazos.length) {
    return <p className="py-8 text-center text-sm text-suave">Nadie está vendiendo mazos completos.</p>
  }
  return (
    <ul className="divide-y divide-borde/70">
      {mazos.map((m) => (
        <li key={m.url} className="flex items-start gap-3 px-3 py-2.5">
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-baseline justify-between gap-x-3">
              <p className="truncate font-medium" title={m.texto ?? undefined}>{m.nombre || 'Lista sin nombre'}</p>
              <p className="cifra text-base font-semibold">{clp(m.precio)}</p>
            </div>
            <p className="text-xs text-suave">
              {m.precio_lote !== null ? 'precio por el lote' : m.factor ? `CK${Math.round(m.factor)} sobre su valor` : 'precio a consultar'}
              {m.cartas > 0 && <> · {m.cartas} cartas · valor CK {usd(m.valor_ck_usd)}</>}
            </p>
            <p className="truncate text-xs text-tenue">
              publicado {hace(m.publicada)} · {m.grupo}{m.autor ? ` · ${m.autor}` : ''}
              {m.error && <span className="text-medio"> · no se pudo bajar la lista</span>}
            </p>
          </div>
          <Acciones url={m.url} contacto={m.contacto} />
        </li>
      ))}
    </ul>
  )
}

/** El recordatorio de exportar: los grupos borran los mensajes a los `diasMensajes` días. */
export function AvisoExportar({ grupos, diasMensajes = 7, compacto = false }: {
  grupos: GrupoWhatsapp[]; diasMensajes?: number; compacto?: boolean
}) {
  const pendientes = grupos.filter((g) => g.exportar)
  if (!pendientes.length) return null
  const perdiendo = pendientes.some((g) => g.perdiendo)
  return (
    <Aviso
      tono={perdiendo ? 'malo' : 'medio'}
      icono={<MessageCircle className="size-5" />}
      titulo={pendientes.length === 1 ? `Exporta el chat de «${pendientes[0].grupo}»` : 'Exporta los chats de WhatsApp'}
    >
      {pendientes.length > 1 && <>{pendientes.map((g) => `«${g.grupo}»`).join(', ')}. </>}
      Se importó {hace(pendientes[0].importado)} y los mensajes se borran a los {diasMensajes} días
      {perdiendo ? ': ya se están perdiendo ofertas.' : '.'}
      {!compacto && ' En el grupo: ⋮ → Más → Exportar chat → Sin archivos → Gmail, y déjalo como borrador: el bot lo toma solo.'}
    </Aviso>
  )
}
