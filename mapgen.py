"""Генерация карт — faithful-порт generateMap / generateTdmMap / generateBombMap /
generateFunMap из оригинального движка.

Сервер — источник истины: он генерирует карту и рассылает её клиентам,
клиент рендерит ровно те же данные-структуры, что и в одиночной игре.
"""
from __future__ import annotations

import math
import random
from typing import Any

import config
from geom import dist_to_segment, get_river_distance

WALL_KINDS = ("wall", "crate", "ammo_crate", "bunker_crate")


def rand(rng: random.Random, a: float, b: float) -> float:
    return a + rng.random() * (b - a)


class _CompactHelpers:
    """Порт buildCompactHelpers: стены/ящики/бочки/камни/деревья/кусты."""

    def __init__(self):
        self.next_obstacle_id = 1
        self.next_loot_id = 1

    def add_wall(self, obstacles: list, x: float, y: float, w: float, h: float, building_id: int | None = None):
        obstacles.append({
            "id": self.next_obstacle_id, "kind": "wall",
            "x": x + w / 2, "y": y + h / 2, "w": w, "h": h,
            "radius": math.hypot(w, h) / 2, "angle": 0,
            "hp": 99999, "maxHp": 99999,
            "solid": True, "destructible": False, "hitFlash": 0, "scale": 1, "variant": 0,
            "buildingId": building_id,
        })
        self.next_obstacle_id += 1

    def add_building(self, buildings: list, obstacles: list, kind: str, bx: float, by: float, w: float, h: float):
        bid = len(buildings) + 1
        floor_color = {"house": "#9e7a52", "warehouse": "#6c7274", "bunker": "#505652"}[kind]
        roof_color = {"house": "#6d4a31", "warehouse": "#4d5c66", "bunker": "#3d473d"}[kind]
        roof_trim = {"house": "#4a311f", "warehouse": "#364148", "bunker": "#2a322a"}[kind]
        buildings.append({
            "id": bid, "kind": kind, "x": bx, "y": by, "w": w, "h": h,
            "floorColor": floor_color, "roofColor": roof_color, "roofTrim": roof_trim,
            "roofAlpha": 1,
        })
        wall_t, door_w = 18, 78
        top_side = (w - door_w) / 2
        self.add_wall(obstacles, bx, by, top_side, wall_t, bid)
        self.add_wall(obstacles, bx + top_side + door_w, by, top_side, wall_t, bid)
        self.add_wall(obstacles, bx, by + h - wall_t, top_side, wall_t, bid)
        self.add_wall(obstacles, bx + top_side + door_w, by + h - wall_t, top_side, wall_t, bid)
        side_h = (h - door_w) / 2
        self.add_wall(obstacles, bx, by + wall_t, wall_t, side_h - wall_t, bid)
        self.add_wall(obstacles, bx, by + side_h + door_w, wall_t, side_h - wall_t, bid)
        self.add_wall(obstacles, bx + w - wall_t, by + wall_t, wall_t, side_h - wall_t, bid)
        self.add_wall(obstacles, bx + w - wall_t, by + side_h + door_w, wall_t, side_h - wall_t, bid)

    def add_crate(self, obstacles: list, x: float, y: float, kind: str = "crate"):
        hp = 140 if kind == "bunker_crate" else 85
        obstacles.append({
            "id": self.next_obstacle_id, "kind": kind, "x": x, "y": y,
            "radius": 21, "w": 38, "h": 38, "angle": 0,
            "hp": hp, "maxHp": hp, "solid": True, "destructible": True,
            "hitFlash": 0, "scale": 1, "variant": 0,
        })
        self.next_obstacle_id += 1

    def add_barrel(self, obstacles: list, x: float, y: float):
        obstacles.append({
            "id": self.next_obstacle_id, "kind": "barrel", "x": x, "y": y,
            "radius": 18, "angle": 0, "hp": 60, "maxHp": 60,
            "solid": True, "destructible": True, "hitFlash": 0, "scale": 1, "variant": 0,
        })
        self.next_obstacle_id += 1

    def add_rock(self, obstacles: list, x: float, y: float, r: float = 38):
        obstacles.append({
            "id": self.next_obstacle_id, "kind": "rock", "x": x, "y": y,
            "radius": r, "angle": rand(_rng, 0, math.tau), "hp": 9999, "maxHp": 9999,
            "solid": True, "destructible": False, "hitFlash": 0, "scale": 1,
            "variant": int(rand(_rng, 0, 3)),
        })
        self.next_obstacle_id += 1

    def add_tree(self, obstacles: list, x: float, y: float):
        obstacles.append({
            "id": self.next_obstacle_id, "kind": "tree", "x": x, "y": y,
            "radius": rand(_rng, 18, 25), "angle": rand(_rng, 0, math.tau),
            "hp": 260, "maxHp": 260, "solid": True, "destructible": False,
            "hitFlash": 0, "scale": rand(_rng, 0.92, 1.38), "variant": int(rand(_rng, 0, 3)),
        })
        self.next_obstacle_id += 1

    def add_bush(self, obstacles: list, x: float, y: float):
        obstacles.append({
            "id": self.next_obstacle_id, "kind": "bush", "x": x, "y": y,
            "radius": rand(_rng, 28, 40), "angle": rand(_rng, 0, math.tau),
            "hp": 9999, "maxHp": 9999, "solid": False, "destructible": False,
            "hitFlash": 0, "scale": 1, "variant": int(rand(_rng, 0, 2)),
        })
        self.next_obstacle_id += 1

    def add_loot(self, loot: list, item_id: str, x: float, y: float, count: int = 1):
        loot.append({
            "id": self.next_loot_id, "itemId": item_id, "x": x, "y": y,
            "vx": 0.0, "vy": 0.0, "count": count, "bobPhase": rand(_rng, 0, math.tau),
        })
        self.next_loot_id += 1


