"""
Caché de lo que la API lee de la base, invalidado por la propia base.

El dashboard de Streamlit cacheaba con un TTL de 60 s: cada minuto volvía a
pagar el historial completo (16 s el 2026-10-04), y aun así podía mostrar un
snapshot viejo durante ese minuto. Ninguna de las dos cosas hace falta, porque
los datos solo cambian cuando alguien escribe en la base: el pipeline al cerrar
una corrida (aunque la lance la tarea programada, otro proceso), la propia API
al guardar configuración, o el dashboard viejo mientras convivan.

SQLite lo dice gratis: `PRAGMA data_version` cambia cada vez que **otra**
conexión confirma una escritura. Una conexión vigía dedicada lo consulta en cada
pedido —microsegundos— y, si cambió, se descarta todo lo memorizado. Las
escrituras de la API pasan por otras conexiones del pool, así que también
cuentan.

Además hay un hilo que mira ese número cada pocos segundos y precalienta el
snapshot y la serie con los parámetros por defecto: la primera visita después
de una corrida encuentra todo listo en vez de esperar la carga.
"""

import sqlite3
import threading
from collections import OrderedDict
from datetime import date
from pathlib import Path
from typing import Any, Callable, Hashable, Optional

import pandas as pd
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from src.db.entregas import es_del_administrador
from src.analytics import (
    CANASTA_CARTAS,
    DIAS_HISTORIAL,
    TOLERANCIA_PREFERENCIA,
    cargar_cobertura,
    cargar_historial,
    cargar_precios_vigentes,
    resumen_historico,
    serie_mejor_oferta,
)
from src.db import TasaCambioNoDisponible, fichas_de_tokens, obtener_tasa_vigente
from src.utils.logger import get_logger

logger = get_logger(__name__)

# Cuántos resultados parametrizados (serie por canasta y tolerancia, etc.) se
# guardan. Mover un slider crea una entrada nueva; sin tope crecería sin fin.
MAXIMO_ENTRADAS = 48

# Cada cuánto mira el hilo vigía si la base cambió. La corrida tarda ~30 min:
# unos segundos de demora en enterarse no se notan.
SEGUNDOS_VIGILANCIA = 5.0


def _ruta_sqlite(engine: Engine) -> Optional[str]:
    """Ruta del archivo SQLite del motor, o None si no es un archivo."""
    if engine.url.get_backend_name() != "sqlite":
        return None
    ruta = engine.url.database
    if not ruta or ruta == ":memory:":
        return None
    return str(Path(ruta).resolve())


