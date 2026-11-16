// El análisis de un mazo (F4 de `.claude/rules/coleccion-mazos.md`): la columna del bracket
// con cada fuente y sus razones (el desacuerdo entre fuentes es parte del valor: los brackets
// son una conversación) y, abajo, roles contra la plantilla, curva, colores y combos.
// El cálculo vive en `src/analytics/analisis_mazo.py`; acá solo se muestra.

import { ExternalLink, Shield } from 'lucide-react'
import { useState } from 'react'

import type { AnalisisMazo as Analisis, RolMazo } from '../api/tipos'
import { SimboloMana } from './Mana'
import { Aviso, Cargando, Insignia, Tarjeta } from './ui/base'

const TONO_ESTADO: Record<string, 'bueno' | 'medio' | 'malo'> = { ok: 'bueno', bajo: 'medio', alto: 'medio' }

function Fuente({ titulo, valor, detalle, enlace }: { titulo: string; valor: string; detalle?: string; enlace?: string | null }) {
  return (
    <div className="border-t border-borde pt-2">
      <div className="flex items-baseline justify-between gap-2">
        <span className="text-sm text-suave">
          {enlace ? <a href={enlace} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 hover:underline">
            {titulo} <ExternalLink className="size-3" /></a> : titulo}
        </span>
        <span className="font-medium">{valor}</span>
      </div>
      {detalle && <p className="text-xs text-tenue">{detalle}</p>}
    </div>
  )
}

export function ColumnaBracket({ analisis, cargando, error }: { analisis?: Analisis; cargando: boolean; error?: Error | null }) {
  return (
    <Tarjeta className="space-y-3 p-4">
      <h2 className="flex items-center gap-2 font-medium"><Shield className="size-4 text-acento" /> Bracket</h2>
      {cargando && <Cargando texto="Consultando Commander Spellbook…" />}
      {error && <p className="text-sm text-malo">{error.message}</p>}
      {analisis && <Fuentes analisis={analisis} />}
    </Tarjeta>
  )
}

function Fuentes({ analisis }: { analisis: Analisis }) {
  const { bracket, fuentes } = analisis
  const sb = fuentes.spellbook
  const mx = fuentes.moxfield
  return (
    <div className="space-y-2">
      <div>
        <p className="text-sm text-suave">Estimado propio</p>
        <p className="text-3xl font-semibold">{bracket.bracket} <span className="text-base font-normal">{bracket.nombre}</span></p>
        <ul className="mt-1 space-y-1 text-xs">
          {bracket.razones.map((r) => (
            <li key={r.motivo} className="flex gap-1.5"><Insignia>{r.bracket}</Insignia><span className="text-suave">{r.motivo}</span></li>
          ))}
        </ul>
        {bracket.nota && <p className="mt-1 text-xs text-tenue">{bracket.nota}</p>}
        <p className="mt-1 text-xs text-tenue">Reglas de Wizards, versión {bracket.version}.</p>
      </div>
      <Fuente titulo="Moxfield" enlace={mx.url}
              valor={mx.estimado ? String(mx.estimado) : '—'}
              detalle={!mx.url ? 'Solo para mazos importados de Moxfield.'
                : [mx.declarado ? `El dueño lo declaró ${mx.declarado}.` : '',
                   !mx.estimado && !mx.declarado ? 'Vuelve a importar el mazo para traer su bracket.' : ''].join(' ').trim() || undefined} />
      <Fuente titulo="Commander Spellbook" valor={sb ? sb.nombre : '—'}
              detalle={sb ? `Escala propia. ${sb.combos} combo(s), ${sb.game_changers.length} Game Changer(s).` : 'No respondió.'} />
      <Fuente titulo="Commander Salt" enlace={fuentes.commander_salt.url} valor="—" detalle="Sin API pública: ábrelo en su sitio." />
    </div>
  )
}

function FilaRol({ rol }: { rol: RolMazo }) {
  const [abierto, setAbierto] = useState(false)
  return (
    <>
      <tr className="border-t border-borde">
        <td className="px-3 py-1.5">
          <button type="button" className="text-left hover:underline" onClick={() => setAbierto(!abierto)}
                  aria-expanded={abierto} disabled={rol.cartas.length === 0}>
            {rol.nombre}
          </button>
        </td>
        <td className="cifra px-3 py-1.5 text-right">{rol.cuenta}</td>
        <td className="px-3 py-1.5 text-suave">{rol.rango ?? '—'}</td>
        <td className="px-3 py-1.5">{rol.estado && <Insignia tono={TONO_ESTADO[rol.estado]}>{rol.estado}</Insignia>}</td>
      </tr>
      {abierto && (
        <tr><td colSpan={4} className="px-3 pb-2 text-xs text-suave">{rol.cartas.join(', ')}</td></tr>
      )}
    </>
  )
}

