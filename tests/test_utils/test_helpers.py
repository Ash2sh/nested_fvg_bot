from datetime import UTC, datetime

import pytest

from utils.helpers import (
    calculate_winrate,
    format_timestamp,
    get_utc_week_start_timestamp,
    load_json,
    make_progress_bar,
    parse_time_to_minutes,
    pts_to_usd,
    save_json,
)

# ============================================================================
# 1. ТЕСТЫ parse_time_to_minutes
# ============================================================================


@pytest.mark.parametrize(
    "time_str, expected_minutes",
    [
        ("00:00", 0),
        ("00:30", 30),
        ("01:00", 60),
        ("13:45", 825),  # 13 * 60 + 45
        ("23:59", 1439),  # 23 * 60 + 59
    ],
)
def test_parse_time_to_minutes_valid(time_str, expected_minutes):
    assert parse_time_to_minutes(time_str) == expected_minutes


def test_parse_time_to_minutes_invalid_format():
    with pytest.raises(ValueError):
        parse_time_to_minutes("invalid_time")


# ============================================================================
# 2. ТЕСТЫ format_timestamp
# ============================================================================


def test_format_timestamp_default():
    # 1700000000000 ms -> 2023-11-14 22:13:20 UTC
    ms_ts = 1700000000000
    expected = "2023-11-14 22:13:20 UTC"
    assert format_timestamp(ms_ts) == expected


def test_format_timestamp_custom_fmt():
    ms_ts = 1700000000000
    custom_fmt = "%Y-%m-%d"
    assert format_timestamp(ms_ts, fmt=custom_fmt) == "2023-11-14"


# ============================================================================
# 3. ТЕСТЫ make_progress_bar
# ============================================================================


@pytest.mark.parametrize(
    "percent, width, expected_bar",
    [
        (0.0, 10, "░" * 10),
        (100.0, 10, "█" * 10),
        (50.0, 10, "█████░░░░░"),
        (0.0, 15, "░" * 15),
        (100.0, 15, "█" * 15),
        (33.3, 15, "█████░░░░░░░░░░"),  # round(0.333 * 15) = round(4.995) = 5
    ],
)
def test_make_progress_bar(percent, width, expected_bar):
    assert make_progress_bar(percent, width=width) == expected_bar


# ============================================================================
# 4. ТЕСТЫ save_json и load_json (используют фикстуру tmp_path)
# ============================================================================


def test_save_and_load_json_success(tmp_path):
    # Создаем пути для файла во вложенной папке
    file_path = tmp_path / "nested_dir" / "test_data.json"
    data = {"name": "Bot", "version": 1.0, "active": True}

    # Сохраняем
    save_json(str(file_path), data)
    assert file_path.exists()

    # Считываем обратно
    loaded_data = load_json(str(file_path))
    assert loaded_data == data


def test_load_json_file_not_found(tmp_path):
    non_existent_file = tmp_path / "does_not_exist.json"

    with pytest.raises(FileNotFoundError, match="не найден"):
        load_json(str(non_existent_file))


# ============================================================================
# 5. ТЕСТЫ calculate_winrate
# ============================================================================


@pytest.mark.parametrize(
    "wins, total, decimals, expected_winrate",
    [
        (5, 10, 1, 50.0),
        (1, 3, 2, 33.33),
        (0, 5, 1, 0.0),
        (10, 10, 1, 100.0),
        (0, 0, 1, 0.0),  # Обработка деления на ноль
        (5, -1, 1, 0.0),  # Граничный случай с некорректным total
    ],
)
def test_calculate_winrate(wins, total, decimals, expected_winrate):
    assert calculate_winrate(wins, total, decimals=decimals) == expected_winrate


# ============================================================================
# 6. ТЕСТЫ get_utc_week_start_timestamp
# ============================================================================


def test_get_utc_week_start_timestamp():
    # Понедельник 13 Ноября 2023 10:00:00 UTC (в ms)
    mon_ms = int(datetime(2023, 11, 13, 10, 0, tzinfo=UTC).timestamp() * 1000)
    # Пятница 17 Ноября 2023 18:30:00 UTC (в ms)
    fri_ms = int(datetime(2023, 11, 17, 18, 30, tzinfo=UTC).timestamp() * 1000)

    # Ожидаемый старт недели: Понедельник 13 Ноября 2023 00:00:00 UTC (в секундах)
    expected_monday_start_sec = int(
        datetime(2023, 11, 13, 0, 0, 0, tzinfo=UTC).timestamp()
    )

    # Для обеих дат из одной и той же недели старт недели должен совпасть
    assert get_utc_week_start_timestamp(mon_ms) == expected_monday_start_sec
    assert get_utc_week_start_timestamp(fri_ms) == expected_monday_start_sec


# ============================================================================
# 7. ТЕСТЫ pts_to_usd
# ============================================================================


@pytest.mark.parametrize(
    "pts, usd_per_pt, decimals, expected_usd",
    [
        (100.0, 2.0, 2, 200.0),
        (10.5, 1.5, 2, 15.75),
        (10.1234, 2.0, 2, 20.25),  # 20.2468 округляется до 20.25
        (-50.0, 2.0, 2, -100.0),  # Убыточная сделка
        (10.0, 0.0, 2, 0.0),
    ],
)
def test_pts_to_usd(pts, usd_per_pt, decimals, expected_usd):
    assert pts_to_usd(pts, usd_per_pt, decimals=decimals) == expected_usd
