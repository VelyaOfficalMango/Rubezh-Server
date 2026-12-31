"""Лут: подбор, дроп при смерти, выпадение из ящиков, аирдропы.

Портировано из tryConsumeItem / autoPickupLoot / dropActorLoot / rollLootSafe /
updateAirdrops оригинального движка.
"""
from __future__ import annotations

import math
import random
from typing import TYPE_CHECKING

import config

if TYPE_CHECKING:
    from actors import Actor
    from engine import Room


def try_consume_item(room: "Room", a: "Actor", item: dict, force_weapon_swap: bool) -> bool:
    """Порт tryConsumeItem — правила подбора. True = предмет взят."""
    iid = item["itemId"]
    if iid in ("ammo_9mm", "ammo_556", "ammo_762", "ammo_12ga"):
        t = iid[5:]
        cap = config.ammo_cap(t, a.pack)
        if a.ammo[t] >= cap:
            return False
        a.ammo[t] = min(cap, a.ammo[t] + item["count"])
        return True
    if iid in ("bandage", "medkit", "soda", "painkiller", "frag", "smoke", "molotov"):
        cap = config.med_cap(iid, a.pack)
        if a.meds[iid] >= cap:
            return False
        a.meds[iid] = min(cap, a.meds[iid] + item["count"])
        if iid == "frag" and not a.slots[3]:
            a.slots[3] = {"weaponId": "frag", "ammoInMag": 1}
        return True
    if iid.startswith("vest"):
        lvl = int(iid[4:])
        if lvl <= a.vest:
            return False
        a.vest = lvl
        return True
    if iid.startswith("helmet"):
        lvl = int(iid[6:])
        if lvl <= a.helmet:
            return False
        a.helmet = lvl
        return True
    if iid.startswith("pack"):
        lvl = int(iid[4:])
        if lvl <= a.pack:
            return False
        a.pack = lvl
        return True
    if iid in ("scope2", "scope4"):
        sc = 4 if iid == "scope4" else 2
        if sc <= a.scope:
            return False
        a.scope = sc
        return True
    if config.is_weapon_item(iid):
        w = config.WEAPONS[iid]
        if not a.slots[0]:
            a.slots[0] = {"weaponId": iid, "ammoInMag": w["magSize"]}
            if a.active_slot == 2:
                a.active_slot = 0
            return True
        if not a.slots[1]:
            if a.slots[0]["weaponId"] == iid:
                return False
            a.slots[1] = {"weaponId": iid, "ammoInMag": w["magSize"]}
            return True
        if force_weapon_swap:
            swap_slot = a.active_slot if a.active_slot in (0, 1) else 0
            old = a.slots[swap_slot]
            if old:
                room.drop_loot(old["weaponId"], a.x, a.y, 1, backward=True)
                # вернуть патроды из магазина в запас
                ow = config.WEAPONS.get(old["weaponId"])
                if ow and ow.get("ammoType"):
                    a.ammo[ow["ammoType"]] += old["ammoInMag"]
            a.slots[swap_slot] = {"weaponId": iid, "ammoInMag": w["magSize"]}
            return True
        return False
    return False


def auto_pickup(room: "Room", a: "Actor"):
    """Порт autoPickupLoot — автоматический подбор в радиусе."""
    r = a.radius + 26
    for item in list(room.loot_near(a, r)):
        if abs(item["x"] - a.x) > r or abs(item["y"] - a.y) > r:
            continue
        if try_consume_item(room, a, item, False):
            room.remove_loot(item)
            room.event_pickup(a, item)


def interact_pickup(room: "Room", a: "Actor"):
    """Порт tryPlayerInteract — принудительный подбор/обмен оружия по F."""
    best = None
    best_dist = 66.0
    for item in room.loot:
        d = math.hypot(a.x - item["x"], a.y - item["y"])
        if d < best_dist:
            best_dist = d
            best = item
    if best is not None:
        if try_consume_item(room, a, best, True):
            room.remove_loot(best)
            room.event_pickup(a, best)


