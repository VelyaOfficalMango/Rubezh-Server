"""Серверный ИИ ботов.

Оригинальный AI клиента работал на локальном движке; здесь — самостоятельный
серверный ИИ с той же стилистикой поведения (архетипы rusher/looter/sniper):
лоот, патруль, преследование, стрейф, стрельба очередями, гранаты, лечение,
побег из зоны, атака/защита бомбы.
"""
from __future__ import annotations

import math
import random
from typing import TYPE_CHECKING

import config
import loot as loot_mod
from actors import K_A, K_D, K_S, K_W, K_SPRINT
from geom import seg_circle, is_in_river

if TYPE_CHECKING:
    from actors import Actor
    from engine import Room

VIEW_DIST = 900.0
SHOOT_DIST = 620.0


def has_line_of_sight(room: "Room", x1: float, y1: float, x2: float, y2: float) -> bool:
    """Луч от (x1,y1) к (x2,y2) не пересекает твёрдые препятствия."""
    dx, dy = x2 - x1, y2 - y1
    dist = math.hypot(dx, dy)
    if dist < 1:
        return True
    for o in room.obs_grid.query((x1 + x2) / 2, (y1 + y2) / 2, dist / 2 + 130):
        if not o["solid"]:
            continue
        if o["kind"] in ("wall", "crate", "ammo_crate", "bunker_crate") and o.get("w"):
            from geom import seg_rect
            r = seg_rect(x1, y1, dx, dy, o["x"] - o["w"] / 2, o["y"] - o["h"] / 2,
                         o["x"] + o["w"] / 2, o["y"] + o["h"] / 2)
            if r and r[0] < 1.0:
                return False
        else:
            if seg_circle(x1, y1, dx, dy, o["x"], o["y"], o["radius"]) >= 0:
                return False
    return True


def nearest_enemy(room: "Room", b: "Actor", max_dist: float = VIEW_DIST) -> "Actor | None":
    best = None
    best_d = max_dist
    for a in room.actors:
        if a is b or not a.alive:
            continue
        if b.team and a.team == b.team:
            continue
        d = math.hypot(a.x - b.x, a.y - b.y)
        if d < best_d and not a.in_bush:
            best_d = d
            best = a
    return best


def update_bot(room: "Room", b: "Actor", dt: float):
    """Основной цикл бота: выставляет b.input (клавиши+угол), вызывает действия."""
    if not b.alive:
        return
    b.bot_timer -= dt
    skill = b.ai_skill

    # --- окружение ---
    enemy = nearest_enemy(room, b)
    storm = room.storm
    outside = math.hypot(b.x - storm["cx"], b.y - storm["cy"]) > storm["radius"]
    near_edge = math.hypot(b.x - storm["cx"], b.y - storm["cy"]) > storm["radius"] * 0.9 \
        if room.mode == "br" and storm["radius"] < room.world_size * 0.7 else False

    # --- выбор цели движения ---
    k = 0
    if b.bot_timer <= 0:
        b.bot_timer = 0.3 + room.rng.random() * 0.5
        _decide(room, b, enemy, skill)

    tx, ty = b.bot_target_x, b.bot_target_y

    # срочный выход из зоны (BR)
    if room.mode == "br" and (outside or near_edge):
        s = storm
        if outside or math.hypot(tx - s["cx"], ty - s["cy"]) > s["radius"] * 0.85:
            ang = math.atan2(s["cy"] - b.y, s["cx"] - b.x)
            tx = b.x + math.cos(ang) * 900
            ty = b.y + math.sin(ang) * 900

    # --- движение к цели ---
    dx, dy = tx - b.x, ty - b.y
    dist = math.hypot(dx, dy)
    if dist > 26:
        mx = dx / dist
        my = dy / dist
        k = 0
        if mx < -0.4:
            k |= K_A
        if mx > 0.4:
            k |= K_D
        if my < -0.4:
            k |= K_W
        if my > 0.4:
            k |= K_S
        # спринт при погоне/бегстве
        if (enemy and math.hypot(enemy.x - b.x, enemy.y - b.y) > 420) or outside:
            k |= K_SPRINT

    # --- бой ---
    angle = b.angle
    fire = False
    if enemy is not None:
        d = math.hypot(enemy.x - b.x, enemy.y - b.y)
        # ведём с упреждением
        w_def = b.weapon_def()
        bullet_speed = w_def.get("bulletSpeed", 800) or 800
        lead = d / bullet_speed
        aim_x = enemy.x + enemy.vx * lead * skill
        aim_y = enemy.y + enemy.vy * lead * skill
        angle = math.atan2(aim_y - b.y, aim_x - b.x)
        los = has_line_of_sight(room, b.x, b.y, enemy.x, enemy.y)
        w_range = w_def.get("range", 500)

        if los and d < w_range:
            # держим дистанцию: снайпер - далеко, рашер - вплотную
            want_d = 520 if b.archetype == "sniper" else 190 if b.archetype == "rusher" else 300
            if d > want_d + 80:
                k = _dir_keys(math.cos(angle), math.sin(angle), k)
            elif d < want_d - 80:
                mx = -math.cos(angle); my = -math.sin(angle)
                k = _dir_keys(mx, my, k)
            else:
                # стрейф
                sx, sy = math.cos(angle + math.pi / 2), math.sin(angle + math.pi / 2)
                if room.rng.random() < 0.015:
                    b.bot_strafe_dir *= -1
                k = _dir_keys(sx * b.bot_strafe_dir, sy * b.bot_strafe_dir, k)

            # стрельба очередями
            b.bot_burst_timer -= dt
            in_range = d < min(SHOOT_DIST, w_range)
            spread_ok = config.is_shotgun(b.slots[b.active_slot]["weaponId"] if b.slots[b.active_slot] else "fists") and d < 260
            if in_range or spread_ok:
                if b.bot_burst_timer <= 0:
                    if room.rng.random() < 0.6:
                        b.bot_burst_timer = 0.25 + room.rng.random() * 0.4 / max(0.4, skill)
                        fire = True
                    else:
                        b.bot_burst_timer = 0.3
            # перезарядка при пустом магазине
            slot = b.slots[b.active_slot]
            if slot and slot["weaponId"] not in ("fists", "frag") and slot["ammoInMag"] <= 0:
                b.start_reload()
        else:
            # нет LOS или далеко — идём к врагу (или к луту)
            k = _dir_keys(math.cos(angle), math.sin(angle), k)
            angle = math.atan2(enemy.y - b.y, enemy.x - b.x)

        # ближний бой
        if d < 60 and b.slots[b.active_slot] and b.slots[b.active_slot]["weaponId"] == "fists":
            fire = True
        # граната изредка
        if room.mode != "tdm" and b.meds.get("frag", 0) > 0 and 180 < d < 480 \
                and los and room.rng.random() < 0.0022 * skill:
            room.actor_throw(b, "frag")
    elif b.active_heal is None and b.hp < b.max_hp * 0.65 and room.rng.random() < 0.004:
        # лечение вне боя
        if b.meds.get("medkit", 0) > 0 and b.hp < b.max_hp * 0.4:
            b.start_heal("medkit")
        elif b.meds.get("bandage", 0) > 0:
            b.start_heal("bandage")
        elif b.meds.get("soda", 0) > 0:
            b.start_heal("soda")

    b.input = {"k": k, "a": angle, "f": 1 if fire else 0}

    # --- проверка застревания ---
    b.bot_stuck_timer += dt
    if b.bot_stuck_timer >= 1.2:
        if math.hypot(b.x - b.bot_last_x, b.y - b.bot_last_y) < 30 and dist > 60:
            # застряли — рывок в случайную сторону
            if b.stamina > 24:
                b.trigger_dash(room.rng.random() * math.tau)
            b.bot_target_x = b.x + room.rng.uniform(-500, 500)
            b.bot_target_y = b.y + room.rng.uniform(-500, 500)
            b.bot_timer = 0.8
        b.bot_last_x, b.bot_last_y = b.x, b.y
        b.bot_stuck_timer = 0.0


