from datetime import datetime
from typing import Any

import pytest

from config import tz
from core.position_manager import PositionManager
from core.state import IndicatorState

# =====================================================================
#  Фикстуры
# =====================================================================


@pytest.fixture
def alert_recorder():
    """Фикстура для перехвата алертов."""
    alerts = []

    def record_alert(event: str, data: dict[str, Any]):
        alerts.append((event, data))

    record_alert.history = alerts  # type: ignore
    return record_alert


@pytest.fixture
def manager(alert_recorder):
    """
    Инстанс PositionManager с четко заданными параметрами:
    - Stop: 10 пунктов
    - Partial: 15 пунктов
    - Target: 30 пунктов
    - Ext: 45 пунктов
    - Стоимость пункта: $20.0
    """
    return PositionManager(
        usd_per_pt=20.0,
        rr_stop_pts=10.0,
        rr_partial_pts=15.0,
        rr_target_pts=30.0,
        rr_ext_pts=45.0,
        alert_trigger_fn=alert_recorder,
    )


@pytest.fixture
def initial_state():
    return IndicatorState()


@pytest.fixture
def dt_sample():
    return datetime(2026, 3, 30, 14, 30, tzinfo=tz)  # 14:30, hour=14


# =====================================================================
#  1. Тесты открытия сделки (open_trade)
# =====================================================================


class TestOpenTrade:
    def test_open_long_trade_calculates_correct_levels_and_logs(
        self, manager, initial_state, dt_sample, alert_recorder
    ):
        entry_price = 1000.0
        candle = {"time": 1700000000, "high": 1005.0, "low": 995.0, "close": 1000.0}

        manager.open_trade(
            initial_state,
            candle,
            direction=1,
            entry_price=entry_price,
            dt_candle=dt_sample,
        )

        # Проверка создания активной позиции
        pos = initial_state.active_position
        assert pos is not None
        assert pos.direction == 1
        assert pos.entry == 1000.0
        assert pos.stop == 990.0  # 1000 - 10
        assert pos.partial == 1015.0  # 1000 + 15
        assert pos.target == 1030.0  # 1000 + 30
        assert pos.ext_target == 1045.0
        assert pos.hour == 14

        # Проверка счетчиков
        assert initial_state.sig_count == 1
        assert initial_state.stat_total == 1
        assert initial_state.daily.trades == 1

        # Проверка записи в лог
        assert len(initial_state.trade_log) == 1
        log = initial_state.trade_log[0]
        assert log.direction == "▲ Bull"
        assert log.result == "Open"
        assert log.pnl == 0.0

        # Проверка алерта
        assert len(alert_recorder.history) == 1
        event, data = alert_recorder.history[0]
        assert event == "NESTED_SIGNAL"
        assert data["action"] == "buy"
        assert data["stop"] == 990.0

    def test_open_short_trade_calculates_correct_levels(
        self, manager, initial_state, dt_sample
    ):
        entry_price = 1000.0
        candle = {"time": 1700000000}

        manager.open_trade(
            initial_state,
            candle,
            direction=-1,
            entry_price=entry_price,
            dt_candle=dt_sample,
        )

        pos = initial_state.active_position
        assert pos.direction == -1
        assert pos.stop == 1010.0  # 1000 + 10
        assert pos.partial == 985.0  # 1000 - 15
        assert pos.target == 970.0  # 1000 - 30
        assert pos.ext_target == 955.0


# =====================================================================
#  2. Тесты сопровождения и выходов (manage_trade_exit)
# =====================================================================


