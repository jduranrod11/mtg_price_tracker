import { clp, fechaCorta, haceHoras, porcentaje, tiendaCorta, usd } from './formato'

describe('formatos', () => {
  it('escribe pesos con punto de miles y sin decimales', () => {
    expect(clp(2027492.9)).toBe('$2.027.493')
    expect(clp(null)).toBe('—')
  })

  it('escribe dólares con dos decimales', () => {
    expect(usd(1.99)).toBe('US$1.99')
  })

  it('pone el signo solo a las alzas', () => {
    expect(porcentaje(0.128)).toBe('+13%')
    expect(porcentaje(0)).toBe('0%')
  })

  it('dice la antigüedad en la unidad que se entiende', () => {
    expect(haceHoras(0.25)).toBe('hace 15 min')
    expect(haceHoras(5)).toBe('hace 5 h')
    expect(haceHoras(72)).toBe('hace 3 días')
    expect(haceHoras(null)).toBe('nunca')
  })

  it('una fecha sola no se corre de día por la zona horaria', () => {
    // Medianoche UTC del 4 es el 3 en Chile; una fecha sin hora es el día 4.
    expect(fechaCorta('2026-10-04')).toBe('04-10-2026')
  })

  it('muestra la tienda sin protocolo ni www', () => {
    expect(tiendaCorta('https://www.paytowin.cl')).toBe('paytowin.cl')
  })
})
