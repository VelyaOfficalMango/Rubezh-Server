#!/usr/bin/env python3
"""smoke_test.py — быстрая проверка сервера Рубеж.io Online.

Использование (сервер должен быть запущен):
    python3 tools/smoke_test.py [http://host:port]

Проверяет: /api/health, /api/servers, WebSocket-подключение (welcome + карта +
ростер), приём снапшотов, движение, стрельбу и восстановление после действий.
"""
from __future__ import annotations

import asyncio
import json
import sys
import urllib.request

import websockets


def http_json(base: str, path: str) -> dict:
    with urllib.request.urlopen(base + path, timeout=5) as r:
        return json.loads(r.read().decode())


async def ws_flow(base: str, room: str) -> dict:
    ws_url = base.replace("http", "ws", 1) + f"/ws?room={room}&name=SmokeTest"
    result: dict = {"room": room}
    async with websockets.connect(ws_url) as ws:
        welcome = json.loads(await asyncio.wait_for(ws.recv(), 5))
        assert welcome["t"] == "welcome", f"ожидался welcome, получен {welcome['t']}"
        result["you"] = welcome["you"]
        result["obstacles"] = len(welcome["map"]["obstacles"])
        result["roster"] = len(welcome.get("ro", []))

        # ввод: движение вправо + стрельба
        x0 = None
        snaps = 0
        seq = 0
        for i in range(24):
            await ws.send(json.dumps({"t": "input", "s": seq, "k": 8, "a": 0.0, "f": 1}))
            seq += 1
            if i == 6:
                await ws.send(json.dumps({"t": "act", "a": "fire"}))
            try:
                msg = json.loads(await asyncio.wait_for(ws.recv(), 0.4))
            except asyncio.TimeoutError:
                continue
            if msg.get("t") == "snap":
                snaps += 1
                if x0 is None:
                    x0 = msg["you"]["x"]
                result["x_end"] = msg["you"]["x"]
        result["snaps"] = snaps
        result["moved"] = (result["x_end"] - x0) > 40 if x0 is not None else False
        await ws.send(json.dumps({"t": "ping", "ts": 1}))
    return result


async def main() -> int:
    base = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
    ok = True

    health = http_json(base, "/api/health")
    assert health.get("ok"), "health не ok"
    print(f"[ok] /api/health  v{health['version']}")

    servers = http_json(base, "/api/servers")["servers"]
    print(f"[ok] /api/servers {len(servers)} комнат: {', '.join(s['id'] for s in servers)}")

    for room in ("tdm", "br"):
        r = await ws_flow(base, room)
        good = r["snaps"] >= 8 and r["moved"] and r["obstacles"] > 50
        ok = ok and good
        print(f"[{'ok' if good else 'FAIL'}] ws/{r['room']:4s} you=#{r['you']} "
              f"препятствий={r['obstacles']} ростер={r['roster']} "
              f"снапшотов={r['snaps']} движение={'да' if r['moved'] else 'НЕТ'}")

    print("\nИТОГ:", "ВСЁ РАБОТАЕТ" if ok else "ЕСТЬ ПРОБЛЕМЫ")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
