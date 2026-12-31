"""Геометрия: сетка препятствий, пересечения отрезков, река/мосты.

Портировано из оригинального движка (distToSegment / segRect / segCircle /
queryObs), чтобы коллизии на сервере совпадали с клиентскими.
"""
from __future__ import annotations

import math
from typing import Iterable


def dist_to_segment(px: float, py: float, x1: float, y1: float, x2: float, y2: float) -> float:
    dx, dy = x2 - x1, y2 - y1
    ln = dx * dx + dy * dy
    if ln <= 1e-9:
        return math.hypot(px - x1, py - y1)
    t = ((px - x1) * dx + (py - y1) * dy) / ln
    t = max(0.0, min(1.0, t))
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


def seg_rect(px: float, py: float, dx: float, dy: float,
             x0: float, y0: float, x1: float, y1: float) -> tuple[float, float, float] | None:
    """Пересечение отрезка (px,py)+(dx,dy) с AABB. Возвращает (t, nx, ny) или None.

    Точный порт segRect из оригинала: t=-1 (None) если нет пересечения;
    если старт внутри — t=0. Нормаль — ось входа, против направления пули.
    """
    tmin, tmax = 0.0, 1.0
    nx = ny = 0.0
    # ось X
    if abs(dx) < 1e-9:
        if px < x0 or px > x1:
            return None
    else:
        inv = 1.0 / dx
        t1, t2 = (x0 - px) * inv, (x1 - px) * inv
        if t1 > t2:
            t1, t2 = t2, t1
        if t1 > tmin:
            tmin = t1
            nx, ny = (-1.0 if dx > 0 else 1.0), 0.0
        if t2 < tmax:
            tmax = t2
        if tmin > tmax:
            return None
    # ось Y
    if abs(dy) < 1e-9:
        if py < y0 or py > y1:
            return None
    else:
        inv = 1.0 / dy
        t1, t2 = (y0 - py) * inv, (y1 - py) * inv
        if t1 > t2:
            t1, t2 = t2, t1
        if t1 > tmin:
            tmin = t1
            nx, ny = 0.0, (-1.0 if dy > 0 else 1.0)
        if t2 < tmax:
            tmax = t2
        if tmin > tmax:
            return None
    return tmin, nx, ny


def seg_circle(px: float, py: float, dx: float, dy: float,
               cx: float, cy: float, r: float) -> float:
    """Пересечение отрезка с окружностью: t в 0..1, 0 если старт внутри, иначе -1."""
    fx, fy = px - cx, py - cy
    if fx * fx + fy * fy <= r * r:
        return 0.0
    a = dx * dx + dy * dy
    if a < 1e-9:
        return -1.0
    b = 2 * (fx * dx + fy * dy)
    c = fx * fx + fy * fy - r * r
    disc = b * b - 4 * a * c
    if disc < 0:
        return -1.0
    t = (-b - math.sqrt(disc)) / (2 * a)
    return t if 0 <= t <= 1 else -1.0


def get_river_distance(x: float, y: float, river_points: list[tuple[float, float]]) -> float:
    best = 1e18
    for i in range(len(river_points) - 1):
        x1, y1 = river_points[i]
        x2, y2 = river_points[i + 1]
        d = dist_to_segment(x, y, x1, y1, x2, y2)
        if d < best:
            best = d
    return best if river_points else 1e18


def is_on_bridge(x: float, y: float, bridges: list[dict], pad: float = 0.0) -> bool:
    for b in bridges:
        if (b["x"] - pad < x < b["x"] + b["w"] + pad
                and b["y"] - pad < y < b["y"] + b["h"] + pad):
            return True
    return False


def is_in_river(x: float, y: float, river_points: list[tuple[float, float]],
                half_w: float, bridges: list[dict]) -> bool:
    if not river_points:
        return False
    if get_river_distance(x, y, river_points) < half_w:
        return not is_on_bridge(x, y, bridges)
    return False


class ObstacleGrid:
    """Равномерная сетка препятствий (как this.obsGrid в клиенте)."""

    def __init__(self, cell: float = 500.0):
        self.cell = cell
        self.grid: dict[int, list[dict]] = {}

    @staticmethod
    def _key(cx: int, cy: int) -> int:
        return cx * 1000 + cy

    def rebuild(self, obstacles: list[dict]):
        self.grid.clear()
        for o in obstacles:
            reach = (max(o.get("w") or 0, o.get("h") or 0) * 0.5
                     if o["kind"] == "wall" else o["radius"] * 3.1 * o.get("scale", 1))
            x0 = int((o["x"] - reach) // self.cell)
            x1 = int((o["x"] + reach) // self.cell)
            y0 = int((o["y"] - reach) // self.cell)
            y1 = int((o["y"] + reach) // self.cell)
            for cx in range(x0, x1 + 1):
                for cy in range(y0, y1 + 1):
                    self.grid.setdefault(self._key(cx, cy), []).append(o)

    def query(self, x: float, y: float, pad: float) -> Iterable[dict]:
        seen: set[int] = set()
        x0 = int((x - pad) // self.cell)
        x1 = int((x + pad) // self.cell)
        y0 = int((y - pad) // self.cell)
        y1 = int((y + pad) // self.cell)
        for cx in range(x0, x1 + 1):
            for cy in range(y0, y1 + 1):
                for o in self.grid.get(self._key(cx, cy), ()):
                    if o["id"] not in seen:
                        seen.add(o["id"])
                        yield o