_rng = random.Random()


def _set_seed(seed: int):
    _rng.seed(seed)


# ---------------------------------------------------------------- BR карта

def generate_br_map(seed: int) -> dict:
    _set_seed(seed)
    rng = _rng
    ws = config.WORLD_SIZE
    obstacles: list[dict] = []
    loot: list[dict] = []
    buildings: list[dict] = []
    bridges: list[dict] = []
    roads: list[dict] = []
    h = _CompactHelpers()

    # река
    river_half_width = 110.0
    river_points: list[tuple[float, float]] = []
    steps = 18
    ry = ws * rand(rng, 0.44, 0.56)
    for i in range(steps + 1):
        rx = ws / steps * i
        if 0 < i < steps:
            ry += rand(rng, -580, 580)
            ry = max(ws * 0.28, min(ws * 0.72, ry))
        river_points.append((rx, ry))

    # дороги + мосты
    road_xs = [ws * f for f in (0.18, 0.39, 0.61, 0.82)]
    road_ys = [ws * f for f in (0.17, 0.35, 0.67, 0.84)]
    for rx in road_xs:
        roads.append({"x1": rx, "y1": 350, "x2": rx, "y2": ws - 350, "w": 120})
        bridge_y = ws / 2
        for i in range(len(river_points) - 1):
            a, b = river_points[i], river_points[i + 1]
            if a[0] <= rx <= b[0]:
                t = (rx - a[0]) / (b[0] - a[0])
                bridge_y = a[1] + (b[1] - a[1]) * t
                break
        bridges.append({"x": rx - 72, "y": bridge_y - river_half_width - 52,
                        "w": 144, "h": 324, "horizontal": False})
    for ry_line in road_ys:
        roads.append({"x1": 350, "y1": ry_line, "x2": ws - 350, "y2": ry_line, "w": 96})

    # сетка для проверки перекрытий
    cell = 400
    grid: dict[int, list[dict]] = {}

    def grid_key(cx: int, cy: int) -> int:
        return cx * 1000 + cy

    def insert(o: dict):
        reach = (max(o.get("w") or 0, o.get("h") or 0) * 0.5
                 if o["kind"] == "wall" else o["radius"])
        x0, x1 = int((o["x"] - reach) // cell), int((o["x"] + reach) // cell)
        y0, y1 = int((o["y"] - reach) // cell), int((o["y"] + reach) // cell)
        for cx in range(x0, x1 + 1):
            for cy in range(y0, y1 + 1):
                grid.setdefault(grid_key(cx, cy), []).append(o)

    for o in obstacles:
        insert(o)

    def overlaps_obstacle(x: float, y: float, r: float, pad: float = 12) -> bool:
        reach = r + pad + 180
        x0, x1 = int((x - reach) // cell), int((x + reach) // cell)
        y0, y1 = int((y - reach) // cell), int((y + reach) // cell)
        for cx in range(x0, x1 + 1):
            for cy in range(y0, y1 + 1):
                for o in grid.get(grid_key(cx, cy), ()):
                    if o["kind"] == "wall" and o.get("w"):
                        if (x + r + pad > o["x"] - o["w"] / 2 and x - r - pad < o["x"] + o["w"] / 2
                                and y + r + pad > o["y"] - o["h"] / 2 and y - r - pad < o["y"] + o["h"] / 2):
                            return True
                    else:
                        dx, dy = x - o["x"], y - o["y"]
                        md = o["radius"] + r + pad
                        if dx * dx + dy * dy < md * md:
                            return True
        return False

    def is_on_road(x: float, y: float, pad: float = 28) -> bool:
        for rd in roads:
            if dist_to_segment(x, y, rd["x1"], rd["y1"], rd["x2"], rd["y2"]) < rd["w"] * 0.5 + pad:
                return True
        return False

    def overlaps_building(x: float, y: float, w: float, h: float, pad: float = 110) -> bool:
        for b in buildings:
            if (x < b["x"] + b["w"] + pad and x + w + pad > b["x"]
                    and y < b["y"] + b["h"] + pad and y + h + pad > b["y"]):
                return True
        return False

    # здания
    specs: list[dict] = []
    for _ in range(6):
        specs.append({"kind": "bunker", "w": 280, "h": 220})
    for _ in range(14):
        specs.append({"kind": "warehouse", "w": 340, "h": 220})
    for _ in range(32):
        specs.append({"kind": "house", "w": 245, "h": 195})
    wall_t, door_w = 18, 74
    hubs = [{"x": hx, "y": hy} for hx in road_xs for hy in road_ys]

    def add_wall(x: float, y: float, w: float, hh: float, bid: int):
        o = {
            "id": h.next_obstacle_id, "kind": "wall",
            "x": x + w / 2, "y": y + hh / 2, "w": w, "h": hh,
            "radius": math.hypot(w, hh) / 2, "angle": 0,
            "hp": 99999, "maxHp": 99999, "solid": True, "destructible": False,
            "hitFlash": 0, "scale": 1, "variant": 0, "buildingId": bid,
        }
        h.next_obstacle_id += 1
        obstacles.append(o)
        insert(o)

    for spec in specs:
        for _attempt in range(90):
            if _attempt < 55 and hubs:
                hub = hubs[int(rand(rng, 0, len(hubs))) % len(hubs)]
                bx = hub["x"] + rand(rng, -950, 950) - spec["w"] / 2
                by = hub["y"] + rand(rng, -800, 800) - spec["h"] / 2
                bx = max(450, min(ws - 450 - spec["w"], bx))
                by = max(450, min(ws - 450 - spec["h"], by))
            else:
                bx = rand(rng, 500, ws - 500 - spec["w"])
                by = rand(rng, 500, ws - 500 - spec["h"])
            cx, cy = bx + spec["w"] / 2, by + spec["h"] / 2
            if get_river_distance(cx, cy, river_points) < river_half_width + max(spec["w"], spec["h"]) * 0.72:
                continue
            if is_on_road(cx, cy, max(spec["w"], spec["h"]) * 0.45):
                continue
            if overlaps_building(bx, by, spec["w"], spec["h"], 140):
                continue
            bid = len(buildings) + 1
            kind = spec["kind"]
            floor_color = {"house": "#9e7a52", "warehouse": "#6c7274", "bunker": "#505652"}[kind]
            roof_color = {"house": "#6d4a31", "warehouse": "#4d5c66", "bunker": "#3d473d"}[kind]
            roof_trim = {"house": "#4a311f", "warehouse": "#364148", "bunker": "#2a322a"}[kind]
            buildings.append({
                "id": bid, "kind": kind, "x": bx, "y": by, "w": spec["w"], "h": spec["h"],
                "floorColor": floor_color, "roofColor": roof_color, "roofTrim": roof_trim,
                "roofAlpha": 1,
            })
            top_side = (spec["w"] - door_w) / 2
            add_wall(bx, by, top_side, wall_t, bid)
            add_wall(bx + top_side + door_w, by, top_side, wall_t, bid)
            add_wall(bx, by + spec["h"] - wall_t, top_side, wall_t, bid)
            add_wall(bx + top_side + door_w, by + spec["h"] - wall_t, top_side, wall_t, bid)
            if kind == "warehouse":
                left_side = (spec["h"] - door_w) / 2
                add_wall(bx, by + wall_t, wall_t, left_side - wall_t, bid)
                add_wall(bx, by + left_side + door_w, wall_t, left_side - wall_t, bid)
            else:
                add_wall(bx, by + wall_t, wall_t, spec["h"] - 36, bid)
            if kind in ("warehouse", "house"):
                right_side = (spec["h"] - door_w) / 2
                add_wall(bx + spec["w"] - wall_t, by + wall_t, wall_t, right_side - wall_t, bid)
                add_wall(bx + spec["w"] - wall_t, by + right_side + door_w, wall_t, right_side - wall_t, bid)
            else:
                add_wall(bx + spec["w"] - wall_t, by + wall_t, wall_t, spec["h"] - 36, bid)
            crate_kind = "bunker_crate" if kind == "bunker" else "crate"
            corners = [
                (bx + 54, by + 54), (bx + spec["w"] - 54, by + 54),
                (bx + 54, by + spec["h"] - 54), (bx + spec["w"] - 54, by + spec["h"] - 54),
            ]
            for idx, (px, py) in enumerate(corners):
                if idx in (0, 3) or kind == "bunker":
                    kind_o = "ammo_crate" if (idx == 1 and kind != "bunker") else crate_kind
                    hp = 140 if crate_kind == "bunker_crate" else 85
                    o = {
                        "id": h.next_obstacle_id, "kind": kind_o, "x": px, "y": py,
                        "radius": 21, "w": 38, "h": 38, "angle": 0,
                        "hp": hp, "maxHp": hp, "solid": True, "destructible": True,
                        "hitFlash": 0, "scale": 1, "variant": idx % 2,
                    }
                    h.next_obstacle_id += 1
                    obstacles.append(o)
                    insert(o)
            bonus_pool_bunker = ["awm", "m249", "svd", "scar", "saiga", "dp28"]
            bonus_pool_other = ["mp5", "vector", "deagle", "m870", "mp220", "saiga",
                                "ak47", "m416", "scar", "mosin", "svd", "m9"]
            bonus_weapon = (bonus_pool_bunker[int(rand(rng, 0, 6))] if kind == "bunker"
                            else bonus_pool_other[int(rand(rng, 0, 12))])
            h.add_loot(loot, bonus_weapon, cx - 24, cy)
            is_shot = bonus_weapon in ("m870", "mp220", "saiga")
            if is_shot:
                ammo_id, ammo_cnt = "ammo_12ga", 12
            elif bonus_weapon in ("mp5", "vector", "m9"):
                ammo_id, ammo_cnt = "ammo_9mm", 30
            elif bonus_weapon in ("m416", "scar", "m249"):
                ammo_id, ammo_cnt = "ammo_556", 30
            else:
                ammo_id, ammo_cnt = "ammo_762", 30
            h.add_loot(loot, ammo_id, cx + 24, cy, ammo_cnt)
            if rng.random() < 0.78:
                h.add_loot(loot, "medkit" if kind == "bunker" else "bandage", cx, cy + 34,
                           1 if kind == "bunker" else 2)
            if rng.random() < 0.45:
                h.add_loot(loot, "smoke", cx, cy - 34, 1)
            break

    # сетка зданий
    b_cell = 1000
    b_grid: dict[int, list[dict]] = {}
    for b in buildings:
        x0, x1 = int((b["x"] - 100) // b_cell), int((b["x"] + b["w"] + 100) // b_cell)
        y0, y1 = int((b["y"] - 100) // b_cell), int((b["y"] + b["h"] + 100) // b_cell)
        for cx in range(x0, x1 + 1):
            for cy in range(y0, y1 + 1):
                b_grid.setdefault(grid_key(cx, cy), []).append(b)

    def inside_building(x: float, y: float, pad: float = 28) -> bool:
        for b in b_grid.get(grid_key(int(x // b_cell), int(y // b_cell)), ()):
            if b["x"] - pad <= x <= b["x"] + b["w"] + pad and b["y"] - pad <= y <= b["y"] + b["h"] + pad:
                return True
        return False

    # ящики
    for _ in range(460):
        for _attempt in range(15):
            x, y = rand(rng, 300, ws - 300), rand(rng, 300, ws - 300)
            if get_river_distance(x, y, river_points) < 170:
                continue
            if inside_building(x, y, 48):
                continue
            if overlaps_obstacle(x, y, 22, 24):
                continue
            is_ammo = rng.random() < 0.25
            kind = "ammo_crate" if is_ammo else "crate"
            hp = 70 if is_ammo else 80
            obstacles.append({
                "id": h.next_obstacle_id, "kind": kind, "x": x, "y": y,
                "radius": 21, "w": 38, "h": 38, "angle": rand(rng, -0.08, 0.08),
                "hp": hp, "maxHp": hp, "solid": True, "destructible": True,
                "hitFlash": 0, "scale": 1, "variant": int(rand(rng, 0, 2)),
            })
            h.next_obstacle_id += 1
            insert(obstacles[-1])
            break

    # бочки
    for _ in range(150):
        for _attempt in range(12):
            x, y = rand(rng, 320, ws - 320), rand(rng, 320, ws - 320)
            if get_river_distance(x, y, river_points) < 175:
                continue
            if inside_building(x, y, 52):
                continue
            if overlaps_obstacle(x, y, 20, 34):
                continue
            obstacles.append({
                "id": h.next_obstacle_id, "kind": "barrel", "x": x, "y": y,
                "radius": 18, "angle": 0, "hp": 65, "maxHp": 65,
                "solid": True, "destructible": True, "hitFlash": 0, "scale": 1, "variant": 0,
            })
            h.next_obstacle_id += 1
            insert(obstacles[-1])
            break

    # камни
    for _ in range(360):
        for _attempt in range(12):
            x, y = rand(rng, 250, ws - 250), rand(rng, 250, ws - 250)
            r = rand(rng, 30, 52)
            if get_river_distance(x, y, river_points) < river_half_width + r + 32:
                continue
            if inside_building(x, y, r + 42):
                continue
            if is_on_road(x, y, r):
                continue
            if overlaps_obstacle(x, y, r, 24):
                continue
            obstacles.append({
                "id": h.next_obstacle_id, "kind": "rock", "x": x, "y": y,
                "radius": r, "angle": rand(rng, 0, math.tau), "hp": 9999, "maxHp": 9999,
                "solid": True, "destructible": False, "hitFlash": 0, "scale": 1,
                "variant": int(rand(rng, 0, 3)),
            })
            h.next_obstacle_id += 1
            insert(obstacles[-1])
            break

    # деревья
    for _ in range(1050):
        for _attempt in range(12):
            x, y = rand(rng, 180, ws - 180), rand(rng, 180, ws - 180)
            trunk_r = rand(rng, 18, 25)
            if get_river_distance(x, y, river_points) < 188:
                continue
            if inside_building(x, y, 86):
                continue
            if is_on_road(x, y, 42):
                continue
            if overlaps_obstacle(x, y, trunk_r + 40, 18):
                continue
            obstacles.append({
                "id": h.next_obstacle_id, "kind": "tree", "x": x, "y": y,
                "radius": trunk_r, "angle": rand(rng, 0, math.tau), "hp": 260, "maxHp": 260,
                "solid": True, "destructible": False, "hitFlash": 0,
                "scale": rand(rng, 0.92, 1.38), "variant": int(rand(rng, 0, 3)),
            })
            h.next_obstacle_id += 1
            insert(obstacles[-1])
            break

    # кусты
    for _ in range(560):
        for _attempt in range(10):
            x, y = rand(rng, 200, ws - 200), rand(rng, 200, ws - 200)
            r = rand(rng, 28, 40)
            if get_river_distance(x, y, river_points) < 154:
                continue
            if inside_building(x, y, 34):
                continue
            if is_on_road(x, y, 18):
                continue
            if overlaps_obstacle(x, y, 18, 12):
                continue
            obstacles.append({
                "id": h.next_obstacle_id, "kind": "bush", "x": x, "y": y,
                "radius": r, "angle": rand(rng, 0, math.tau), "hp": 9999, "maxHp": 9999,
                "solid": False, "destructible": False, "hitFlash": 0, "scale": 1,
                "variant": int(rand(rng, 0, 2)),
            })
            h.next_obstacle_id += 1
            insert(obstacles[-1])
            break

    # рассыпанный лут (весовой пул из оригинала)
    loose_pool = [
        ("m9", 6, 1), ("deagle", 5, 1), ("mp5", 7, 1), ("vector", 5, 1),
        ("p90", 7, 1), ("aa12", 4, 1), ("gauss", 2, 1), ("m870", 6, 1),
        ("mp220", 5, 1), ("saiga", 4, 1), ("ak47", 5, 1), ("m416", 5, 1),
        ("scar", 4, 1), ("mosin", 4, 1), ("svd", 3, 1), ("awm", 2, 1), ("m249", 2, 1),
        ("ammo_9mm", 11, 30), ("ammo_556", 12, 30), ("ammo_762", 11, 30), ("ammo_12ga", 10, 12),
        ("bandage", 12, 2), ("soda", 7, 1), ("medkit", 3, 1),
        ("frag", 5, 1), ("smoke", 5, 1), ("molotov", 4, 1),
        ("vest1", 6, 1), ("helmet1", 6, 1), ("pack1", 5, 1), ("scope2", 5, 1),
    ]
    total_weight = sum(w for _, w, _ in loose_pool)
    for _ in range(620):
        for _attempt in range(10):
            x, y = rand(rng, 250, ws - 250), rand(rng, 250, ws - 250)
            if get_river_distance(x, y, river_points) < 156:
                continue
            if overlaps_obstacle(x, y, 16, 12):
                continue
            r = rng.random() * total_weight
            picked = loose_pool[0]
            for entry in loose_pool:
                r -= entry[1]
                if r <= 0:
                    picked = entry
                    break
            h.add_loot(loot, picked[0], x, y, picked[2])
            break

    return {
        "worldSize": ws, "mapKm": 10,
        "riverPoints": [{"x": p[0], "y": p[1]} for p in river_points],
        "riverHalfWidth": river_half_width,
        "bridges": bridges, "buildings": buildings, "obstacles": obstacles,
        "loot": loot, "roads": roads,
        "bombSites": [], "spawnsBlue": [], "spawnsRed": [],
        "nextObstacleId": h.next_obstacle_id, "nextLootId": h.next_loot_id,
    }


# ---------------------------------------------------------------- TDM карта

def generate_tdm_map() -> dict:
    _set_seed(1337)
    buildings: list[dict] = []
    obstacles: list[dict] = []
    loot: list[dict] = []
    roads = [
        {"x1": 120, "y1": 1000, "x2": 1880, "y2": 1000, "w": 110},
        {"x1": 1000, "y1": 120, "x2": 1000, "y2": 1880, "w": 100},
        {"x1": 280, "y1": 420, "x2": 1720, "y2": 420, "w": 72},
        {"x1": 280, "y1": 1580, "x2": 1720, "y2": 1580, "w": 72},
    ]
    h = _CompactHelpers()
    h.add_building(buildings, obstacles, "warehouse", 830, 860, 340, 280)
    h.add_building(buildings, obstacles, "house", 470, 310, 250, 200)
    h.add_building(buildings, obstacles, "house", 1280, 310, 250, 200)
    h.add_building(buildings, obstacles, "house", 470, 1490, 250, 200)
    h.add_building(buildings, obstacles, "house", 1280, 1490, 250, 200)
    h.add_building(buildings, obstacles, "bunker", 160, 880, 220, 240)
    h.add_building(buildings, obstacles, "bunker", 1620, 880, 220, 240)
    for cx, cy in [(660, 820), (1340, 820), (660, 1180), (1340, 1180),
                   (820, 620), (1180, 620), (820, 1380), (1180, 1380),
                   (520, 1000), (1480, 1000)]:
        h.add_crate(obstacles, cx, cy, "ammo_crate")
    h.add_crate(obstacles, 920, 960, "bunker_crate")
    h.add_crate(obstacles, 1080, 1040, "bunker_crate")
    for bx, by in [(760, 960), (1240, 1040), (1000, 740), (1000, 1260), (600, 410), (1400, 1590)]:
        h.add_barrel(obstacles, bx, by)
    for rx, ry, rr in [(420, 680, 40), (1580, 680, 40), (420, 1320, 40), (1580, 1320, 40),
                       (1000, 260, 42), (1000, 1740, 42)]:
        h.add_rock(obstacles, rx, ry, rr)
    for tx, ty in [(240, 240), (1760, 240), (240, 1760), (1760, 1760), (760, 200), (1240, 200),
                   (760, 1800), (1240, 1800), (200, 640), (1800, 640), (200, 1360), (1800, 1360)]:
        h.add_tree(obstacles, tx, ty)
    for bx, by in [(620, 640), (1380, 640), (620, 1360), (1380, 1360), (880, 460), (1120, 1540)]:
        h.add_bush(obstacles, bx, by)
    for iid, lx, ly, cnt in [
        ("awm", 1000, 920, 1), ("m249", 1000, 1080, 1), ("saiga", 595, 410, 1),
        ("scar", 1405, 410, 1), ("vector", 595, 1590, 1), ("svd", 1405, 1590, 1),
        ("medkit", 930, 1000, 1), ("medkit", 1070, 1000, 1),
        ("ammo_556", 740, 1000, 60), ("ammo_762", 1260, 1000, 60),
        ("smoke", 1000, 580, 2), ("frag", 1000, 1420, 2), ("molotov", 1000, 1000, 2),
    ]:
        h.add_loot(loot, iid, lx, ly, cnt)
    spawns_blue = [{"x": 260, "y": 740}, {"x": 260, "y": 1000}, {"x": 260, "y": 1260},
                   {"x": 420, "y": 860}, {"x": 420, "y": 1140}, {"x": 340, "y": 540}]
    spawns_red = [{"x": 1740, "y": 740}, {"x": 1740, "y": 1000}, {"x": 1740, "y": 1260},
                  {"x": 1580, "y": 860}, {"x": 1580, "y": 1140}, {"x": 1660, "y": 540}]
    return {
        "worldSize": 2000, "mapKm": 1, "riverPoints": [], "riverHalfWidth": 0,
        "bridges": [], "buildings": buildings, "obstacles": obstacles, "loot": loot,
        "roads": roads, "bombSites": [],
        "spawnsBlue": spawns_blue, "spawnsRed": spawns_red,
        "nextObstacleId": h.next_obstacle_id, "nextLootId": h.next_loot_id,
    }


# ---------------------------------------------------------------- Bomb карта

def generate_bomb_map() -> dict:
    _set_seed(7331)
    buildings: list[dict] = []
    obstacles: list[dict] = []
    loot: list[dict] = []
    roads = [
        {"x1": 300, "y1": 900, "x2": 3700, "y2": 900, "w": 110},
        {"x1": 300, "y1": 2000, "x2": 3700, "y2": 2000, "w": 120},
        {"x1": 300, "y1": 3100, "x2": 3700, "y2": 3100, "w": 110},
        {"x1": 950, "y1": 750, "x2": 950, "y2": 3250, "w": 96},
        {"x1": 2000, "y1": 650, "x2": 2000, "y2": 3350, "w": 104},
        {"x1": 3050, "y1": 750, "x2": 3050, "y2": 3250, "w": 96},
    ]
    h = _CompactHelpers()
    bomb_sites = [{"id": "A", "x": 2480, "y": 900, "radius": 165},
                  {"id": "B", "x": 2480, "y": 3100, "radius": 165}]
    h.add_building(buildings, obstacles, "bunker", 1840, 1850, 320, 300)
    h.add_building(buildings, obstacles, "warehouse", 1420, 680, 340, 220)
    h.add_building(buildings, obstacles, "house", 2740, 660, 240, 200)
    h.add_building(buildings, obstacles, "warehouse", 1420, 3100, 340, 220)
    h.add_building(buildings, obstacles, "house", 2740, 3140, 240, 200)
    h.add_building(buildings, obstacles, "house", 1180, 1420, 240, 190)
    h.add_building(buildings, obstacles, "house", 1180, 2390, 240, 190)
    h.add_building(buildings, obstacles, "bunker", 2380, 1340, 240, 210)
    h.add_building(buildings, obstacles, "bunker", 2380, 2450, 240, 210)
    h.add_building(buildings, obstacles, "warehouse", 340, 1820, 280, 360)
    h.add_building(buildings, obstacles, "warehouse", 3380, 1820, 280, 360)
    for cx, cy in [(2370, 810), (2590, 810), (2370, 990), (2590, 990),
                   (2370, 3010), (2590, 3010), (2370, 3190), (2590, 3190),
                   (1920, 1680), (2080, 1680), (1920, 2320), (2080, 2320),
                   (1640, 1950), (2340, 2050)]:
        h.add_crate(obstacles, cx, cy, "bunker_crate")
    for bx, by in [(2480, 740), (2480, 3260), (2000, 1500), (2000, 2500),
                   (1600, 1080), (1600, 2920)]:
        h.add_barrel(obstacles, bx, by)
    for i in range(42):
        rx, ry = rand(_rng, 280, 3720), rand(_rng, 260, 3740)
        if any(math.hypot(rx - s["x"], ry - s["y"]) < s["radius"] + 90 for s in bomb_sites):
            continue
        if any(b["x"] - 65 < rx < b["x"] + b["w"] + 65 and b["y"] - 65 < ry < b["y"] + b["h"] + 65
               for b in buildings):
            continue
        if any(dist_to_segment(rx, ry, rd["x1"], rd["y1"], rd["x2"], rd["y2"]) < rd["w"] * 0.5 + 48
               for rd in roads):
            continue
        if i % 3 == 0:
            h.add_rock(obstacles, rx, ry, rand(_rng, 30, 48))
        elif i % 3 == 1:
            h.add_tree(obstacles, rx, ry)
        else:
            h.add_bush(obstacles, rx, ry)
    for iid, lx, ly, cnt in [
        ("awm", 2000, 2000, 1), ("m249", 1590, 790, 1), ("scar", 1590, 3210, 1),
        ("medkit", 2500, 1445, 1), ("medkit", 2500, 2555, 1),
        ("smoke", 1800, 900, 2), ("smoke", 1800, 3100, 2), ("frag", 2160, 2000, 2),
        ("vest3", 1940, 2000, 1),
    ]:
        h.add_loot(loot, iid, lx, ly, cnt)
    spawns_blue = [{"x": 620, "y": 2000}, {"x": 560, "y": 1760}, {"x": 560, "y": 2240},
                   {"x": 680, "y": 1620}, {"x": 680, "y": 2380}, {"x": 540, "y": 2000}]
    spawns_red = [{"x": 3400, "y": 1760}, {"x": 3400, "y": 2000}, {"x": 3400, "y": 2240},
                  {"x": 3320, "y": 1620}, {"x": 3320, "y": 2380}, {"x": 3440, "y": 2000}]
    return {
        "worldSize": 4000, "mapKm": 2, "riverPoints": [], "riverHalfWidth": 0,
        "bridges": [], "buildings": buildings, "obstacles": obstacles, "loot": loot,
        "roads": roads, "bombSites": bomb_sites,
        "spawnsBlue": spawns_blue, "spawnsRed": spawns_red,
        "nextObstacleId": h.next_obstacle_id, "nextLootId": h.next_loot_id,
    }


# ---------------------------------------------------------------- Fun карты

FUN_CELL = 200
FUN_SIZE = 30


def _fun_layout(defn: dict) -> list[tuple[float, float, float, float]]:
    """Порт buildFunLayout: объединяет '#' в прямоугольники."""
    rows = defn["rows"]
    solid: list[tuple[int, int, int, int]] = []
    used = [0] * (FUN_SIZE * FUN_SIZE)

    def is_solid(x: int, y: int) -> bool:
        return 0 <= x < FUN_SIZE and 0 <= y < FUN_SIZE and rows[y][x] == "#"

    for y in range(FUN_SIZE):
        for x in range(FUN_SIZE):
            if used[y * FUN_SIZE + x] or not is_solid(x, y):
                continue
            w = 1
            while x + w < FUN_SIZE and not used[y * FUN_SIZE + x + w] and is_solid(x + w, y):
                w += 1
            hh = 1
            outer = False
            while y + hh < FUN_SIZE:
                stop = False
                for k in range(w):
                    if used[(y + hh) * FUN_SIZE + x + k] or not is_solid(x + k, y + hh):
                        stop = True
                        break
                if stop:
                    break
                hh += 1
            for yy in range(y, y + hh):
                for xx in range(x, x + w):
                    used[yy * FUN_SIZE + xx] = 1
            solid.append((x, y, w, hh))
    return [(cx * FUN_CELL, cy * FUN_CELL, cw * FUN_CELL, ch * FUN_CELL) for cx, cy, cw, ch in solid]


def generate_fun_map(map_id: str) -> dict:
    defn = next((m for m in config.FUN_MAPS if m["id"] == map_id), config.FUN_MAPS[0])
    th = defn["theme"]
    _set_seed(hash(defn["id"]) & 0xFFFFFFFF)
    buildings: list[dict] = []
    obstacles: list[dict] = []
    loot: list[dict] = []
    h = _CompactHelpers()

    def paint():
        o = obstacles[-1]
        o["wallColor"], o["wallEdge"], o["wallLight"] = th["wall"], th["wallEdge"], th["wallLight"]

    for x, y, w, hh in _fun_layout(defn):
        h.add_wall(obstacles, x, y, w, hh)
        paint()
    for cx, cy, cw, ch in defn["extraWalls"]:
        r = (cx * FUN_CELL, cy * FUN_CELL, cw * FUN_CELL, ch * FUN_CELL)
        h.add_wall(obstacles, r[0], r[1], r[2], r[3])
        paint()
    for kind, cx, cy, cw, ch in defn["buildings"]:
        r = (cx * FUN_CELL, cy * FUN_CELL, cw * FUN_CELL, ch * FUN_CELL)
        h.add_building(buildings, obstacles, kind, r[0], r[1], r[2], r[3])
    for o in obstacles:
        if o["kind"] == "wall" and "wallColor" not in o:
            o["wallColor"], o["wallEdge"], o["wallLight"] = th["wall"], th["wallEdge"], th["wallLight"]

    def at(cx: float, cy: float) -> tuple[float, float]:
        return (cx + 0.5) * FUN_CELL, (cy + 0.5) * FUN_CELL

    for entry in defn["crates"]:
        cx, cy = entry[0], entry[1]
        kind = entry[2] if len(entry) > 2 else None
        p = at(cx, cy)
        h.add_crate(obstacles, p[0], p[1], kind or "crate")
    for cx, cy in defn["barrels"]:
        p = at(cx, cy)
        h.add_barrel(obstacles, p[0], p[1])
    for entry in defn["rocks"]:
        cx, cy = entry[0], entry[1]
        r = entry[2] if len(entry) > 2 else None
        p = at(cx, cy)
        h.add_rock(obstacles, p[0], p[1], r or 36)
    for cx, cy in defn["trees"]:
        p = at(cx, cy)
        h.add_tree(obstacles, p[0], p[1])
    for cx, cy in defn["bushes"]:
        p = at(cx, cy)
        h.add_bush(obstacles, p[0], p[1])
    for entry in defn["loot"]:
        item_id, cx, cy = entry[0], entry[1], entry[2]
        count = entry[3] if len(entry) > 3 else 1
        p = at(cx, cy)
        h.add_loot(loot, item_id, p[0], p[1], count)

    bomb_sites = [{"id": e[0], "x": (e[1] + 0.5) * FUN_CELL, "y": (e[2] + 0.5) * FUN_CELL,
                   "radius": e[3]} for e in defn["sites"]]
    spawns_blue = [{"x": (cx + 0.5) * FUN_CELL, "y": (cy + 0.5) * FUN_CELL} for cx, cy in defn["spawnsBlue"]]
    spawns_red = [{"x": (cx + 0.5) * FUN_CELL, "y": (cy + 0.5) * FUN_CELL} for cx, cy in defn["spawnsRed"]]
    zones = [{"color": color, "x": cx * FUN_CELL, "y": cy * FUN_CELL,
              "w": cw * FUN_CELL, "h": ch * FUN_CELL} for color, cx, cy, cw, ch in defn["zones"]]
    labels = [{"text": e[0], "x": (e[1] + 0.5) * FUN_CELL, "y": (e[2] + 0.5) * FUN_CELL,
               "size": e[3] if len(e) > 3 else 36} for e in defn["labels"]]
    return {
        "worldSize": FUN_SIZE * FUN_CELL, "mapKm": 3,
        "riverPoints": [], "riverHalfWidth": 0, "bridges": [],
        "buildings": buildings, "obstacles": obstacles, "loot": loot, "roads": [],
        "bombSites": bomb_sites, "spawnsBlue": spawns_blue, "spawnsRed": spawns_red,
        "nextObstacleId": h.next_obstacle_id, "nextLootId": h.next_loot_id,
        "name": defn["name"], "theme": th, "zones": zones, "labels": labels,
    }


def generate_map(mode: str, map_id: str | None, seed: int | None = None) -> dict:
    """Главная точка входа: mode = br|tdm|bomb|fun."""
    if mode == "tdm":
        return generate_tdm_map()
    if mode == "bomb":
        if map_id and map_id in config.FUN_THEMES:
            return generate_fun_map(map_id)
        return generate_bomb_map()
    if mode == "fun":
        return generate_fun_map(map_id or "mirage")
    return generate_br_map(seed if seed is not None else 42)
