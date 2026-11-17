// Mejorar un mazo (F5, `.claude/rules/constructor.md`): hasta N cambios con su porqué
// y su costo. En los brackets 3-5 el puntaje suma la señal de juego (EDHREC, EDHTop16); aun así
// el modelo puede no ver el poder de una carta (Karn, Oko): por eso cada carta que propone sacar se puede
// "mantener", y el modelo vuelve a proponer sin tocarla. No escribe nada.

import { ArrowDownRight, ArrowUpRight, Lock, Sparkles } from 'lucide-react'
import { useEffect, useState } from 'react'

import { useMejorarMazo } from '../api/consultas'
import { SelectorDeArquetipo, nombreDeCuota } from './ArmarMazo'
import type { DatoEdhrec, MejoraMazo } from '../api/tipos'
import { clp } from '../lib/formato'
import { Aviso, Boton, Insignia, Segmentado, Tarjeta } from './ui/base'

const ROLES: Record<string, string> = { ramp: 'Ramp', robo: 'Robo', removal: 'Removal', barridas: 'Barridas', tutores: 'Tutores',
                                        proteccion: 'Protección' }

export function MejorarMazo({ mazoId, bracketPropio }: { mazoId: number; bracketPropio?: number }) {
  const mejorar = useMejorarMazo(mazoId)
  const [cambios, setCambios] = useState(8)
  const [modo, setModo] = useState<'coleccion' | 'presupuesto'>('coleccion')
  const [presupuesto, setPresupuesto] = useState(30000)
  const [bracket, setBracket] = useState(bracketPropio ?? 3)
  const [bracketElegido, setBracketElegido] = useState(false)
  // El estimado propio llega con el análisis: es el objetivo por defecto, si no se eligió otro.
  useEffect(() => {
    if (bracketPropio && !bracketElegido) setBracket(bracketPropio)
  }, [bracketPropio, bracketElegido])
  const [fijas, setFijas] = useState<string[]>([])
  const [arquetipo, setArquetipo] = useState<string | null>(null)

  const pedir = (conFijas: string[] = fijas, tipo: string | null = arquetipo) => mejorar.mutate({
    cambios, bracket_objetivo: bracket, fijas: conFijas, presupuesto_clp: modo === 'presupuesto' ? presupuesto : null,
    arquetipo: tipo,
  })
  const mantener = (nombre: string) => {
    const nuevas = [...fijas, nombre]
    setFijas(nuevas)
    pedir(nuevas)
  }

  return (
    <Tarjeta className="space-y-4 p-4">
      <h2 className="flex items-center gap-2 font-medium"><Sparkles className="size-4 text-acento" /> Mejorar este mazo</h2>
      <div className="flex flex-wrap items-end gap-3 text-sm">
        <Segmentado etiqueta="Con qué cartas" valor={modo} alCambiar={setModo}
                    opciones={[{ valor: 'coleccion', etiqueta: 'Solo mi colección' }, { valor: 'presupuesto', etiqueta: 'Con presupuesto' }]} />
        {modo === 'presupuesto' && (
          <label>
            <span className="mb-1 block text-xs text-tenue">Presupuesto (CLP)</span>
            <input type="number" min={0} step={5000} value={presupuesto} aria-label="Presupuesto"
                   onChange={(e) => setPresupuesto(Math.max(0, Number(e.target.value) || 0))}
                   className="h-9 w-32 rounded-lg border border-borde bg-superficie px-2" />
          </label>
        )}
        <label>
          <span className="mb-1 block text-xs text-tenue">Cambios</span>
          <input type="number" min={1} max={40} value={cambios} aria-label="Cambios"
                 onChange={(e) => setCambios(Math.min(40, Math.max(1, Number(e.target.value) || 1)))}
                 className="h-9 w-20 rounded-lg border border-borde bg-superficie px-2" />
        </label>
        <label>
          <span className="mb-1 block text-xs text-tenue">Bracket objetivo</span>
          <select value={bracket} aria-label="Bracket objetivo" onChange={(e) => { setBracket(Number(e.target.value)); setBracketElegido(true) }}
                  className="h-9 rounded-lg border border-borde bg-superficie px-2">
            {[1, 2, 3, 4, 5].map((b) => <option key={b} value={b}>{b}</option>)}
          </select>
        </label>
        <Boton variante="primario" cargando={mejorar.isPending} onClick={() => pedir()}>Proponer cambios</Boton>
      </div>
      {fijas.length > 0 && (
        <p className="flex flex-wrap items-center gap-1 text-xs text-suave">
          <Lock className="size-3" /> Se mantienen: {fijas.join(', ')}
          <button type="button" className="ml-1 text-acento hover:underline" onClick={() => { setFijas([]); pedir([]) }}>soltar todas</button>
        </p>
      )}
      {mejorar.error && <Aviso tono="malo" titulo="No se pudo proponer">{mejorar.error.message}</Aviso>}
      {mejorar.data && (mejorar.data.arquetipos?.length ?? 0) > 0 && (
        <SelectorDeArquetipo arquetipos={mejorar.data.arquetipos ?? []} actual={mejorar.data.arquetipo?.slug ?? 'ninguno'}
                             tribu={mejorar.data.arquetipo?.tribu ?? null}
                             alElegir={(slug) => { setArquetipo(slug); pedir(fijas, slug) }} />
      )}
      {mejorar.data && <Resultado mejora={mejorar.data} alMantener={mantener} />}
    </Tarjeta>
  )
}

