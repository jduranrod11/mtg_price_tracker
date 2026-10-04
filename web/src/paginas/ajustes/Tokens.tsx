// Qué impresión es cada token: el nombre no lo identifica (Plant son el 0/1
// de Zendikar, el 0/2 de Ixalan y el 1/1 de Karlov Manor). Scryfall lo
// resuelve desde la carta que lo genera; declarada la impresión, las demás
// quedan fuera del ranking y del benchmark.

import { RefreshCw, Sparkles } from 'lucide-react'
import { useState } from 'react'

import { useAjuste, useEscribirAjuste } from '../../api/consultas'
import { Boton, Insignia } from '../../componentes/ui/base'
import { Bloque, Resultado } from './comun'

interface DatosTokens {
  tokens: { carta_nombre: string; generado_por: string; ficha: string; homonimo: boolean; impresiones_aceptadas: number; impresiones_total: number }[]
  impresiones: { id: number; carta_nombre: string; set_code: string; set_nombre: string; padre: string; numero: string; aceptada: boolean }[]
  faltantes: string[]
}

interface RespuestaIdentificar {
  identificados: { carta_nombre: string; ficha: string; impresiones: number; homonima: boolean }[]
  fallidos: { carta_nombre: string; motivo: string }[]
}

export function Tokens() {
  const { data } = useAjuste<DatosTokens>('tokens')
  const identificar = useEscribirAjuste<RespuestaIdentificar>()
  const escribir = useEscribirAjuste()
  const [abierto, setAbierto] = useState<string | null>(null)

  const resumen = identificar.data
  return (
    <Bloque
      titulo="Tokens: cuál es el que buscas"
      descripcion="Scryfall identifica cada token a partir de la carta que lo genera y lista sus impresiones. Las ofertas de otra impresión se siguen viendo, con el motivo, pero no ganan."
      accion={
        data && data.faltantes.length > 0 ? (
          <Boton
            variante="primario" icono={<Sparkles className="size-4" />} cargando={identificar.isPending && !identificar.variables?.cuerpo}
            onClick={() => identificar.mutate({ metodo: 'POST', ruta: 'tokens/identificar', cuerpo: { nombres: null } })}
          >
            Identificar los {data.faltantes.length} que faltan
          </Boton>
        ) : <span className="text-sm text-bueno">Todos los tokens activos están identificados.</span>
      }
    >
      <Resultado error={identificar.error ?? escribir.error} />
      {resumen && (
        <ul className="mb-3 space-y-1 text-sm">
          {resumen.identificados.map((i) => (
            <li key={i.carta_nombre} className="text-bueno">
              {i.carta_nombre} → {i.ficha} · {i.impresiones} impresión(es) aceptada(s)
              {i.homonima && <span className="text-medio"> · hay una carta con el mismo nombre: fuera de Card Kingdom solo cuenta el set de tokens</span>}
            </li>
          ))}
          {resumen.fallidos.map((f) => <li key={f.carta_nombre} className="text-medio">{f.carta_nombre}: {f.motivo}</li>)}
        </ul>
      )}
      <div className="overflow-x-auto">
        <table className="w-full min-w-[640px] text-sm">
          <thead className="text-left text-xs text-tenue">
            <tr className="border-b border-borde">
              <th className="py-2 pr-2 font-medium">Token</th>
              <th className="py-2 pr-2 font-medium">Qué es</th>
              <th className="py-2 pr-2 font-medium">Generado por</th>
              <th className="py-2 pr-2 font-medium">Impresiones</th>
              <th className="py-2" />
            </tr>
          </thead>
          <tbody>
            {data?.tokens.map((t) => {
              const propias = data.impresiones.filter((i) => i.carta_nombre === t.carta_nombre)
              return [
                <tr key={t.carta_nombre} className="border-b border-borde/70">
                  <td className="py-1.5 pr-2 font-medium">{t.carta_nombre}{t.homonimo && <Insignia tono="medio" className="ml-1.5">homónimo</Insignia>}</td>
                  <td className="py-1.5 pr-2 text-suave">{t.ficha || '—'}</td>
                  <td className="py-1.5 pr-2 text-suave">{t.generado_por || '—'}</td>
                  <td className="py-1.5 pr-2">
                    {t.impresiones_total ? (
                      <button type="button" className="text-acento hover:underline" onClick={() => setAbierto(abierto === t.carta_nombre ? null : t.carta_nombre)}>
                        {t.impresiones_aceptadas} de {t.impresiones_total}
                      </button>
                    ) : <span className="text-tenue" title="Sin impresiones declaradas: compite por precio">—</span>}
                  </td>
                  <td className="py-1.5 text-right">
                    <Boton
                      tamano="sm" variante="fantasma" icono={<RefreshCw className="size-3.5" />}
                      cargando={identificar.isPending && (identificar.variables?.cuerpo as { nombres?: string[] })?.nombres?.[0] === t.carta_nombre}
                      onClick={() => identificar.mutate({ metodo: 'POST', ruta: 'tokens/identificar', cuerpo: { nombres: [t.carta_nombre] } })}
                    >
                      Volver a identificar
                    </Boton>
                  </td>
                </tr>,
                abierto === t.carta_nombre && (
                  <tr key={`${t.carta_nombre}-impresiones`} className="border-b border-borde/70 bg-superficie-2">
                    <td colSpan={5} className="px-3 py-2">
                      <p className="mb-1 text-xs text-tenue">Cada fila es una impresión que sí es el token. Destilda las que no quieras.</p>
                      <div className="flex flex-wrap gap-2">
                        {propias.map((i) => (
                          <label key={i.id} className="flex items-center gap-2 rounded-md border border-borde bg-superficie px-2 py-1 text-xs">
                            <input
                              type="checkbox" checked={i.aceptada} className="accent-[var(--acento)]"
                              onChange={(e) => escribir.mutate({ metodo: 'PATCH', ruta: `tokens/impresiones/${i.id}`, cuerpo: { aceptada: e.target.checked } })}
                            />
                            <span className="font-medium uppercase">{i.set_code}</span>
                            <span className="text-suave">{i.set_nombre}{i.padre && ` · padre ${i.padre.toUpperCase()}`}{i.numero && ` · #${i.numero}`}</span>
                          </label>
                        ))}
                      </div>
                    </td>
                  </tr>
                ),
              ]
            })}
          </tbody>
        </table>
        {data && data.tokens.length === 0 && <p className="py-6 text-center text-sm text-tenue">No hay tokens activos en la wishlist.</p>}
      </div>
    </Bloque>
  )
}
