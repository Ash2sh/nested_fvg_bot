from datetime import datetime
from unittest.mock import MagicMock, patch

import pytest

from config import tz
from core.indicator import Indicator

# =====================================================================
#  Фикстуры
# =====================================================================


@pytest.fixture
def alert_recorder():
    alerts = []

    def record_alert(event: str, data: dict):
        alerts.append((event, data))

    record_alert.history = alerts  # type: ignore
    return record_alert


@pytest.fixture
def indicator(alert_recorder):
    """
    Инстанцирует Indicator с отключенными реальными зависимостями (заменены моками),
    чтобы гарантировать изоляцию тестов.
    """
    ind = Indicator(
        usd_per_pt=20.0,
        cooldown_bars=30,
        break_intervals=[
            ("12:00", "13:00"),
            ("23:00", "01:00"),
        ],  # Перерыв днём и через полночь
    )
    ind.set_alert_callback(alert_recorder)

    # Изолируем дочерние компоненты моками
    ind.fvg_detector = MagicMock()
    ind.position_manager = MagicMock()
    ind.analytics = MagicMock()

    return ind


# Helper для создания тестовых свечей
def make_candle(time_ms: int, open_=1000.0, high=1005.0, low=995.0, close=1000.0):
    return {
        "time": time_ms,
        "open": open_,
        "high": high,
        "low": low,
        "close": close,
    }


# =====================================================================
#  1. Тесты определения торговой сессии и перерывов (check_in_session)
# =====================================================================


class TestCheckInSession:
    def test_normal_time_is_in_session(self, indicator):
        dt = datetime(2026, 3, 30, 10, 30, tzinfo=tz)
        assert indicator.check_in_session(dt) is True

    def test_daytime_break_is_out_of_session(self, indicator):
        # Перерыв 12:00 - 13:00
        dt_in_break = datetime(2026, 3, 30, 12, 15, tzinfo=tz)
        dt_at_start = datetime(2026, 3, 30, 12, 0, tzinfo=tz)
        dt_at_end = datetime(2026, 3, 30, 13, 0, tzinfo=tz)

        assert indicator.check_in_session(dt_in_break) is False
        assert indicator.check_in_session(dt_at_start) is False
        assert (
            indicator.check_in_session(dt_at_end) is True
        )  # Граница конца -> уже в сессии

    def test_midnight_crossing_break_is_out_of_session(self, indicator):
        # Перерыв с переходом через полночь: 23:00 - 01:00
        dt_late_night = datetime(2026, 3, 30, 23, 45, tzinfo=tz)
        dt_early_morning = datetime(2026, 3, 31, 0, 30, tzinfo=tz)
        dt_after_break = datetime(2026, 3, 31, 1, 15, tzinfo=tz)

        assert indicator.check_in_session(dt_late_night) is False
        assert indicator.check_in_session(dt_early_morning) is False
        assert indicator.check_in_session(dt_after_break) is True


# =====================================================================
#  2. Тесты управления состоянием и сбросом сессии
# =====================================================================


class TestSessionReset:
    def test_session_reset_triggers_only_on_entering_session(self, indicator):
        with patch.object(indicator.state, "reset") as mock_reset:
            # Был вне сессии -> Вошел в сессию => Должен вызваться reset()
            indicator.was_in_session = False
            indicator.handle_session_reset(is_in_session=True)
            mock_reset.assert_called_once()

            mock_reset.reset_mock()

            # Уже был в сессии -> Остается в сессии => reset() НЕ должен вызываться
            indicator.handle_session_reset(is_in_session=True)
            mock_reset.assert_not_called()


# =====================================================================
#  3. Тесты агрегации 5-минутных свечей (is_new_5m & close_5m_bar)
# =====================================================================


class Test5mAggregation:
    def test_is_new_5m_bucket_detection(self, indicator):
        # 10:00:00 (bucket minute // 5 = 0)
        t1_ms = int(datetime(2026, 3, 30, 10, 0, 0, tzinfo=tz).timestamp() * 1000)
        # 10:04:00 (тот же bucket)
        t2_ms = int(datetime(2026, 3, 30, 10, 4, 0, tzinfo=tz).timestamp() * 1000)
        # 10:05:00 (новый bucket: minute // 5 = 1)
        t3_ms = int(datetime(2026, 3, 30, 10, 5, 0, tzinfo=tz).timestamp() * 1000)

        assert indicator.is_new_5m(t1_ms) is True
        assert indicator.is_new_5m(t2_ms) is False
        assert indicator.is_new_5m(t3_ms) is True

    def test_5m_candle_high_low_aggregation_and_shift(self, indicator):
        t1_ms = int(datetime(2026, 3, 30, 10, 0, 0, tzinfo=tz).timestamp() * 1000)
        t2_ms = int(datetime(2026, 3, 30, 10, 1, 0, tzinfo=tz).timestamp() * 1000)

        c1 = make_candle(t1_ms, high=1010.0, low=990.0)
        c2 = make_candle(t2_ms, high=1020.0, low=985.0)

        indicator._update_5m_aggregation(c1)  # Новый 5m бакет
        indicator._update_5m_aggregation(c2)  # Обновление внутри бакета

        assert indicator.running5High == 1020.0
        assert indicator.running5Low == 985.0

    def test_close_5m_bar_shifts_highs_and_lows_correctly(self, indicator):
        indicator.running5High = 105.0
        indicator.running5Low = 95.0

        indicator.close_5m_bar()

        assert indicator.state.h5_c0 == 105.0
        assert indicator.state.l5_c0 == 95.0
        indicator.fvg_detector.detect_5m_fvg.assert_called_once_with(indicator.state)


