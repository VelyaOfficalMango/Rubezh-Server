"""Актёры (игроки и боты): состояние, физика, инвентарь.

Портировано из createActor / updatePlayerInput / updateActorCommon /
resolveActorObstacles оригинального движка — сервер авторитетен по позициям.
"""
from __future__ import annotations

import math
import random
from typing import TYPE_CHECKING, Any, Optional

import config
from geom import is_in_river

if TYPE_CHECKING:
    from engine import Room

AMMO_TYPES = ("9mm", "556", "762", "12ga")
MED_KINDS = ("bandage", "medkit", "soda", "painkiller", "frag", "smoke", "molotov")

# биты клавиш во входе клиента
K_W, K_A, K_S, K_D, K_SPRINT, K_FIRE, K_ADS = 1, 2, 4, 8, 16, 32, 64


class Actor:
    __slots__ = (
        "id", "name", "is_bot", "x", "y", "vx", "vy", "angle", "radius",
        "hp", "max_hp", "boost", "alive", "color", "hand_color", "accent_color",
        "knife_id", "weapon_skin_id", "vest", "helmet", "pack", "scope",
        "slots", "active_slot", "ammo", "meds", "spread_bloom", "fire_cooldown",
        "reload_timer", "reload_duration", "active_heal", "melee_swing", "melee_hand",
        "recoil_offset", "hit_flash", "muzzle_flash", "walk_dist", "kills",
        "damage_dealt", "in_bush", "inside_building_id", "death_timer", "last_hit_by",
        "stamina", "dash_timer", "dash_cooldown", "dash_vx", "dash_vy",
        "kill_streak", "kill_streak_timer", "team", "has_bomb", "archetype",
        "last_dmg_angle", "last_dmg_timer",
        "ai_skill", "respawn_timer", "conn", "input", "last_seq", "fury_until",
        "bot_state", "bot_timer", "bot_target_x", "bot_target_y", "bot_target_id",
        "bot_strafe_dir", "bot_burst_timer", "bot_stuck_timer", "bot_last_x",
        "bot_last_y", "bot_site", "fired_shots", "hit_shots", "room", "heals_used",
        "comeback_used", "damage_taken",
    )

    def __init__(self, actor_id: int, name: str, x: float, y: float, *,
                 is_bot: bool, color: str, room: "Room",
                 team: str | None = None, archetype: str = "looter"):
        self.id = actor_id
        self.name = name
        self.is_bot = is_bot
        self.room = room
        self.x = x
        self.y = y
        self.vx = 0.0
        self.vy = 0.0
        self.angle = random.random() * math.tau
        self.radius = config.ACTOR_RADIUS
        self.hp = config.ACTOR_MAX_HP
        self.max_hp = config.ACTOR_MAX_HP
        self.boost = 0.0
        self.alive = True
        self.color = color if is_bot else "#f0be86"
        self.hand_color = color if is_bot else "#e8b27a"
        self.accent_color = None
        self.knife_id = "fists"
        self.weapon_skin_id = "default"
        self.vest = 0
        self.helmet = 0
        self.pack = 0
        self.scope = 1
        # slots: [primary, secondary, fists, grenade]
        self.slots: list[Optional[dict]] = [None, None,
                                            {"weaponId": "fists", "ammoInMag": 0}, None]
        self.active_slot = 2
        self.ammo = {t: 0 for t in AMMO_TYPES}
        self.meds = {k: 0 for k in MED_KINDS}
        self.spread_bloom = 0.0
        self.fire_cooldown = 0.0
        self.reload_timer = 0.0
        self.reload_duration = 0.0
        self.active_heal: Optional[dict] = None
        self.melee_swing = 0.0
        self.melee_hand = 0
        self.recoil_offset = 0.0
        self.hit_flash = 0.0
        self.muzzle_flash = 0.0
        self.walk_dist = 0.0
        self.kills = 0
        self.damage_dealt = 0.0
        self.in_bush = False
        self.inside_building_id: Optional[int] = None
        self.death_timer = 0.0
        self.last_hit_by: Optional[int] = None
        self.stamina = 100.0
        self.dash_timer = 0.0
        self.dash_cooldown = 0.0
        self.dash_vx = 0.0
        self.dash_vy = 0.0
        self.kill_streak = 0
        self.kill_streak_timer = 0.0
        self.last_dmg_angle = 0.0
        self.last_dmg_timer = 0.0
        self.team = team
        self.has_bomb = False
        self.archetype = archetype
        self.ai_skill = 0.65
        self.respawn_timer = 0.0
        self.conn = None  # сессия для живых игроков
        self.input: dict[str, Any] = {}
        self.last_seq = 0
        self.fury_until = -1.0
        self.fired_shots = 0
        self.hit_shots = 0
        self.heals_used = 0
        self.comeback_used = False
        self.damage_taken = 0.0
        # AI (серверные боты)
        self.bot_state = "loot"
        self.bot_timer = random.random() * 0.5
        self.bot_target_x = x
        self.bot_target_y = y
        self.bot_target_id: Optional[int] = None
        self.bot_strafe_dir = 1 if random.random() < 0.5 else -1
        self.bot_burst_timer = 0.0
        self.bot_stuck_timer = 0.0
        self.bot_last_x = x
        self.bot_last_y = y
        self.bot_site: Optional[str] = None

    # ------------------------------------------------------------ инвентарь

    def weapon_def(self) -> dict:
        slot = self.slots[self.active_slot]
        if slot:
            w = config.WEAPONS.get(slot["weaponId"])
            if w:
                return w
        return config.WEAPONS["fists"]

    def apply_input(self, msg: dict):
        self.last_seq = int(msg.get("s", 0))
        self.input = msg

    # ------------------------------------------------------------ физика (тик)

    def update_common(self, dt: float):
        """Порт updateActorCommon — таймеры + движение + коллизии."""
        self.fire_cooldown = max(0.0, self.fire_cooldown - dt)
        self.hit_flash = max(0.0, self.hit_flash - dt * 8)
        self.muzzle_flash = max(0.0, self.muzzle_flash - dt * 18)
        self.recoil_offset = max(0.0, self.recoil_offset - dt * 32)
        self.spread_bloom = max(0.0, self.spread_bloom - dt * 3)
        self.dash_timer = max(0.0, self.dash_timer - dt)
        self.dash_cooldown = max(0.0, self.dash_cooldown - dt)
        self.last_dmg_timer = max(0.0, self.last_dmg_timer - dt)
        if self.melee_swing > 0:
            self.melee_swing = max(0.0, self.melee_swing - dt * 4.8)
        if self.kill_streak_timer > 0:
            self.kill_streak_timer -= dt
        if self.boost > 0:
            regen = 3.8 if self.boost >= 50 else 1.7
            if self.hp < self.max_hp:
                self.hp = min(self.max_hp, self.hp + regen * dt)
            self.boost = max(0.0, self.boost - 1.35 * dt)
        if self.reload_timer > 0:
            self.reload_timer -= dt
            if self.reload_timer <= 0:
                self.finish_reload()
        if self.active_heal:
            self.active_heal["timer"] += dt
            if self.active_heal["timer"] >= self.active_heal["duration"]:
                self.finish_heal()

        prev_x, prev_y = self.x, self.y
        self.x += self.vx * dt
        self.y += self.vy * dt
        r = self.radius
        self.x = max(r + 16, min(self.room.world_size - r - 16, self.x))
        self.y = max(r + 16, min(self.room.world_size - r - 16, self.y))
        self.resolve_obstacles()
        self.walk_dist += math.hypot(self.x - prev_x, self.y - prev_y)

        self.in_bush = False
        for o in self.room.obs_grid.query(self.x, self.y, 64):
            if o["kind"] == "bush" and math.hypot(self.x - o["x"], self.y - o["y"]) < o["radius"] - 2:
                self.in_bush = True
                break
        self.inside_building_id = None
        for b in self.room.buildings:
            if b["x"] + 8 < self.x < b["x"] + b["w"] - 8 and b["y"] + 8 < self.y < b["y"] + b["h"] - 8:
                self.inside_building_id = b["id"]
                break

    def resolve_obstacles(self):
        """Порт resolveActorObstacles — выталкивание из стен и кругов."""
        for o in self.room.obs_grid.query(self.x, self.y, 190):
            if not o["solid"]:
                continue
            if o["kind"] in ("wall", "crate", "ammo_crate", "bunker_crate") and o.get("w"):
                hw, hh = o["w"] / 2, o["h"] / 2
                cx = max(o["x"] - hw, min(self.x, o["x"] + hw))
                cy = max(o["y"] - hh, min(self.y, o["y"] + hh))
                dx, dy = self.x - cx, self.y - cy
                dist_sq = dx * dx + dy * dy
                if dist_sq < self.radius * self.radius:
                    dist = math.sqrt(dist_sq)
                    if dist > 0.001:
                        push = self.radius - dist
                        self.x += dx / dist * push
                        self.y += dy / dist * push
                    else:
                        pen_l = abs(self.x - (o["x"] - hw))
                        pen_r = abs(o["x"] + hw - self.x)
                        pen_t = abs(self.y - (o["y"] - hh))
                        pen_b = abs(o["y"] + hh - self.y)
                        m = min(pen_l, pen_r, pen_t, pen_b)
                        if m == pen_l:
                            self.x = o["x"] - hw - self.radius
                        elif m == pen_r:
                            self.x = o["x"] + hw + self.radius
                        elif m == pen_t:
                            self.y = o["y"] - hh - self.radius
                        else:
                            self.y = o["y"] + hh + self.radius
            else:
                dx, dy = self.x - o["x"], self.y - o["y"]
                min_d = self.radius + o["radius"]
                d_sq = dx * dx + dy * dy
                if 1e-4 < d_sq < min_d * min_d:
                    d = math.sqrt(d_sq)
                    push = min_d - d
                    self.x += dx / d * push
                    self.y += dy / d * push

    def resolve_actor_push(self, others: list["Actor"]):
        """Актор-актор расталкивание (вторая половина resolveActorObstacles)."""
        for other in others:
            if other is self or not other.alive:
                continue
            dx, dy = self.x - other.x, self.y - other.y
            min_d = self.radius + other.radius
            d_sq = dx * dx + dy * dy
            if 0.001 < d_sq < min_d * min_d:
                d = math.sqrt(d_sq)
                push = (min_d - d) * 0.5
                self.x += dx / d * push
                self.y += dy / d * push
                other.x -= dx / d * push
                other.y -= dy / d * push

    # ------------------------------------------------------------ передвижение

    def apply_movement(self, dt: float):
        """Порт updatePlayerInput: скорость от инпута (или решения бота).

        Боты используют self.input тоже — их «клавиши» выставляет AI.
        """
        k = self.input.get("k", 0)
        mx = (-1 if k & K_A else 0) + (1 if k & K_D else 0)
        my = (-1 if k & K_W else 0) + (1 if k & K_S else 0)
        ln = math.hypot(mx, my)
        if ln > 0:
            mx /= ln
            my /= ln
        w_def = self.weapon_def()
        speed = 265 * w_def.get("movePenalty", 1)
        moving = ln > 0.01
        if (k & K_SPRINT) and moving and not self.active_heal and self.stamina > 2:
            speed *= 1.32
            self.stamina = max(0.0, self.stamina - 24 * dt)
        else:
            self.stamina = min(100.0, self.stamina + (36 if self.boost > 0 else 20) * dt)
        if self.boost >= 50:
            speed *= 1.13
        elif self.boost > 0:
            speed *= 1.06
        if self.active_heal:
            speed *= 0.45
        if is_in_river(self.x, self.y, self.room.river_points, self.room.river_half_width,
                       self.room.bridges):
            speed *= 0.68
        if self.dash_timer > 0:
            self.vx = self.dash_vx
            self.vy = self.dash_vy
        else:
            accel = min(1.0, dt * 16)
            self.vx += (mx * speed - self.vx) * accel
            self.vy += (my * speed - self.vy) * accel
        angle = self.input.get("a")
        if angle is not None:
            self.angle = angle

    def trigger_dash(self, ang: float) -> bool:
        if self.dash_cooldown > 0 or self.stamina < 24 or self.active_heal:
            return False
        self.dash_vx = math.cos(ang) * 680
        self.dash_vy = math.sin(ang) * 680
        self.dash_timer = 0.19
        self.dash_cooldown = 1.55
        self.stamina = max(0.0, self.stamina - 24)
        return True

    # ------------------------------------------------------------ оружие

    def switch_slot(self, idx: int):
        if idx == self.active_slot or not (0 <= idx <= 3) or not self.slots[idx]:
            return False
        self.active_slot = idx
        self.reload_timer = 0.0
        self.reload_duration = 0.0
        self.active_heal = None
        return True

    def start_reload(self) -> bool:
        slot = self.slots[self.active_slot]
        if not slot or self.reload_timer > 0:
            return False
        w = config.WEAPONS.get(slot["weaponId"])
        if not w or not w.get("ammoType") or slot["ammoInMag"] >= w["magSize"]:
            return False
        if self.ammo.get(w["ammoType"], 0) <= 0:
            return False
        self.active_heal = None
        self.reload_duration = w["reloadTime"]
        self.reload_timer = w["reloadTime"]
        return True

    def finish_reload(self):
        slot = self.slots[self.active_slot]
        if not slot:
            return
        w = config.WEAPONS.get(slot["weaponId"])
        if not w or not w.get("ammoType"):
            return
        need = w["magSize"] - slot["ammoInMag"]
        take = min(need, self.ammo[w["ammoType"]])
        slot["ammoInMag"] += take
        self.ammo[w["ammoType"]] -= take

    def start_heal(self, kind: str) -> bool:
        if self.active_heal or self.meds.get(kind, 0) <= 0:
            return False
        if kind in ("bandage", "medkit") and self.hp >= self.max_hp:
            return False
        if kind in ("soda", "painkiller") and self.boost >= 100:
            return False
        self.reload_timer = 0.0
        durations = {"bandage": 2.4, "medkit": 4.2, "soda": 2.4, "painkiller": 3.6}
        self.active_heal = {"kind": kind, "timer": 0.0, "duration": durations.get(kind, 3.0)}
        return True

    def finish_heal(self):
        h = self.active_heal
        self.active_heal = None
        if not h or self.meds.get(h["kind"], 0) <= 0:
            return
        self.meds[h["kind"]] -= 1
        if h["kind"] == "bandage":
            self.hp = min(self.max_hp, self.hp + 18)
        elif h["kind"] == "medkit":
            self.hp = self.max_hp
        elif h["kind"] == "soda":
            self.boost = min(100.0, self.boost + 30)
        elif h["kind"] == "painkiller":
            self.boost = min(100.0, self.boost + 55)
        self.heals_used += 1

    def equip_combat_loadout(self, is_player: bool):
        """Порт equipCombatLoadout — боевая экипировка для TDM/bomb."""
        primary_pool = ["p90", "aa12", "gauss", "m416", "ak47", "scar", "vector", "svd", "saiga"]
        secondary_pool = ["m870", "deagle", "mp220", "mp5"]
        w0 = "m416" if is_player else random.choice(primary_pool)
        w1 = "m9" if is_player else random.choice(secondary_pool)
        self.slots[0] = {"weaponId": w0, "ammoInMag": config.WEAPONS[w0]["magSize"]}
        self.slots[1] = {"weaponId": w1, "ammoInMag": config.WEAPONS[w1]["magSize"]}
        self.slots[3] = {"weaponId": "frag", "ammoInMag": 1}
        self.active_slot = 0
        self.ammo = {"9mm": 90, "556": 120, "762": 90, "12ga": 30}
        self.meds = {"bandage": 3, "medkit": 1, "soda": 2, "painkiller": 0,
                     "frag": 2, "smoke": 2, "molotov": 2}
        self.vest, self.helmet, self.pack, self.scope = 2, 2, 2, 1
        if is_player:
            self.slots[3] = None
            self.ammo["12ga"] = 0
            self.meds["frag"] = self.meds["smoke"] = self.meds["molotov"] = 0
        self.hp = self.max_hp
        self.boost = 0.0
        self.stamina = 100.0
        self.alive = True
        self.reload_timer = 0.0
        self.active_heal = None
