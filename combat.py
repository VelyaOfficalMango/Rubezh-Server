"""Бой: стрельба, пули, урон, взрывы. Портировано из tryFire / updateBullets /
damageActor / performMeleeHit / triggerExplosion оригинального движка.
"""
from __future__ import annotations

import math
import random
from typing import TYPE_CHECKING

import config
from geom import seg_circle, seg_rect

if TYPE_CHECKING:
    from actors import Actor
    from engine import Room

# отскок доступен этим снайперкам
RICOCHET_WEAPONS = {"awm", "deagle", "mosin", "svd"}


class Bullet:
    __slots__ = ("id", "owner_id", "owner_name", "x", "y", "prev_x", "prev_y",
                 "vx", "vy", "damage", "dist", "max_range", "width", "tracer_len",
                 "color", "ricochets_left", "falloff_start", "knockback",
                 "armor_pierce", "weapon_id", "dead")

    def __init__(self, bullet_id: int, owner: "Actor", x: float, y: float,
                 ang: float, speed: float, w: dict, max_range: float, weapon_id: str):
        self.id = bullet_id
        self.owner_id = owner.id
        self.owner_name = owner.name
        self.x = x
        self.y = y
        self.prev_x = owner.x + math.cos(owner.angle) * 16
        self.prev_y = owner.y + math.sin(owner.angle) * 16
        self.vx = math.cos(ang) * speed
        self.vy = math.sin(ang) * speed
        self.damage = w["damage"]
        self.dist = 0.0
        self.max_range = max_range
        self.width = w.get("tracerWidth", 2)
        self.tracer_len = w.get("tracerLength", 30)
        st = w.get("soundType")
        if st == "sniper":
            self.color = "#e6f7ff" if weapon_id == "awm" else "#fff7c2"
        elif config.is_shotgun(weapon_id):
            self.color = "#ffb74d"
        elif w.get("ammoType") == "556":
            self.color = "#d9ffbf"
        else:
            self.color = "#ffe896"
        self.ricochets_left = 1 if weapon_id in RICOCHET_WEAPONS else 0
        is_shot = config.is_shotgun(weapon_id)
        self.falloff_start = (w["range"] * (0.42 if is_shot else 0.85 if config.is_sniper(weapon_id) else 0.55))
        self.knockback = 72 if is_shot else 190 if weapon_id == "awm" else 95 if weapon_id == "deagle" else 32
        self.armor_pierce = {"awm": 0.55, "svd": 0.35, "mosin": 0.35, "deagle": 0.25}.get(weapon_id, 0.0)
        self.weapon_id = weapon_id
        self.dead = False


class Grenade:
    __slots__ = ("id", "owner_id", "kind", "x", "y", "z", "vx", "vy", "vz",
                 "fuse", "max_fuse", "angle")

    def __init__(self, grenade_id: int, owner: "Actor", kind: str, speed: float, vz: float, fuse: float):
        self.id = grenade_id
        self.owner_id = owner.id
        self.kind = kind
        self.x = owner.x + math.cos(owner.angle) * 24
        self.y = owner.y + math.sin(owner.angle) * 24
        self.z = 14
        self.vx = math.cos(owner.angle) * speed
        self.vy = math.sin(owner.angle) * speed
        self.vz = vz
        self.fuse = fuse
        self.max_fuse = fuse
        self.angle = 0.0


