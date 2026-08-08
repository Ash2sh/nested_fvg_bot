from core.indicator import Indicator
from core.state import IndicatorState
from utils.helpers import make_progress_bar


def _get_formatted_hourly_rows(hourly_ratings: dict) -> list[str]:
    """Формирует строки часов в 2 колонки по 12 часов."""
    hours_list = []
    for h in range(24):
        h_key = f"{h:02d}:00 UTC"
        rating = hourly_ratings.get(h_key, {}).get("rating", "No Trades")
        hours_list.append(f"{h_key}: {rating}")

    rows = []
    for i in range(12):
        left = hours_list[i]
        right = hours_list[i + 12]
        rows.append(f"│  {left:<35} │  {right:<35} │")
    return rows


def _render_position_info(state: IndicatorState) -> list[str]:
    """Возвращает форматированный блок строк об активной позиции."""
    pos = state.active_position
    if pos is None:
        return [
            "│ ⚪ СТАТУС ПОЗИЦИИ: ВНЕ РЫНКА (NO ACTIVE TRADE)                            │"
        ]

    dir_str = "▲ LONG" if pos.direction == 1 else "▼ SHORT"
    stop_pts = abs(pos.entry - pos.stop)
    part_pts = abs(pos.partial - pos.entry)
    target_pts = abs(pos.target - pos.entry)
    ext_pts = abs(pos.ext_target - pos.entry)

    # Динамически выравниваем строку под ширину рамки (76 символов между границами)
    lines = [
        "│ 🟢 АКТИВНАЯ ПОЗИЦИЯ (IN TRADE)                                            │",
        f"│ • Направление: {dir_str:<58} │",
        f"│ • Вход:        {pos.entry:<58.2f} │",
        f"│ • Stop Loss:   {pos.stop:<10.2f} (-{stop_pts:.1f} pts)" + " " * 26 + "│",
        f"│ • Partial:     {pos.partial:<10.2f} (+{part_pts:.1f} pts)" + " " * 26 + "│",
        f"│ • Target 1:    {pos.target:<10.2f} (+{target_pts:.1f} pts)"
        + " " * 26
        + "│",
        f"│ • Target 2:    {pos.ext_target:<10.2f} (+{ext_pts:.1f} pts)"
        + " " * 26
        + "│",
    ]
    return lines


def render_dashboard(
    mode_str: str, symbol: str, indicator: Indicator, last_candle_time: int
) -> None:
    """Печать консольного дашборда."""
    today = indicator.get_today_summary()
    weekly = indicator.get_weekly_summary(last_candle_time or 0)
    hourly_ratings = indicator.get_hourly_ratings()

    wr_today_bar = make_progress_bar(today["daily_winrate"])
    wr_week_bar = make_progress_bar(weekly["week_winrate"])

    print("\n┌" + "─" * 76 + "┐")
    print(
        f"│ 📊 NESTED FVG DASHBOARD │ Режим: {mode_str:<10} │ Инструмент: {symbol:<10} │"
    )
    print("├" + "─" * 76 + "┤")

    # Секция "Дневная / Общая статистика"
    print(
        "│ 📈 ОБЩАЯ СТАТИСТИКА / СЕГОДНЯ                                             │"
    )
    print(
        f"│ • PnL:         {today['daily_pnl_pts']:>+8.1f} "
        f"pts (${today['daily_pnl_usd']:>+9.2f})                           │"
    )
    print(
        f"│ • Сделки:      {today['daily_trades']:<3} "
        f"(W: {today['daily_wins']} | L: {today['daily_losses']} | "
        f"BE/Part: {today['daily_partials']})                          │"
    )
    print(
        f"│ • WinRate:     [{wr_today_bar}] {today['daily_winrate']:>5.1f}%                                │"
    )
    print(f"│ • Серия:       {today['streak']:<58} │")
    print("├" + "─" * 76 + "┤")

    # Секция "Неделя"
    print(
        "│ 🗓 СТАТИСТИКА ЗА НЕДЕЛЮ                                                   │"
    )
    print(
        f"│ • PnL:         {weekly['week_pnl_pts']:>+8.1f} "
        f"pts (${weekly['week_pnl_usd']:>+9.2f})                           │"
    )
    print(
        f"│ • Сделки:      {weekly['week_trades']:<3} | "
        f"WinRate: [{wr_week_bar}] {weekly['week_winrate']:>5.1f}%                  │"
    )
    print("├" + "─" * 76 + "┤")

    # Секция "Почасовая детализация"
    print(
        "│ ⏱ ОЦЕНКА ТОРГОВЫХ ЧАСОВ (UTC TIME) - ПО ПОРЯДКУ                          │"
    )
    for row in _get_formatted_hourly_rows(hourly_ratings):
        print(row)
    print("├" + "─" * 76 + "┤")

    # Секция "Активная позиция"
    for line in _render_position_info(indicator.state):
        print(line)

    print("└" + "─" * 76 + "┘")
