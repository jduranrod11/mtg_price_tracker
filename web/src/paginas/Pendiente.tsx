// Las secciones que todavía no se migraron: siguen en el dashboard de
// Streamlit mientras tanto, que convive con esta app sobre la misma base.

import { Construction } from 'lucide-react'

import { Tarjeta } from '../componentes/ui/base'

export function Pendiente({ titulo, descripcion }: { titulo: string; descripcion: string }) {
  return (
    <Tarjeta className="mx-auto mt-10 max-w-xl p-8 text-center">
      <Construction className="mx-auto size-8 text-medio" />
      <h1 className="mt-3 text-lg font-semibold">{titulo}</h1>
      <p className="mt-1 text-sm text-suave">{descripcion}</p>
      <p className="mt-4 text-sm text-suave">
        Mientras se migra, sigue disponible en el dashboard anterior:
      </p>
      <code className="mt-2 inline-block rounded-md bg-superficie-2 px-3 py-1.5 text-sm">uv run streamlit run dashboard.py</code>
    </Tarjeta>
  )
}
