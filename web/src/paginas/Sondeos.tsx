// Sondear un set entero: ¿ya hay copias de este set a la venta en Chile? Lanza
// `scripts/sondear_set.py` como subproceso, muestra su avance por fuente y lee lo
// que dejó en `reportes/`. No toca la wishlist ni la base.

import { Layers, Radar, StopCircle, TrendingDown, TrendingUp } from 'lucide-react'
import { useState, type FormEvent } from 'react'

import {
  useAvanceSondeo,
  useCancelarSondeo,
  useDetalleSondeo,
  useIniciarSondeo,
  useRecargarSondeos,
  useSetsSondeados,
} from '../api/consultas'
import type { AvanceSondeo, CartaSondeo, ComparacionSondeo, DetalleSondeo, OfertaSondeo } from '../api/tipos'
import { Aviso, Boton, Cargando, Insignia, Interruptor, Tarjeta } from '../componentes/ui/base'
import { clp, duracion, porcentaje, tiendaCorta, usd } from '../lib/formato'
import { CuadroDelSet } from '../componentes/CuadroDelSet'
import { Registro, TarjetaTienda } from './Actualizar'
import { Kpi } from './Comprar'

const MAXIMO_MOVIMIENTOS = 8

/** "2026-11-05_2000" → "05-11-2026 20:00". El nombre de la carpeta es la fecha del sondeo. */
export function fechaSondeo(nombre: string): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})_(\d{2})(\d{2})(_parcial)?$/.exec(nombre)
  if (!m) return nombre
  return `${m[3]}-${m[2]}-${m[1]} ${m[4]}:${m[5]}${m[6] ? ' (parcial)' : ''}`
}

function Enlace({ url, children }: { url: string | null; children: string }) {
  if (!url) return <>{children}</>
  return <a href={url} target="_blank" rel="noreferrer" className="text-acento hover:underline">{children}</a>
}

function Avance({ avance }: { avance: AvanceSondeo }) {
  const cancelar = useCancelarSondeo()
  return (
    <Tarjeta className="p-4">
      <div className="mb-3 flex flex-wrap items-center gap-x-5 gap-y-2 text-sm text-suave">
        <span className="font-medium text-texto">Sondeando {avance.set_code?.toUpperCase()}</span>
        <span>⏱ {duracion(avance.duracion_s)}</span>
        <span>{avance.resumen.terminadas}/{avance.resumen.total} fuentes listas</span>
        <Boton
          tamano="sm"
          variante="peligro"
          className="ml-auto"
          icono={<StopCircle className="size-4" />}
          cargando={cancelar.isPending}
          onClick={() => cancelar.mutate()}
        >
          Cancelar
        </Boton>
      </div>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
        {avance.tiendas.map((t) => <TarjetaTienda key={t.nombre} progreso={t} />)}
      </div>
      <Registro avance={avance} />
    </Tarjeta>
  )
}