def fire_weapon(room: "Room", a: "Actor", single_click: bool) -> bool:
    """Порт tryFire. Возвращает True, если выстрел/удар произошёл.

    single_click — для неавтоматического оружия (клик мыши как действие).
    """
    if a.fire_cooldown > 0 or a.reload_timer > 0 or not a.alive:
        return False
    a.active_heal = None
    slot = a.slots[a.active_slot]
    if not slot:
        return False
    weapon_id = slot["weaponId"]
    w = config.WEAPONS.get(weapon_id)
    if not w:
        return False

    if weapon_id == "fists":
        knife = config.KNIVES.get(a.knife_id) or config.KNIVES["fists"]
        a.fire_cooldown = 1 / knife["fireRate"]
        a.melee_swing = 1
        a.melee_hand = 1 - a.melee_hand
        room.event_shot(a, "fists")
        perform_melee_hit(room, a, knife["damage"], knife["range"], knife["name"])
        return True

    if w.get("auto") or single_click:
        pass
    else:
        return False  # полуавто ждёт отдельного клика

    if slot["ammoInMag"] <= 0:
        a.start_reload()
        return False
    slot["ammoInMag"] -= 1
    a.fire_cooldown = 1 / w["fireRate"]
    a.recoil_offset = w["recoilKick"]
    a.muzzle_flash = 1
    muzzle_x = a.x + math.cos(a.angle) * (w["barrelLength"] + 6)
    muzzle_y = a.y + math.sin(a.angle) * (w["barrelLength"] + 6)
    a.fired_shots += 1
    room.event_shot(a, weapon_id)

    is_scoped = (not a.is_bot) and bool(a.input.get("ad")) and _can_scope(a)
    scope_mag = _scope_mag(a) if is_scoped else 1.0
    is_shotgun = config.is_shotgun(weapon_id)
    spread_mult = _spread_mult(a, weapon_id, is_scoped, scope_mag)
    a.spread_bloom = min(1.0, a.spread_bloom + (0.16 if w.get("auto") else 0.32))
    rng = room.rng
    for i in range(w["pellets"]):
        if is_shotgun and w["pellets"] > 1:
            base_offset = ((i / (w["pellets"] - 1)) - 0.5) * w["spread"] * spread_mult + (rng.random() - 0.5) * 0.045
        else:
            base_offset = (rng.random() - 0.5) * w["spread"] * spread_mult
        ang = a.angle + base_offset
        if is_shotgun:
            spd = w["bulletSpeed"] * (0.86 + rng.random() * 0.28)
            max_range = w["range"] * (0.82 + rng.random() * 0.28)
        else:
            spd = w["bulletSpeed"] * (0.97 + rng.random() * 0.06)
            max_range = w["range"]
        room.spawn_bullet(Bullet(room.next_bullet_id, a, muzzle_x, muzzle_y, ang, spd, w, max_range, weapon_id))
        room.next_bullet_id += 1
    if slot["ammoInMag"] <= 0 and w.get("ammoType") and a.ammo.get(w["ammoType"], 0) > 0:
        a.start_reload()
    return True


def _can_scope(a: "Actor") -> bool:
    return a.scope and a.scope > 1 and _has_scoped_weapon(a)


def _has_scoped_weapon(a: "Actor") -> bool:
    slot = a.slots[a.active_slot]
    if not slot:
        return False
    wid = slot["weaponId"]
    return wid in ("mosin", "awm", "svd", "gauss")


def _scope_mag(a: "Actor") -> float:
    return float(a.scope) if a.scope > 1 else 1.0


def _spread_mult(a: "Actor", weapon_id: str, is_scoped: bool, scope_mag: float) -> float:
    w = config.WEAPONS[weapon_id]
    if is_scoped:
        base = max(0.18, 0.56 - scope_mag * 0.035)
    elif not a.is_bot:
        base = 1.0
    else:
        base = max(0.8, 1.5 - a.ai_skill * 0.85)
    move_factor = min(1.0, math.hypot(a.vx, a.vy) / 250)
    bloom_weight = 0.3 if is_scoped else (0.6 if not a.is_bot and w.get("auto") else 0.35 if not a.is_bot else 0.5)
    move_weight = (0.3 if is_scoped else 0.55 if not a.is_bot else 0.4)
    if config.is_shotgun(weapon_id):
        move_weight *= 0.5
    return base * (1 + a.spread_bloom * bloom_weight + move_factor * move_weight)


def perform_melee_hit(room: "Room", a: "Actor", damage: float, range_: float, knife_name: str):
    hit_x = a.x + math.cos(a.angle) * (range_ * 0.72)
    hit_y = a.y + math.sin(a.angle) * (range_ * 0.72)
    hit_r = 26.0
    for target in room.actors:
        if target is a or not target.alive:
            continue
        if a.team and target.team == a.team:
            continue
        if math.hypot(target.x - hit_x, target.y - hit_y) < hit_r + target.radius:
            room.damage_actor(target, damage, a, knife_name, is_melee=True)
            break


