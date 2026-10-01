"""
Siembra el catálogo inicial en la base: tiendas, wishlist y tasa de cambio.

Script de arranque, idempotente: se corre una vez al migrar desde la versión
que tenía el catálogo incrustado en `main.py`, y se puede repetir sin duplicar
nada. Después de esto, la wishlist se administra desde la base
(`src.db.agregar_a_wishlist`, `desactivar_carta`) y no desde el código.

    uv run scripts/sembrar_catalogo.py

Las 117 cartas de abajo son exactamente las que vivían en `CARTAS_TARGET`.
Quedan acá como registro del punto de partida; la fuente de verdad a partir
de ahora es la tabla `dim_wishlist`.
"""

import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.config import TASA_USD_CLP_SEMILLA
from src.db import (
    SessionLocal,
    Tienda,
    Wishlist,
    agregar_a_wishlist,
    historial_tasas,
    registrar_tasa,
    registrar_tienda,
)
from src.db.wishlist import TIPO_TOKEN
from src.utils.tokens import nombre_canonico_token
from src.pipeline import TIENDAS_SEMILLA
from src.utils.logger import get_logger

logger = get_logger(__name__)

# Tiendas que se siembran apagadas: existen en la tabla pero no se consultan.
# huntercardtcg bajó su stock hasta nuevo aviso y respondía 200 con lista vacía.
TIENDAS_INACTIVAS = ("huntercardtcg.com",)

# Fecha de vigencia de la tasa semilla: antecede a todos los datos ya cargados,
# para que ninguna consulta histórica quede sin tasa aplicable.
VIGENCIA_SEMILLA = date(2026, 1, 1)

