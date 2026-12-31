"""Hub — реестр комнат, публика (авто-скейлинг), снапшот-рассылка.

Комнаты создаются по шаблонам (паблики). Когда комната заполняется,
создаётся следующая того же режима.
"""
from __future__ import annotations

import asyncio
import time
from typing import Optional

from engine import Room
from settings import settings

# Шаблоны публичных серверов: (base_id, name, mode, map_id, target_squad, is_fun)
PUBLIC_TEMPLATES = [
    ("br", "RU · Батл-рояль", "br", None, 1, False),
    ("br2", "RU · Батл-рояль дуо", "br", None, 2, False),
    ("br3", "RU · Батл-рояль трио", "br", None, 3, False),
    ("br4", "RU · Батл-рояль компания", "br", None, 4, False),
    ("tdm", "RU · Командный бой", "tdm", None, 1, False),
    ("bomb", "RU · Закладка бомбы", "bomb", None, 1, False),
    ("fun-mirage", "FunRubezh · Мираж", "bomb", "mirage", 1, True),
    ("fun-dust2", "FunRubezh · Даст II", "bomb", "dust2", 1, True),
    ("fun-cache", "FunRubezh · Кэш", "bomb", "cache", 1, True),
]


class Hub:
    def __init__(self):
        self.rooms: dict[str, Room] = {}
        self._started = False
        self.started_at = time.time()
        self._ensure_public_rooms()

    # ------------------------------------------------------------ комнаты

    def _ensure_public_rooms(self):
        for base_id, name, mode, map_id, squad, is_fun in PUBLIC_TEMPLATES:
            self._ensure_room(base_id, name, mode, map_id, squad, is_fun)

    def _ensure_room(self, base_id: str, name: str, mode: str, map_id: str | None,
                     squad: int, is_fun: bool) -> Room:
        room = self.rooms.get(base_id)
        if room is None:
            room = Room(base_id, name, mode, map_id, is_fun=is_fun, target_squad=squad)
            self.rooms[base_id] = room
        return room

    def pick_room(self, base_id: str) -> Optional[Room]:
        """Комната для присоединения; при переполнении создаёт клон."""
        room = self.rooms.get(base_id)
        if room is None:
            return None
        if room.human_count >= room.max_humans:
            # ищем свободный клон
            idx = 2
            while f"{base_id}-{idx}" in self.rooms:
                clone = self.rooms[f"{base_id}-{idx}"]
                if clone.human_count < clone.max_humans:
                    return clone
                idx += 1
            if len([r for r in self.rooms.values()
                    if r.id.split("-")[0] == base_id]) < settings.max_rooms_per_mode:
                # создаём клон (лимит)
                tpl = next(t for t in PUBLIC_TEMPLATES if t[0] == base_id)
                clone = Room(f"{base_id}-{idx}", tpl[1], tpl[2], tpl[3],
                             is_fun=tpl[5], target_squad=tpl[4])
                self.rooms[clone.id] = clone
                self.start_room(clone)
                return clone
            return room
        return room

    def start_room(self, room: Room):
        if not room._task or room._task.done():  # noqa: SLF001
            room.start_loop()

    async def start(self):
        """Запуск тик-лупов комнат, у которых есть люди."""
        self._started = True
        while True:
            for room in list(self.rooms.values()):
                has_humans = room.human_count > 0
                running = room._task is not None and not room._task.done()  # noqa: SLF001
                if has_humans and not running:
                    room.status = "running"
                    room.start_loop()
                elif not has_humans and running:
                    # пустая комната: тики не нужны (статус waiting)
                    room.stop_loop()
                    room.status = "waiting"
                # удаление давно пустых клонов
                if room.id not in {t[0] for t in PUBLIC_TEMPLATES} \
                        and room.human_count == 0 \
                        and time.time() - room.last_active > settings.room_idle_ttl:
                    room.stop_loop()
                    self.rooms.pop(room.id, None)
            await asyncio.sleep(2.0)

    # ------------------------------------------------------------ API

    def servers_info(self) -> list[dict]:
        out = []
        for base_id, name, mode, map_id, squad, is_fun in PUBLIC_TEMPLATES:
            rooms = [r for r in self.rooms.values()
                     if r.id == base_id or r.id.startswith(base_id + "-")]
            players = sum(r.human_count for r in rooms)
            max_p = sum(r.max_humans for r in rooms)
            main = self.rooms.get(base_id)
            out.append({
                "id": base_id, "name": name,
                "mode": mode, "mapId": map_id or "",
                "mapName": (main.map_name if main else None) or self._fallback_map_name(mode, map_id),
                "players": players, "maxPlayers": max_p,
                "status": "online" if main and main.status else "online",
                "squad": squad, "isFun": is_fun,
                "ping": 0,
            })
        return out

    @staticmethod
    def _fallback_map_name(mode: str, map_id: str | None) -> str:
        if mode == "br":
            return "Рубеж 10×10 км"
        if mode == "tdm":
            return "Склад 1×1 км"
        if mode == "bomb":
            return {"mirage": "Мираж", "dust2": "Даст II", "cache": "Кэш"}.get(map_id, "Порт 2×2 км")
        return "—"

    def stats(self) -> dict:
        humans = sum(r.human_count for r in self.rooms.values())
        return {
            "uptime": int(time.time() - self.started_at),
            "rooms": len(self.rooms),
            "players": humans,
            "roomsDetail": [
                {**r.info(), "tickRate": settings.tick_rate, "snapRate": settings.snap_rate}
                for r in self.rooms.values()
            ],
        }


hub = Hub()
