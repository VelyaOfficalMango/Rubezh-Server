"""FastAPI-приложение: статический клиент, REST API, WebSocket."""
from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response

__version__ = "1.0.0"

from hub import hub
from session import ClientSession
from settings import settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("rubezh")

app = FastAPI(title="Rubezh.io Online Server", version=__version__)

_client_html = (Path(settings.client_dir) if settings.client_dir
               else Path(__file__).resolve().parent / "index.html")

_hub_task: asyncio.Task | None = None


@app.on_event("startup")
async def _startup():
    global _hub_task
    _hub_task = asyncio.get_event_loop().create_task(hub.start())
    log.info("Rubezh server v%s · tick=%d Hz snap=%d Hz", __version__,
             settings.tick_rate, settings.snap_rate)


@app.on_event("shutdown")
async def _shutdown():
    if _hub_task:
        _hub_task.cancel()
    for room in hub.rooms.values():
        room.stop_loop()


# ---------------------------------------------------------------- REST

@app.get("/api/servers")
async def api_servers():
    """Список публичных серверов для браузера в клиенте."""
    return JSONResponse({"servers": hub.servers_info(), "domain": settings.domain})


@app.get("/api/health")
async def api_health():
    return {"ok": True, "version": __version__, "uptime": __import__("time").time() - hub.started_at}


@app.get("/api/stats")
async def api_stats():
    return JSONResponse(hub.stats())


# ---------------------------------------------------------------- клиент

@app.get("/")
async def index():
    if _client_html.exists():
        return FileResponse(_client_html, media_type="text/html")
    return JSONResponse({"error": "client/index.html не найден"}, status_code=404)


_FAVICON = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
    '<circle cx="32" cy="32" r="30" fill="#e6b83f" stroke="#182011" stroke-width="4"/>'
    '<circle cx="32" cy="32" r="7" fill="#c93326"/>'
    '<path d="M32 4v14M32 46v14M4 32h14M46 32h14" stroke="#182011" stroke-width="5" stroke-linecap="round"/>'
    '</svg>'
)


@app.get("/favicon.ico")
async def favicon():
    return Response(_FAVICON, media_type="image/svg+xml")


# ---------------------------------------------------------------- WebSocket

@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await ws.accept()
    room_id = ws.query_params.get("room", "br")
    name = ws.query_params.get("name", "Боец")
    room = hub.pick_room(room_id)
    if room is None:
        await ws.send_text('{"t":"kick","reason":"Сервер не найден"}')
        await ws.close()
        return
    hub.start_room(room)
    session = ClientSession(ws, room, name)
    try:
        await session.run()
    except WebSocketDisconnect:
        pass
    finally:
        await session.close()