# nombre de carta (Scryfall) -> mazo
CARTAS_INICIALES = {
    "Akroma's Memorial": "Zhulodok, Void Gorger",
    "All Is Dust": "Zhulodok, Void Gorger",
    "Arch of Orazca": "Zhulodok, Void Gorger",
    "Artisan of Kozilek": "Zhulodok, Void Gorger",
    "Blast Zone": "Zhulodok, Void Gorger",
    "Blasted Landscape": "Zhulodok, Void Gorger",
    "Breaker of Creation": "Zhulodok, Void Gorger",
    "Buried Ruin": "Zhulodok, Void Gorger",
    "Cityscape Leveler": "Zhulodok, Void Gorger",
    "Coldsteel Heart": "Zhulodok, Void Gorger",
    "Darksteel Citadel": "Zhulodok, Void Gorger",
    "Darksteel Monolith": "Zhulodok, Void Gorger",
    "Devourer of Destiny": "Zhulodok, Void Gorger",
    "Eldritch Immunity": "Zhulodok, Void Gorger",
    "Eye of Ugin": "Zhulodok, Void Gorger",
    "Field of Ruin": "Zhulodok, Void Gorger",
    "Forsaken Monument": "Zhulodok, Void Gorger",
    "Fractured Powerstone": "Zhulodok, Void Gorger",
    "H.E.R.B.I.E., Lovable Robot": "Zhulodok, Void Gorger",
    "It That Betrays": "Zhulodok, Void Gorger",
    "Kozilek, the Great Distortion": "Zhulodok, Void Gorger",
    "Manakin": "Zhulodok, Void Gorger",
    "Myr Convert": "Zhulodok, Void Gorger",
    "Page, Loose Leaf": "Zhulodok, Void Gorger",
    "Palladium Myr": "Zhulodok, Void Gorger",
    "Plague Myr": "Zhulodok, Void Gorger",
    "Scavenger Grounds": "Zhulodok, Void Gorger",
    "Solar Transformer": "Zhulodok, Void Gorger",
    "Solemn Simulacrum": "Zhulodok, Void Gorger",
    "Spawnbed Protector": "Zhulodok, Void Gorger",
    "Stonespeaker Crystal": "Zhulodok, Void Gorger",
    "Summon: Bahamut": "Zhulodok, Void Gorger",
    "The Irencrag": "Zhulodok, Void Gorger",
    "Ugin, the Spirit Dragon": "Zhulodok, Void Gorger",
    "Ugin's Labyrinth": "Zhulodok, Void Gorger",
    "Ulamog, the Ceaseless Hunger": "Zhulodok, Void Gorger",
    "Ulamog, the Defiler": "Zhulodok, Void Gorger",
    "Ulamog, the Infinite Gyre": "Zhulodok, Void Gorger",
    "Ultima, Origin of Oblivion": "Zhulodok, Void Gorger",
    "Urza's Cave": "Zhulodok, Void Gorger",
    "Urza's Tower": "Zhulodok, Void Gorger",
    "Vibranium Dynamo": "Zhulodok, Void Gorger",
    "Void Winnower": "Zhulodok, Void Gorger",
    "Volatile Fault": "Zhulodok, Void Gorger",
    "Wastes": "Zhulodok, Void Gorger",
    "Wayfarer's Bauble": "Zhulodok, Void Gorger",
    "Acorn Harvest": "The Unbeatable Squirrel Girl",
    "Avatar Sanctuary": "The Unbeatable Squirrel Girl",
    "Banner of Kinship": "The Unbeatable Squirrel Girl",
    "Beastmaster Ascension": "The Unbeatable Squirrel Girl",
    "Chatter of the Squirrel": "The Unbeatable Squirrel Girl",
    "Chitterspitter": "The Unbeatable Squirrel Girl",
    "Deep Forest Hermit": "The Unbeatable Squirrel Girl",
    "Druid's Call": "The Unbeatable Squirrel Girl",
    "Emerald Medallion": "The Unbeatable Squirrel Girl",
    "Enduring Vitality": "The Unbeatable Squirrel Girl",
    "Essence Warden": "The Unbeatable Squirrel Girl",
    "Firdoch Core": "The Unbeatable Squirrel Girl",
    "Fog": "The Unbeatable Squirrel Girl",
    "Growing Rites of Itlimoc // Itlimoc, Cradle of the Sun": "The Unbeatable Squirrel Girl",
    "Guardian Project": "The Unbeatable Squirrel Girl",
    "Idol of Oblivion": "The Unbeatable Squirrel Girl",
    "Jaheira, Friend of the Forest": "The Unbeatable Squirrel Girl",
    "Mana Reflection": "The Unbeatable Squirrel Girl",
    "Nature's Lore": "The Unbeatable Squirrel Girl",
    "Noxious Newt": "The Unbeatable Squirrel Girl",
    "Ohran Frostfang": "The Unbeatable Squirrel Girl",
    "Patchwork Banner": "The Unbeatable Squirrel Girl",
    "Primal Rage": "The Unbeatable Squirrel Girl",
    "Quest for Renewal": "The Unbeatable Squirrel Girl",
    "Rootcast Apprenticeship": "The Unbeatable Squirrel Girl",
    "Sakura-Tribe Elder": "The Unbeatable Squirrel Girl",
    "Scurrid Colony": "The Unbeatable Squirrel Girl",
    "Scurry of Squirrels": "The Unbeatable Squirrel Girl",
    "Search for Tomorrow": "The Unbeatable Squirrel Girl",
    "Seedborn Muse": "The Unbeatable Squirrel Girl",
    "Selfless Safewright": "The Unbeatable Squirrel Girl",
    "Shamanic Revelation": "The Unbeatable Squirrel Girl",
    "Skullclamp": "The Unbeatable Squirrel Girl",
    "Skyshroud Claim": "The Unbeatable Squirrel Girl",
    "Squirrel Mob": "The Unbeatable Squirrel Girl",
    "Squirrel Sovereign": "The Unbeatable Squirrel Girl",
    "Studious First-Year // Rampant Growth": "The Unbeatable Squirrel Girl",
    "Swarmyard": "The Unbeatable Squirrel Girl",
    "Tippy-Toe, Terrific Partner": "The Unbeatable Squirrel Girl",
    "Tribute to the World Tree": "The Unbeatable Squirrel Girl",
    "Triumph of the Hordes": "The Unbeatable Squirrel Girl",
    "Verdant Command": "The Unbeatable Squirrel Girl",
    "Dark Deal": "Sheoldred, the Apocalypse",
    "Defile": "Sheoldred, the Apocalypse",
    "Elder Brain": "Sheoldred, the Apocalypse",
    "Eldritch Pact": "Sheoldred, the Apocalypse",
    "Erebos, God of the Dead": "Sheoldred, the Apocalypse",
    "Fate Unraveler": "Sheoldred, the Apocalypse",
    "Feed the Swarm": "Sheoldred, the Apocalypse",
    "Feign Death": "Sheoldred, the Apocalypse",
    "Geier Reach Sanitarium": "Sheoldred, the Apocalypse",
    "Gixian Puppeteer": "Sheoldred, the Apocalypse",
    "Greed": "Sheoldred, the Apocalypse",
    "Malakir Rebirth // Malakir Mire": "Sheoldred, the Apocalypse",
    "Marauding Blight-Priest": "Sheoldred, the Apocalypse",
    "Master of the Feast": "Sheoldred, the Apocalypse",
    "Mutilate": "Sheoldred, the Apocalypse",
    "Not Dead After All": "Sheoldred, the Apocalypse",
    "Ob Nixilis, the Hate-Twisted": "Sheoldred, the Apocalypse",
    "Psychosis Crawler": "Sheoldred, the Apocalypse",
    "Rankle, Master of Pranks": "Sheoldred, the Apocalypse",
    "Read the Bones": "Sheoldred, the Apocalypse",
    "Sanguine Bond": "Sheoldred, the Apocalypse",
    "Scrawling Crawler": "Sheoldred, the Apocalypse",
    "Seizan, Perverter of Truth": "Sheoldred, the Apocalypse",
    "Sheoldred's Edict": "Sheoldred, the Apocalypse",
    "Sign in Blood": "Sheoldred, the Apocalypse",
    "Snuff Out": "Sheoldred, the Apocalypse",
    "Undying Malice": "Sheoldred, the Apocalypse",
    "Vito, Thorn of the Dusk Rose": "Sheoldred, the Apocalypse",
    "Witch of the Moors": "Sheoldred, the Apocalypse",
}