def update_bullets(room: "Room", dt: float):
    """Порт updateBullets — движение, препятствия, попадания в актёров."""
    bullets = room.bullets
    if not bullets:
        return
    actors = room.actors
    by_id = room.actors_by_id
    for b in bullets:
        if b.dead:
            continue
        px, py = b.x, b.y
        dx, dy = b.vx * dt, b.vy * dt
        step_len = math.hypot(dx, dy)
        remaining = b.max_range - b.dist
        clipped = False
        if step_len > remaining:
            k = max(0.0, remaining) / step_len if step_len > 0 else 0.0
            dx *= k
            dy *= k
            step_len *= k
            clipped = True
        nx, ny = px + dx, py + dy
        b.prev_x, b.prev_y = px, py
        b.x, b.y = nx, ny
        b.dist += step_len
        shooter = by_id.get(b.owner_id)
        best_t = math.inf
        hit_obs = None
        hit_normal = None
        for o in room.obs_grid.query(px + dx * 0.5, py + dy * 0.5, step_len * 0.5 + 190):
            if not o["solid"]:
                continue
            if o["kind"] in ("wall", "crate", "ammo_crate", "bunker_crate") and o.get("w"):
                r = seg_rect(px, py, dx, dy, o["x"] - o["w"] / 2, o["y"] - o["h"] / 2,
                             o["x"] + o["w"] / 2, o["y"] + o["h"] / 2)
                if r and 0 <= r[0] < best_t:
                    best_t = r[0]
                    hit_obs = o
                    hit_normal = (r[1], r[2]) if (r[1] or r[2]) else None
            else:
                t = seg_circle(px, py, dx, dy, o["x"], o["y"], o["radius"])
                if 0 <= t < best_t:
                    best_t = t
                    hit_obs = o
                    hit_normal = None
        hit_actor = None
        for a in actors:
            if not a.alive or a.id == b.owner_id:
                continue
            t = seg_circle(px, py, dx, dy, a.x, a.y, a.radius + 2)
            if t < 0 or t >= best_t:
                continue
            if shooter and shooter.team and a.team == shooter.team:
                continue
            best_t = t
            hit_actor = a
            hit_obs = None
        if hit_actor is not None:
            a = hit_actor
            b.x = px + dx * best_t
            b.y = py + dy * best_t
            weapon_name = _shooter_weapon_name(room, shooter)
            travelled = b.dist - step_len + step_len * best_t
            falloff = 1.0
            if travelled > b.falloff_start:
                falloff = 1 - min(1.0, (travelled - b.falloff_start) / max(1.0, b.max_range - b.falloff_start)) * 0.52
            if shooter is not None:
                shooter.hit_shots += 1
            room.damage_actor(a, b.damage * falloff, shooter, weapon_name, armor_pierce=b.armor_pierce)
            b_speed = math.hypot(b.vx, b.vy) or 1.0
            a.vx += b.vx / b_speed * b.knockback
            a.vy += b.vy / b_speed * b.knockback
            armor_tier = max(a.vest, a.helmet)
            room.event_hit(b.x, b.y, armor_tier, a.hp <= 0, shooter)
            b.dead = True
            continue
        if hit_obs is not None:
            o = hit_obs
            hx, hy = px + dx * best_t, py + dy * best_t
            if o["kind"] in ("rock", "wall"):
                if b.ricochets_left > 0 and room.rng.random() < (0.55 if o["kind"] == "rock" else 0.35):
                    b.ricochets_left -= 1
                    if hit_normal:
                        if hit_normal[0]:
                            b.vx *= -1
                        else:
                            b.vy *= -1
                    elif o["kind"] == "rock":
                        nl = math.hypot(hx - o["x"], hy - o["y"]) or 1
                        nx2, ny2 = (hx - o["x"]) / nl, (hy - o["y"]) / nl
                        dot = b.vx * nx2 + b.vy * ny2
                        b.vx = (b.vx - 2 * dot * nx2) * 0.85
                        b.vy = (b.vy - 2 * dot * ny2) * 0.85
                    else:
                        b.vx *= -1
                        b.vy *= -1
                    b.x, b.y = px, py
                    b.damage *= 0.72
                    room.event_ricochet(hx, hy)
                    continue
                room.event_obs_hit(hx, hy, "stone")
            else:
                room.damage_obstacle(o, b.damage, shooter)
            b.dead = True
            continue
        if clipped or nx < 0 or nx > room.world_size or ny < 0 or ny > room.world_size:
            b.dead = True
    room.bullets = [b for b in bullets if not b.dead]


def _shooter_weapon_name(room: "Room", shooter: "Actor | None") -> str:
    if shooter is not None:
        slot = shooter.slots[shooter.active_slot]
        if slot and slot["weaponId"] in config.WEAPONS:
            return config.WEAPONS[slot["weaponId"]]["name"]
    return "Оружие"


