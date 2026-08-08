import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any


def parse_time_to_minutes(time_str: str) -> int:
    """Вспомогательный метод для перевода 'HH:MM' в минуты от начала дня."""
    hours, minutes = map(int, time_str.split(":"))
    return hours * 60 + minutes


def format_timestamp(ms_timestamp: int, fmt: str = "%Y-%m-%d %H:%M:%S UTC") -> str:
    """Преобразует миллисекунды в форматированную строку даты/времени UTC."""
    return datetime.fromtimestamp(ms_timestamp / 1000, tz=UTC).strftime(fmt)


def make_progress_bar(percent: float, width: int = 15) -> str:
    """Генерирует текстовый прогресс-бар для процента (WinRate)."""
    filled = round((percent / 100.0) * width)
    return "█" * filled + "░" * (width - filled)


def save_json(filepath: str, data: Any) -> None:
    """Сохраняет данные в JSON файл с автосозданием директорий."""
    path = Path(filepath)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def load_json(filepath: str) -> Any:
    """Загружает данные из JSON файла."""
    if not os.path.exists(filepath):
        raise FileNotFoundError(f"Файл {filepath} не найден!")
    with open(filepath, "r", encoding="utf-8") as f:
        return json.load(f)


def calculate_winrate(wins: int, total: int, decimals: int = 1) -> float:
    """Безопасный расчёт процента побед с округлением."""
    if total <= 0:
        return 0.0
    return round((wins / total) * 100.0, decimals)


def get_utc_week_start_timestamp(timestamp_ms: int) -> int:
    """Возвращает UNIX-таймстемп (в секундах) начала недели (Понедельник 00:00:00 UTC)."""
    dt_utc = datetime.fromtimestamp(timestamp_ms / 1000, tz=UTC)
    monday_start = (dt_utc - timedelta(days=dt_utc.weekday())).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    return int(monday_start.timestamp())


def pts_to_usd(pts: float, usd_per_pt: float, decimals: int = 2) -> float:
    """Конвертирует пункты движения цены в USD."""
    return round(pts * usd_per_pt, decimals)