def roll_loot_safe(tier: str, rng: random.Random) -> list[dict]:
    """Порт rollLootSafe — выпадение из ящиков/бочек."""
    drops: list[dict] = []
    r = rng.random()
    if tier == "ammo":
        c = rng.random()
        if c < 0.28:
            drops.append({"itemId": "ammo_9mm", "count": 30})
        elif c < 0.56:
            drops.append({"itemId": "ammo_556", "count": 30})
        elif c < 0.82:
            drops.append({"itemId": "ammo_762", "count": 30})
        else:
            drops.append({"itemId": "ammo_12ga", "count": 12})
        if rng.random() < 0.38:
            drops.append({"itemId": "frag", "count": 1})
        if rng.random() < 0.42:
            drops.append({"itemId": "smoke", "count": 1})
        if rng.random() < 0.2:
            drops.append({"itemId": "molotov", "count": 1})
        if rng.random() < 0.45:
            drops.append({"itemId": "bandage", "count": 2})
        return drops
    if tier == "bunker":
        if r < 0.22:
            drops += [{"itemId": "awm", "count": 1}, {"itemId": "ammo_762", "count": 20}]
        elif r < 0.4:
            drops += [{"itemId": "m249", "count": 1}, {"itemId": "ammo_556", "count": 60}]
        elif r < 0.56:
            drops += [{"itemId": "svd", "count": 1}, {"itemId": "ammo_762", "count": 20}]
        elif r < 0.72:
            drops += [{"itemId": "scar", "count": 1}, {"itemId": "ammo_556", "count": 40}]
        elif r < 0.86:
            drops += [{"itemId": "saiga", "count": 1}, {"itemId": "ammo_12ga", "count": 16}]
        else:
            drops += [{"itemId": "dp28", "count": 1}, {"itemId": "ammo_762", "count": 30}]
        g = rng.random()
        if g < 0.35:
            drops.append({"itemId": "vest3", "count": 1})
        elif g < 0.65:
            drops.append({"itemId": "helmet3", "count": 1})
        else:
            drops.append({"itemId": "scope4", "count": 1})
        drops.append({"itemId": "medkit" if rng.random() < 0.5 else "painkiller", "count": 1})
        return drops
    # tier "wood"
    if r < 0.1:
        drops += [{"itemId": "ak47", "count": 1}, {"itemId": "ammo_762", "count": 30}]
    elif r < 0.2:
        drops += [{"itemId": "m416", "count": 1}, {"itemId": "ammo_556", "count": 30}]
    elif r < 0.28:
        drops += [{"itemId": "scar", "count": 1}, {"itemId": "ammo_556", "count": 30}]
    elif r < 0.36:
        drops += [{"itemId": "vector", "count": 1}, {"itemId": "ammo_9mm", "count": 30}]
    elif r < 0.44:
        drops += [{"itemId": "mp5", "count": 1}, {"itemId": "ammo_9mm", "count": 30}]
    elif r < 0.52:
        drops += [{"itemId": "m870", "count": 1}, {"itemId": "ammo_12ga", "count": 12}]
    elif r < 0.6:
        drops += [{"itemId": "mp220", "count": 1}, {"itemId": "ammo_12ga", "count": 12}]
    elif r < 0.67:
        drops += [{"itemId": "saiga", "count": 1}, {"itemId": "ammo_12ga", "count": 14}]
    elif r < 0.74:
        drops += [{"itemId": "mosin", "count": 1}, {"itemId": "ammo_762", "count": 15}]
    elif r < 0.79:
        drops += [{"itemId": "svd", "count": 1}, {"itemId": "ammo_762", "count": 15}]
    elif r < 0.83:
        drops += [{"itemId": "deagle", "count": 1}, {"itemId": "ammo_762", "count": 15}]
    elif r < 0.86:
        drops += [{"itemId": "awm", "count": 1}, {"itemId": "ammo_762", "count": 10}]
    else:
        drops.append({"itemId": rng.choice(["ammo_9mm", "ammo_556", "ammo_762"]), "count": 30})
    g = rng.random()
    if g < 0.14:
        drops.append({"itemId": "vest1" if rng.random() < 0.75 else "vest2", "count": 1})
    elif g < 0.27:
        drops.append({"itemId": "helmet1" if rng.random() < 0.75 else "helmet2", "count": 1})
    elif g < 0.39:
        drops.append({"itemId": "pack1" if rng.random() < 0.7 else "pack2", "count": 1})
    elif g < 0.49:
        drops.append({"itemId": "scope2" if rng.random() < 0.75 else "scope4", "count": 1})
    elif g < 0.66:
        drops.append({"itemId": "bandage", "count": 2})
    elif g < 0.76:
        drops.append({"itemId": "soda", "count": 1})
    elif g < 0.86:
        drops.append({"itemId": "smoke", "count": 1})
    elif g < 0.94:
        drops.append({"itemId": "molotov", "count": 1})
    else:
        drops.append({"itemId": "frag", "count": 1})
    return drops


