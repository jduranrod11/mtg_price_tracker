// ¿Cuánto sale esta carta hoy? En todas las tiendas, sin agregarla a la
// wishlist ni escribir precios en la base. Acepta el nombre de Oracle
// (cualquier impresión) o el alternativo de una impresión ("Dwight Schrute,
// Hay King" es la Secret Lair #2165 de Heliod, Sun-Crowned).

import clsx from 'clsx'
import { AlertTriangle, ExternalLink, Loader2, RefreshCw, Search } from 'lucide-react'
import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useMemo, useState, type FormEvent, type ReactNode } from 'react'
import { useSearchParams } from 'react-router-dom'

import { urlImagen } from '../api/cliente'
import { useBusqueda, useIniciarBusqueda, useTiendas, useVeredicto } from '../api/consultas'
import { useEsAdmin } from '../lib/sesion'
import type { Busqueda, OfertaBuscada, Situacion } from '../api/tipos'
import { Anteriores, ComparacionBusquedas, Historial, fechaHoraBusqueda } from '../componentes/HistorialBusquedas'
import { BuscadorDeCarta } from '../componentes/BuscadorDeCarta'
import { ETIQUETA_FAMILIA, SelectorVersion } from '../componentes/SelectorVersion'
import { CartaQueSeDaVuelta, Dorso } from '../componentes/Dorso'
import { Impresion, TONO_EVALUACION } from '../componentes/TablaCarrito'
import { Aviso, Boton, Insignia, Tarjeta } from '../componentes/ui/base'
import { SeleccionMultiple } from '../componentes/ui/desplegable'
import { clp, entero, fechaCorta, hace, tiendaCorta, usd } from '../lib/formato'
import { useParametros } from '../lib/parametros'

const SITUACION: Record<Situacion, { texto: string; tono: 'bueno' | 'medio' | 'malo' | 'neutro' }> = {
  compite: { texto: 'compite', tono: 'bueno' },
  confirmada: { texto: 'es esta (según tú)', tono: 'bueno' },
  sin_confirmar: { texto: 'sin confirmar: abre el enlace', tono: 'medio' },
  no_es_segun_tu: { texto: 'otra impresión (según tú)', tono: 'malo' },
  otra_impresion: { texto: 'otra impresión', tono: 'malo' },
  sin_edicion: { texto: 'impresión sin declarar', tono: 'medio' },
  rechazada: { texto: 'rechazada por ti', tono: 'malo' },
  descartada: { texto: 'descartada', tono: 'neutro' },
}

const OTRAS: Situacion[] = ['no_es_segun_tu', 'otra_impresion', 'rechazada', 'descartada']

/** La impresión que se está mirando, siempre por `/api/imagen` (Reglas #5): antes la impresión
 *  exacta iba directo a api.scryfall.com desde el navegador. Con una familia elegida, su impresión
 *  más reciente; con «todas», la más reciente que no es Universes Beyond (un amigo buscó una carta
 *  y le salió la de UB, 2026-12-07). */
export function imagenDe(busqueda: Busqueda): string {
  const { carta } = busqueda
  const versiones = busqueda.versiones ?? []
  const i = carta.impresion
    ?? (carta.grupo ? versiones.find((v) => v.ub === (carta.grupo === 'ub')) : undefined)
    ?? (versiones.some((v) => v.ub) ? versiones.find((v) => !v.ub) : undefined)
  return i
    ? urlImagen(carta.nombre, i.set_code, 'normal', { id: null, numero: i.numero, idioma: null })
    : urlImagen(carta.nombre)
}

function SelectorVeredicto({ oferta, idBusqueda, version }: { oferta: OfertaBuscada; idBusqueda: string; version?: string }) {
  const veredicto = useVeredicto(idBusqueda)
  const valor = oferta.veredicto === true ? 'si' : oferta.veredicto === false ? 'no' : 'auto'
  return (
    <select
      value={valor}
      disabled={veredicto.isPending}
      onChange={(e) =>
        veredicto.mutate({
          tienda: oferta.tienda, clave: oferta.clave, titulo: oferta.titulo,
          es_la_impresion: e.target.value === 'si' ? true : e.target.value === 'no' ? false : null,
          version,
        })
      }
      title="Abre el enlace y dilo: manda sobre la clasificación automática y se recuerda para las próximas búsquedas."
      aria-label="¿Es esta impresión?"
      className="h-8 rounded-md border border-borde bg-superficie px-1.5 text-xs"
    >
      <option value="auto">automático</option>
      <option value="si">es esta</option>
      <option value="no">no es esta</option>
    </select>
  )
}

