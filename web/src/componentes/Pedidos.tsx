// Cuánto se paga de verdad: una fila por PEDIDO (no por tienda), con la
// entrega cobrada una vez por pedido. En el marketplace cada vendedor es un
// pedido aparte (Reglas #7), y por eso pueden ser muchos.

import { Calculator, Truck } from 'lucide-react'

import type { Carrito } from '../api/tipos'
import { clp, tiendaCorta } from '../lib/formato'
import { Boton, Tarjeta } from './ui/base'

export function Pedidos({ carrito, alOptimizar }: { carrito: Carrito; alOptimizar: () => void }) {
  const { pedidos, total, vendedores_marketplace: vendedores } = carrito
  const ordenados = [...pedidos].sort((a, b) => b.total - a.total)

  return (
    <Tarjeta className="flex max-h-[calc(100vh-7rem)] flex-col">
      <header className="flex items-center justify-between border-b border-borde px-4 py-3">
        <h2 className="font-semibold">Pedidos</h2>
        <span className="text-xs text-tenue">{pedidos.length} pedido{pedidos.length === 1 ? '' : 's'}</span>
      </header>
      <ul className="flex-1 divide-y divide-borde/70 overflow-y-auto">
        {ordenados.map((p) => (
          <li key={p.pedido} className="flex items-center justify-between gap-3 px-4 py-2 text-sm">
            <div className="min-w-0">
              <p className="truncate">{tiendaCorta(p.pedido)}</p>
              <p className="flex items-center gap-1 text-xs text-tenue">
                {p.cartas} carta{p.cartas === 1 ? '' : 's'}
                <Truck className="ml-1 size-3" />
                {p.entrega > 0 ? clp(p.entrega) : <span className="text-bueno">gratis</span>}
              </p>
            </div>
            <span className="cifra shrink-0 font-medium">{clp(p.total)}</span>
          </li>
        ))}
      </ul>
      {total && (
        <footer className="space-y-3 border-t border-borde px-4 py-3">
          <div className="cifra flex items-baseline justify-between">
            <span className="text-sm text-suave">Total ({total.cartas} cartas)</span>
            <span className="text-lg font-semibold">{clp(total.total)}</span>
          </div>
          <p className="cifra text-xs text-tenue">
            {clp(total.subtotal)} en cartas + {clp(total.entrega)} en entregas
          </p>
          {vendedores.vendedores > 1 && (
            <p className="text-xs text-medio">
              {vendedores.cartas} cartas vienen de {vendedores.vendedores} vendedores del marketplace
              ({vendedores.sueltos} te venden una sola): cada uno es un pedido con su despacho.
            </p>
          )}
          <Boton variante="secundario" className="w-full" icono={<Calculator className="size-4" />} onClick={alOptimizar}>
            Optimizar pedidos
          </Boton>
        </footer>
      )}
    </Tarjeta>
  )
}
