"""Room — авторитетная комната-матч: тик 30 Гц, режимы BR/TDM/Bomb,
события, снапшоты с interest-менеджментом.

Вся симуляция на сервере; клиенты присылают только ввод.
"""
from __future__ import annotations

import asyncio
import math
import random
import time
from typing import Any, Optional

import config
from settings import settings
import bots as bots_ai
import combat
import loot as loot_mod
from actors import Actor, K_A, K_D, K_S, K_W
from geom import ObstacleGrid
from mapgen import generate_map

LOOT_CELL = 128.0
SNAP_CULL_DIST = 1600.0  # радиус видимости для снапшота


class Room:
    def __init__(self, room_id: str, name: str, mode: str, map_id: str | None,
                 *, is_fun: bool = False, max_humans: int | None = None,
                 target_squad: int = 1, hub=None):
        self.id = room_id
        self.name = name
        self.mode = mode            # br | tdm | bomb
        self.map_id = map_id
        self.is_fun = is_fun
        self.max_humans = max_humans or settings.room_max_humans
        self.target_squad = target_squad
        self.hub = hub
        self.created_at = time.time()
        self.last_active = time.time()

        self.rng = random.Random()
        seed = self.rng.randrange(1 << 31)
        if mode == "br":
            self.map = generate_map("br", None, seed=seed)
        elif mode == "tdm":
            self.map = generate_map("tdm", None)
        else:  # bomb
            fun_map = map_id if (map_id and map_id in config.FUN_THEMES) else None
            self.map = generate_map("bomb", fun_map)
        self.world_size: float = self.map["worldSize"]
        self.map_km: int = self.map["mapKm"]
        self.map_name: str | None = self.map.get("name")
        self.map_theme = self.map.get("theme")
        self.river_points: list[tuple[float, float]] = [
            (p["x"], p["y"]) for p in self.map["riverPoints"]]
        self.river_half_width: float = self.map["riverHalfWidth"]
        self.bridges: list[dict] = self.map["bridges"]
        self.buildings: list[dict] = self.map["buildings"]
        self.roads: list[dict] = self.map["roads"]
        self.bomb_sites: list[dict] = self.map["bombSites"]
        self.spawns_blue: list[dict] = self.map["spawnsBlue"]
        self.spawns_red: list[dict] = self.map["spawnsRed"]
        self.obstacles: list[dict] = self.map["obstacles"]
        self.loot: list[dict] = list(self.map["loot"])
        self.obs_grid = ObstacleGrid(500.0)
        self.obs_grid.rebuild(self.obstacles)
        self._rebuild_loot_index()

        # динамическое состояние
        self.actors: list[Actor] = []
        self.actors_by_id: dict[int, Actor] = {}
        self.bullets: list[combat.Bullet] = []
        self.grenades: list[combat.Grenade] = []
        self.fire_zones: list[dict] = []
        self.smoke_clouds: list[dict] = []
        self.airdrops: list[dict] = []
        self.airdrop_timer = 30.0
        self.kill_feed: list[dict] = []
        self.next_actor_id = 1
        self.next_bullet_id = 1
        self.next_grenade_id = 1
        self.next_loot_id = self.map["nextLootId"]
        self.next_kill_id = 1
        self.events: list[dict] = []      # копится между снапшотами
        self.loot_added: list[dict] = []
        self.loot_removed: set[int] = set()
        self.roster_dirty = True          # ростер изменился — отправить клиентам
        self.match_time = 0.0
        self.status = "waiting"           # waiting | running | ended
        self.restart_timer = 0.0

        # зона
        if mode == "br":
            self.storm = {
                "phase": 0, "cx": self.world_size / 2, "cy": self.world_size / 2,
                "radius": self.world_size * 0.72,
                "nextCx": self.world_size * (0.36 + self.rng.random() * 0.28),
                "nextCy": self.world_size * (0.36 + self.rng.random() * 0.28),
                "nextRadius": config.STORM_PHASES[0]["radius"],
                "startCx": self.world_size / 2, "startCy": self.world_size / 2,
                "startRadius": self.world_size * 0.72,
                "timer": config.STORM_PHASES[0]["wait"],
                "duration": config.STORM_PHASES[0]["wait"],
                "shrinking": False, "dps": config.STORM_PHASES[0]["dps"],
            }
        else:
            big = self.world_size * 5
            self.storm = {"phase": 0, "cx": self.world_size / 2, "cy": self.world_size / 2,
                         "radius": big, "nextCx": self.world_size / 2, "nextCy": self.world_size / 2,
                         "nextRadius": big, "startCx": self.world_size / 2, "startCy": self.world_size / 2,
                         "startRadius": big, "timer": 1e9, "duration": 1e9,
                         "shrinking": False, "dps": 0.0}

        # счёт режимов
        self.team_score_blue = 0
        self.team_score_red = 0
        self.tdm_target_kills = settings.tdm_target_kills
        self.tdm_time_limit = settings.tdm_time_limit
        self.round_number = 1
        self.round_wins_blue = 0
        self.round_wins_red = 0
        self.round_target_wins = settings.bomb_fun_target_wins if is_fun else settings.bomb_target_wins
        self.round_time_left = settings.bomb_fun_round_time if is_fun else settings.bomb_round_time
        self.round_reset_timer = 0.0
        self.winner_team: str | None = None
        self.bomb = {
            "status": "carried", "carrierId": None, "x": 0.0, "y": 0.0,
            "siteId": None, "timer": settings.bomb_timer,
            "maxTimer": settings.bomb_fun_timer if is_fun else settings.bomb_timer,
            "actionProgress": 0.0, "actionKind": None, "actorActionId": None,
        }
        self.bomb_beep_timer = 0.0
        self.match_ended = False
        self.end_outcome: dict | None = None

        # тик-луп
        self._task: asyncio.Task | None = None
        self._running = False
        self._bot_tick_accum = 0.0
        self._snap_accum = 0.0
        self.tick_count = 0

        self._spawn_bots_initial()
        if self.mode in ("tdm", "bomb"):
            self._start_team_match()

    @property
    def human_count(self) -> int:
        return sum(1 for a in self.actors if a.conn is not None)

    # ================================================================ жизненный цикл

    def start_loop(self):
        if self._task is None or self._task.done():
            self._running = True
            self._task = asyncio.get_event_loop().create_task(self._loop())
            self.status = "running"

    async def _loop(self):
        dt = 1.0 / settings.tick_rate
        last = time.monotonic()
        while self._running:
            now = time.monotonic()
            elapsed = now - last
            if elapsed < dt:
                await asyncio.sleep(dt - elapsed)
                continue
            last = now
            try:
                self.tick(dt)
            except Exception:  # noqa: BLE001
                import traceback
                traceback.print_exc()
            # пустая комната (без людей) останавливает тики, но живёт
            if self.human_count == 0:
                self.status = "waiting"

    def stop_loop(self):
        self._running = False
        if self._task:
            self._task.cancel()
        self._task = None

    def info(self) -> dict:
        humans = sum(1 for a in self.actors if not a.is_bot and a.conn is not None)
        bots_alive = sum(1 for a in self.actors if a.is_bot)
        return {
            "id": self.id, "name": self.name, "mode": self.mode,
            "modeLabel": self._mode_label(), "mapId": self.map_id,
            "mapName": self.map_name or self._default_map_name(),
            "players": humans, "bots": bots_alive,
            "maxPlayers": self.max_humans, "status": self.status,
            "targetSquad": self.target_squad,
            "isFun": self.is_fun,
            "uptime": int(time.time() - self.created_at),
        }

    def _mode_label(self) -> str:
        if self.mode == "br":
            return {1: "КБ: соло", 2: "КБ: дуо", 3: "КБ: трио", 4: "КБ: компания"}[self.target_squad]
        return {"tdm": "Командный бой", "bomb": "Закладка бомбы"}[self.mode]

    def _default_map_name(self) -> str:
        if self.mode == "br":
            return "Рубеж 10×10 км"
        return {"tdm": "Склад 1×1 км", "bomb": "Порт 2×2 км"}.get(self.mode, "—")

    # ================================================================ спавн

    def find_safe_spawn(self, min_c: float, max_c: float, min_player_dist: float = 0.0,
                        avoid: "Actor | None" = None) -> tuple[float, float]:
        from geom import get_river_distance
        for _attempt in range(150):
            x = self.rng.uniform(min_c, max_c)
            y = self.rng.uniform(min_c, max_c)
            if get_river_distance(x, y, self.river_points) < self.river_half_width + 45:
                continue
            if min_player_dist > 0 and avoid is not None \
                    and math.hypot(x - avoid.x, y - avoid.y) < min_player_dist:
                continue
            blocked = False
            for o in self.obs_grid.query(x, y, 220):
                if not o["solid"]:
                    continue
                if o["kind"] == "wall" and o.get("w"):
                    if (o["x"] - o["w"] / 2 - 28 < x < o["x"] + o["w"] / 2 + 28
                            and o["y"] - o["h"] / 2 - 28 < y < o["y"] + o["h"] / 2 + 28):
                        blocked = True
                        break
                elif math.hypot(x - o["x"], y - o["y"]) < o["radius"] + 33:
                    blocked = True
                    break
            if not blocked:
                return x, y
        return self.world_size / 2, self.world_size / 2

    def add_player(self, conn, name: str) -> Actor:
        """Присоединение человека."""
        self.last_active = time.time()
        taken = {a.name for a in self.actors}
        name = (name or "Боец").strip()[: settings.name_max_len] or "Боец"
        if name in taken:
            for i in range(2, 99):
                if f"{name} {i}" not in taken:
                    name = f"{name} {i}"
                    break
        if self.mode in ("tdm", "bomb"):
            # баланс команд
            blues = sum(1 for a in self.actors if a.team == "blue" and not a.is_bot)
            reds = sum(1 for a in self.actors if a.team == "red" and not a.is_bot)
            team = "blue" if blues <= reds else "red"
            spawns = self.spawns_blue if team == "blue" else self.spawns_red
            sp = spawns[0] if spawns else {"x": self.world_size / 2, "y": self.world_size / 2}
            a = self._create_actor(name, sp["x"] + self.rng.uniform(-30, 30),
                                  sp["y"] + self.rng.uniform(-30, 30), is_bot=False,
                                  color="#7fb8ff" if team == "blue" else "#ff8f7a", team=team)
            a.conn = conn
            self.equip_team_loadout(a)
            if self.mode == "bomb" and team == "blue" and self.bomb["status"] == "dropped":
                pass
            self.event_join(a)
            self._send_team_state()
            return a
        # BR
        pos = self.find_safe_spawn(280, self.world_size - 280)
        a = self._create_actor(name, pos[0], pos[1], is_bot=False, color="#f0be86")
        a.conn = conn
        if self.target_squad > 1:
            a.team = "t0"  # люди попадают в один отряд t0 (упрощение: общий сквад людей)
        self.event_join(a)
        return a

    def equip_team_loadout(self, a: Actor):
        a.equip_combat_loadout(is_player=not a.is_bot)
        if self.mode == "bomb" and a.team == "blue":
            pass

    def _create_actor(self, name: str, x: float, y: float, *, is_bot: bool,
                      color: str, team: str | None = None, archetype: str = "looter") -> Actor:
        a = Actor(self.next_actor_id, name, x, y, is_bot=is_bot, color=color,
                  room=self, team=team, archetype=archetype)
        self.next_actor_id += 1
        self.actors.append(a)
        self.actors_by_id[a.id] = a
        self.roster_dirty = True
        return a

    def _spawn_bots_initial(self):
        if self.mode == "br":
            total = min(settings.br_lobby_size, self.max_humans + settings.max_bots_per_room)
            squad = self.target_squad
            # команды ботов по squad
            n_bots = total - 1  # место для человека
            n_bots = min(n_bots, settings.max_bots_per_room)
            names = config.pick_bot_names(n_bots, {a.name for a in self.actors})
            archetypes = ("rusher", "looter", "sniper")
            for i in range(n_bots):
                pos = self.find_safe_spawn(450, self.world_size - 450, 480,
                                           avoid=self.actors[0] if self.actors else None)
                bot = self._create_actor(names[i], pos[0], pos[1], is_bot=True,
                                         color=config.BOT_COLORS[i % len(config.BOT_COLORS)],
                                         archetype=archetypes[i % 3])
                bot.ai_skill = min(1.0, max(0.25, 0.62 + self.rng.uniform(-0.11, 0.11)))
                if squad > 1:
                    bot.team = f"t{(i // squad) + 1}"
        elif self.mode in ("tdm", "bomb"):
            self._fill_team_bots()

    def _fill_team_bots(self):
        team_size = settings.tdm_team_size if self.mode == "tdm" else settings.bomb_team_size
        for team, spawns in (("blue", self.spawns_blue), ("red", self.spawns_red)):
            have = sum(1 for a in self.actors if a.team == team)
            need = team_size - have
            if need <= 0:
                continue
            names = config.pick_bot_names(need, {a.name for a in self.actors})
            archetypes = ("rusher", "looter", "sniper")
            for i in range(need):
                sp = spawns[(have + i) % len(spawns)] if spawns else {
                    "x": self.world_size / 2, "y": self.world_size / 2}
                color = "#63a6ff" if team == "blue" else "#ff7a6a"
                bot = self._create_actor(names[i], sp["x"] + self.rng.uniform(-30, 30),
                                         sp["y"] + self.rng.uniform(-30, 30), is_bot=True,
                                         color=color, team=team,
                                         archetype=archetypes[i % 3])
                bot.ai_skill = min(1.0, max(0.25, 0.62 + self.rng.uniform(-0.11, 0.11)))
                self.equip_team_loadout(bot)

    def _start_team_match(self):
        """Расстановка TDM/bomb в начало матча."""
        self.bomb = {
            "status": "carried", "carrierId": None, "x": 0.0, "y": 0.0,
            "siteId": None, "timer": settings.bomb_timer,
            "maxTimer": settings.bomb_fun_timer if self.is_fun else settings.bomb_timer,
            "actionProgress": 0.0, "actionKind": None, "actorActionId": None,
        }
        if self.mode == "tdm":
            for a in self.actors:
                sp = self.rng.choice(self.spawns_blue if a.team == "blue" else self.spawns_red)
                a.x, a.y = sp["x"] + self.rng.uniform(-30, 30), sp["y"] + self.rng.uniform(-30, 30)
                a.angle = 0 if a.team == "blue" else math.pi
                self.equip_team_loadout(a)
        else:
            self._reset_bomb_round(first=True)

    def _reset_bomb_round(self, first: bool = False):
        if not first:
            self.round_number += 1
        self.round_time_left = settings.bomb_fun_round_time if self.is_fun else settings.bomb_round_time
        self.bullets.clear()
        self.grenades.clear()
        self.smoke_clouds.clear()
        self.fire_zones.clear()
        b_idx = r_idx = 0
        for a in self.actors:
            if a.team == "blue":
                sp = self.spawns_blue[b_idx % max(1, len(self.spawns_blue))]
                b_idx += 1
                a.angle = 0
            else:
                sp = self.spawns_red[r_idx % max(1, len(self.spawns_red))]
                r_idx += 1
                a.angle = math.pi
            a.x, a.y = sp["x"], sp["y"]
            a.vx = a.vy = 0
            a.has_bomb = False
            a.alive = True
            self.equip_team_loadout(a)
        carrier = next((a for a in self.actors if a.team == "blue" and a.conn), None) \
            or next((a for a in self.actors if a.team == "blue"), None)
        if carrier:
            carrier.has_bomb = True
            self.bomb.update({"status": "carried", "carrierId": carrier.id,
                              "x": carrier.x, "y": carrier.y, "siteId": None,
                              "timer": self.bomb["maxTimer"], "actionProgress": 0.0,
                              "actionKind": None, "actorActionId": None})
        self.event("bomb_round", {"round": self.round_number})

    def remove_player(self, actor: Actor):
        if actor in self.actors:
            self.actors.remove(actor)
        self.actors_by_id.pop(actor.id, None)
        self.roster_dirty = True
        self.event_left(actor)
        if self.mode == "bomb" and self.bomb["carrierId"] == actor.id:
            self.bomb["status"] = "dropped"
            self.bomb["carrierId"] = None
            self.bomb["x"], self.bomb["y"] = actor.x, actor.y

    # ================================================================ действия игроков

    def handle_action(self, actor: Actor, act: dict) -> None:
        """Обработка действия от клиента (act из ws-сообщения)."""
        if not actor.alive and act.get("a") not in ("slot",):
            return
        kind = act.get("a")
        if kind == "fire":
            # одиночный клик (полуавто) — проверка кулдауна внутри fire_weapon
            slot = actor.slots[actor.active_slot]
            wid = slot["weaponId"] if slot else "fists"
            w = config.WEAPONS.get(wid)
            if wid == "fists" or (w and not w.get("auto")):
                combat.fire_weapon(self, actor, single_click=True)
            else:
                combat.fire_weapon(self, actor, single_click=False)
        elif kind == "reload":
            actor.start_reload()
        elif kind == "interact":
            loot_mod.interact_pickup(self, actor)
        elif kind == "slot":
            actor.switch_slot(int(act.get("i", -1)))
        elif kind == "heal":
            k = act.get("k", "")
            if k in ("bandage", "medkit", "soda", "painkiller"):
                actor.start_heal(k)
        elif kind == "throw":
            k = act.get("k", "")
            if k in ("frag", "smoke", "molotov"):
                self.actor_throw(actor, k)
        elif kind == "dash":
            ang = act.get("ang")
            if ang is None:
                k = actor.input.get("k", 0)
                dx = (1 if k & K_D else 0) - (1 if k & K_A else 0)
                dy = (1 if k & K_S else 0) - (1 if k & K_W else 0)
                ang = math.atan2(dy, dx) if (dx or dy) else actor.angle
            actor.trigger_dash(float(ang))
        elif kind == "cancel_heal":
            actor.active_heal = None

    # ================================================================ тик

    def tick(self, dt: float):
        if self.status == "ended":
            self.restart_timer -= dt
            if self.restart_timer <= 0:
                self._restart_match()
            return
        if self.status == "waiting" and self.human_count == 0:
            # симуляция приостановлена, но время идёт для respawn-таймеров не критично
            return
        self.match_time += dt
        self.tick_count += 1

        # режимные подсистемы
        if self.mode == "br":
            self._update_storm(dt)
            self._update_airdrops(dt)
        elif self.mode == "bomb":
            self._update_bomb_logic(dt)

        # актёры
        for a in list(self.actors):
            if not a.alive:
                a.death_timer += dt
                if self.mode == "tdm" and a.respawn_timer > 0:
                    a.respawn_timer -= dt
                    if a.respawn_timer <= 0:
                        spawns = self.spawns_red if a.team == "red" else self.spawns_blue
                        sp = self.rng.choice(spawns) if spawns else {"x": self.world_size / 2, "y": self.world_size / 2}
                        a.x, a.y = sp["x"] + self.rng.uniform(-20, 20), sp["y"] + self.rng.uniform(-20, 20)
                        a.vx = a.vy = 0.0
                        a.respawn_timer = 0.0
                        a.alive = True
                        self.equip_team_loadout(a)
                        self.event_respawn(a)
                continue
            if a.is_bot:
                bots_ai.update_bot(self, a, dt)
            a.apply_movement(dt)
            # автоматический огонь по зажатой ЛКМ (авто/кулаки; полуавто — действие "fire")
            if a.input.get("f") and a.alive:
                slot = a.slots[a.active_slot]
                wid = slot["weaponId"] if slot else "fists"
                w = config.WEAPONS.get(wid)
                if wid == "fists" or (w and w.get("auto")):
                    combat.fire_weapon(self, a, single_click=False)
            a.update_common(dt)
            loot_mod.auto_pickup(self, a)

        # расталкивание
        alive = [a for a in self.actors if a.alive]
        for i, a in enumerate(alive):
            a.resolve_actor_push(alive[i + 1:])

        # лут: инерция
        for item in self.loot:
            if abs(item["vx"]) > 2 or abs(item["vy"]) > 2:
                item["x"] = max(60, min(self.world_size - 60, item["x"] + item["vx"] * dt))
                item["y"] = max(60, min(self.world_size - 60, item["y"] + item["vy"] * dt))
                drag = 0.06 ** dt
                item["vx"] *= drag
                item["vy"] *= drag

        combat.update_bullets(self, dt)
        combat.update_grenades(self, dt)

        # дым (жизнь)
        for sc in list(self.smoke_clouds):
            sc["life"] -= dt
            if sc["life"] <= 0:
                self.smoke_clouds.remove(sc)

        # победа/поражение
        if self.mode == "br":
            self._check_br_end()
        elif self.mode == "tdm":
            self._check_tdm_end()

        # killfeed стареет
        for kf in list(self.kill_feed):
            kf["age"] = kf.get("age", 0.0) + dt
            if kf["age"] > 6.5:
                self.kill_feed.remove(kf)

    # ------------------------------------------------------------ зона

    def _update_storm(self, dt: float):
        s = self.storm
        s["timer"] -= dt
        if s["shrinking"]:
            t = max(0.0, min(1.0, 1 - s["timer"] / s["duration"]))
            s["cx"] = s["startCx"] + (s["nextCx"] - s["startCx"]) * t
            s["cy"] = s["startCy"] + (s["nextCy"] - s["startCy"]) * t
            s["radius"] = s["startRadius"] + (s["nextRadius"] - s["startRadius"]) * t
            if s["timer"] <= 0:
                s["phase"] += 1
                spec = config.STORM_PHASES[min(s["phase"], len(config.STORM_PHASES) - 1)]
                s["shrinking"] = False
                s["timer"] = spec["wait"]
                s["duration"] = spec["wait"]
                s["dps"] = spec["dps"]
                s["startCx"], s["startCy"], s["startRadius"] = s["cx"], s["cy"], s["radius"]
                max_shift = max(0.0, s["radius"] - spec["radius"]) * 0.55
                ang = self.rng.random() * math.tau
                s["nextCx"] = max(200, min(self.world_size - 200, s["cx"] + math.cos(ang) * max_shift))
                s["nextCy"] = max(200, min(self.world_size - 200, s["cy"] + math.sin(ang) * max_shift))
                s["nextRadius"] = spec["radius"]
        elif s["timer"] <= 0:
            spec = config.STORM_PHASES[min(s["phase"], len(config.STORM_PHASES) - 1)]
            s["shrinking"] = True
            s["timer"] = spec["shrink"]
            s["duration"] = spec["shrink"]
            s["startCx"], s["startCy"], s["startRadius"] = s["cx"], s["cy"], s["radius"]
        for a in self.actors:
            if not a.alive:
                continue
            if math.hypot(a.x - s["cx"], a.y - s["cy"]) > s["radius"]:
                self.damage_actor(a, s["dps"] * dt, None, "Зона", is_zone=True)

    def _update_airdrops(self, dt: float):
        self.airdrop_timer -= dt
        if self.airdrop_timer <= 0 and len(self.airdrops) < 3:
            self.airdrop_timer = 46.0
            s = self.storm
            ang = self.rng.random() * math.tau
            rad = self.rng.random() * max(400, s["nextRadius"] * 0.65)
            ax = max(500, min(self.world_size - 500, s["nextCx"] + math.cos(ang) * rad))
            ay = max(500, min(self.world_size - 500, s["nextCy"] + math.sin(ang) * rad))
            self.airdrops.append({"x": ax, "y": ay, "altitude": 1.0,
                                  "landed": False, "opened": False})
            self.event("airdrop", {"x": ax, "y": ay})
        for ad in list(self.airdrops):
            if not ad["landed"]:
                ad["altitude"] = max(0.0, ad["altitude"] - dt / 8.5)
                if ad["altitude"] <= 0:
                    ad["landed"] = True
                    self.event("airdrop_landed", {"x": ad["x"], "y": ad["y"]})
            elif not ad["opened"]:
                for a in self.actors:
                    if not a.alive:
                        continue
                    if math.hypot(a.x - ad["x"], a.y - ad["y"]) < 52:
                        ad["opened"] = True
                        for d in loot_mod.airdrop_items(self.rng):
                            self.drop_loot(d["itemId"], ad["x"], ad["y"], d["count"])
                        self.event("airdrop_opened", {"x": ad["x"], "y": ad["y"]})
                        break
            if ad["opened"]:
                self.airdrops.remove(ad)

    # ------------------------------------------------------------ бомба

    def _update_bomb_logic(self, dt: float):
        if self.round_reset_timer > 0:
            self.round_reset_timer -= dt
            if self.round_reset_timer <= 0 and not self.match_ended:
                self._reset_bomb_round()
            return
        if self.bomb["status"] != "planted":
            self.round_time_left -= dt
            if self.round_time_left <= 0 and not self.match_ended:
                self._finish_bomb_round("red", "ВРЕМЯ ВЫШЛО — РАУНД ПРОИГРАН")
                return
        if self.bomb["status"] == "carried":
            carrier = self.actors_by_id.get(self.bomb["carrierId"])
            if carrier and carrier.alive:
                self.bomb["x"], self.bomb["y"] = carrier.x, carrier.y
            else:
                self.bomb["status"] = "dropped"
                self.bomb["carrierId"] = None
        elif self.bomb["status"] == "dropped":
            for a in self.actors:
                if a.alive and a.team == "blue" and math.hypot(a.x - self.bomb["x"], a.y - self.bomb["y"]) < 48:
                    a.has_bomb = True
                    self.bomb["status"] = "carried"
                    self.bomb["carrierId"] = a.id
                    break

        # действия игроков (F): заложить/разрядить
        action_active = False
        for a in self.actors:
            if not (a.alive and a.input.get("fk")):
                continue
            site = self._bomb_site_at(a.x, a.y)
            if a.team == "blue" and a.has_bomb and self.bomb["status"] == "carried" and site:
                action_active = True
                self.bomb["actionKind"] = "plant"
                self.bomb["actorActionId"] = a.id
                self.bomb["actionProgress"] = min(1.0, self.bomb["actionProgress"] + dt / 1.8)
                if self.bomb["actionProgress"] >= 1:
                    a.has_bomb = False
                    self.bomb.update({"status": "planted", "carrierId": None,
                                      "siteId": site["id"], "x": a.x, "y": a.y,
                                      "timer": self.bomb["maxTimer"],
                                      "actionProgress": 0.0, "actionKind": None})
                    self.event("bomb_plant", {"site": site["id"]})
                break
            if a.team == "red" and self.bomb["status"] == "planted" \
                    and math.hypot(a.x - self.bomb["x"], a.y - self.bomb["y"]) < 58:
                action_active = True
                self.bomb["actionKind"] = "defuse"
                self.bomb["actorActionId"] = a.id
                self.bomb["actionProgress"] = min(1.0, self.bomb["actionProgress"] + dt / 3.4)
                if self.bomb["actionProgress"] >= 1:
                    self.bomb["status"] = "defused"
                    self.bomb["actionProgress"] = 0.0
                    self.bomb["actionKind"] = None
                    self.event("bomb_defuse", {})
                    self._finish_bomb_round("red", "БОМБА ОБЕЗВРЕЖЕНА!")
                break
        # боты: заложить/разрядить
        if not action_active:
            if self.bomb["status"] == "carried":
                carrier = self.actors_by_id.get(self.bomb["carrierId"])
                if carrier and carrier.alive and carrier.is_bot:
                    site = self._bomb_site_at(carrier.x, carrier.y)
                    if site:
                        action_active = True
                        self.bomb["actionKind"] = "plant"
                        self.bomb["actorActionId"] = carrier.id
                        self.bomb["actionProgress"] = min(1.0, self.bomb["actionProgress"] + dt / 2.2)
                        if self.bomb["actionProgress"] >= 1:
                            carrier.has_bomb = False
                            self.bomb.update({"status": "planted", "carrierId": None,
                                              "siteId": site["id"], "x": carrier.x, "y": carrier.y,
                                              "timer": self.bomb["maxTimer"],
                                              "actionProgress": 0.0, "actionKind": None})
                            self.event("bomb_plant", {"site": site["id"]})
            elif self.bomb["status"] == "planted":
                for a in self.actors:
                    if a.alive and a.team == "red" and a.is_bot \
                            and math.hypot(a.x - self.bomb["x"], a.y - self.bomb["y"]) < 58:
                        action_active = True
                        self.bomb["actionKind"] = "defuse"
                        self.bomb["actorActionId"] = a.id
                        self.bomb["actionProgress"] = min(1.0, self.bomb["actionProgress"] + dt / 3.4)
                        if self.bomb["actionProgress"] >= 1:
                            self.bomb["status"] = "defused"
                            self.bomb["actionProgress"] = 0.0
                            self.bomb["actionKind"] = None
                            self.event("bomb_defuse", {})
                            self._finish_bomb_round("red", "БОМБА ОБЕЗВРЕЖЕНА!")
                        break
        if not action_active and self.bomb["actionProgress"] > 0:
            self.bomb["actionProgress"] = max(0.0, self.bomb["actionProgress"] - dt * 1.5)
            if self.bomb["actionProgress"] <= 0:
                self.bomb["actionKind"] = None
                self.bomb["actorActionId"] = None

        if self.bomb["status"] == "planted":
            self.bomb["timer"] -= dt
            if self.bomb["timer"] <= 0:
                self.bomb["status"] = "exploded"
                combat.trigger_explosion(self, self.bomb["x"], self.bomb["y"], 440, 180, None, "Бомба C4")
                self.event("bomb_boom", {"x": self.bomb["x"], "y": self.bomb["y"]})
                self._finish_bomb_round("blue", "БОМБА ВЗОРВАЛАСЬ!")
                return

        blue_alive = sum(1 for a in self.actors if a.team == "blue" and a.alive)
        red_alive = sum(1 for a in self.actors if a.team == "red" and a.alive)
        if red_alive == 0 and self.bomb["status"] != "exploded":
            self._finish_bomb_round("blue", "ВСЕ ВРАГИ УНИЧТОЖЕНЫ!")
        elif blue_alive == 0 and self.bomb["status"] != "planted":
            self._finish_bomb_round("red", "АТАКА РАЗБИТА!")

    def _bomb_site_at(self, x: float, y: float) -> dict | None:
        for s in self.bomb_sites:
            if math.hypot(x - s["x"], y - s["y"]) < s["radius"]:
                return s
        return None

    def _finish_bomb_round(self, winner: str, label: str):
        if self.round_reset_timer > 0 or self.match_ended:
            return
        if winner == "blue":
            self.round_wins_blue += 1
        else:
            self.round_wins_red += 1
        self.event("bomb_round_end", {"winner": winner, "label": label,
                                      "winsBlue": self.round_wins_blue,
                                      "winsRed": self.round_wins_red})
        if self.round_wins_blue >= self.round_target_wins:
            self._end_match("blue")
        elif self.round_wins_red >= self.round_target_wins:
            self._end_match("red")
        else:
            self.round_reset_timer = 2.8

    # ------------------------------------------------------------ урон/смерть

    def damage_actor(self, target: Actor, raw_dmg: float, attacker: "Actor | None",
                     weapon_name: str, is_zone: bool = False,
                     armor_pierce: float = 0.0, is_melee: bool = False):
        if not target.alive:
            return
        if not is_zone and attacker is not None and attacker is not target \
                and attacker.fury_until > self.match_time:
            raw_dmg *= 1.25
        dmg = raw_dmg
        if not is_zone:
            red = min(0.68, config.VEST_REDUCTION[min(target.vest, 3)]
                      + config.HELMET_REDUCTION[min(target.helmet, 3)]) * (1 - armor_pierce)
            dmg *= 1 - red
        target.hp -= dmg
        if not is_zone:
            target.damage_taken += dmg
            target.hit_flash = 1.0
            if attacker and attacker is not target:
                target.last_hit_by = attacker.id
                target.last_dmg_angle = math.atan2(attacker.y - target.y, attacker.x - target.x)
        if attacker is not None and attacker is not target:
            attacker.damage_dealt += dmg
        if target.hp <= 0:
            target.hp = 0.0
            target.alive = False
            target.death_timer = 0.0
            target.active_heal = None
            target.kill_streak = 0
            if attacker is not None and attacker is not target:
                attacker.kills += 1
                attacker.kill_streak = (attacker.kill_streak or 0) + 1
                attacker.kill_streak_timer = 7.5
                if not attacker.is_bot:
                    attacker.hp = min(attacker.max_hp, attacker.hp + 12)
                    if attacker.kill_streak >= 3:
                        attacker.fury_until = self.match_time + 8
            if not target.is_bot and target.conn is not None and self.mode == "br":
                self.event("you_died", {
                    "killer": ("Красная зона" if is_zone else (attacker.name if attacker else "Неизвестно")),
                    "weapon": ("Шторм" if is_zone else weapon_name),
                    "rank": self._br_rank_of(target),
                }, to=target.conn)
            self.event("kill", {
                "k": "Зона" if is_zone else (attacker.name if attacker else "?"),
                "v": target.name, "w": "Шторм" if is_zone else weapon_name,
                "zone": 1 if is_zone else 0, "melee": 1 if is_melee else 0,
                "kp": 1 if (attacker and not attacker.is_bot) else 0,
                "vp": 0 if target.is_bot else 1,
            })
            self.kill_feed.insert(0, {"id": self.next_kill_id, "k": ("Зона" if is_zone else (attacker.name if attacker else "?")),
                                      "v": target.name, "w": ("Шторм" if is_zone else weapon_name),
                                      "zone": is_zone, "melee": is_melee})
            self.next_kill_id += 1
            self.kill_feed = self.kill_feed[:5]
            if self.mode == "tdm":
                if target.team == "red":
                    self.team_score_blue += 1
                elif target.team == "blue":
                    self.team_score_red += 1
                target.respawn_timer = 2.6
            elif self.mode == "bomb":
                if target.has_bomb and self.bomb["status"] == "carried":
                    target.has_bomb = False
                    self.bomb["status"] = "dropped"
                    self.bomb["carrierId"] = None
                    self.bomb["x"], self.bomb["y"] = target.x, target.y
            elif self.mode == "br":
                loot_mod.drop_actor_loot(self, target)

    def _br_rank_of(self, target: Actor) -> int:
        alive = sum(1 for a in self.actors if a.alive)
        return alive + 1

    def _check_br_end(self):
        if self.match_ended:
            return
        alive = [a for a in self.actors if a.alive]
        alive_teams = {a.team if (self.target_squad > 1 and a.team) else a.id for a in alive}
        if not alive:
            self._end_match(None)
            return
        if len(alive_teams) <= 1:
            self._end_match(alive[0])

    def _check_tdm_end(self):
        if self.match_ended:
            return
        human = next((a for a in self.actors if a.conn is not None), None)
        if human is None:
            return
        if self.team_score_blue >= self.tdm_target_kills or \
                (self.match_time >= self.tdm_time_limit and self.team_score_blue >= self.team_score_red):
            self._end_match("blue")
        elif self.team_score_red >= self.tdm_target_kills or \
                (self.match_time >= self.tdm_time_limit and self.team_score_red > self.team_score_blue):
            self._end_match("red")

    def _end_match(self, winner: "Actor | str | None", human_rank: int | None = None):
        """Завершение матча: winner = Actor (BR), 'blue'/'red' (команды) или None."""
        if self.match_ended:
            return
        self.match_ended = True
        self.status = "ended"
        self.restart_timer = settings.br_restart_delay
        self.winner_team = winner if isinstance(winner, str) else None
        for human in [a for a in self.actors if a.conn is not None]:
            outcome = None
            rank = None
            if self.mode == "br":
                won = (winner is human) or (
                    self.target_squad > 1 and winner is not None
                    and human.team and winner.team == human.team)
                if human.alive and won:
                    outcome, rank = "victory", 1
                elif human.alive:
                    outcome, rank = "victory", max(1, len({a.team for a in self.actors if a.alive}))
                else:
                    outcome, rank = "defeat", human_rank or self._br_rank_of(human)
            else:
                if self.winner_team == human.team:
                    outcome, rank = "victory", 1
                else:
                    outcome, rank = "defeat", 2
            self.event("match_end", {
                "outcome": outcome, "rank": rank, "kills": human.kills,
                "damage": round(human.damage_dealt), "alive": human.alive,
                "winnerTeam": self.winner_team,
                "scoreBlue": self.team_score_blue, "scoreRed": self.team_score_red,
                "winsBlue": self.round_wins_blue, "winsRed": self.round_wins_red,
            }, to=human.conn)

    def _restart_match(self):
        """Новый матч в комнате с новой картой BR / сбросом счёта."""
        self.match_ended = False
        self.end_outcome = None
        self.status = "running"
        self.match_time = 0.0
        self.bullets.clear()
        self.grenades.clear()
        self.fire_zones.clear()
        self.smoke_clouds.clear()
        self.airdrops.clear()
        self.kill_feed.clear()
        self.team_score_blue = self.team_score_red = 0
        self.round_wins_blue = self.round_wins_red = 0
        self.round_number = 1
        self.winner_team = None
        # новая карта
        seed = self.rng.randrange(1 << 31)
        if self.mode == "br":
            self.map = generate_map("br", None, seed=seed)
        else:
            self.map = generate_map("fun" if self.is_fun else self.mode, self.map_id, seed=seed)
        self._apply_map(self.map)
        # респавн всех
        for a in list(self.actors):
            if a.conn is None:
                # ботов пересоздаём
                self.actors.remove(a)
                self.actors_by_id.pop(a.id, None)
        self._spawn_bots_initial()
        if self.mode in ("tdm", "bomb"):
            self._start_team_match()
            self._send_team_state()
        for a in self.actors:
            if a.conn is not None:
                if self.mode == "br":
                    pos = self.find_safe_spawn(280, self.world_size - 280)
                    a.x, a.y = pos
                a.alive = True
                a.hp = a.max_hp
                a.kills = 0
                a.damage_dealt = 0
                if self.mode in ("tdm", "bomb"):
                    self.equip_team_loadout(a)
        self.event("map_reset", {"mapSeed": seed})

    def _apply_map(self, map_data: dict):
        self.world_size = map_data["worldSize"]
        self.map_km = map_data["mapKm"]
        self.map_name = map_data.get("name")
        self.river_points = [(p["x"], p["y"]) for p in map_data["riverPoints"]]
        self.river_half_width = map_data["riverHalfWidth"]
        self.bridges = map_data["bridges"]
        self.buildings = map_data["buildings"]
        self.roads = map_data["roads"]
        self.bomb_sites = map_data["bombSites"]
        self.obstacles = map_data["obstacles"]
        self.loot = list(map_data["loot"])
        self.obs_grid.rebuild(self.obstacles)
        self._rebuild_loot_index()
        self.next_loot_id = map_data["nextLootId"]
        if self.mode == "br":
            self.storm = {
                "phase": 0, "cx": self.world_size / 2, "cy": self.world_size / 2,
                "radius": self.world_size * 0.72,
                "nextCx": self.world_size * (0.36 + self.rng.random() * 0.28),
                "nextCy": self.world_size * (0.36 + self.rng.random() * 0.28),
                "nextRadius": config.STORM_PHASES[0]["radius"],
                "startCx": self.world_size / 2, "startCy": self.world_size / 2,
                "startRadius": self.world_size * 0.72,
                "timer": config.STORM_PHASES[0]["wait"],
                "duration": config.STORM_PHASES[0]["wait"],
                "shrinking": False, "dps": config.STORM_PHASES[0]["dps"],
            }
        self.airdrop_timer = 30.0

    # ------------------------------------------------------------ препятствия/лут API

    def spawn_bullet(self, bullet: "combat.Bullet"):
        self.bullets.append(bullet)

    def damage_obstacle(self, o: dict, dmg: float, owner: "Actor | None"):
        """Порт damageObstacle."""
        if o["kind"] == "tree":
            o["hp"] -= dmg
            if o["hp"] <= 0:
                o["kind"] = "stump"
                o["solid"] = False
                o["destructible"] = False
                o["radius"] = max(12, o["radius"] * 0.68)
                self.obs_grid.rebuild(self.obstacles)
                self.event("obs_change", {"id": o["id"], "kind": "stump"})
            return
        if not o.get("destructible"):
            return
        o["hp"] -= dmg
        if o["hp"] <= 0:
            if o in self.obstacles:
                self.obstacles.remove(o)
            self.obs_grid.rebuild(self.obstacles)
            tier = {"bunker_crate": "bunker", "ammo_crate": "ammo"}.get(o["kind"], "wood")
            if o["kind"] == "barrel":
                combat.trigger_explosion(self, o["x"], o["y"], 165, 110, owner, "Бочка")
            else:
                for d in loot_mod.roll_loot_safe(tier, self.rng):
                    self.drop_loot(d["itemId"], o["x"], o["y"], d["count"])
            self.event("obs_destroy", {"id": o["id"]})

    def drop_loot(self, item_id: str, x: float, y: float, count: int = 1,
                  backward: bool = False, angle: float | None = None):
        ang = self.rng.random() * math.tau if angle is None else angle
        spd = 80 + self.rng.random() * 140
        item = {"id": self.next_loot_id, "itemId": item_id, "x": x, "y": y,
                "vx": math.cos(ang) * spd, "vy": math.sin(ang) * spd,
                "count": count, "bobPhase": self.rng.random() * math.tau}
        self.next_loot_id += 1
        self.loot.append(item)
        self._loot_index_insert(item)
        self.loot_added.append(item)
        return item

    def remove_loot(self, item: dict):
        if item in self.loot:
            self.loot.remove(item)
        self.loot_removed.add(item["id"])
        self._loot_index_remove(item)

    def loot_near(self, a: "Actor", r: float) -> list[dict]:
        """Лут рядом с актёром через индексную сетку (для автоподбора)."""
        return self.loot_query(a.x, a.y, r)

    def loot_query(self, x: float, y: float, r: float) -> list[dict]:
        res = []
        cols = self._loot_cols
        cx0 = max(0, int((x - r) / LOOT_CELL))
        cx1 = min(cols - 1, int((x + r) / LOOT_CELL))
        cy0 = max(0, int((y - r) / LOOT_CELL))
        cy1 = min(cols - 1, int((y + r) / LOOT_CELL))
        for cy in range(cy0, cy1 + 1):
            for cx in range(cx0, cx1 + 1):
                for item in self._loot_grid.get(cy * cols + cx, ()):
                    res.append(item)
        return res

    def _rebuild_loot_index(self):
        cols = max(1, math.ceil(self.world_size / LOOT_CELL))
        self._loot_cols = cols
        self._loot_grid: dict[int, list[dict]] = {}
        for item in self.loot:
            self._loot_index_insert(item)

    def _loot_index_insert(self, item: dict):
        cols = self._loot_cols
        k = min(cols - 1, max(0, int(item["y"] / LOOT_CELL))) * cols \
            + min(cols - 1, max(0, int(item["x"] / LOOT_CELL)))
        self._loot_grid.setdefault(k, []).append(item)

    def _loot_index_remove(self, item: dict):
        cols = self._loot_cols
        k = min(cols - 1, max(0, int(item["y"] / LOOT_CELL))) * cols \
            + min(cols - 1, max(0, int(item["x"] / LOOT_CELL)))
        arr = self._loot_grid.get(k)
        if arr and item in arr:
            arr.remove(item)

    # ------------------------------------------------------------ гранаты

    def actor_throw(self, a: "Actor", kind: str) -> bool:
        """Порт throwGrenade/throwSmoke/throwMolotov."""
        speeds = {"frag": 510, "smoke": 460, "molotov": 540}
        vz = {"frag": 165, "smoke": 150, "molotov": 150}
        fuse = {"frag": 2.0, "smoke": 1.35, "molotov": 1.7}
        if a.fire_cooldown > 0 or a.meds.get(kind, 0) <= 0:
            return False
        a.meds[kind] -= 1
        a.fire_cooldown = 0.75 if kind == "frag" else 0.6
        if kind == "frag" and a.meds["frag"] <= 0:
            a.slots[3] = None
            if a.active_slot == 3:
                a.active_slot = 0 if a.slots[0] else 1 if a.slots[1] else 2
        g = combat.Grenade(self.next_grenade_id, a, kind, speeds[kind], vz[kind], fuse[kind])
        self.next_grenade_id += 1
        self.grenades.append(g)
        self.event("throw", {"x": a.x, "y": a.y, "kind": kind, "sid": a.id})
        return True

    def remove_grenade(self, g: "combat.Grenade"):
        if g in self.grenades:
            self.grenades.remove(g)

    def ignite_fire(self, x: float, y: float, owner_id: int | None):
        self.fire_zones.append({"x": x, "y": y, "r": 30.0, "maxR": 150.0,
                                "life": 7.5, "maxLife": 7.5, "tick": 0.2,
                                "ownerId": owner_id})
        self.event("fire", {"x": x, "y": y})

    def spawn_smoke(self, x: float, y: float):
        self.smoke_clouds.append({"x": x, "y": y, "r": 42.0, "maxR": 168.0,
                                  "life": 13.5, "maxLife": 13.5})
        self.event("smoke_popped", {"x": x, "y": y})

    # ------------------------------------------------------------ события

    def event(self, kind: str, data: dict, to=None):
        ev = {"e": kind, **data}
        if to is not None:
            to.send_event(ev)
        else:
            self.events.append(ev)

    def event_shot(self, a: "Actor", weapon_id: str):
        self.events.append({"e": "shot", "x": round(a.x, 1), "y": round(a.y, 1),
                            "wid": weapon_id, "sid": a.id})

    def event_hit(self, x: float, y: float, armor_tier: int, lethal: bool, shooter: "Actor | None"):
        self.events.append({"e": "hit", "x": round(x, 1), "y": round(y, 1),
                            "armor": armor_tier, "lethal": 1 if lethal else 0,
                            "sid": shooter.id if shooter else 0})

    def event_obs_hit(self, x: float, y: float, surface: str):
        self.events.append({"e": "obs_hit", "x": round(x, 1), "y": round(y, 1), "s": surface})

    def event_ricochet(self, x: float, y: float):
        self.events.append({"e": "ricochet", "x": round(x, 1), "y": round(y, 1)})

    def event_explosion(self, x: float, y: float, radius: float):
        self.events.append({"e": "explosion", "x": round(x, 1), "y": round(y, 1),
                            "r": round(radius)})

    def event_pickup(self, a: "Actor", item: dict):
        self.events.append({"e": "pickup", "iid": item["itemId"],
                            "sid": a.id, "you": 0 if a.is_bot else 1})

    def event_join(self, a: "Actor"):
        self.events.append({"e": "join", "name": a.name, "id": a.id,
                           "team": a.team or "", "bot": 1 if a.is_bot else 0})

    def event_left(self, a: "Actor"):
        self.events.append({"e": "left", "name": a.name, "id": a.id})

    def event_respawn(self, a: "Actor"):
        self.events.append({"e": "respawn", "sid": a.id})

    def _send_team_state(self):
        pass

    # ------------------------------------------------------------ снапшоты

    def build_snapshot(self, viewer: "Actor") -> dict:
        """Снапшот мира для конкретного игрока (interest-менеджмент)."""
        vx, vy = viewer.x, viewer.y
        cull = SNAP_CULL_DIST if self.mode == "br" else max(self.world_size, SNAP_CULL_DIST) * 1.5

        players = []
        for a in self.actors:
            d = math.hypot(a.x - vx, a.y - vy)
            if a is not viewer and d > cull:
                continue
            slot = a.slots[a.active_slot]
            wid = slot["weaponId"] if slot else "fists"
            heal = a.active_heal["kind"] if a.active_heal else ""
            players.append([
                a.id, round(a.x, 1), round(a.y, 1), round(a.angle, 3),
                round(a.hp, 1), 1 if a.alive else 0, a.active_slot, wid,
                a.vest, a.helmet,
                round(a.melee_swing, 2), round(a.muzzle_flash, 2),
                1 if a.dash_timer > 0 else 0, a.team or "",
                round(a.boost), heal, round(a.reload_timer, 2), round(a.reload_duration, 2),
                round(a.walk_dist, 1), 1 if a.in_bush else 0,
                1 if (a.has_bomb and self.mode == "bomb") else 0,
            ])

        bullets = []
        for b in self.bullets:
            if math.hypot(b.x - vx, b.y - vy) > cull + 300:
                continue
            bullets.append([b.id, round(b.x, 1), round(b.y, 1), round(b.prev_x, 1),
                            round(b.prev_y, 1), round(b.vx, 1), round(b.vy, 1),
                            b.weapon_id, b.owner_id])

        grenades = [[g.id, g.kind, round(g.x, 1), round(g.y, 1), round(g.z, 1), round(g.angle, 2)]
                    for g in self.grenades]
        smokes = [[round(s["x"], 1), round(s["y"], 1), round(s["r"], 1),
                   round(s["maxR"]), round(s["life"], 1), round(s["maxLife"], 1)]
                  for s in self.smoke_clouds]
        fires = [[round(f["x"], 1), round(f["y"], 1), round(f["r"], 1), round(f["life"], 1)]
                 for f in self.fire_zones]
        airdrops = [[round(ad["x"], 1), round(ad["y"], 1), round(ad["altitude"], 3),
                     1 if ad["landed"] else 0] for ad in self.airdrops]

        # лут: удаления шлём все (клиент игнорирует неизвестные), добавления — только видимые
        loot_add = [[it["id"], it["itemId"], round(it["x"], 1), round(it["y"], 1), it["count"]]
                    for it in self.loot_added
                    if math.hypot(it["x"] - vx, it["y"] - vy) < cull]
        loot_del = list(self.loot_removed)

        storm = self.storm
        snap = {
            "t": "snap", "st": round(self.match_time, 2), "tick": self.tick_count,
            "as": viewer.last_seq,
            "you": self._own_state(viewer),
            "p": players, "b": bullets, "g": grenades, "sm": smokes,
            "fz": fires, "ad": airdrops,
            "storm": [round(storm["cx"], 1), round(storm["cy"], 1), round(storm["radius"], 1),
                      storm["phase"], round(storm["timer"], 1), 1 if storm["shrinking"] else 0,
                      storm["dps"]],
            "lA": loot_add, "lD": loot_del,
            "ev": self.events,
            "alive": sum(1 for a in self.actors if a.alive),
            "total": len(self.actors),
            "bomb": self._bomb_state(),
            "sc": self._score_state(),
        }
        if self.roster_dirty:
            snap["ro"] = self._roster_rows()
        return snap

    def _roster_rows(self) -> list[list]:
        return [[a.id, a.name, a.team or "", 1 if a.is_bot else 0, a.color]
                for a in self.actors]

    def _own_state(self, a: "Actor") -> dict:
        slots = []
        for sl in a.slots:
            if sl is None:
                slots.append(None)
            else:
                w = config.WEAPONS.get(sl["weaponId"], {})
                slots.append({"wid": sl["weaponId"], "mag": sl["ammoInMag"]})
        return {
            "x": round(a.x, 2), "y": round(a.y, 2), "a": round(a.angle, 3),
            "hp": round(a.hp, 1), "boost": round(a.boost, 1), "stam": round(a.stamina, 1),
            "alive": a.alive, "slot": a.active_slot, "slots": slots,
            "ammo": a.ammo, "meds": a.meds,
            "vest": a.vest, "helmet": a.helmet, "pack": a.pack, "scope": a.scope,
            "reload": round(a.reload_timer, 2), "reloadDur": round(a.reload_duration, 2),
            "heal": a.active_heal["kind"] if a.active_heal else None,
            "healP": round(a.active_heal["timer"] / a.active_heal["duration"], 3)
            if a.active_heal else 0,
            "dashCd": round(a.dash_cooldown, 2),
            "dashT": round(a.dash_timer, 2),
            "dashVx": round(a.dash_vx, 1), "dashVy": round(a.dash_vy, 1),
            "kills": a.kills, "dmg": round(a.damage_dealt),
            "team": a.team or "", "hasBomb": a.has_bomb,
            "resawn": round(a.respawn_timer, 1),
        }

    def _bomb_state(self) -> list | None:
        if self.mode != "bomb":
            return None
        b = self.bomb
        return [b["status"], round(b["x"], 1), round(b["y"], 1), b["siteId"] or "",
                round(b["timer"], 1), round(b["actionProgress"], 3), b["actionKind"] or "",
                b["actorActionId"] or 0]

    def _score_state(self) -> dict:
        return {
            "tb": self.team_score_blue, "tr": self.team_score_red,
            "target": self.tdm_target_kills,
            "timeLeft": round(max(0.0, self.tdm_time_limit - self.match_time), 1),
            "rNum": self.round_number, "wb": self.round_wins_blue,
            "wr": self.round_wins_red, "rTarget": self.round_target_wins,
            "rTime": round(self.round_time_left, 1),
        }

    def flush_frame_events(self):
        """Сброс накопленных событий после рассылки снапшотов."""
        self.events = []
        self.loot_added = []
        self.loot_removed = set()
        self.roster_dirty = False

    def map_payload(self) -> dict:
        """Компактная карта для клиента (welcome)."""
        return {
            "worldSize": self.world_size, "mapKm": self.map_km,
            "name": self.map_name, "theme": self.map_theme,
            "river": [[round(p[0]), round(p[1])] for p in self.river_points],
            "rhw": self.river_half_width,
            "bridges": self.bridges,
            "roads": self.roads,
            "buildings": [[b["id"], b["kind"], b["x"], b["y"], b["w"], b["h"],
                           b["floorColor"], b["roofColor"], b["roofTrim"]] for b in self.buildings],
            "obstacles": self._obstacle_rows(),
            "loot": [[it["id"], it["itemId"], round(it["x"]), round(it["y"]), it["count"]]
                     for it in self.loot],
            "bombSites": self.bomb_sites,
            "spawnsBlue": self.spawns_blue, "spawnsRed": self.spawns_red,
            "mapZones": self.map.get("zones", []),
            "mapLabels": self.map.get("labels", []),
        }

    def _obstacle_rows(self) -> list[list]:
        rows = []
        for o in self.obstacles:
            rows.append([
                o["id"], o["kind"], round(o["x"], 1), round(o["y"], 1),
                round(o["radius"], 1),
                o.get("w") or 0, o.get("h") or 0,
                round(o.get("angle", 0), 3),
                o["hp"], o["maxHp"], 1 if o["solid"] else 0,
                1 if o.get("destructible") else 0,
                round(o.get("scale", 1), 3), o.get("variant", 0),
                o.get("buildingId") or 0,
                o.get("wallColor") or "", o.get("wallEdge") or "", o.get("wallLight") or "",
            ])
        return rows
