// WhatsApp: lo que se vende en los grupos de compra y venta, al lado de las
// tiendas pero sin competir con ellas en el carrito. Las cartas salen de las
// listas de ManaBox y Moxfield que publican los vendedores, con el precio que
// dice el mensaje ("CK750" = $750 por dólar de Card Kingdom).

import { Info, Layers, MessageCircle, Package } from 'lucide-react'

import { useWhatsapp } from '../api/consultas'
import type { GrupoWhatsapp } from '../api/tipos'
import { AvisoExportar, CartasWhatsapp, MazosWhatsapp } from '../componentes/Whatsapp'
import { Aviso, Cargando, Tarjeta } from '../componentes/ui/base'
import { entero, fechaHora, hace } from '../lib/formato'
import { Kpi } from './Comprar'

function Grupos({ grupos }: { grupos: GrupoWhatsapp[] }) {
  return (
    <div className="flex flex-wrap gap-x-5 gap-y-1 text-sm text-suave">
      {grupos.map((g) => (
        <span key={g.grupo} title={`Exportar antes del ${fechaHora(g.vence)} para no perder mensajes`}>
          <MessageCircle className={`mr-1 inline size-3.5 ${g.exportar ? 'text-medio' : 'text-bueno'}`} />
          {g.grupo}: importado {hace(g.importado)}
        </span>
      ))}
    </div>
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
        <li>Guarda el archivo en el teléfono (o en Drive).</li>
        <li>
          En el chat del bot de Telegram, usa 📎 → <strong>Archivo</strong> y elígelo. Si Telegram ofrece
          «Importar chat», no lo uses: copia los mensajes a otro chat y al bot no le llega nada.
        </li>
        <li>El bot responde con tus cartas en venta; aquí se ven todas.</li>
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
  const { data, isLoading, error } = useWhatsapp()

  if (isLoading) return <Cargando texto="Cargando las listas de WhatsApp…" />
  if (error) return <Aviso tono="malo" titulo="No se pudieron cargar las ofertas de WhatsApp">{error.message}</Aviso>
  if (!data) return null

  const sinGrupos = data.grupos.length === 0
  const masBaratas = data.cartas.filter((c) => (c.ahorro ?? 0) > 0 || (!c.tienda && c.mejor.precio !== null)).length

  return (
    <div className="space-y-5">
      <AvisoExportar grupos={data.grupos} diasMensajes={data.dias_mensajes} />

      {sinGrupos ? (
        <Aviso tono="info" icono={<MessageCircle className="size-5" />} titulo="Todavía no hay chats importados">
          Exporta un grupo de compra y venta y mándaselo al bot de Telegram como archivo.
        </Aviso>
      ) : (
        <Grupos grupos={data.grupos} />
      )}

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Kpi etiqueta="Tu wishlist en venta" valor={String(data.cartas.length)} detalle="cartas en listas vigentes" />
        <Kpi etiqueta="Más baratas que las tiendas" valor={String(masBaratas)} tono="bueno" detalle="contra la mejor tienda, con entrega" />
        <Kpi
          etiqueta="Listas en venta" valor={String(data.listas.en_venta)}
          detalle={`${entero(data.listas.cartas)} cartas sueltas · ${data.listas.mazos} mazos`}
        />
        <Kpi etiqueta="Vigencia" valor={`${data.dias_vigencia} días`} detalle="una lista no republicada se descarta" />
      </div>

      <div className="grid items-start gap-5 xl:grid-cols-[1fr_420px]">
        <Tarjeta className="min-w-0">
          <header className="flex items-center justify-between gap-2 border-b border-borde px-4 py-3">
            <h2 className="flex items-center gap-2 font-semibold"><Layers className="size-4" /> Tu wishlist en venta</h2>
            <span className="text-xs text-tenue">precio = factor × Card Kingdom de esa impresión</span>
          </header>
          <CartasWhatsapp cartas={data.cartas} />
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
