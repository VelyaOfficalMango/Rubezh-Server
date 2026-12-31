"""WebSocket-сессия игрока: подключение, ввод, снапшоты, пинг.

Протокол (JSON):
  клиент -> сервер:
    {"t":"input","s":seq,"k":bitmask,"a":angle,"f":0|1,"ad":0|1,"fk":0|1}
    {"t":"act","a":"fire"|"reload"|"interact"|"slot"|"heal"|"throw"|"dash", ...}
    {"t":"ping","ts":...}
  сервер -> клиент:
    {"t":"welcome","you":id,"room":{...},"map":{...}}
    {"t":"snap",...} — 15 Гц
    {"t":"pong","ts":...}
    {"t":"kick","reason":...}
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import TYPE_CHECKING

from fastapi import WebSocket

from settings import settings

if TYPE_CHECKING:
    from actors import Actor
    from engine import Room

log = logging.getLogger("rubezh.net")

MAX_WS_MSG = 8 * 1024  # байт на сообщение


class ClientSession:
    """Одно подключение = один игрок в комнате."""

    def __init__(self, ws: WebSocket, room: Room, name: str):
        self.ws = ws
        self.room = room
        self.name = name
        self.actor: Actor | None = None
        self.alive_task: asyncio.Task | None = None
        self.snap_task: asyncio.Task | None = None
        self.closed = False
        self.rtt = 0
        self._input_times: list[float] = []  # rate limit

    # ------------------------------------------------------------ отправка

    async def send(self, msg: dict):
        if self.closed:
            return
        try:
            await self.ws.send_text(json.dumps(msg, ensure_ascii=False, separators=(",", ":")))
        except Exception:  # noqa: BLE001
            self.closed = True

    def send_event(self, ev: dict):
        """Событие, отправляемое немедленно (you_died, match_end)."""
        asyncio.ensure_future(self.send({"t": "ev", "ev": ev}))

    # ------------------------------------------------------------ жизненный цикл

    async def run(self):
        """Основной цикл: читать из ws, пока открыт."""
        self.actor = self.room.add_player(self, self.name)
        await self.send({
            "t": "welcome",
            "you": self.actor.id,
            "room": self.room.info(),
            "map": self.room.map_payload(),
            "ro": self.room._roster_rows(),
            "tick": settings.tick_rate,
            "snap": settings.snap_rate,
        })
        self.snap_task = asyncio.get_event_loop().create_task(self._snapshot_loop())
        try:
            while not self.closed:
                raw = await self.ws.receive_text()
                if len(raw) > MAX_WS_MSG:
                    continue
                try:
                    msg = json.loads(raw)
                except (ValueError, TypeError):
                    continue
                if not isinstance(msg, dict):
                    continue
                await self._handle(msg)
        except Exception:  # noqa: BLE001
            pass
        finally:
            await self.close()

    async def _handle(self, msg: dict):
        t = msg.get("t")
        if t == "input":
            # rate limit
            now = time.monotonic()
            self._input_times.append(now)
            cutoff = now - 1.0
            self._input_times = [x for x in self._input_times if x > cutoff]
            if len(self._input_times) > settings.input_rate_limit:
                return
            if self.actor and self.actor.alive:
                self.actor.apply_input({
                    "k": int(msg.get("k", 0)) & 0xFF,
                    "a": float(msg.get("a", self.actor.angle)),
                    "f": 1 if msg.get("f") else 0,
                    "ad": 1 if msg.get("ad") else 0,
                    "fk": 1 if msg.get("fk") else 0,
                    "s": int(msg.get("s", 0)),
                })
        elif t == "act":
            if self.actor:
                try:
                    self.room.handle_action(self.actor, msg)
                except Exception:  # noqa: BLE001
                    log.exception("action error")
        elif t == "ping":
            await self.send({"t": "pong", "ts": msg.get("ts")})
        elif t == "leave":
            self.closed = True

    # ------------------------------------------------------------ снапшоты

    async def _snapshot_loop(self):
        interval = 1.0 / settings.snap_rate
        last = time.monotonic()
        while not self.closed:
            now = time.monotonic()
            if now - last < interval:
                await asyncio.sleep(max(0.001, interval - (now - last)))
                continue
            last = now
            room = self.room
            a = self.actor
            if a is None:
                continue
            try:
                snap = room.build_snapshot(a)
                await self.send(snap)
            except Exception:  # noqa: BLE001
                log.exception("snapshot error")
                continue
            # события, отправленные всем, считаются доставленными
            room.flush_frame_events()
            # карта могла смениться — шлём новую
            if any(ev.get("e") == "map_reset" for ev in (snap.get("ev") or [])):
                await self.send({"t": "map", "map": room.map_payload()})
            await asyncio.sleep(0)

    async def close(self):
        if self.closed:
            return
        self.closed = True
        if self.snap_task:
            self.snap_task.cancel()
        if self.actor is not None:
            self.room.remove_player(self.actor)
            self.actor.conn = None
            self.actor = None
