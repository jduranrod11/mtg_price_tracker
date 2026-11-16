// Armar un mazo desde cero (F5, `constructor.md`, `armar_mazo.py`): se elige el
// comandante, de quién es la colección, si se compra algo y el bracket; el modelo propone las
// 99 con su porqué. No escribe nada hasta "Guardar como mazo", que pasa la lista por el mismo
// importador de Ajustes (queda en diseño y lo que falta entra a la wishlist).

import { Check, Copy, Hammer, Plus, Save, X } from 'lucide-react'
import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'

import { urlImagen } from '../api/cliente'
import { useArmarDesdeCero, useComandantes, useGuardarMazoArmado } from '../api/consultas'
import type { DatoEdhrec, MazoArmadoNuevo } from '../api/tipos'
import { clp } from '../lib/formato'
import { CartaAsomada } from './CartaAsomada'
import { Identidad } from './Mana'
import { Aviso, Boton, Insignia, Segmentado, Tarjeta } from './ui/base'

const BRACKETS = [1, 2, 3, 4, 5]
const claseEntrada = 'h-9 rounded-lg border border-borde bg-superficie px-2 text-sm'

function Edhrec({ dato }: { dato?: DatoEdhrec | null }) {
  if (!dato || dato.inclusion === null) return null
  return (
    <span className="cifra text-xs text-tenue" title="EDHREC: a la vista, no entra al puntaje">
      {' · '}EDHREC {Math.round(dato.inclusion * 100)}%
    </span>
  )
}

/** Los hechizos por su tipo principal, como se ordena un mazo en la mesa. */
function porTipo(hechizos: MazoArmadoNuevo['hechizos']) {
  const orden = ['Creature', 'Planeswalker', 'Instant', 'Sorcery', 'Artifact', 'Enchantment', 'Battle']
  const nombres: Record<string, string> = {
    Creature: 'Criaturas', Planeswalker: 'Planeswalkers', Instant: 'Instantáneos', Sorcery: 'Conjuros',
    Artifact: 'Artefactos', Enchantment: 'Encantamientos', Battle: 'Batallas', Otro: 'Otros',
  }
  const grupos = new Map<string, MazoArmadoNuevo['hechizos']>()
  for (const h of hechizos) {
    const clave = orden.find((t) => h.tipo.includes(t)) ?? 'Otro'
    grupos.set(clave, [...(grupos.get(clave) ?? []), h])
  }
  return [...orden, 'Otro'].filter((t) => grupos.has(t)).map((t) => ({ nombre: nombres[t], cartas: grupos.get(t)! }))
}