/** Qué se está midiendo, en palabras: la versión elegida explica por qué otras no compiten. */
function Encabezado({ busqueda }: { busqueda: Busqueda }) {
  const { carta } = busqueda
  if (carta.impresion) {
    const pedida = busqueda.version === busqueda.version_pedida
    return (
      <>
        <h2 className="text-xl font-semibold">{carta.impresion.nombre_alterno ?? carta.nombre}</h2>
        <p className="text-sm text-suave">
          {carta.impresion.nombre_alterno && `${carta.nombre} · `}{carta.impresion.set_nombre} ({carta.impresion.set_code.toUpperCase()}) #{carta.impresion.numero}
        </p>
        <p className="text-xs text-tenue">
          {pedida && carta.impresion.nombre_alterno ? 'Pediste esta impresión' : 'Elegiste esta impresión'}: las demás se muestran, pero no compiten.
        </p>
      </>
    )
  }
  return (
    <>
      <h2 className="text-xl font-semibold">{carta.nombre}</h2>
      <p className="text-xs text-tenue">
        {carta.grupo
          ? `Solo ${ETIQUETA_FAMILIA[carta.grupo]}: compiten esas impresiones; las demás se muestran aparte.`
          : 'Cualquier impresión: compiten todas, como en el carrito.'}
      </p>
    </>
  )
}