# =====================================================================
#  4. Тесты фильтрации сигналов и кулдауна (process_signals)
# =====================================================================


class TestProcessSignalsAndCooldown:
    def test_signals_ignored_if_buffer_insufficient(self, indicator):
        # Буфер свечей < 3
        indicator.close.append(100.0)
        indicator.close.append(101.0)

        indicator.fvg_detector.find_nested_signal.return_value = (1, 100.0)
        indicator.process_signals(
            make_candle(1000), datetime.now(tz), is_in_session=True
        )

        # Открытие позиции НЕ должно вызываться
        indicator.position_manager.open_trade.assert_not_called()

    def test_signals_ignored_outside_session(self, indicator):
        for p in [100.0, 101.0, 102.0]:
            indicator.close.append(p)

        indicator.fvg_detector.find_nested_signal.return_value = (1, 100.0)
        # is_in_session = False
        indicator.process_signals(
            make_candle(1000), datetime.now(tz), is_in_session=False
        )

        indicator.position_manager.open_trade.assert_not_called()

    def test_bullish_signal_opens_trade_and_updates_cooldown_bars(self, indicator):
        for p in [100.0, 101.0, 102.0]:
            indicator.close.append(p)

        indicator.bar_index = 50
        indicator.state.last_signal_bar = 10
        indicator.state.last_bull_bar = 10
        indicator.state.last_bear_bar = 10
        dt_sample = datetime(2026, 3, 30, 10, 0, tzinfo=tz)

        # Детектор возвращает бычий сигнал direction=1
        indicator.fvg_detector.find_nested_signal.return_value = (1, 100.5)

        indicator.process_signals(make_candle(1000), dt_sample, is_in_session=True)

        # Проверяем открытие сделки
        indicator.position_manager.open_trade.assert_called_once_with(
            indicator.state,
            make_candle(1000),
            direction=1,
            entry_price=100.5,
            dt_candle=dt_sample,
        )
        # Проверяем обновление баров последнего сигнала
        assert indicator.state.last_bull_bar == 50
        assert indicator.state.last_signal_bar == 50

    def test_cooldown_blocks_signal_if_bars_not_elapsed(self, indicator):
        for p in [100.0, 101.0, 102.0]:
            indicator.close.append(p)

        indicator.bar_index = 35
        indicator.cooldown_bars = 30
        indicator.state.last_signal_bar = 10  # Прошло 25 баров (< 30)
        indicator.state.last_bull_bar = 10

        indicator.fvg_detector.find_nested_signal.return_value = (1, 100.5)
        indicator.process_signals(
            make_candle(1000), datetime.now(tz), is_in_session=True
        )

        # Сигнал заблокирован из-за кулдауна
        indicator.position_manager.open_trade.assert_not_called()


# =====================================================================
#  5. Интеграционный тест цикла обработки бара (on_new_bar)
# =====================================================================


class TestOnNewBarPipeline:
    def test_on_new_bar_executes_complete_sequence(self, indicator):
        t_ms = int(datetime(2026, 3, 30, 10, 0, 0, tzinfo=tz).timestamp() * 1000)
        candle = make_candle(t_ms, open_=1000.0, high=1010.0, low=990.0, close=1005.0)

        initial_bar_index = indicator.bar_index

        indicator.on_new_bar(candle)

        # 1. Инкремент индекса бара
        assert indicator.bar_index == initial_bar_index + 1

        # 2. Буферы обновлены
        assert indicator.close[-1] == 1005.0

        # 3. Сопровождение позиций вызвано
        indicator.position_manager.manage_trade_exit.assert_called_once_with(
            indicator.state, candle
        )

        # 4. Митигация FVG зон выполнена
        indicator.fvg_detector.mitigate_5m_fvgs.assert_called_once_with(
            indicator.state, 1005.0
        )


# =====================================================================
#  6. Тесты вызова аналитики и принудительного закрытия
# =====================================================================


class TestAnalyticsAndForceCloseDelegation:
    def test_force_close_delegates_to_position_manager(self, indicator):
        candle = make_candle(1000)
        indicator.force_close_at_end(candle)
        indicator.position_manager.force_close_at_end.assert_called_once_with(
            indicator.state, candle
        )

    def test_summary_methods_delegate_to_analytics(self, indicator):
        indicator.get_today_summary()
        indicator.analytics.get_today_summary.assert_called_once_with(indicator.state)

        indicator.get_weekly_summary(1700000000)
        indicator.analytics.get_weekly_summary.assert_called_once_with(
            indicator.state, 1700000000
        )

        indicator.get_hourly_ratings()
        indicator.analytics.get_hourly_ratings.assert_called_once_with(indicator.state)
