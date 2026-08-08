from collections import deque
from collections.abc import Callable
from datetime import datetime
from typing import Any

from config import tz, usd_per_pt
from core.detector import FVGDetector
from core.position_manager import PositionManager
from core.state import IndicatorState
from services.analytics import AnalyticsReporter
from utils.helpers import parse_time_to_minutes


class Indicator:
    def __init__(
        self,
        usd_per_pt: float = usd_per_pt,
        cooldown_bars: int = 30,
        break_intervals: list[tuple[str, str]] | None = None,
    ):
        self.state = IndicatorState()
        self.bar_index = 0
        self.cooldown_bars = cooldown_bars
        self.was_in_session = False

        if break_intervals is None:
            break_intervals = []  # [("HH:MM", "HH:MM"), ...]

        self._break_minutes: list[tuple[int, int]] = [
            (parse_time_to_minutes(start), parse_time_to_minutes(end))
            for start, end in break_intervals
        ]

        self._max_buffer_size = 500
        self.open: deque[float] = deque(maxlen=self._max_buffer_size)
        self.high: deque[float] = deque(maxlen=self._max_buffer_size)
        self.low: deque[float] = deque(maxlen=self._max_buffer_size)
        self.close: deque[float] = deque(maxlen=self._max_buffer_size)
        self.time: deque[int] = deque(maxlen=self._max_buffer_size)

        self.current5m: tuple[int, int, int, int, int] | None = None
        self.running5High: float | None = None
        self.running5Low: float | None = None

        # Инициализация дочерних модулей
        self.alert_callback: Callable[[str, dict[str, Any]], None] | None = None
        self.fvg_detector = FVGDetector()
        self.position_manager = PositionManager(
            usd_per_pt=usd_per_pt, alert_trigger_fn=self._trigger_alert
        )
        self.analytics = AnalyticsReporter(usd_per_pt=usd_per_pt)

    def set_alert_callback(
        self, callback: Callable[[str, dict[str, Any]], None]
    ) -> None:
        self.alert_callback = callback

    def _trigger_alert(self, event_type: str, data: dict[str, Any]) -> None:
        if self.alert_callback:
            self.alert_callback(event_type, data)

    def check_in_session(self, dt_candle: datetime) -> bool:
        """Проверяет, находится ли текущее время свечи вне перерывов."""
        minute_of_day = dt_candle.hour * 60 + dt_candle.minute

        for start_min, end_min in self._break_minutes:
            if start_min <= end_min:
                # Обычный дневной перерыв (например, 16:00 -> 17:00)
                if start_min <= minute_of_day < end_min:
                    return False
            else:
                # Перерыв с переходом через полночь (например, 23:30 -> 01:00)
                if minute_of_day >= start_min or minute_of_day < end_min:
                    return False

        return True

    def handle_session_reset(self, is_in_session: bool) -> None:
        if is_in_session and not self.was_in_session:
            self.state.reset()
        self.was_in_session = is_in_session

    def is_new_5m(self, timestamp_ms: int) -> bool:
        dt = datetime.fromtimestamp(timestamp_ms / 1000, tz=tz)
        bucket = (dt.year, dt.month, dt.day, dt.hour, dt.minute // 5)

        if self.current5m != bucket:
            self.current5m = bucket
            return True
        return False

    def close_5m_bar(self) -> None:
        s = self.state
        if self.running5High is None or self.running5Low is None:
            return

        s.h5_c2, s.h5_c1, s.h5_c0 = s.h5_c1, s.h5_c0, self.running5High
        s.l5_c2, s.l5_c1, s.l5_c0 = s.l5_c1, s.l5_c0, self.running5Low

        self.fvg_detector.detect_5m_fvg(s)

    def _update_candle_buffers(self, candle: dict[str, Any]) -> None:
        """Добавляет данные новой свечи в кольцевой буфер O(1)."""
        self.open.append(float(candle["open"]))
        self.high.append(float(candle["high"]))
        self.low.append(float(candle["low"]))
        self.close.append(float(candle["close"]))
        self.time.append(int(candle["time"]))

    def _update_5m_aggregation(self, candle: dict[str, Any]) -> None:
        """Агрегирует текущие 1-минутные данные в 5-минутную свечу."""
        candle_high = float(candle["high"])
        candle_low = float(candle["low"])

        if self.is_new_5m(candle["time"]):
            self.close_5m_bar()
            self.running5High, self.running5Low = candle_high, candle_low
        else:
            self.running5High = (
                candle_high
                if self.running5High is None
                else max(self.running5High, candle_high)
            )
            self.running5Low = (
                candle_low
                if self.running5Low is None
                else min(self.running5Low, candle_low)
            )

    def process_signals(
        self, candle: dict[str, Any], dt_candle: datetime, is_in_session: bool
    ) -> None:
        s = self.state
        if len(self.close) < 3 or not is_in_session:
            return

        _shared_ok = (self.bar_index - s.last_signal_bar) >= self.cooldown_bars
        bull_cooldown_ok = (
            _shared_ok and (self.bar_index - s.last_bull_bar) >= self.cooldown_bars
        )
        bear_cooldown_ok = (
            _shared_ok and (self.bar_index - s.last_bear_bar) >= self.cooldown_bars
        )

        direction, entry_price = self.fvg_detector.find_nested_signal(
            s, self.high, self.low, candle
        )

        if (
            direction is not None
            and entry_price is not None
            and s.active_position is None
        ):
            if direction == 1 and bull_cooldown_ok:
                s.last_bull_bar = s.last_signal_bar = self.bar_index
                self.position_manager.open_trade(
                    s,
                    candle,
                    direction=1,
                    entry_price=entry_price,
                    dt_candle=dt_candle,
                )
            elif direction == -1 and bear_cooldown_ok:
                s.last_bear_bar = s.last_signal_bar = self.bar_index
                self.position_manager.open_trade(
                    s,
                    candle,
                    direction=-1,
                    entry_price=entry_price,
                    dt_candle=dt_candle,
                )

    def on_new_bar(self, candle: dict[str, Any]) -> None:
        self.bar_index += 1
        dt_candle = datetime.fromtimestamp(candle["time"] / 1000, tz=tz)

        is_in_sess = self.check_in_session(dt_candle)
        self.handle_session_reset(is_in_sess)

        self._update_candle_buffers(candle)
        self.position_manager.manage_trade_exit(self.state, candle)
        self._update_5m_aggregation(candle)
        self.fvg_detector.mitigate_5m_fvgs(self.state, candle["close"])
        self.process_signals(candle, dt_candle, is_in_sess)

    def force_close_at_end(self, last_candle: dict[str, Any]) -> None:
        self.position_manager.force_close_at_end(self.state, last_candle)

    def get_today_summary(self) -> dict[str, Any]:
        return self.analytics.get_today_summary(self.state)

    def get_weekly_summary(self, current_timestamp_ms: int) -> dict[str, Any]:
        return self.analytics.get_weekly_summary(self.state, current_timestamp_ms)

    def get_hourly_ratings(self) -> dict[str, Any]:
        return self.analytics.get_hourly_ratings(self.state)