def trigger_explosion(room: "Room", x: float, y: float, radius: float, max_dmg: float,
                      owner: "Actor | None", weapon_name: str):
    """Порт triggerExplosion — гранаты, бочки, бомба."""
    room.event_explosion(x, y, radius)
    for a in list(room.actors):
        if not a.alive:
            continue
        d = math.hypot(a.x - x, a.y - y)
        if d < radius + a.radius:
            falloff = max(0.18, 1 - d / (radius + a.radius))
            room.damage_actor(a, max_dmg * falloff, owner, weapon_name)
            ang = math.atan2(a.y - y, a.x - x)
            a.vx += math.cos(ang) * 280 * falloff
            a.vy += math.sin(ang) * 280 * falloff
    for o in list(room.obs_grid.query(x, y, radius + 60)):
        if not o.get("destructible"):
            continue
        if math.hypot(o["x"] - x, o["y"] - y) < radius + o["radius"]:
            room.damage_obstacle(o, max_dmg * 1.1, owner)


def update_grenades(room: "Room", dt: float):
    """Порт updateGrenades + updateFireZones (урон) + дым."""
    rng = room.rng
    for g in list(room.grenades):
        g.fuse -= dt
        g.angle += dt * 7
        nx, ny = g.x + g.vx * dt, g.y + g.vy * dt
        bounced = False
        for o in room.obs_grid.query(nx, ny, 120):
            if not o["solid"]:
                continue
            if o["kind"] in ("wall", "crate", "ammo_crate", "bunker_crate") and o.get("w"):
                hw, hh = o["w"] / 2 + 8, o["h"] / 2 + 8
                if o["x"] - hw < nx < o["x"] + hw and o["y"] - hh < ny < o["y"] + hh:
                    if g.x <= o["x"] - hw or g.x >= o["x"] + hw:
                        g.vx *= -0.55
                    else:
                        g.vy *= -0.55
                    bounced = True
                    break
            elif math.hypot(nx - o["x"], ny - o["y"]) < o["radius"] + 8:
                ang = math.atan2(g.y - o["y"], g.x - o["x"])
                spd = math.hypot(g.vx, g.vy) * 0.55
                g.vx, g.vy = math.cos(ang) * spd, math.sin(ang) * spd
                bounced = True
                break
        if not bounced:
            g.x, g.y = nx, ny
        if bounced and g.kind == "molotov":
            room.ignite_fire(g.x, g.y, g.owner_id)
            room.remove_grenade(g)
            continue
        g.vz -= 460 * dt
        g.z += g.vz * dt
        if g.z < 0:
            g.z = 0.0
            g.vz = abs(g.vz) * 0.42
            g.vx *= 0.62
            g.vy *= 0.62
            if g.kind == "molotov":
                room.ignite_fire(g.x, g.y, g.owner_id)
                room.remove_grenade(g)
                continue
        g.vx *= 0.42 ** dt
        g.vy *= 0.42 ** dt
        if g.fuse <= 0:
            if g.kind == "molotov":
                room.ignite_fire(g.x, g.y, g.owner_id)
            elif g.kind == "smoke":
                room.spawn_smoke(g.x, g.y)
            else:
                owner = room.actors_by_id.get(g.owner_id)
                trigger_explosion(room, g.x, g.y, 170, 120, owner, "Граната")
            room.remove_grenade(g)

    # огненные зоны (урон)
    for f in list(room.fire_zones):
        f["life"] -= dt
        if f["life"] <= 0:
            room.fire_zones.remove(f)
            continue
        age = f["maxLife"] - f["life"]
        if age < 0.45:
            f["r"] = f["maxR"] * (age / 0.45)
        elif f["life"] < 1.5:
            f["r"] = f["maxR"] * max(0.25, f["life"] / 1.5)
        else:
            f["r"] = f["maxR"]
        f["tick"] -= dt
        if f["tick"] <= 0:
            f["tick"] = 0.5
            for a in room.actors:
                if not a.alive:
                    continue
                if math.hypot(a.x - f["x"], a.y - f["y"]) < f["r"] * 0.92 + a.radius * 0.4:
                    room.damage_actor(a, 6, room.actors_by_id.get(f.get("ownerId")), "Молотов", armor_pierce=1.0)
