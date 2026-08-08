from datetime import UTC, datetime
from typing import Any, ClassVar

from config import usd_per_pt
from core.state import IndicatorState
from utils.helpers import calculate_winrate, get_utc_week_start_timestamp, pts_to_usd


class AnalyticsReporter:
    """Генератор отчетов и статистических выгрузок (строго UTC)."""

    DAY_NAMES: ClassVar[tuple[str, ...]] = (
        "Mon",
        "Tue",
        "Wed",
        "Thu",
        "Fri",
        "Sat",
        "Sun",
    )

    def __init__(self, usd_per_pt: float = usd_per_pt):
        self.usd_per_pt = usd_per_pt

    def get_today_summary(self, state: IndicatorState) -> dict[str, Any]:
        """Формирует сводку за текущий торговый день и общую статистику."""
        d = state.daily
        return {
            "daily_pnl_pts": round(d.pnl, 1),
            "daily_pnl_usd": pts_to_usd(d.pnl, self.usd_per_pt),
            "daily_trades": d.trades,
            "daily_wins": d.wins,
            "daily_losses": d.losses,
            "daily_partials": d.partials,
            "daily_winrate": calculate_winrate(d.wins, d.trades),
            "total_pnl_pts": round(state.stat_total_pnl, 1),
            "total_pnl_usd": pts_to_usd(state.stat_total_pnl, self.usd_per_pt),
            "total_trades": state.stat_total,
            "streak": self._format_streak(state.stat_streak),
        }

    def get_weekly_summary(
        self, state: IndicatorState, current_timestamp_ms: int
    ) -> dict[str, Any]:
        """Агрегирует статистику за текущую календарную неделю по UTC (Пн 00:00 - Вс 23:59)."""
        week_open_ts = get_utc_week_start_timestamp(current_timestamp_ms)

        day_stats = [
            {"wins": 0, "losses": 0, "partials": 0, "trades": 0, "pnl": 0.0}
            for _ in range(7)
        ]
        wk_wins = wk_losses = wk_partials = wk_total = 0
        wk_pnl = 0.0

        for entry in state.trade_log:
            if entry.timestamp >= week_open_ts:
                dt_entry = datetime.fromtimestamp(entry.timestamp, tz=UTC)
                w = dt_entry.weekday()

                wk_total += 1
                wk_pnl += entry.pnl
                day_stats[w]["trades"] += 1
                day_stats[w]["pnl"] += entry.pnl

                outcome = self._classify_result(entry.result)
                if outcome == "win":
                    wk_wins += 1
                    day_stats[w]["wins"] += 1
                elif outcome == "loss":
                    wk_losses += 1
                    day_stats[w]["losses"] += 1
                elif outcome == "partial":
                    wk_partials += 1
                    day_stats[w]["partials"] += 1

        settled = wk_wins + wk_losses + wk_partials

        return {
            "week_pnl_pts": round(wk_pnl, 1),
            "week_pnl_usd": pts_to_usd(wk_pnl, self.usd_per_pt),
            "week_trades": wk_total,
            "week_wins": wk_wins,
            "week_losses": wk_losses,
            "week_partials": wk_partials,
            "week_winrate": calculate_winrate(wk_wins, settled),
            "days_breakdown": self._build_days_breakdown(day_stats),
        }

    def get_hourly_ratings(self, state: IndicatorState) -> dict[str, Any]:
        """Возвращает продуктивность торговли с разбивкой по часам суток в UTC (00:00 - 23:00)."""
        ratings = {}

        for h in range(24):
            h_stat = state.hourly_stats[h]
            hour_key = f"{h:02d}:00 UTC"

            if h_stat.trades == 0:
                ratings[hour_key] = self._empty_hourly_dict()
                continue

            settled = h_stat.wins + h_stat.losses + h_stat.partials
            wr = calculate_winrate(h_stat.wins, settled)
            rating = self._determine_hourly_rating(h, h_stat.pnl, wr, h_stat.trades)

            ratings[hour_key] = {
                "signals": h_stat.trades,
                "wins": h_stat.wins,
                "losses": h_stat.losses,
                "winrate": wr,
                "pnl_pts": round(h_stat.pnl, 1),
                "pnl_usd": pts_to_usd(h_stat.pnl, self.usd_per_pt),
                "rating": rating,
            }

        return ratings

    @staticmethod
    def _format_streak(streak: int) -> str:
        """Форматирует плашку серии побед/поражений."""
        if streak > 0:
            return f"🔥 {streak}W"
        if streak < 0:
            return f"🧊 {abs(streak)}L"
        return "-"

    @staticmethod
    def _classify_result(result_str: str) -> str:
        """Классифицирует строковый статус результата сделки."""
        if "Win" in result_str:
            return "win"
        if "Loss" in result_str:
            return "loss"
        if "Partial" in result_str:
            return "partial"
        return "other"

    def _build_days_breakdown(self, day_stats: list[dict[str, Any]]) -> dict[str, Any]:
        """Формирует детализацию по дням недели для недельного отчета."""
        breakdown = {}
        for d in range(7):
            stats = day_stats[d]
            if stats["trades"] > 0:
                settled = stats["wins"] + stats["losses"] + stats["partials"]
                breakdown[self.DAY_NAMES[d]] = {
                    "trades": stats["trades"],
                    "wins": stats["wins"],
                    "losses": stats["losses"],
                    "partials": stats["partials"],
                    "winrate": calculate_winrate(stats["wins"], settled),
                    "pnl_pts": round(stats["pnl"], 1),
                    "pnl_usd": pts_to_usd(stats["pnl"], self.usd_per_pt),
                }
        return breakdown

    @staticmethod
    def _determine_hourly_rating(
        hour: int, pnl: float, winrate: float, total_trades: int
    ) -> str:
        """Определяет продуктивность торгового часа по пресетам."""
        is_power = 13 <= hour <= 14
        is_afternoon = 18 <= hour <= 19
        is_evening = 2 <= hour <= 3

        is_recommended = (is_power or is_afternoon or is_evening) and pnl > 0
        is_strong = pnl >= 300 and winrate >= 30
        is_weak = winrate < 15 or (0 < pnl < 150 and total_trades >= 10)

        if is_strong and is_recommended:
            return "** USE **"
        if is_recommended or is_strong:
            return "* Use *"
        if is_weak:
            return "X Cut X"
        return "! Caution"

    @staticmethod
    def _empty_hourly_dict() -> dict[str, Any]:
        """Возвращает шаблон пустой статистики для часа без сделок."""
        return {
            "signals": 0,
            "wins": 0,
            "losses": 0,
            "winrate": 0.0,
            "pnl_pts": 0.0,
            "pnl_usd": 0.0,
            "rating": "No Trades",
        }