# Tokens y emblemas iniciales: nombre pelado (o con ` // ` si es de doble
# cara) -> cartas que lo generan. `agregar_a_wishlist` les pone la marca
# ("Bird Token") y los deja sin mazo: no pertenecen a ninguno.
TOKENS_INICIALES = {
    "Bird": "Swan Song",
    "Otter": "Ral, Crackling Wit",
    "Ral, Crackling Wit Emblem": "Ral, Crackling Wit",
    "Eldrazi Scion": "Spawnbed Protector, Warping Wail",
    "Eldrazi Spawn": "Glaring Fleshraker",
    "Copy": "Shredder, Shadow Master",
}


def sembrar_tiendas(session) -> tuple[int, int]:
    """Registra las tiendas que falten. Devuelve (nuevas, ya existentes)."""
    existentes = {t.url_base.rstrip("/") for t in session.query(Tienda).all()}

    nuevas = 0
    for url in TIENDAS_SEMILLA:
        if url.rstrip("/") in existentes:
            continue
        activa = not any(dominio in url for dominio in TIENDAS_INACTIVAS)
        registrar_tienda(session, url, activa=activa)
        nuevas += 1

    return nuevas, len(TIENDAS_SEMILLA) - nuevas


def sembrar_wishlist(session) -> tuple[int, int]:
    """Inserta las cartas que falten. Devuelve (insertadas, ya existentes)."""
    existentes = {
        nombre for (nombre,) in session.query(Wishlist.carta_nombre).all()
    }

    nuevas = [
        Wishlist(carta_nombre=nombre, mazo=mazo, activa=True)
        for nombre, mazo in CARTAS_INICIALES.items()
        if nombre not in existentes
    ]
    session.add_all(nuevas)
    session.commit()

    return len(nuevas), len(CARTAS_INICIALES) - len(nuevas)


def sembrar_tokens(session) -> tuple[int, int]:
    """Inserta los tokens que falten. Devuelve (insertados, ya existentes).

    Pasa por `agregar_a_wishlist` y no por `Wishlist(...)` directo para que el
    nombre quede canonizado igual que desde el dashboard.
    """
    existentes = {
        nombre for (nombre,) in session.query(Wishlist.carta_nombre).all()
    }

    insertados = 0
    for nombre, generado_por in TOKENS_INICIALES.items():
        if nombre_canonico_token(nombre) in existentes:
            continue
        agregar_a_wishlist(session, nombre, tipo=TIPO_TOKEN, generado_por=generado_por)
        insertados += 1

    return insertados, len(TOKENS_INICIALES) - insertados


def sembrar_tasa(session) -> None:
    """Deja una tasa inicial solo si la tabla está vacía.

    No pisa el historial: si ya hay tasas registradas, las respeta tal cual.
    """
    if historial_tasas(session):
        logger.info("`dim_tasa_cambio` ya tiene historial, no se siembra nada.")
        return

    registrar_tasa(session, VIGENCIA_SEMILLA, TASA_USD_CLP_SEMILLA)


def main() -> None:
    with SessionLocal() as session:
        tiendas_nuevas, tiendas_previas = sembrar_tiendas(session)
        logger.info(
            f"Tiendas sembradas: {tiendas_nuevas} nuevas, {tiendas_previas} ya estaban."
        )

        insertadas, existentes = sembrar_wishlist(session)
        logger.info(
            f"Wishlist sembrada: {insertadas} cartas nuevas, "
            f"{existentes} ya estaban ({len(CARTAS_INICIALES)} en el catálogo inicial)."
        )
        tokens_nuevos, tokens_previos = sembrar_tokens(session)
        logger.info(
            f"Tokens sembrados: {tokens_nuevos} nuevos, {tokens_previos} ya estaban "
            f"({len(TOKENS_INICIALES)} en el catálogo inicial)."
        )
        sembrar_tasa(session)

        activas = session.query(Wishlist).filter_by(activa=True).count()
        tiendas_activas = session.query(Tienda).filter_by(activa=True).count()
        logger.info(
            f"Total activo: {activas} cartas en `dim_wishlist`, "
            f"{tiendas_activas} tiendas en `dim_tiendas`."
        )


if __name__ == "__main__":
    main()
