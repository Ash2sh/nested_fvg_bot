from datetime import UTC, datetime
from unittest.mock import MagicMock, patch

import pytest

from services.analytics import AnalyticsReporter


@pytest.fixture
def reporter():
    """Фикстура для создания экземпляра AnalyticsReporter с известным usd_per_pt."""
    return AnalyticsReporter(usd_per_pt=2.0)


# ============================================================================
# 1. ТЕСТЫ Init & _format_streak
# ============================================================================


def test_init_default_and_custom():
    with patch("services.analytics.usd_per_pt", 10.0):
        with patch.object(AnalyticsReporter.__init__, "__defaults__", (10.0,)):
            rep_default = AnalyticsReporter()
            assert rep_default.usd_per_pt == 10.0

    rep_custom = AnalyticsReporter(usd_per_pt=5.0)
    assert rep_custom.usd_per_pt == 5.0


@pytest.mark.parametrize(
    "streak_input, expected_output",
    [
        (5, "🔥 5W"),
        (1, "🔥 1W"),
        (-3, "🧊 3L"),
        (-1, "🧊 1L"),
        (0, "-"),
    ],
)
def test_format_streak(streak_input, expected_output):
    assert AnalyticsReporter._format_streak(streak_input) == expected_output


# ============================================================================
# 2. ТЕСТЫ _classify_result
# ============================================================================


@pytest.mark.parametrize(
    "result_str, expected_category",
    [
        ("Full Win", "win"),
        ("Win (TP1)", "win"),
        ("Loss Hit", "loss"),
        ("Partial Close", "partial"),
        ("Breakeven", "other"),
        ("Unknown", "other"),
    ],
)
def test_classify_result(result_str, expected_category):
    assert AnalyticsReporter._classify_result(result_str) == expected_category


# ============================================================================
# 3. ТЕСТЫ get_today_summary (Использует реальные хелперы без лишних моков)
# ============================================================================


def test_get_today_summary(reporter):
    # Подготовка Mock состояния
    mock_state = MagicMock()
    mock_state.daily.pnl = 100.456
    mock_state.daily.trades = 10
    mock_state.daily.wins = 6
    mock_state.daily.losses = 3
    mock_state.daily.partials = 1

    mock_state.stat_total_pnl = 250.89
    mock_state.stat_total = 25
    mock_state.stat_streak = 3

    summary = reporter.get_today_summary(mock_state)

    # Реальные математические расчеты
    # 100.456 rounded to 1 decimal -"> 100.5
    assert summary["daily_pnl_pts"] == 100.5
    # pts_to_usd(100.456, 2.0) -> 200.91
    assert summary["daily_pnl_usd"] == 200.91
    assert summary["daily_trades"] == 10
    assert summary["daily_wins"] == 6
    assert summary["daily_losses"] == 3
    assert summary["daily_partials"] == 1
    # calculate_winrate(6, 10) -> 60.0
    assert summary["daily_winrate"] == 60.0

    # 250.89 rounded to 1 decimal -> 250.9
    assert summary["total_pnl_pts"] == 250.9
    # pts_to_usd(250.89, 2.0) -> 501.78
    assert summary["total_pnl_usd"] == 501.78
    assert summary["total_trades"] == 25
    assert summary["streak"] == "🔥 3W"


# ============================================================================
# 4. ТЕСТЫ get_weekly_summary
# ============================================================================