function Resultado({ mazo, alPedir, presupuesto }: {
  mazo: MazoArmadoNuevo; alPedir: (nombre: string) => void; presupuesto: number | null
}) {
  const [copiado, setCopiado] = useState(false)
  const [nombre, setNombre] = useState(`${mazo.comandantes[0]} (armado)`)
  const guardar = useGuardarMazoArmado()
  const grupos = useMemo(() => porTipo(mazo.hechizos), [mazo.hechizos])
  if (!mazo.ok) return <Aviso tono="medio" titulo="Sin mazo">{mazo.motivo}</Aviso>
  const propias = mazo.hechizos.filter((h) => h.propia).length
  const copiar = async () => {
    try {
      await navigator.clipboard.writeText(mazo.texto)
      setCopiado(true)
    } catch { /* sin portapapeles: el texto sigue en "Guardar" */ }
  }
  return (
    <div className="animate-aparecer space-y-4">
      <div className="flex flex-wrap gap-4">
        <img src={urlImagen(mazo.comandantes[0], null, 'normal')} alt={mazo.comandantes[0]}
             className="aspect-[488/680] w-36 rounded-[4.5%] shadow-lg" />
        <div className="min-w-0 flex-1 space-y-2 text-sm">
          <p className="flex flex-wrap items-center gap-2">
            <span className="font-titulo text-xl font-semibold">{mazo.comandantes[0]}</span>
            <Identidad colores={mazo.identidad} />
            <Insignia>{mazo.cartas} cartas</Insignia>
            <Insignia tono="acento">bracket {mazo.bracket_objetivo}</Insignia>
            {mazo.bracket_estimado && mazo.bracket_estimado.bracket !== mazo.bracket_objetivo && (
              <Insignia tono="medio" title="Con las reglas de los brackets, sin combos (se ven al guardarlo)">
                estimado {mazo.bracket_estimado.bracket} {mazo.bracket_estimado.nombre}
              </Insignia>
            )}
          </p>
          <p className="text-suave">
            {propias} de {mazo.hechizos.length} hechizos ya los tiene {mazo.dueno}
            {mazo.modo === 'presupuesto' && <> · comprar el resto cuesta <strong className="text-texto">{clp(mazo.costo_clp)}</strong></>}
            {presupuesto !== null && mazo.costo_clp > presupuesto && (
              <span className="text-medio"> (con la entrega de cada pedido pasa el presupuesto: el modelo la reparte por carta)</span>
            )}
            {' · '}temas: {mazo.temas.map((t) => t.nombre).join(', ') || 'ninguno claro'}
          </p>
          {mazo.edhrec && (
            <p className="text-xs text-tenue">
              EDHREC, a la vista y fuera del puntaje:{' '}
              <a href={mazo.edhrec.enlace} target="_blank" rel="noreferrer" className="text-acento hover:underline">
                {mazo.edhrec.mazos.toLocaleString('es-CL')} mazos en bracket {mazo.edhrec.bracket}
              </a>
            </p>
          )}
          {mazo.sin_curva && <p className="text-xs text-medio">Con estas cartas no alcanzó para la curva (pocas baratas o muchas caras): se armó sin ella.</p>}
          {mazo.fijas_fuera.length > 0 && (
            <p className="text-xs text-medio">
              No entraron: {mazo.fijas_fuera.map((f) => `${f.nombre} (${f.motivo})`).join('; ')}.
            </p>
          )}
          {mazo.game_changers_fuera.length > 0 && (
            <p className="text-xs text-tenue">Fuera por el tope de Game Changers: {mazo.game_changers_fuera.join(', ')}.</p>
          )}
          <table className="cifra text-xs">
            <thead className="text-tenue"><tr><th className="pr-4 text-left font-normal">Rol</th><th className="pr-3 font-normal">Lleva</th><th className="font-normal">Piso – promedio</th></tr></thead>
            <tbody>
              {mazo.roles.map((r) => (
                <tr key={r.rol}>
                  <td className="pr-4">{r.rol}</td>
                  <td className={`pr-3 text-center ${r.cuenta < r.piso ? 'text-malo' : ''}`}>{r.cuenta}</td>
                  <td className="text-center text-suave">{r.piso} – {r.promedio}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="cifra text-xs text-suave">Curva: {mazo.curva.map((n, i) => `${i === 7 ? '7+' : i}: ${n}`).join(' · ')}</p>
        </div>
      </div>

      <div className="grid gap-x-6 gap-y-3 sm:grid-cols-2 xl:grid-cols-3">
        {grupos.map((g) => (
          <div key={g.nombre}>
            <p className="mb-1 text-sm font-medium">{g.nombre} ({g.cartas.length})</p>
            <ul className="space-y-0.5 text-sm">
              {g.cartas.map((h) => (
                <li key={h.nombre} title={h.motivo}>
                  <CartaAsomada nombre={h.nombre} enfocable={false} />
                  {h.propia ? <Check className="ml-1 inline size-3.5 text-bueno" aria-label="la tiene" />
                    : <span className="cifra ml-1 text-xs text-suave">{clp(h.precio_clp ?? 0)}</span>}
                  <Edhrec dato={h.edhrec} />
                </li>
              ))}
            </ul>
          </div>
        ))}
        <div>
          <p className="mb-1 text-sm font-medium">Tierras ({mazo.tierras.reduce((s, t) => s + t.cantidad, 0)})</p>
          <ul className="space-y-0.5 text-sm">
            {mazo.tierras.map((t) => (
              <li key={t.nombre} title={t.motivo}>
                {t.cantidad > 1 && <span className="cifra mr-1">{t.cantidad}</span>}
                {t.basica ? t.nombre : <CartaAsomada nombre={t.nombre} enfocable={false} />}
                <Edhrec dato={t.edhrec} />
              </li>
            ))}
          </ul>
        </div>
      </div>

      <PedirCarta alPedir={alPedir} />

      <div className="flex flex-wrap items-end gap-3 border-t border-borde pt-3">
        <Boton tamano="sm" icono={copiado ? <Check className="size-4" /> : <Copy className="size-4" />} onClick={copiar}>
          {copiado ? 'Lista copiada' : 'Copiar lista'}
        </Boton>
        <label className="text-xs text-tenue">
          Nombre del mazo
          <input value={nombre} onChange={(e) => setNombre(e.target.value)} className={`${claseEntrada} mt-1 block w-72`} />
        </label>
        <Boton tamano="sm" variante="primario" icono={<Save className="size-4" />} cargando={guardar.isPending}
               disabled={!nombre.trim() || guardar.isSuccess}
               onClick={() => guardar.mutate({ texto: mazo.texto, nombre: nombre.trim(), dueno: mazo.dueno })}>
          Guardar como mazo de {mazo.dueno}
        </Boton>
        {guardar.isSuccess && <span className="text-sm text-bueno">Guardado en diseño. <Link to="/mazos" className="underline">Verlo en la lista</Link>; lo que falta ya está en la wishlist.</span>}
        {guardar.error && <span className="text-sm text-malo">{guardar.error.message}</span>}
      </div>
    </div>
  )
}

/** Una carta que el usuario quiere sí o sí: se vuelve a armar con ella. */
function PedirCarta({ alPedir }: { alPedir: (nombre: string) => void }) {
  const [carta, setCarta] = useState('')
  return (
    <form className="flex items-center gap-2 text-sm" onSubmit={(e) => { e.preventDefault(); if (carta.trim()) { alPedir(carta.trim()); setCarta('') } }}>
      <span className="text-suave">¿Falta alguna?</span>
      <input value={carta} onChange={(e) => setCarta(e.target.value)} placeholder="Zulaport Cutthroat"
             aria-label="Carta que quieres en el mazo" className={`${claseEntrada} w-64`} />
      <Boton tamano="sm" type="submit" icono={<Plus className="size-4" />} disabled={!carta.trim()}>Agregarla y volver a armar</Boton>
    </form>
  )
}

export function ArmarMazo({ duenos, alCerrar }: { duenos: string[]; alCerrar: () => void }) {
  const [comandante, setComandante] = useState('')
  const [dueno, setDueno] = useState(duenos.includes('Pepe') ? 'Pepe' : duenos[0] ?? 'Pepe')
  const [modo, setModo] = useState<'coleccion' | 'presupuesto'>('coleccion')
  const [presupuesto, setPresupuesto] = useState(50000)
  const [bracket, setBracket] = useState(3)
  const [fijas, setFijas] = useState<string[]>([])
  const sugerencias = useComandantes(comandante)
  const armar = useArmarDesdeCero()
  const pedir = (extra: string[] = fijas) => armar.mutate({
    comandante: comandante.trim(), dueno, bracket_objetivo: bracket,
    presupuesto_clp: modo === 'presupuesto' ? presupuesto : null, fijas: extra,
  })
  return (
    <Tarjeta className="space-y-4 p-4">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 className="flex items-center gap-2 text-lg font-semibold"><Hammer className="size-4 text-acento" /> Armar un mazo</h2>
          <p className="text-sm text-suave">Las 99 para un comandante, con lo que ya tienes o con un presupuesto. No se guarda hasta que lo pidas.</p>
        </div>
        <button type="button" onClick={alCerrar} aria-label="Cerrar" className="rounded-lg p-1 text-suave hover:bg-superficie-2"><X className="size-4" /></button>
      </div>
      <div className="flex flex-wrap items-end gap-3">
        <label className="text-xs text-tenue">
          Comandante
          <input value={comandante} onChange={(e) => setComandante(e.target.value)} list="comandantes-armar"
                 placeholder="K'rrik, Teysa Karlov…" aria-label="Comandante" className={`${claseEntrada} mt-1 block w-72`} />
          <datalist id="comandantes-armar">
            {(sugerencias.data?.comandantes ?? []).map((c) => <option key={c} value={c} />)}
          </datalist>
        </label>
        <label className="text-xs text-tenue">
          Colección de
          <select value={dueno} onChange={(e) => setDueno(e.target.value)} aria-label="Dueño" className={`${claseEntrada} mt-1 block`}>
            {(duenos.length ? duenos : ['Pepe']).map((d) => <option key={d}>{d}</option>)}
          </select>
        </label>
        <Segmentado etiqueta="Con qué cartas" valor={modo} alCambiar={setModo}
                    opciones={[{ valor: 'coleccion', etiqueta: 'Solo mi colección' }, { valor: 'presupuesto', etiqueta: 'Con presupuesto' }]} />
        {modo === 'presupuesto' && (
          <label className="text-xs text-tenue">
            Presupuesto (CLP)
            <input type="number" min={1000} step={5000} value={presupuesto} onChange={(e) => setPresupuesto(Number(e.target.value))}
                   aria-label="Presupuesto" className={`${claseEntrada} cifra mt-1 block w-32`} />
          </label>
        )}
        <label className="text-xs text-tenue">
          Bracket
          <select value={bracket} onChange={(e) => setBracket(Number(e.target.value))} aria-label="Bracket objetivo"
                  className={`${claseEntrada} mt-1 block`}>
            {BRACKETS.map((b) => <option key={b} value={b}>{b}</option>)}
          </select>
        </label>
        <Boton variante="primario" icono={<Hammer className="size-4" />} cargando={armar.isPending}
               disabled={!comandante.trim()} onClick={() => pedir()}>
          Armar
        </Boton>
      </div>
      {fijas.length > 0 && (
        <p className="text-xs text-suave">
          Pedidas: {fijas.join(', ')}
          <button type="button" className="ml-2 text-acento hover:underline" onClick={() => { setFijas([]); pedir([]) }}>soltarlas</button>
        </p>
      )}
      {armar.isPending && <p className="text-sm text-suave">Armando: unos segundos con tu colección, unos más con presupuesto (cotiza cada carta).</p>}
      {armar.error && <Aviso tono="malo" titulo="No se pudo armar">{armar.error.message}</Aviso>}
      {armar.data && !armar.isPending && (
        <Resultado mazo={armar.data} presupuesto={modo === 'presupuesto' ? presupuesto : null}
                   alPedir={(n) => { const nuevas = [...new Set([...fijas, n])]; setFijas(nuevas); pedir(nuevas) }} />
      )}
    </Tarjeta>
  )
}