function Resultado({ busqueda, alActualizar, actualizando, alElegirVersion }: {
  busqueda: Busqueda; alActualizar?: () => void; actualizando?: boolean; alElegirVersion: (version: string) => void
}) {
  // El veredicto es de quien lo da desde el 2026-12-07: cada persona decide por la suya.
  const editable = busqueda.editable
  // La versión va al veredicto solo si no es la pedida (una búsqueda vieja no guardó sus versiones).
  const versionElegida = busqueda.version !== busqueda.version_pedida ? busqueda.version : undefined
  const aproximada = (busqueda.referencia ?? []).some((r) => r.aproximada)
  const [verOtras, setVerOtras] = useState(false)
  const { carta, mejor } = busqueda
  const ofertas = busqueda.ofertas ?? []
  const otras = ofertas.filter((o) => OTRAS.includes(o.situacion))
  const orden = (o: OfertaBuscada) => (['compite', 'confirmada'].includes(o.situacion) ? 0 : o.situacion === 'sin_confirmar' ? 1 : 2)
  const visibles = useMemo(
    () => ofertas
      .filter((o) => verOtras || !OTRAS.includes(o.situacion))
      .sort((a, b) => orden(a) - orden(b) || (a.precio_total ?? a.precio) - (b.precio_total ?? b.precio)),
    [ofertas, verOtras],
  )

  return (
    <div className="space-y-4">
      <Tarjeta className="grid gap-5 p-4 sm:grid-cols-[180px_1fr]">
        <CartaQueSeDaVuelta src={imagenDe(busqueda)} alt={carta.nombre} className="mx-auto w-[150px] sm:w-[180px]" />
        <div className="min-w-0 space-y-3">
          <div>
            <Encabezado busqueda={busqueda} />
            {busqueda.versiones && busqueda.version && (
              <div className="mt-2">
                <SelectorVersion versiones={busqueda.versiones} version={busqueda.version} alCambiar={alElegirVersion} />
              </div>
            )}
            <p className="mt-1 text-xs text-tenue">
              Buscada el <span className="cifra">{fechaHoraBusqueda(busqueda.inicio)}</span>
              {busqueda.origen === 'telegram' && ' desde el bot de Telegram'} como {carta.consultas.join(' · ')} en {busqueda.tiendas} tiendas.
            </p>
            {(busqueda.tiendas_en_memoria ?? 0) > 0 && (
              // Lo que una tienda respondió hace poco por esta carta se reusa 6 h (`extraer_con_cache`):
              // así varias personas buscando lo mismo no le preguntan cada una a cada tienda.
              <p className="mt-1 flex flex-wrap items-center gap-2 text-xs text-tenue">
                <span>
                  Precios de {hace(busqueda.consultada)}: {busqueda.tiendas_en_memoria} de {busqueda.tiendas} tiendas
                  ya se habían consultado por esta carta y no se les volvió a preguntar.
                </span>
                {alActualizar && (
                  <Boton tamano="sm" icono={<RefreshCw className="size-3.5" />} cargando={actualizando} onClick={alActualizar}>
                    Consultar de nuevo
                  </Boton>
                )}
              </p>
            )}
          </div>

          {(busqueda.errores ?? []).map((e) => (
            <Aviso key={e} tono="medio" icono={<AlertTriangle className="size-4" />}>Un motor falló y la búsqueda siguió sin él: {e}</Aviso>
          ))}
          {busqueda.benchmark_fecha === null && <Aviso tono="medio">Sin pricelist de Card Kingdom: no hay Dólar Efectivo.</Aviso>}
          {busqueda.benchmark_viejo && (
            <Aviso tono="medio">El pricelist de Card Kingdom es del {fechaCorta(busqueda.benchmark_fecha)}: renueva el pase en Actualizar.</Aviso>
          )}

          {mejor ? (
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
              <div>
                <p className="text-xs text-tenue">Mejor compra</p>
                <p className="cifra text-xl font-semibold">{clp(mejor.precio_total)}</p>
                <p className="text-xs text-suave">precio + comisión + entrega</p>
              </div>
              <div className="col-span-2 min-w-0 sm:order-none sm:col-span-1 max-sm:order-first">
                <p className="text-xs text-tenue">Dónde</p>
                <p className="text-lg font-semibold break-words">{tiendaCorta(mejor.tienda)}</p>
                <p className="text-xs text-suave">{mejor.idioma}/{mejor.estado} {mejor.acabado}</p>
              </div>
              <div>
                <p className="text-xs text-tenue">Dólar efectivo</p>
                {mejor.evaluacion && mejor.dolar_efectivo !== null ? (
                  <Insignia tono={TONO_EVALUACION[mejor.evaluacion]} className="cifra mt-1 text-lg">{entero(mejor.dolar_efectivo)}</Insignia>
                ) : <p className="text-lg">—</p>}
                <p className="cifra text-xs text-suave">CK {usd(mejor.ck_usd)}</p>
              </div>
            </div>
          ) : (
            <Aviso tono="info">
              {carta.impresion || carta.grupo
                ? 'Ninguna oferta de esta versión en stock (EN/ES, NM/LP): prueba con «Todas».'
                : 'Ninguna tienda la tiene en stock (EN/ES, NM/LP).'}
            </Aviso>
          )}
        </div>
      </Tarjeta>

      {ofertas.length > 0 && (
        <Tarjeta className="p-4">
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
            <h3 className="font-semibold">Ofertas <span className="font-normal text-tenue">({ofertas.length})</span></h3>
            {otras.length > 0 && (
              <label className="flex items-center gap-2 text-sm text-suave">
                <input type="checkbox" checked={verOtras} onChange={(e) => setVerOtras(e.target.checked)} className="accent-[var(--acento)]" />
                Mostrar las {otras.length} de otras versiones
              </label>
            )}
          </div>
          {/* En el teléfono, una tarjeta por oferta: la tabla pedía desplazarse de lado. */}
          <ul className="divide-y divide-borde/70 sm:hidden">
            {visibles.map((o) => (
              <OfertaEnTarjeta
                key={`${o.tienda}-${o.clave}-${o.idioma}-${o.estado}-${o.acabado}-${o.precio}`} oferta={o} apagada={orden(o) === 2}
                veredicto={editable ? <SelectorVeredicto oferta={o} idBusqueda={busqueda.id} version={versionElegida} /> : null}
              />
            ))}
          </ul>
          <div className="hidden overflow-x-auto sm:block">
            <table className="w-full min-w-[760px] text-sm">
              <thead className="text-left text-xs text-tenue">
                <tr className="border-b border-borde">
                  <th className="py-2 pr-2 font-medium">Tienda e impresión</th>
                  <th className="py-2 pr-2 text-right font-medium">Costo real</th>
                  <th className="py-2 pr-2 text-right font-medium">Dólar ef.</th>
                  <th className="py-2 pr-2 font-medium">Situación</th>
                  {editable && <th className="py-2 pr-2 font-medium">¿Es esta impresión?</th>}
                  <th className="py-2" />
                </tr>
              </thead>
              <tbody>
                {visibles.map((o) => (
                  <tr key={`${o.tienda}-${o.clave}-${o.idioma}-${o.estado}-${o.acabado}-${o.precio}`} className={clsx('border-b border-borde/70 last:border-0', orden(o) === 2 && 'text-tenue')}>
                    <td className="max-w-[360px] py-2 pr-2">
                      <p>{tiendaCorta(o.tienda)}</p>
                      <Impresion edicion={o.edicion} idioma={o.idioma} estado={o.estado} acabado={o.acabado} />
                      {o.marco && <Insignia className="ml-1">{o.marco}</Insignia>}
                      {o.titulo && <p className="truncate text-xs text-tenue" title={o.titulo}>{o.titulo}</p>}
                    </td>
                    <td className="cifra py-2 pr-2 text-right">
                      <p>{clp(o.precio_total ?? o.precio)}</p>
                      {o.precio_total !== null && Math.round(o.precio_total) !== Math.round(o.precio) && (
                        <p className="text-xs text-tenue">{clp(o.precio)}</p>
                      )}
                    </td>
                    <td className="py-2 pr-2 text-right">
                      {o.evaluacion && o.dolar_efectivo !== null
                        ? <Insignia tono={TONO_EVALUACION[o.evaluacion]} className="cifra">{entero(o.dolar_efectivo)}</Insignia>
                        : <span className="text-tenue">—</span>}
                      {o.dolar_efectivo !== null && o.comparabilidad?.includes('sin marco equivalente') && (
                        <p className="text-xs text-tenue" title="Card Kingdom no tiene ese marco: se mide contra la más barata">aprox., otro marco</p>
                      )}
                    </td>
                    <td className="py-2 pr-2"><Insignia tono={SITUACION[o.situacion].tono}>{SITUACION[o.situacion].texto}</Insignia></td>
                    {editable && <td className="py-2 pr-2"><SelectorVeredicto oferta={o} idBusqueda={busqueda.id} version={versionElegida} /></td>}
                    <td className="py-2 text-right">
                      {o.url && (
                        <a href={o.url} target="_blank" rel="noreferrer" className="rounded-md p-1.5 text-suave hover:text-acento">
                          <ExternalLink className="inline size-4" />
                        </a>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {(busqueda.descartadas_idioma_estado ?? 0) > 0 && (
            <p className="mt-2 text-xs text-tenue">
              {busqueda.descartadas_idioma_estado} oferta(s) descartadas por idioma o estado (solo EN/ES, NM/LP, como en la carga).
            </p>
          )}
        </Tarjeta>
      )}

      {busqueda.referencia && busqueda.referencia.length > 0 && (
        <Tarjeta className="p-4">
          <h3 className="mb-2 font-semibold">Referencia Card Kingdom</h3>
          <ul className="space-y-1 text-sm">
            {busqueda.referencia.map((r) => (
              <li key={`${r.marco}-${r.acabado}-${r.estado}`} className="flex justify-between gap-3">
                <span className="text-suave">{r.marco ? `${r.marco} · ` : ''}{r.acabado} · {r.estado}{r.aproximada && ' · aprox.'}</span>
                <span className="cifra">{usd(r.usd)} <span className="text-tenue">· {clp(r.precio)}</span></span>
              </li>
            ))}
          </ul>
          <p className="mt-2 text-xs text-tenue">
            La más barata por acabado y estado: es contra la que se mide el Dólar Efectivo. Una oferta Showcase,
            Borderless, Extended Art o Retro se mide contra la de su mismo marco, si Card Kingdom la tiene.
          </p>
          {aproximada && (
            <p className="mt-1 text-xs text-medio">
              Aprox.: Card Kingdom no publica el número de esta impresión, así que se mide contra sus filas del mismo set.
            </p>
          )}
        </Tarjeta>
      )}
    </div>
  )
}

/** Una oferta en el teléfono: tienda y costo arriba, lo demás debajo, sin desplazarse de lado. */
function OfertaEnTarjeta({ oferta: o, apagada, veredicto }: { oferta: OfertaBuscada; apagada: boolean; veredicto: ReactNode }) {
  return (
    <li className={clsx('py-3', apagada && 'text-tenue')}>
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="font-medium">{tiendaCorta(o.tienda)}</p>
          <Impresion edicion={o.edicion} idioma={o.idioma} estado={o.estado} acabado={o.acabado} />
          {o.marco && <Insignia className="ml-1">{o.marco}</Insignia>}
        </div>
        <div className="cifra shrink-0 text-right">
          <p className="text-lg font-semibold">{clp(o.precio_total ?? o.precio)}</p>
          {o.precio_total !== null && Math.round(o.precio_total) !== Math.round(o.precio) && (
            <p className="text-xs text-tenue">{clp(o.precio)} en la tienda</p>
          )}
        </div>
      </div>
      <div className="mt-2 flex flex-wrap items-center gap-2">
        {o.evaluacion && o.dolar_efectivo !== null && (
          <Insignia tono={TONO_EVALUACION[o.evaluacion]} className="cifra" title="Dólar efectivo: pesos por cada dólar de Card Kingdom">Dólar ef. {entero(o.dolar_efectivo)}</Insignia>
        )}
        <Insignia tono={SITUACION[o.situacion].tono}>{SITUACION[o.situacion].texto}</Insignia>
        {veredicto}
        {o.url && (
          <a href={o.url} target="_blank" rel="noreferrer" className="ml-auto inline-flex h-9 items-center gap-1 rounded-md px-2 text-sm text-acento">
            Ver <ExternalLink className="size-4" />
          </a>
        )}
      </div>
      {o.titulo && <p className="mt-1 truncate text-xs text-tenue" title={o.titulo}>{o.titulo}</p>}
    </li>
  )
}

export function Buscar() {
  const { parametros } = useParametros()
  const [params, setParams] = useSearchParams()
  const id = params.get('id')
  // El historial y las comparaciones son de todos (y del bot): del administrador (`cuentas.md`).
  const admin = useEsAdmin()
  // Con qué búsqueda anterior se compara la abierta (`?id=...&con=...`).
  const con = params.get('con')
  const cliente = useQueryClient()
  const [nombre, setNombre] = useState('')
  const [tiendasElegidas, setTiendasElegidas] = useState<string[] | null>(null)
  const { data: tiendas } = useTiendas()
  const iniciar = useIniciarBusqueda()
  // La versión elegida va en la URL (`?v=`): se comparte y sobrevive a recargar. Sin ella, la pedida.
  const version = params.get('v')
  const busqueda = useBusqueda(id, parametros.canasta, parametros.tolerancia, version)

  const activas = (tiendas ?? []).filter((t) => t.activa).map((t) => t.nombre)
  const seleccion = tiendasElegidas ?? activas

  const lanzar = (texto: string) => {
    if (!texto.trim() || seleccion.length === 0) return
    iniciar.mutate(
      { nombre: texto.trim(), tiendas: seleccion.length === activas.length ? null : seleccion },
      { onSuccess: (r) => setParams({ id: r.id }) },
    )
  }
  const buscar = (e: FormEvent) => {
    e.preventDefault()
    lanzar(nombre)
  }

  const datos = busqueda.data
  const [pedidaSet, pedidaNumero] = datos?.version_pedida?.includes(':')
    ? datos.version_pedida.split(':') as [string, string]
    : [datos?.version_pedida ? null : datos?.carta.impresion?.set_code ?? null, datos?.version_pedida ? null : datos?.carta.impresion?.numero ?? null]
  // Al terminar, la búsqueda ya está en el historial con su resumen.
  const estado = datos?.estado
  useEffect(() => {
    if (estado && estado !== 'buscando' && estado !== 'en_cola') cliente.invalidateQueries({ queryKey: ['historial'] })
  }, [estado, id, cliente])

  return (
    <div className="mx-auto grid max-w-[1400px] items-start gap-5 xl:grid-cols-[1fr_300px]">
    <div className="min-w-0 space-y-5">
      <Tarjeta className="p-4">
        <form onSubmit={buscar} className="flex flex-wrap items-center gap-2">
          <BuscadorDeCarta
            valor={nombre} alCambiar={setNombre} alElegir={lanzar}
            placeholder="Heliod, Sun-Crowned · Dwight Schrute, Hay King"
          />
          <SeleccionMultiple
            etiqueta={seleccion.length === activas.length ? 'Todas las tiendas' : 'Tiendas'}
            opciones={activas} seleccion={seleccion.length === activas.length ? [] : seleccion}
            alCambiar={(s) => setTiendasElegidas(s.length ? s : null)} formatear={tiendaCorta}
          />
          <Boton type="submit" variante="primario" icono={<Search className="size-4" />} cargando={iniciar.isPending} disabled={!nombre.trim()}>
            Buscar
          </Boton>
        </form>
        <p className="mt-2 text-xs text-tenue">
          El precio de hoy en todas las tiendas, sin agregarla a la wishlist ni escribir precios en la base. Acepta errores de
          tipeo y el nombre alternativo de una impresión.
        </p>
        {iniciar.error && <p className="mt-2 text-sm text-malo">{iniciar.error.message}</p>}
      </Tarjeta>

      {busqueda.error && <Aviso tono="malo" titulo="No se pudo leer la búsqueda">{busqueda.error.message}</Aviso>}
      {(datos?.estado === 'buscando' || datos?.estado === 'en_cola') && (
        <Tarjeta className="flex items-center gap-5 p-4 text-sm">
          {/* Boca abajo mientras busca: se da vuelta cuando llegan los precios. */}
          <Dorso className="dorso-esperando w-20 shrink-0" />
          <span className="flex items-center gap-2">
            <Loader2 className="size-4 shrink-0 animate-spin text-acento" />
            {datos.estado === 'en_cola' ? (
              <span>
                Esperando turno: {datos.posicion === 1 ? 'hay 1 búsqueda' : `hay ${datos.posicion} búsquedas`} antes que la
                tuya. Las tiendas se consultan de a una búsqueda, para no recargarlas.
              </span>
            ) : (
              <span>Buscando <strong>{datos.carta.consultas.join(' / ')}</strong> en {datos.tiendas} tiendas… suele tardar entre 10 y 60 segundos.</span>
            )}
          </span>
        </Tarjeta>
      )}
      {!id && !iniciar.isPending && (
        <div className="flex flex-col items-center gap-4 py-10 text-center">
          <Dorso className="w-36 -rotate-3" />
          <p className="max-w-sm text-sm text-suave">
            Escribe una carta y búscala: se da vuelta cuando llegan los precios de todas las tiendas.
          </p>
        </div>
      )}
      {datos?.estado === 'fallida' && <Aviso tono="malo" titulo="La búsqueda falló">{datos.error}</Aviso>}
      {datos?.estado === 'lista' && (
        <>
          <Resultado
            busqueda={datos} actualizando={iniciar.isPending}
            alElegirVersion={(v) => setParams(v === datos.version_pedida ? { id: datos.id } : { id: datos.id, v })}
            alActualizar={admin ? () => iniciar.mutate(
              { nombre: datos.pedido || datos.carta.nombre, tiendas: null, actualizar: true },
              { onSuccess: (r) => setParams(version ? { id: r.id, v: version } : { id: r.id }) },
            ) : undefined}
          />
          {admin && <Anteriores
            id={datos.id} carta={datos.carta.nombre}
            // La impresión pedida, no la que se está mirando: el historial compara preguntas iguales.
            setCode={pedidaSet} numero={pedidaNumero}
            comparandoCon={con}
            alComparar={(otra) => setParams(otra ? { id: datos.id, con: otra } : { id: datos.id })}
          />}
          {admin && con && (
            <ComparacionBusquedas
              antes={con} ahora={datos.id} canasta={parametros.canasta} tolerancia={parametros.tolerancia}
              alCerrar={() => setParams({ id: datos.id })}
            />
          )}
        </>
      )}
    </div>
    <div className="xl:sticky xl:top-20">
      {admin && <Historial actual={id} alElegir={(otro) => setParams({ id: otro })} />}
    </div>
    </div>
  )
}