def drop_actor_loot(room: "Room", a: "Actor"):
    """Порт dropActorLoot — что выпадает при смерти (точно как в оригинале)."""
    for i in (0, 1):
        sl = a.slots[i]
        if sl and sl["weaponId"] not in ("fists", "frag"):
            room.drop_loot(sl["weaponId"], a.x, a.y, 1)
    if a.ammo["9mm"] > 0:
        room.drop_loot("ammo_9mm", a.x, a.y, min(60, a.ammo["9mm"]))
    if a.ammo["556"] > 0:
        room.drop_loot("ammo_556", a.x, a.y, min(60, a.ammo["556"]))
    if a.ammo["762"] > 0:
        room.drop_loot("ammo_762", a.x, a.y, min(60, a.ammo["762"]))
    if a.ammo["12ga"] > 0:
        room.drop_loot("ammo_12ga", a.x, a.y, min(20, a.ammo["12ga"]))
    if a.meds["bandage"] > 0:
        room.drop_loot("bandage", a.x, a.y, min(4, a.meds["bandage"]))
    if a.meds["medkit"] > 0:
        room.drop_loot("medkit", a.x, a.y, 1)
    if a.meds["soda"] > 0:
        room.drop_loot("soda", a.x, a.y, min(2, a.meds["soda"]))
    if a.meds["frag"] > 0:
        room.drop_loot("frag", a.x, a.y, min(2, a.meds["frag"]))
    if a.meds["smoke"] > 0:
        room.drop_loot("smoke", a.x, a.y, min(2, a.meds["smoke"]))
    if a.meds["molotov"] > 0:
        room.drop_loot("molotov", a.x, a.y, min(2, a.meds["molotov"]))
    if a.vest > 0:
        room.drop_loot(f"vest{a.vest}", a.x, a.y, 1)
    if a.helmet > 0:
        room.drop_loot(f"helmet{a.helmet}", a.x, a.y, 1)
    if a.pack > 0:
        room.drop_loot(f"pack{a.pack}", a.x, a.y, 1)
    if a.scope == 4:
        room.drop_loot("scope4", a.x, a.y, 1)
    elif a.scope == 2:
        room.drop_loot("scope2", a.x, a.y, 1)


def bot_wants_loot(b: "Actor", item_id: str) -> bool:
    """Порт botWantsLoot — нужен ли предмет боту."""
    if item_id.startswith("ammo_"):
        t = item_id[5:]
        return b.ammo.get(t, 0) < config.ammo_cap(t, b.pack) - 10
    if item_id in ("bandage", "medkit", "soda", "painkiller", "frag", "smoke", "molotov"):
        return b.meds[item_id] < config.med_cap(item_id, b.pack)
    if item_id.startswith("vest"):
        return int(item_id[4:]) > b.vest
    if item_id.startswith("helmet"):
        return int(item_id[6:]) > b.helmet
    if item_id.startswith("pack"):
        return int(item_id[4:]) > b.pack
    if item_id in ("scope2", "scope4"):
        return (4 if item_id == "scope4" else 2) > b.scope
    if config.is_weapon_item(item_id):
        s0 = b.slots[0]["weaponId"] if b.slots[0] else None
        s1 = b.slots[1]["weaponId"] if b.slots[1] else None
        powers = [config.weapon_power(s) for s in (s0, s1) if s]
        return not b.slots[0] or not b.slots[1] or (
            config.weapon_power(item_id) > min(powers) + 0.4)
    return False


def airdrop_items(rng: random.Random) -> list[dict]:
    """Порт содержимого аирдропа."""
    return [
        {"itemId": rng.choice(["awm", "m249", "svd", "scar"]), "count": 1},
        {"itemId": "ammo_762", "count": 40},
        {"itemId": "ammo_556", "count": 50},
        {"itemId": "vest3" if rng.random() < 0.5 else "helmet3", "count": 1},
        {"itemId": "scope4", "count": 1},
        {"itemId": "medkit", "count": 1},
        {"itemId": "smoke", "count": 2},
        {"itemId": "molotov", "count": 1},
    ]
