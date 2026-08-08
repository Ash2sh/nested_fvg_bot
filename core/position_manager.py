from collections.abc import Callable
from datetime import datetime
from typing import Any

from config import rr_ext_pts, rr_partial_pts, rr_stop_pts, rr_target_pts, usd_per_pt
from core.state import ActivePosition, IndicatorState, TradeLogEntry


class PositionManager:
    """Управление позициями, вычисление SL/TP, сопровождение сделок."""

    def __init__(
        self,
        usd_per_pt: float = usd_per_pt,
        rr_stop_pts: float = rr_stop_pts,
        rr_target_pts: float = rr_target_pts,
        rr_partial_pts: float = rr_partial_pts,
        rr_ext_pts: float = rr_ext_pts,
        alert_trigger_fn: Callable[[str, dict[str, Any]], None] | None = None,
    ):
        self.usd_per_pt = usd_per_pt
        self.rr_stop_pts = rr_stop_pts
        self.rr_target_pts = rr_target_pts
        self.rr_partial_pts = rr_partial_pts
        self.rr_ext_pts = rr_ext_pts
        self._trigger_alert = alert_trigger_fn or (lambda event, data: None)

    @staticmethod
    def _calc_pnl_pts(direction: int, entry: float, exit_price: float) -> float:
        """Возвращает прибыль/убыток в пунктах с учётом направления (1=Bull, -1=Bear)."""
        return (exit_price - entry) if direction == 1 else (entry - exit_price)

    def _pts_to_usd(self, pts: float) -> float:
        """Конвертирует пункты в USD."""
        return pts * self.usd_per_pt

    def _calculate_levels(
        self, entry: float, is_bull: bool
    ) -> tuple[float, float, float, float]:
        """Расчёт ценовых уровней (Stop, Partial, Target, Ext Target)."""
        sign = 1 if is_bull else -1
        stop = entry - sign * self.rr_stop_pts
        part = entry + sign * self.rr_partial_pts
        target = entry + sign * self.rr_target_pts
        ext = entry + sign * self.rr_ext_pts
        return stop, part, target, ext

    @staticmethod
    def _record_pnl(state: IndicatorState, hour: int, pnl: float) -> None:
        """Единый метод обновления PnL в общей, дневной и почасовой статистике."""
        state.stat_total_pnl += pnl
        state.daily.pnl += pnl
        state.hourly_stats[hour].pnl += pnl

    def open_trade(
        self,
        state: IndicatorState,
        candle: dict[str, Any],
        direction: int,
        entry_price: float,
        dt_candle: datetime,
    ) -> None:
        """Открытие позиции и запись в торговый лог."""
        state.sig_count += 1
        state.stat_total += 1
        state.daily.trades += 1

        is_bull = direction == 1
        stop, part, target, ext = self._calculate_levels(entry_price, is_bull)

        dir_str = "▲ Bull" if is_bull else "▼ Bear"
        action = "buy" if is_bull else "sell"

        log_entry = TradeLogEntry(
            number=state.sig_count,
            date=dt_candle.strftime("%m/%d"),
            timestamp=int(candle["time"]) / 1000,
            time_str=dt_candle.strftime("%H:%M"),
            direction=dir_str,
            entry=entry_price,
            stop=stop,
            partial=part,
            target=target,
            ext_target=ext,
            result="Open",
            pnl=0.0,
        )
        state.trade_log.append(log_entry)

        state.active_position = ActivePosition(
            direction=direction,
            entry=entry_price,
            stop=stop,
            partial=part,
            target=target,
            ext_target=ext,
            hour=dt_candle.hour,
            log_index=len(state.trade_log) - 1,
            partial_hit=False,
        )

        self._trigger_alert(
            "NESTED_SIGNAL",
            {
                "signal_id": state.sig_count,
                "action": action,
                "entry": entry_price,
                "stop": stop,
                "target": target,
                "ext_target": ext,
                "time": dt_candle.strftime("%H:%M:%S"),
            },
        )

    def manage_trade_exit(self, state: IndicatorState, candle: dict[str, Any]) -> None:
        """Проверка условий выхода (Take Profit, Stop Loss, Partial)."""
        pos = state.active_position
        if pos is None:
            return

        is_long = pos.direction == 1
        high, low = float(candle["high"]), float(candle["low"])

        stop_hit = low <= pos.stop if is_long else high >= pos.stop
        target_hit = high >= pos.target if is_long else low <= pos.target
        part_hit = high >= pos.partial if is_long else low <= pos.partial

        if stop_hit:
            if pos.partial_hit:
                self.close_trade(state, pnl_remainder=0.0, result="Partial-BE")
            else:
                pnl_loss = self._calc_pnl_pts(pos.direction, pos.entry, pos.stop)
                self.close_trade(state, pnl_remainder=pnl_loss, result="Loss")

        elif target_hit:
            mult = 0.5 if pos.partial_hit else 1.0
            pnl_target = self._calc_pnl_pts(pos.direction, pos.entry, pos.target) * mult
            self.close_trade(state, pnl_remainder=pnl_target, result="Win")

        elif part_hit and not pos.partial_hit:
            self._process_partial_hit(state, pos)

    def close_trade(
        self, state: IndicatorState, pnl_remainder: float, result: str
    ) -> None:
        """Закрытие позиции и обновление статистики."""
        pos = state.active_position
        if pos is None:
            return

        h = pos.hour
        log_entry = state.trade_log[pos.log_index]

        if result == "Win":
            self._handle_win(state, pos, log_entry, pnl_remainder, h)
        elif result == "Loss":
            self._handle_loss(state, pos, log_entry, pnl_remainder, h)
        elif result == "Partial-BE":
            self._handle_partial_be(state, log_entry)

        state.hourly_stats[h].trades += 1
        state.active_position = None

    def force_close_at_end(
        self, state: IndicatorState, last_candle: dict[str, Any]
    ) -> None:
        """Принудительное закрытие позиции в конце бэктеста."""
        pos = state.active_position
        if pos is None:
            return

        close_price = float(last_candle["close"])
        pnl_pts = self._calc_pnl_pts(pos.direction, pos.entry, close_price)
        log_index = pos.log_index

        if pos.partial_hit:
            remainder_pnl = pnl_pts * 0.5
            result = (
                "Partial-BE"
                if remainder_pnl == 0.0
                else ("Win" if remainder_pnl > 0 else "Loss")
            )
        else:
            remainder_pnl = pnl_pts
            result = "Win" if remainder_pnl >= 0 else "Loss"

        self.close_trade(state, pnl_remainder=remainder_pnl, result=result)

        state.trade_log[log_index].result = (
            "Close @ End (Part)" if pos.partial_hit else "Close @ End"
        )

        self._trigger_alert(
            "FORCE_CLOSE_END",
            {
                "signal_id": state.trade_log[log_index].number,
                "exit_price": close_price,
                "pnl_pts": round(pnl_pts, 2),
                "pnl_usd": round(self._pts_to_usd(pnl_pts), 2),
            },
        )

    def _process_partial_hit(self, state: IndicatorState, pos: ActivePosition) -> None:
        """Обработка достижения первой цели (Partial Take Profit)."""
        partial_pnl = self._calc_pnl_pts(pos.direction, pos.entry, pos.partial) * 0.5
        pos.partial_hit = True
        pos.stop = pos.entry  # Перенос стопа в безубыток (БУ)

        state.stat_partials += 1
        state.daily.partials += 1
        self._record_pnl(state, pos.hour, partial_pnl)

        log_entry = state.trade_log[pos.log_index]
        log_entry.result = "Partial"
        log_entry.pnl = partial_pnl

        state.hourly_stats[pos.hour].partials += 1

        self._trigger_alert(
            "PARTIAL_HIT",
            {
                "signal_id": log_entry.number,
                "pnl_pts": round(partial_pnl, 2),
                "pnl_usd": round(self._pts_to_usd(partial_pnl), 2),
                "status": "Stop loss moved to Breakeven",
            },
        )

    def _handle_win(
        self,
        state: IndicatorState,
        pos: ActivePosition,
        log_entry: TradeLogEntry,
        pnl_remainder: float,
        hour: int,
    ) -> None:
        """Внутренняя логика при выходе по Тейк-Профиту."""
        state.stat_wins += 1
        state.daily.wins += 1
        state.hourly_stats[hour].wins += 1
        state.stat_streak = 1 if state.stat_streak < 0 else state.stat_streak + 1

        final_pnl = (
            (log_entry.pnl + pnl_remainder) if pos.partial_hit else pnl_remainder
        )
        log_entry.result = "Win (Part+Tgt)" if pos.partial_hit else "Win"
        log_entry.pnl = final_pnl

        self._record_pnl(state, hour, pnl_remainder)

        self._trigger_alert(
            "TARGET_HIT",
            {
                "signal_id": log_entry.number,
                "pnl_pts": round(final_pnl, 2),
                "pnl_usd": round(self._pts_to_usd(final_pnl), 2),
            },
        )

    def _handle_loss(
        self,
        state: IndicatorState,
        pos: ActivePosition,
        log_entry: TradeLogEntry,
        pnl_remainder: float,
        hour: int,
    ) -> None:
        """Внутренняя логика при выходе по Стоп-Лоссу."""
        state.stat_losses += 1
        state.daily.losses += 1
        state.hourly_stats[hour].losses += 1
        state.stat_streak = -1 if state.stat_streak > 0 else state.stat_streak - 1

        final_pnl = (
            (log_entry.pnl + pnl_remainder) if pos.partial_hit else pnl_remainder
        )
        log_entry.result = "Loss"
        log_entry.pnl = final_pnl

        self._record_pnl(state, hour, pnl_remainder)

        self._trigger_alert(
            "STOP_HIT",
            {
                "signal_id": log_entry.number,
                "pnl_pts": round(final_pnl, 2),
                "pnl_usd": round(self._pts_to_usd(final_pnl), 2),
            },
        )

    def _handle_partial_be(
        self, state: IndicatorState, log_entry: TradeLogEntry
    ) -> None:
        """Внутренняя логика при закрытии по Безубытку (после Partial)."""
        final_pnl = log_entry.pnl
        log_entry.result = "Partial-BE"

        self._trigger_alert(
            "BREAKEVEN_HIT",
            {
                "signal_id": log_entry.number,
                "pnl_pts": round(final_pnl, 2),
                "pnl_usd": round(self._pts_to_usd(final_pnl), 2),
            },
        )