function TablaOfertas({ ofertas }: { ofertas: OfertaSondeo[] }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[640px] text-sm">
        <thead className="text-left text-xs text-tenue">
          <tr className="border-b border-borde">
            <th className="py-2 pr-2 font-medium">Carta</th>
            <th className="py-2 pr-2 font-medium">Dónde</th>
            <th className="py-2 pr-2 font-medium">Publicación</th>
            <th className="py-2 pr-2 text-right font-medium">Precio</th>
          </tr>
        </thead>
        <tbody>
          {ofertas.map((o, i) => (
            <tr key={`${o.fuente}-${o.url ?? o.titulo}-${i}`} className="border-b border-borde/70 last:border-0">
              <td className="py-1.5 pr-2">{o.carta}</td>
              <td className="py-1.5 pr-2 text-suave">
                {tiendaCorta(o.fuente)}
                {o.en_sistema === false && <Insignia className="ml-2">externa</Insignia>}
              </td>
              <td className="py-1.5 pr-2 text-suave"><Enlace url={o.url}>{o.titulo}</Enlace></td>
              <td className="cifra py-1.5 pr-2 text-right">{o.precio === null ? 'ver enlace' : clp(o.precio)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function Cambios({ comparacion }: { comparacion: ComparacionSondeo }) {
  const movimientos = comparacion.referencias.slice(0, MAXIMO_MOVIMIENTOS)
  return (
    <Tarjeta className="p-4">
      <h3 className="font-medium">Desde el {fechaSondeo(comparacion.contra)}</h3>
      <p className="mt-1 text-sm text-suave">
        {comparacion.nuevas.length} ofertas del set nuevas · {comparacion.idas.length} ya no están
        {comparacion.mediana_pct !== null && (
          <> · referencia de tcgmatch: mediana {porcentaje(comparacion.mediana_pct / 100)}</>
        )}
      </p>
      {comparacion.nuevas.length > 0 && <div className="mt-3"><TablaOfertas ofertas={comparacion.nuevas} /></div>}
      {movimientos.length > 0 && (
        <ul className="mt-3 grid gap-x-6 gap-y-1 text-sm sm:grid-cols-2">
          {movimientos.map((m) => (
            <li key={m.numero} className="flex items-center gap-2">
              {m.cambio_pct < 0
                ? <TrendingDown className="size-4 shrink-0 text-bueno" />
                : <TrendingUp className="size-4 shrink-0 text-malo" />}
              <span className="truncate">{m.carta}</span>
              <span className="cifra ml-auto shrink-0 text-suave">
                {clp(m.antes)} → {clp(m.ahora)} ({porcentaje(m.cambio_pct / 100)})
              </span>
            </li>
          ))}
        </ul>
      )}
    </Tarjeta>
  )
}

function TablaReferencia({ cartas }: { cartas: CartaSondeo[] }) {
  const ordenadas = [...cartas].sort((a, b) => (b.referencia ?? 0) - (a.referencia ?? 0))
  return (
    <details className="rounded-xl border border-borde bg-superficie px-4 py-3 text-sm">
      <summary className="flex cursor-pointer items-center gap-2 font-medium">
        <Layers className="size-4 text-acento" /> Las {cartas.length} cartas, con su referencia
      </summary>
      <div className="mt-3 overflow-x-auto">
        <table className="w-full min-w-[640px]">
          <thead className="text-left text-xs text-tenue">
            <tr className="border-b border-borde">
              <th className="py-2 pr-2 font-medium">#</th>
              <th className="py-2 pr-2 font-medium">Carta</th>
              <th className="py-2 pr-2 text-right font-medium">Scryfall</th>
              <th className="py-2 pr-2 text-right font-medium">Foil</th>
              <th className="py-2 pr-2 text-right font-medium">tcgmatch</th>
              <th className="py-2 pr-2 text-right font-medium">Publicaciones</th>
              <th className="py-2 pr-2 text-right font-medium">Mejor oferta</th>
            </tr>
          </thead>
          <tbody>
            {ordenadas.map((c) => (
              <tr key={c.numero} className="border-b border-borde/70 last:border-0">
                <td className="cifra py-1.5 pr-2 text-tenue">{c.numero}</td>
                <td className="py-1.5 pr-2">
                  <Enlace url={c.url}>{c.carta}</Enlace>
                  {c.reimpresion && <Insignia className="ml-2">reimpresión</Insignia>}
                </td>
                <td className="cifra py-1.5 pr-2 text-right text-suave">{usd(c.usd)}</td>
                <td className="cifra py-1.5 pr-2 text-right text-suave">{usd(c.usd_foil)}</td>
                <td className="cifra py-1.5 pr-2 text-right">{clp(c.referencia)}</td>
                <td className="cifra py-1.5 pr-2 text-right text-suave">{c.publicaciones ?? '—'}</td>
                <td className="cifra py-1.5 pr-2 text-right">
                  {c.mejor_precio === null ? '—' : (
                    <Enlace url={c.mejor_url}>{`${clp(c.mejor_precio)} · ${tiendaCorta(c.mejor_fuente ?? '')}`}</Enlace>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  )
}

function Detalle({ detalle, alElegir }: { detalle: DetalleSondeo; alElegir: (sondeo: string) => void }) {
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <h2 className="text-lg font-semibold">{detalle.set_nombre ?? detalle.set_code.toUpperCase()}</h2>
        <label className="flex items-center gap-2 text-sm text-suave">
          Sondeo del
          <select
            value={detalle.sondeo}
            onChange={(e) => alElegir(e.target.value)}
            className="rounded-lg border border-borde bg-superficie px-2 py-1 text-sm"
          >
            {detalle.guardados.map((g) => <option key={g} value={g}>{fechaSondeo(g)}</option>)}
          </select>
        </label>
        {detalle.parcial && <Insignia tono="medio">acotado a algunas cartas</Insignia>}
      </div>

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Kpi
          etiqueta="Cartas con oferta del set"
          valor={`${detalle.cartas_con_oferta} de ${detalle.cartas}`}
          detalle={`${detalle.del_set.length} ofertas`}
          tono={detalle.cartas_con_oferta > 0 ? 'bueno' : undefined}
        />
        <Kpi etiqueta="Dudosas" valor={String(detalle.dudosas.length)} detalle="declaran el set, no el número" />
        <Kpi
          etiqueta="Fichas de tcgmatch con publicaciones"
          valor={`${detalle.fichas_con_publicaciones} de ${detalle.fichas}`}
        />
        <Kpi
          etiqueta="Referencia de tcgmatch"
          valor={detalle.comparacion?.mediana_pct != null ? porcentaje(detalle.comparacion.mediana_pct / 100) : '—'}
          detalle={detalle.comparacion ? 'mediana contra el sondeo anterior' : 'sin sondeo anterior'}
        />
      </div>

      <CuadroDelSet cartas={detalle.referencia} />

      {detalle.avisos.map((a) => <Aviso key={a} tono="medio" titulo={a} />)}
      {detalle.comparacion && <Cambios comparacion={detalle.comparacion} />}

      <Tarjeta className="p-4">
        <h3 className="mb-2 font-medium">Ofertas del set</h3>
        {detalle.del_set.length > 0
          ? <TablaOfertas ofertas={detalle.del_set} />
          : <p className="text-sm text-suave">Ninguna copia del set a la venta en este sondeo.</p>}
      </Tarjeta>

      {detalle.dudosas.length > 0 && (
        <Tarjeta className="p-4">
          <h3 className="font-medium">Dudosas</h3>
          <p className="mb-2 text-sm text-suave">Declaran el set pero no el número: hay que abrir el enlace para saber.</p>
          <TablaOfertas ofertas={detalle.dudosas} />
        </Tarjeta>
      )}

      <TablaReferencia cartas={detalle.referencia} />
      <p className="text-xs text-tenue">Archivos: <code>{detalle.carpeta}</code></p>
    </div>
  )
}

export function Sondeos() {
  const { data: avance } = useAvanceSondeo()
  const { data: guardados } = useSetsSondeados()
  const iniciar = useIniciarSondeo()
  const [codigo, setCodigo] = useState('')
  const [soloSistema, setSoloSistema] = useState(false)
  // Lo que eligió el usuario; sin elección, el último set lanzado o el último guardado.
  const [elegido, setElegido] = useState<{ set: string; sondeo: string | null } | null>(null)

  const corriendo = avance?.corriendo ?? false
  useRecargarSondeos(avance?.corriendo)

  const sets = guardados?.sets ?? []
  const lanzado = sets.find((s) => s.set_code === avance?.set_code)?.set_code
  const setVisible = elegido?.set ?? lanzado ?? sets.at(-1)?.set_code ?? null
  const { data: detalle, isLoading } = useDetalleSondeo(setVisible, elegido?.sondeo ?? null)

  const lanzar = (e: FormEvent) => {
    e.preventDefault()
    iniciar.mutate(
      { set_code: codigo.trim() || setVisible || '', solo_sistema: soloSistema },
      { onSuccess: () => setElegido(null) },
    )
  }

  return (
    <div className="space-y-4">
      <Tarjeta className="p-4">
        <form onSubmit={lanzar} className="flex flex-wrap items-center gap-3">
          <label className="flex items-center gap-2 text-sm text-suave">
            Código del set en Scryfall
            <input
              value={codigo}
              onChange={(e) => setCodigo(e.target.value)}
              placeholder={setVisible ?? 'mbc'}
              maxLength={6}
              className="w-24 rounded-lg border border-borde bg-superficie px-2 py-1.5 text-sm text-texto uppercase"
            />
          </label>
          <span className="flex items-center gap-2 text-sm text-suave">
            <Interruptor activo={soloSistema} alCambiar={setSoloSistema} etiqueta="Solo las tiendas del sistema" />
            Solo las tiendas del sistema
          </span>
          <Boton
            type="submit"
            variante="primario"
            icono={<Radar className="size-4" />}
            cargando={iniciar.isPending}
            disabled={corriendo || !(codigo.trim() || setVisible)}
          >
            Sondear
          </Boton>
          {sets.length > 1 && (
            <span className="ml-auto flex gap-1">
              {sets.map((s) => (
                <Boton key={s.set_code} tamano="sm" onClick={() => setElegido({ set: s.set_code, sondeo: null })}>
                  {s.set_code.toUpperCase()}
                </Boton>
              ))}
            </span>
          )}
        </form>
        <p className="mt-2 text-xs text-tenue">
          Busca el set entero en las tiendas del sistema, las tiendas externas, tcgmatch y las listas de WhatsApp, sin
          tocar la wishlist ni la base. Tarda unos 20 minutos con 80 cartas y puedes seguir usando la app.
        </p>
        {iniciar.error && <p className="mt-2 text-sm text-malo">{iniciar.error.message}</p>}
      </Tarjeta>

      {corriendo && avance && <Avance avance={avance} />}
      {!corriendo && avance?.hubo && !avance.exitosa && (
        <Aviso tono={avance.cancelada ? 'medio' : 'malo'} titulo={avance.cancelada ? 'Sondeo cancelado' : `El sondeo falló (código ${avance.codigo_salida})`}>
          <Registro avance={avance} />
        </Aviso>
      )}

      {setVisible === null && !corriendo && (
        <p className="text-sm text-suave">Todavía no hay sondeos guardados. Escribe un código para hacer el primero.</p>
      )}
      {isLoading && <Cargando />}
      {detalle && <Detalle detalle={detalle} alElegir={(sondeo) => setElegido({ set: detalle.set_code, sondeo })} />}
    </div>
  )
}