@patch("services.analytics.get_utc_week_start_timestamp", return_value=1699833600)
def test_get_weekly_summary(mock_week_start, reporter):
    # Понедельник 13 Ноя 2023, 10:00 UTC -> 1699869600
    mon_ts = int(datetime(2023, 11, 13, 10, 0, tzinfo=UTC).timestamp())

    # Среда 15 Ноя 2023, 12:00 UTC -> 1700050800
    wed_ts = int(datetime(2023, 11, 15, 12, 0, tzinfo=UTC).timestamp())

    # Воскресенье 12 Ноя 2023, 23:00 UTC -> 1699830000 (СТРОГО МЕНЬШЕ week_start)
    old_ts = int(datetime(2023, 11, 12, 23, 0, tzinfo=UTC).timestamp())

    entry_mon_win = MagicMock(timestamp=mon_ts, pnl=50.0, result="Win")
    entry_wed_loss = MagicMock(timestamp=wed_ts, pnl=-20.0, result="Loss")
    entry_old = MagicMock(timestamp=old_ts, pnl=100.0, result="Win")

    mock_state = MagicMock()
    mock_state.trade_log = [entry_mon_win, entry_wed_loss, entry_old]

    summary = reporter.get_weekly_summary(
        mock_state, current_timestamp_ms=mon_ts * 1000
    )

    # Проверки итоговой статистики (с реальными хелперами)
    assert summary["week_pnl_pts"] == 30.0
    assert summary["week_pnl_usd"] == 60.0
    assert summary["week_trades"] == 2
    assert summary["week_wins"] == 1
    assert summary["week_losses"] == 1
    assert summary["week_partials"] == 0
    assert summary["week_winrate"] == 50.0

    # Проверка детализации по дням (Mon и Wed)
    breakdown = summary["days_breakdown"]
    assert "Mon" in breakdown
    assert breakdown["Mon"]["trades"] == 1
    assert breakdown["Mon"]["pnl_pts"] == 50.0

    assert "Wed" in breakdown
    assert breakdown["Wed"]["trades"] == 1
    assert breakdown["Wed"]["pnl_pts"] == -20.0

    # Во вторник сделок не было
    assert "Tue" not in breakdown


# ============================================================================
# 5. ТЕСТЫ _determine_hourly_rating
# ============================================================================


@pytest.mark.parametrize(
    "hour, pnl, winrate, total_trades, expected_rating",
    [
        (13, 350.0, 40.0, 5, "** USE **"),
        (18, 50.0, 20.0, 5, "* Use *"),
        (10, 400.0, 50.0, 5, "* Use *"),
        (10, 100.0, 10.0, 5, "X Cut X"),
        (10, 50.0, 20.0, 10, "X Cut X"),
        (10, 200.0, 25.0, 5, "! Caution"),
    ],
)
def test_determine_hourly_rating(hour, pnl, winrate, total_trades, expected_rating):
    result = AnalyticsReporter._determine_hourly_rating(
        hour, pnl, winrate, total_trades
    )
    assert result == expected_rating


# ============================================================================
# 6. ТЕСТЫ get_hourly_ratings
# ============================================================================


def test_get_hourly_ratings(reporter):
    mock_state = MagicMock()

    # Создаем моки для 24 часов
    mock_hourly = []
    for h in range(24):
        h_stat = MagicMock()
        if h == 13:
            h_stat.trades = 4
            h_stat.wins = 2
            h_stat.losses = 2
            h_stat.partials = 0
            h_stat.pnl = 350.0
        else:
            h_stat.trades = 0
            h_stat.wins = 0
            h_stat.losses = 0
            h_stat.partials = 0
            h_stat.pnl = 0.0
        mock_hourly.append(h_stat)

    mock_state.hourly_stats = mock_hourly

    ratings = reporter.get_hourly_ratings(mock_state)

    assert len(ratings) == 24
    assert "00:00 UTC" in ratings
    assert "13:00 UTC" in ratings

    # Час без сделок
    assert ratings["00:00 UTC"]["rating"] == "No Trades"
    assert ratings["00:00 UTC"]["signals"] == 0

    # Час со сделками (13:00)
    assert ratings["13:00 UTC"]["signals"] == 4
    assert ratings["13:00 UTC"]["pnl_pts"] == 350.0
    assert ratings["13:00 UTC"]["pnl_usd"] == 700.0
    assert ratings["13:00 UTC"]["rating"] == "** USE **"