/** El dato de EDHREC de una carta: a la vista para decidir, no en el puntaje. */
function Edhrec({ dato }: { dato?: DatoEdhrec | null }) {
  if (!dato) return null
  const pct = (x: number) => `${Math.round(x * 100)}%`
  return (
    <span className="cifra block text-xs text-suave" title="EDHREC: no entra al puntaje (su sinergia se retroalimenta con lo que se recomienda)">
      EDHREC: {dato.inclusion !== null ? `en ${pct(dato.inclusion)} de los mazos` : `en ${dato.mazos} mazos`}
      {' · '}sinergia {dato.synergy > 0 ? '+' : ''}{pct(dato.synergy)}
    </span>
  )
}

function Resultado({ mejora, alMantener }: { mejora: MejoraMazo; alMantener: (nombre: string) => void }) {
  if (!mejora.ok) return <Aviso tono="medio" titulo="Sin propuesta">{mejora.motivo}</Aviso>
  if (mejora.entran.length === 0) {
    return <Aviso tono="bueno" titulo="Nada que cambiar">Con estas condiciones, ninguna candidata mejora el mazo.</Aviso>
  }
  return (
    <div className="animate-aparecer space-y-3">
      <p className="text-xs text-suave">
        Temas que el mazo juega: {mejora.temas.map((t) => t.nombre).join(', ') || 'ninguno claro'} · pisos según {mejora.fuente_pisos}
        {mejora.modo === 'presupuesto' && <> · comprar lo que entra cuesta <strong className="text-texto">{clp(mejora.costo_clp)}</strong></>}
        {mejora.edhrec && (
          <> · EDHREC{mejora.juego ? '' : ', a la vista y fuera del puntaje'}:{' '}
            <a href={mejora.edhrec.enlace} target="_blank" rel="noreferrer" className="text-acento hover:underline">
              {mejora.edhrec.mazos.toLocaleString('es-CL')} mazos{mejora.edhrec.bracket ? ` en bracket ${mejora.edhrec.bracket}` : ''}
            </a>
          </>
        )}
        {mejora.juego?.fuente && <> · señal de juego: {mejora.juego.fuente}</>}
      </p>
      {mejora.juego?.aviso && <p className="text-xs text-medio">{mejora.juego.aviso}</p>}
      <div className="grid gap-3 lg:grid-cols-2">
        <div>
          <p className="mb-1 flex items-center gap-1 text-sm font-medium"><ArrowUpRight className="size-4 text-bueno" /> Entran ({mejora.entran.length})</p>
          <ul className="space-y-1.5 text-sm">
            {mejora.entran.map((e) => (
              <li key={e.nombre} className="rounded-lg bg-superficie-2 px-3 py-1.5">
                <span className="font-medium">{e.nombre}</span>{' '}
                {e.propia ? <Insignia tono="bueno">la tienes</Insignia>
                  : <span className="text-xs text-suave">{clp(e.precio_clp ?? 0)}{e.origen_precio === 'card_kingdom' && <Insignia tono="medio" className="ml-1">CK</Insignia>}</span>}
                <p className="text-xs text-tenue">{e.motivo}</p>
                <Edhrec dato={e.edhrec} />
              </li>
            ))}
          </ul>
        </div>
        <div>
          <p className="mb-1 flex items-center gap-1 text-sm font-medium"><ArrowDownRight className="size-4 text-medio" /> Salen ({mejora.salen.length})</p>
          <ul className="space-y-1.5 text-sm">
            {mejora.salen.map((s) => (
              <li key={s.nombre} className="flex items-start justify-between gap-2 rounded-lg bg-superficie-2 px-3 py-1.5">
                <span>
                  <span className="font-medium">{s.nombre}</span>
                  <span className="block text-xs text-tenue">{s.motivo}</span>
                  <Edhrec dato={s.edhrec} />
                </span>
                <Boton tamano="sm" variante="fantasma" icono={<Lock className="size-3.5" />} onClick={() => alMantener(s.nombre)}
                       title="El modelo no ve el poder de una carta que no toca los temas: fíjala y vuelve a proponer">
                  Mantener
                </Boton>
              </li>
            ))}
          </ul>
        </div>
      </div>
      <table className="text-xs">
        <thead className="text-left text-tenue">
          <tr><th className="pr-4">Rol</th><th className="pr-4 text-right">Piso</th><th className="pr-4 text-right">Promedio</th>
            <th className="pr-4 text-right">Antes</th><th className="text-right">Después</th></tr>
        </thead>
        <tbody>
          {mejora.roles.map((r) => (
            <tr key={r.rol}>
              <td className="pr-4">{ROLES[r.rol] ?? nombreDeCuota(r.rol)}</td>
              <td className="cifra pr-4 text-right">{String(r.piso).replace('.', ',')}</td>
              <td className="cifra pr-4 text-right">{String(r.promedio).replace('.', ',')}</td>
              <td className="cifra pr-4 text-right">{r.antes}</td>
              <td className="cifra text-right font-medium">{r.despues}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
