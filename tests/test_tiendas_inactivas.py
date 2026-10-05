"""Una tienda desactivada no compite por la mejor oferta.

Caso real (2026-10-04): huntercardtcg quedó desactivada porque bajó sus singles,
pero su último snapshot sano seguía siendo "el vigente" y ganaba cartas en el
carrito y en el optimizador con precios de 45 días. `activa` es configuración:
apagarla la saca también de lo ya cargado, y volver a activarla la recupera.
"""

from sqlalchemy import update

from src.analytics import cargar_cobertura, cargar_historial, cargar_precios_vigentes
from src.db.models import CorridaTienda, Tienda
from tests.test_api import _cliente, _sembrar, base, entorno  # noqa: F401  (fixtures)


def _activar(Sesion, nombre: str, activa: bool) -> None:
    with Sesion() as sesion:
        sesion.execute(update(Tienda).where(Tienda.nombre == nombre).values(activa=activa))
        sesion.commit()


def test_una_tienda_desactivada_sale_del_snapshot_de_la_historia_y_de_la_salud(base):
    engine, Sesion, _ = base
    _sembrar(Sesion)
    with Sesion() as sesion:
        for tienda in sesion.query(Tienda).all():
            sesion.add(CorridaTienda(ejecucion_id="20260915_120000", tienda_id=tienda.id,
                                     cartas_buscadas=2, cartas_con_oferta=1, ofertas=1))
        sesion.commit()

    _activar(Sesion, "catlotus.cl", False)
    assert "catlotus.cl" not in set(cargar_precios_vigentes(engine)["Tienda"])
    assert "catlotus.cl" not in set(cargar_historial(engine, dias=None)["Tienda"])
    assert "catlotus.cl" not in set(cargar_cobertura(engine)["Tienda"])

    _activar(Sesion, "catlotus.cl", True)
    assert "catlotus.cl" in set(cargar_precios_vigentes(engine)["Tienda"])


def test_desactivarla_desde_ajustes_la_saca_del_carrito_al_instante(base, entorno):
    with _cliente(base, entorno) as cliente:
        antes = [c["carta"] for c in cliente.get("/api/carrito").json()["cartas"]]
        catlotus = next(t for t in cliente.get("/api/ajustes/tiendas").json() if t["nombre"] == "catlotus.cl")
        cliente.patch(f"/api/ajustes/tiendas/{catlotus['id']}", json={"activa": False})
        despues = cliente.get("/api/carrito").json()

    # Defile solo se vendía en catlotus: sin ella no queda oferta local que elegir.
    assert "Defile" in antes
    assert [c["carta"] for c in despues["cartas"]] == ["Sol Ring"]
    assert "catlotus.cl" not in despues["opciones"]["tiendas"]
