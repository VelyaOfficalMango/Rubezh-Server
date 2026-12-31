"""Игровая конфигурация, распарсенная из оригинального rubezh-io.html.

Значения берутся из data/game_config.json (генерируется tools/parse_game_config.py),
поэтому онлайн-баланс полностью совпадает с оригинальной игрой.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

_CONFIG_PATH = Path(__file__).resolve().parent / "game_config.json"

_raw: dict[str, Any] = json.loads(_CONFIG_PATH.read_text(encoding="utf-8"))

# ---------------------------------------------------------------- оружие

WEAPONS: dict[str, dict] = _raw["WEAPONS"]
ITEM_LABELS: dict[str, str] = _raw["ITEM_LABELS"]
KNIVES: dict[str, dict] = _raw["KNIVES"]

_WEAPON_IDS = set(WEAPONS)
_AMMO_IDS = {"ammo_9mm": "9mm", "ammo_556": "556", "ammo_762": "762", "ammo_12ga": "12ga"}
_MED_IDS = {"bandage", "medkit", "soda", "painkiller", "frag", "smoke", "molotov"}

BASE_AMMO_CAP: dict[str, int] = {k: int(v) for k, v in _raw["BASE_AMMO_CAP"].items()}
PACK_AMMO_MULT: list[float] = [float(x) for x in _raw["PACK_AMMO_MULT"]]
PACK_MED_CAP: list[dict[str, int]] = [
    {k: int(v) for k, v in tier.items()} for tier in _raw["PACK_MED_CAP"]
]
VEST_REDUCTION: list[float] = [float(x) for x in _raw["VEST_REDUCTION"]]
HELMET_REDUCTION: list[float] = [float(x) for x in _raw["HELMET_REDUCTION"]]
AMMO_COLORS: dict[str, str] = _raw["AMMO_COLORS"]

STORM_PHASES: list[dict] = _raw["STORM_PHASES"]
BOT_NAMES: list[str] = _raw["BOT_NAMES"]
BOT_COLORS: list[str] = _raw["BOT_COLORS"]
FUN_THEMES: dict[str, dict] = _raw["FUN_THEMES"]
FUN_MAPS: list[dict] = _raw["FUN_MAPS"]
MODE_OPTIONS: list[dict] = _raw["MODE_OPTIONS"]

# ---------------------------------------------------------------- мир

WORLD_SIZE = 20000
PIXELS_PER_KM = WORLD_SIZE / 10
ACTOR_RADIUS = 19
ACTOR_MAX_HP = 100
OBS_CELL = 500  # размер ячейки сетки препятствий (как в клиенте)

SHOTGUN_WEAPONS = {"aa12", "m870", "saiga", "mp220"}
SNIPER_WEAPONS = {"mosin", "awm", "svd", "gauss"}


def is_weapon_item(item_id: str) -> bool:
    return item_id in _WEAPON_IDS and item_id not in ("fists",)


def is_shotgun(weapon_id: str) -> bool:
    return weapon_id in SHOTGUN_WEAPONS


def is_sniper(weapon_id: str) -> bool:
    return weapon_id in SNIPER_WEAPONS


def ammo_cap(ammo_type: str, pack_level: int) -> int:
    base = BASE_AMMO_CAP.get(ammo_type, 0)
    mult = PACK_AMMO_MULT[min(pack_level, len(PACK_AMMO_MULT) - 1)]
    return int(base * mult)


def med_cap(kind: str, pack_level: int) -> int:
    tier = PACK_MED_CAP[min(pack_level, len(PACK_MED_CAP) - 1)]
    return tier.get(kind, 0)


def pick_bot_names(count: int, avoid: set[str]) -> list[str]:
    """Имена ботов без повторов (в т.ч. с уже занятыми людьми)."""
    pool = [n for n in BOT_NAMES if n not in avoid]
    out: list[str] = []
    i = 0
    while len(out) < count:
        if i < len(pool):
            out.append(pool[i])
            i += 1
        else:
            out.append(f"Бот-{len(out) + 1}")
    return out


def weapon_power(weapon_id: str) -> float:
    w = WEAPONS.get(weapon_id)
    if not w:
        return 0.0
    dps = w.get("damage", 0) * w.get("fireRate", 1) * max(1, w.get("pellets", 1))
    return math.log2(dps + 1)