def _dir_keys(mx: float, my: float, k: int) -> int:
    if mx < -0.4:
        k |= K_A
    if mx > 0.4:
        k |= K_D
    if my < -0.4:
        k |= K_W
    if my > 0.4:
        k |= K_S
    return k


def _decide(room: "Room", b: "Actor", enemy: "Actor | None", skill: float):
    """Пересмотр цели бота (вызывается ~2 раза/с)."""
    rng = room.rng
    # лут поблизости
    best_item = None
    best_d = 380.0
    for item in room.loot:
        d = math.hypot(item["x"] - b.x, item["y"] - b.y)
        if d < best_d and loot_mod.bot_wants_loot(b, item["itemId"]):
            best_d = d
            best_item = item
    if best_item is not None and enemy is None:
        b.bot_target_x, b.bot_target_y = best_item["x"], best_item["y"]
        return

    if enemy is not None:
        # держимся от врага на комфортной дистанции
        want = 520 if b.archetype == "sniper" else 190 if b.archetype == "rusher" else 300
        ang = math.atan2(b.y - enemy.y, b.x - enemy.x)
        b.bot_target_x = enemy.x + math.cos(ang) * want
        b.bot_target_y = enemy.y + math.sin(ang) * want
        return

    # бомба: цели по режиму
    if room.mode == "bomb":
        _bomb_goal(room, b)
        return

    # свободное блуждание (лутер ищет лут, остальные бродят)
    if b.archetype == "looter" and room.loot:
        item = rng.choice(room.loot)
        b.bot_target_x, b.bot_target_y = item["x"], item["y"]
    else:
        b.bot_target_x = rng.uniform(200, room.world_size - 200)
        b.bot_target_y = rng.uniform(200, room.world_size - 200)
    if room.mode == "br":
        s = room.storm
        # держимся в следующем круге зоны
        if math.hypot(b.bot_target_x - s["cx"], b.bot_target_y - s["cy"]) > s["radius"] * 0.8:
            ang = rng.random() * math.tau
            rr = rng.uniform(0.1, 0.7) * s["radius"]
            b.bot_target_x = s["cx"] + math.cos(ang) * rr
            b.bot_target_y = s["cy"] + math.sin(ang) * rr


def _bomb_goal(room: "Room", b: "Actor"):
    """Цели бота в режиме бомбы (атака/защита, заложить/разрядить)."""
    rng = room.rng
    bomb = room.bomb
    sites = room.bomb_sites or []
    if b.team == "blue":
        if bomb["status"] == "carried" and b.has_bomb and sites:
            site = sites[0] if b.bot_site is None else next(
                (s for s in sites if s["id"] == b.bot_site), sites[0])
            b.bot_site = site["id"]
            b.bot_target_x, b.bot_target_y = site["x"], site["y"]
        elif sites:
            site = rng.choice(sites)
            b.bot_target_x, b.bot_target_y = site["x"], site["y"]
        elif bomb["status"] == "dropped":
            b.bot_target_x, b.bot_target_y = bomb["x"], bomb["y"]
    else:
        if bomb["status"] == "planted":
            b.bot_target_x, b.bot_target_y = bomb["x"], bomb["y"]
        elif sites:
            site = rng.choice(sites)
            b.bot_target_x, b.bot_target_y = site["x"] + rng.uniform(-220, 220), \
                site["y"] + rng.uniform(-220, 220)