class TestManageTradeExit:
    def test_no_exit_when_price_in_range(self, manager, initial_state, dt_sample):
        manager.open_trade(
            initial_state,
            {"time": 1},
            direction=1,
            entry_price=1000.0,
            dt_candle=dt_sample,
        )

        # Свеча не доходит до SL (990) и Partial (1015)
        manager.manage_trade_exit(initial_state, {"high": 1010.0, "low": 995.0})

        assert initial_state.active_position is not None
        assert initial_state.active_position.partial_hit is False

    def test_direct_stop_loss_hit(
        self, manager, initial_state, dt_sample, alert_recorder
    ):
        manager.open_trade(
            initial_state,
            {"time": 1},
            direction=1,
            entry_price=1000.0,
            dt_candle=dt_sample,
        )

        # Свеча цепляет Стоп (low <= 990)
        manager.manage_trade_exit(initial_state, {"high": 995.0, "low": 988.0})

        assert initial_state.active_position is None
        assert initial_state.stat_losses == 1
        assert initial_state.stat_streak == -1
        assert initial_state.stat_total_pnl == -10.0  # -10 пунктов
        assert initial_state.daily.pnl == -10.0
        assert initial_state.hourly_stats[14].pnl == -10.0
        assert initial_state.trade_log[0].result == "Loss"

        # Проверка отправки алерта STOP_HIT
        assert any(e[0] == "STOP_HIT" for e in alert_recorder.history)

    def test_direct_full_target_hit_without_partial_step(
        self, manager, initial_state, dt_sample
    ):
        manager.open_trade(
            initial_state,
            {"time": 1},
            direction=1,
            entry_price=1000.0,
            dt_candle=dt_sample,
        )

        # Свеча с гэпом пробивает сразу и Partial (1015), и Target (1030)
        manager.manage_trade_exit(initial_state, {"high": 1035.0, "low": 1005.0})

        assert initial_state.active_position is None
        assert initial_state.stat_wins == 1
        assert initial_state.stat_streak == 1
        assert initial_state.stat_total_pnl == 30.0  # Полные +30 пунктов
        assert initial_state.trade_log[0].result == "Win"

    def test_two_stage_exit_partial_then_breakeven_stop(
        self, manager, initial_state, dt_sample
    ):
        manager.open_trade(
            initial_state,
            {"time": 1},
            direction=1,
            entry_price=1000.0,
            dt_candle=dt_sample,
        )

        # Шаг 1: Достигаем Partial (high >= 1015)
        manager.manage_trade_exit(initial_state, {"high": 1016.0, "low": 1001.0})

        pos = initial_state.active_position
        assert pos is not None
        assert pos.partial_hit is True
        assert pos.stop == 1000.0  # Стоп переносят в безубыток (Entry)
        assert initial_state.stat_partials == 1
        assert initial_state.stat_total_pnl == 7.5  # 15 пунктов * 0.5 позиции = +7.5

        # Шаг 2: Разворот цены и срабатывание нового стопа (low <= 1000)
        manager.manage_trade_exit(initial_state, {"high": 1005.0, "low": 999.0})

        assert initial_state.active_position is None
        assert initial_state.stat_losses == 0  # Это НЕ убыток, это Partial-BE
        assert initial_state.stat_total_pnl == 7.5  # PnL с шага 1 сохранился
        assert initial_state.trade_log[0].result == "Partial-BE"

    def test_two_stage_exit_partial_then_full_target(
        self, manager, initial_state, dt_sample
    ):
        manager.open_trade(
            initial_state,
            {"time": 1},
            direction=1,
            entry_price=1000.0,
            dt_candle=dt_sample,
        )

        # Шаг 1: Partial
        manager.manage_trade_exit(initial_state, {"high": 1016.0, "low": 1002.0})

        # Шаг 2: Target (high >= 1030)
        manager.manage_trade_exit(initial_state, {"high": 1031.0, "low": 1010.0})

        assert initial_state.active_position is None
        assert initial_state.stat_wins == 1
        # PnL = 7.5 (от Partial) + (30 * 0.5 остатка = 15) = 22.5
        assert initial_state.stat_total_pnl == 22.5
        assert initial_state.trade_log[0].result == "Win (Part+Tgt)"


# =====================================================================
#  3. Тесты серии сделок и стрейков (Streak logic)
# =====================================================================


class TestStreakAndStatistics:
    def test_winning_and_losing_streaks(self, manager, initial_state, dt_sample):
        # Сделка 1: Win -> streak +1
        manager.open_trade(initial_state, {"time": 1}, 1, 1000.0, dt_sample)
        manager.manage_trade_exit(initial_state, {"high": 1030.0, "low": 1000.0})
        assert initial_state.stat_streak == 1

        # Сделка 2: Win -> streak +2
        manager.open_trade(initial_state, {"time": 2}, 1, 1000.0, dt_sample)
        manager.manage_trade_exit(initial_state, {"high": 1030.0, "low": 1000.0})
        assert initial_state.stat_streak == 2

        # Сделка 3: Loss -> streak сбрасывается на -1
        manager.open_trade(initial_state, {"time": 3}, 1, 1000.0, dt_sample)
        manager.manage_trade_exit(initial_state, {"high": 1000.0, "low": 980.0})
        assert initial_state.stat_streak == -1


# =====================================================================
#  4. Тесты принудительного закрытия (force_close_at_end)
# =====================================================================


class TestForceCloseAtEnd:
    def test_force_close_position_without_partial(
        self, manager, initial_state, dt_sample, alert_recorder
    ):
        manager.open_trade(
            initial_state,
            {"time": 1},
            direction=1,
            entry_price=1000.0,
            dt_candle=dt_sample,
        )

        # Конец бэктеста, цена закрытия 1020 (+20 пунктов прибыли)
        last_candle = {"close": 1020.0}
        manager.force_close_at_end(initial_state, last_candle)

        assert initial_state.active_position is None
        assert initial_state.stat_total_pnl == 20.0
        assert initial_state.trade_log[0].result == "Close @ End"

        # Проверка расчета USD в алерте: 20 пунктов * $20.0/pt = $400.0
        assert any(e[0] == "FORCE_CLOSE_END" for e in alert_recorder.history)
        event_data = [d for e, d in alert_recorder.history if e == "FORCE_CLOSE_END"][0]
        assert event_data["pnl_pts"] == 20.0
        assert event_data["pnl_usd"] == 400.0

    def test_force_close_position_after_partial_hit(
        self, manager, initial_state, dt_sample
    ):
        manager.open_trade(
            initial_state,
            {"time": 1},
            direction=1,
            entry_price=1000.0,
            dt_candle=dt_sample,
        )
        # Сначала фиксируем Partial (+7.5 pnl)
        manager.manage_trade_exit(initial_state, {"high": 1015.0, "low": 1000.0})

        # Принудительно закрываем остаток по цене 1010 (+10 пунктов на оставшиеся 0.5 объёма = +5 pnl)
        last_candle = {"close": 1010.0}
        manager.force_close_at_end(initial_state, last_candle)

        assert initial_state.active_position is None
        # Итого: 7.5 + 5.0 = 12.5
        assert initial_state.stat_total_pnl == 12.5
        assert initial_state.trade_log[0].result == "Close @ End (Part)"