function Curva({ analisis }: { analisis: Analisis }) {
  const maximo = Math.max(1, ...analisis.curva.barras.map((b) => b.cartas))
  return (
    <div>
      <p className="mb-2 text-sm text-suave">Curva (sin tierras) · promedio {analisis.curva.promedio.toFixed(2)}</p>
      <div className="flex h-28 items-end gap-1.5" role="img"
           aria-label={analisis.curva.barras.map((b) => `${b.valor === 7 ? '7+' : b.valor}: ${b.cartas}`).join(', ')}>
        {analisis.curva.barras.map((b) => (
          <div key={b.valor} className="flex flex-1 flex-col items-center gap-1">
            <span className="text-xs text-tenue">{b.cartas || ''}</span>
            <div className="w-full rounded-t bg-acento/70" style={{ height: `${(b.cartas / maximo) * 80}px` }} />
            <span className="text-xs text-suave">{b.valor === 7 ? '7+' : b.valor}</span>
          </div>
        ))}
      </div>
    </div>
  )
}

function Colores({ analisis }: { analisis: Analisis }) {
  if (analisis.identidad === null) {
    return <p className="text-sm text-suave">El mazo no tiene comandante: no se sabe su identidad de color.</p>
  }
  if (analisis.colores.length === 0) {
    return <p className="text-sm text-suave">Comandante incoloro: el mazo no tiene requisitos de color.</p>
  }
  return (
    <div className="space-y-1.5">
      <p className="text-sm text-suave">Lo que piden los costes contra las fuentes (tierras y ramp)</p>
      {analisis.colores.map((c) => (
        <div key={c.color} className="flex items-center gap-2 text-sm">
          <SimboloMana color={c.color} />
          <div className="h-2 flex-1 overflow-hidden rounded bg-superficie-2">
            <div className="h-full bg-acento/70" style={{ width: `${c.porcentaje}%` }} />
          </div>
          <span className="w-56 shrink-0 text-right whitespace-nowrap text-suave">{c.porcentaje}% de los símbolos · {c.fuentes} fuentes</span>
        </div>
      ))}
    </div>
  )
}

export function AnalisisDelMazo({ analisis }: { analisis: Analisis }) {
  return (
    <div className="space-y-4">
      <h2 className="text-lg font-semibold">Análisis</h2>
      {analisis.sin_catalogo.length > 0 && (
        <Aviso tono="info" titulo={`${analisis.sin_catalogo.length} carta(s) sin el catálogo de Scryfall`}>
          No entran al análisis: {analisis.sin_catalogo.join(', ')}.
        </Aviso>
      )}
      <div className="grid gap-4 lg:grid-cols-2">
        <Tarjeta className="p-4">
          <p className="mb-2 text-sm text-suave">
            Roles contra la plantilla (The Command Zone) · tierras {analisis.tierras.cuenta} (plantilla {analisis.tierras.rango})
          </p>
          <table className="w-full text-sm">
            <thead className="text-left text-xs text-tenue">
              <tr><th className="px-3 py-1">Rol</th><th className="px-3 py-1 text-right">Cartas</th><th className="px-3 py-1">Plantilla</th><th className="px-3 py-1" /></tr>
            </thead>
            <tbody>{analisis.roles.map((r) => <FilaRol key={r.clave} rol={r} />)}</tbody>
          </table>
        </Tarjeta>
        <Tarjeta className="space-y-5 p-4">
          <Curva analisis={analisis} />
          <Colores analisis={analisis} />
        </Tarjeta>
      </div>
      {analisis.combos.length > 0 && (
        <Tarjeta className="p-4">
          <p className="mb-2 text-sm text-suave">Combos según Commander Spellbook</p>
          <ul className="space-y-2 text-sm">
            {analisis.combos.map((c) => (
              <li key={c.cartas.join('+')}>
                <span className="font-medium">{c.cartas.join(' + ')}</span>
                {c.dos_cartas && <Insignia tono="medio" className="ml-2">de dos cartas</Insignia>}
                {c.enlace && <a href={c.enlace} target="_blank" rel="noreferrer" className="ml-2 inline-flex text-acento"><ExternalLink className="size-3.5" /></a>}
                <p className="text-xs text-tenue">{c.produce.slice(0, 3).join(' · ')}</p>
              </li>
            ))}
          </ul>
        </Tarjeta>
      )}
    </div>
  )
}
