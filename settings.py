"""Настройки сервера (переопределяются переменными окружения)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def _float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


@dataclass
class Settings:
    # --- сеть / приложение ---
    host: str = os.environ.get("RUBEZH_HOST", "0.0.0.0")
    port: int = _int("RUBEZH_PORT", 8000)
    domain: str = os.environ.get("RUBEZH_DOMAIN", "app.onreza.ru")  # для ссылки в браузере серверов
    external_ws: str = os.environ.get("RUBEZH_EXTERNAL_WS", "")  # ws(s)://host — если за прокси
    max_players_total: int = _int("RUBEZH_MAX_PLAYERS_TOTAL", 500)

    # --- симуляция ---
    tick_rate: int = _int("RUBEZH_TICK_RATE", 30)          # Гц симуляции
    snap_rate: int = _int("RUBEZH_SNAP_RATE", 15)          # Гц снапшотов клиентам
    bot_tick_rate: int = _int("RUBEZH_BOT_TICK_RATE", 10)  # Гц принятия решений ботами
    max_bots_per_room: int = _int("RUBEZH_MAX_BOTS_PER_ROOM", 59)

    # --- матч BR ---
    br_target_squad: dict = field(default_factory=lambda: {
        "br": 1, "br2": 2, "br3": 3, "br4": 4,
    })
    br_lobby_size: int = _int("RUBEZH_BR_LOBBY_SIZE", 60)  # всего бойцов в БР-матче
    br_restart_delay: float = _float("RUBEZH_BR_RESTART_DELAY", 10.0)

    # --- TDM ---
    tdm_target_kills: int = _int("RUBEZH_TDM_TARGET_KILLS", 25)
    tdm_time_limit: float = _float("RUBEZH_TDM_TIME_LIMIT", 240.0)
    tdm_team_size: int = _int("RUBEZH_TDM_TEAM_SIZE", 6)

    # --- Bomb ---
    bomb_team_size: int = _int("RUBEZH_BOMB_TEAM_SIZE", 5)
    bomb_round_time: float = _float("RUBEZH_BOMB_ROUND_TIME", 115.0)
    bomb_fun_round_time: float = _float("RUBEZH_BOMB_FUN_ROUND_TIME", 130.0)
    bomb_timer: float = _float("RUBEZH_BOMB_TIMER", 30.0)
    bomb_fun_timer: float = _float("RUBEZH_BOMB_FUN_TIMER", 40.0)
    bomb_target_wins: int = _int("RUBEZH_BOMB_TARGET_WINS", 3)
    bomb_fun_target_wins: int = _int("RUBEZH_BOMB_FUN_TARGET_WINS", 5)

    # --- комнаты ---
    room_max_humans: int = _int("RUBEZH_ROOM_MAX_HUMANS", 40)  # людей на комнату
    room_idle_ttl: float = _float("RUBEZH_ROOM_IDLE_TTL", 1800.0)  # пустые комнаты живут 30 минут

    # --- защита ---
    input_rate_limit: int = _int("RUBEZH_INPUT_RATE_LIMIT", 60)  # пакетов/сек от клиента
    name_max_len: int = _int("RUBEZH_NAME_MAX_LEN", 16)
    max_rooms_per_mode: int = _int("RUBEZH_MAX_ROOMS_PER_MODE", 3)

    # --- разное ---
    client_dir: str = os.environ.get("RUBEZH_CLIENT_DIR", "")  # путь к client/index.html


settings = Settings()