class CacheDatos:
    """Lo caro de leer, memorizado mientras la base no cambie."""

    def __init__(self, engine: Engine, sesiones: Optional[sessionmaker] = None) -> None:
        self.engine = engine
        self.sesiones = sesiones or sessionmaker(bind=engine)
        self._memo: "OrderedDict[Hashable, Any]" = OrderedDict()
        self._lock = threading.RLock()
        self._lock_vigia = threading.Lock()
        self._version: Optional[int] = None
        self._vigia: Optional[sqlite3.Connection] = None
        ruta = _ruta_sqlite(engine)
        if ruta is not None:
            self._vigia = sqlite3.connect(ruta, check_same_thread=False)
        self._hilo: Optional[threading.Thread] = None
        self._detener = threading.Event()

    # -- Invalidación ----------------------------------------------------
    def version(self) -> Optional[int]:
        """`PRAGMA data_version` de la conexión vigía (None sin SQLite)."""
        if self._vigia is None:
            return None
        with self._lock_vigia:
            return int(self._vigia.execute("PRAGMA data_version").fetchone()[0])

    def _validar(self) -> bool:
        """Descarta lo memorizado si la base cambió. True si lo descartó."""
        actual = self.version()
        with self._lock:
            if actual is not None and actual == self._version:
                return False
            cambio = self._version is not None
            self._version = actual
            self._memo.clear()
        if cambio:
            logger.info("La base cambió: se descarta el caché de la API.")
        return cambio

    def invalidar(self) -> None:
        """Olvida todo. Para escrituras que la vigía no ve (sin SQLite)."""
        with self._lock:
            self._memo.clear()

    def obtener(self, clave: Hashable, calcular: Callable[[], Any]) -> Any:
        """El valor memorizado bajo `clave`, o lo calcula y lo guarda.

        Un solo cálculo a la vez: es una app de un usuario, y dos pedidos que
        llegan juntos pidiendo el historial no tienen que cargarlo dos veces.
        """
        self._validar()
        with self._lock:
            if clave in self._memo:
                self._memo.move_to_end(clave)
                return self._memo[clave]
            valor = calcular()
            self._memo[clave] = valor
            while len(self._memo) > MAXIMO_ENTRADAS:
                self._memo.popitem(last=False)
            return valor

    # -- Datos -----------------------------------------------------------
    def snapshot(self, persona: Optional[str] = None) -> pd.DataFrame:
        """Snapshot vigente: la última corrida sana de cada tienda (Reglas #2).

        Con `persona`, el que ve ella: su entrega en cada tienda y sus rechazos (2026-12-07).
        Sin persona (o el administrador), el del administrador, que es el que se precalienta.
        """
        if es_del_administrador(persona):
            return self.obtener("snapshot", lambda: cargar_precios_vigentes(self.engine))
        return self.obtener(("snapshot", persona), lambda: cargar_precios_vigentes(self.engine, persona=persona))

    def tasa(self) -> Optional[float]:
        """Tasa CLP/USD vigente hoy, o None si no hay ninguna (Reglas #3)."""
        def _leer() -> Optional[float]:
            with self.sesiones() as sesion:
                try:
                    return float(obtener_tasa_vigente(sesion))
                except TasaCambioNoDisponible:
                    return None
        return self.obtener(("tasa", date.today()), _leer)

    def fichas(self) -> dict:
        """Qué es cada token ("Plant 0/2 · Token Creature — Plant")."""
        def _leer() -> dict:
            with self.sesiones() as sesion:
                return fichas_de_tokens(sesion)
        return self.obtener("fichas", _leer)

    # La historia, como el snapshot, es la que ve una persona (2026-12-07): con su entrega y sus
    # rechazos. El administrador (persona None) usa las claves de siempre, que se precalientan.
    @staticmethod
    def _de(persona: Optional[str]) -> tuple:
        return () if es_del_administrador(persona) else (persona,)

    def historial(self, dias: Optional[int], persona: Optional[str] = None) -> pd.DataFrame:
        persona = None if es_del_administrador(persona) else persona
        return self.obtener(("historial", dias, *self._de(persona)),
                            lambda: cargar_historial(self.engine, dias=dias, persona=persona))

    def serie(self, dias: Optional[int], tasa: float, canasta: int, tolerancia: float,
              persona: Optional[str] = None) -> pd.DataFrame:
        """Serie diaria del ranking con los mismos parámetros que la vista."""
        return self.obtener(
            ("serie", dias, tasa, canasta, round(tolerancia, 4), *self._de(persona)),
            lambda: serie_mejor_oferta(
                self.historial(dias, persona), tasa_ref=tasa, canasta=canasta, tolerancia=tolerancia
            ),
        )

    def resumen(self, dias: Optional[int], tasa: float, canasta: int, tolerancia: float,
                persona: Optional[str] = None) -> pd.DataFrame:
        """Resumen del período por carta (mínimo, mediana, vs. mínimo...)."""
        def _calcular() -> pd.DataFrame:
            serie = self.serie(dias, tasa, canasta, tolerancia, persona)
            return resumen_historico(serie) if not serie.empty else pd.DataFrame()
        return self.obtener(("resumen", dias, tasa, canasta, round(tolerancia, 4), *self._de(persona)), _calcular)

    def cobertura(self, dias: Optional[int]) -> pd.DataFrame:
        return self.obtener(("cobertura", dias), lambda: cargar_cobertura(self.engine, dias=dias))

    # -- Precalentado ----------------------------------------------------
    def precalentar(self) -> None:
        """Deja listo lo que pide la portada con los parámetros por defecto."""
        try:
            self.snapshot()
            tasa = self.tasa()
            if tasa is not None:
                self.resumen(DIAS_HISTORIAL, tasa, CANASTA_CARTAS, TOLERANCIA_PREFERENCIA)
        except Exception as e:  # El precalentado nunca debe tumbar el servidor.
            logger.warning(f"No se pudo precalentar el caché de la API: {e}")

    def vigilar(self) -> None:
        """Arranca el hilo que precalienta cada vez que la base cambia."""
        if self._vigia is None or self._hilo is not None:
            return

        def _bucle() -> None:
            self.precalentar()
            while not self._detener.wait(SEGUNDOS_VIGILANCIA):
                if self._validar():
                    self.precalentar()

        self._hilo = threading.Thread(target=_bucle, name="vigia-cache", daemon=True)
        self._hilo.start()

    def cerrar(self) -> None:
        self._detener.set()
        if self._hilo is not None:
            self._hilo.join(timeout=SEGUNDOS_VIGILANCIA * 2)
        if self._vigia is not None:
            self._vigia.close()
            self._vigia = None


def sesion_de(cache: CacheDatos) -> Session:
    """Una sesión nueva sobre la misma base del caché."""
    return cache.sesiones()
