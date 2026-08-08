import argparse

from interfaces.bot import Mode, TradingBot


def parse_args():
    parser = argparse.ArgumentParser(
        description="Запуск торгового бота / бэктестера Nested FVG"
    )

    parser.add_argument(
        "--mode",
        "-m",
        type=str,
        choices=[m.value for m in Mode],
        default=Mode.HISTORICAL.value,
        help="Режим работы бота: HISTORICAL, SIMULATED, REALTIME (по умолчанию: HISTORICAL)",
    )

    parser.add_argument(
        "--file",
        "-f",
        type=str,
        default="data/btcusdt_1m_backtest.json",
        help="Путь к JSON-файлу со свечами (по умолчанию: data/btcusdt_1m_backtest.json)",
    )

    parser.add_argument(
        "--start",
        "-s",
        type=str,
        default=None,
        help="Стартовая дата/время для бэктеста (например, '3 days ago UTC', '2024-08-01'). "
        "Если не указано, выставляется автоматически в зависимости от режима.",
    )

    parser.add_argument(
        "--delay",
        "-d",
        type=float,
        default=None,
        help="Задержка между итерациями в секундах (float). "
        "Если не указано, выставляется автоматически в зависимости от режима.",
    )

    return parser.parse_args()


def main():
    args = parse_args()

    current_mode = Mode(args.mode)

    bot = TradingBot(mode=current_mode)

    if current_mode == Mode.HISTORICAL:
        start_str = args.start or "7 days ago UTC"
        delay_sec = args.delay if args.delay is not None else 0.0

        bot.run_backtest_from_file(
            filepath=args.file,
            start_str=start_str,
            delay_sec=delay_sec,
        )

    elif current_mode == Mode.SIMULATED:
        start_str = args.start or "1 day ago UTC"
        delay_sec = args.delay if args.delay is not None else 5.0

        bot.run_backtest_from_file(
            filepath=args.file,
            start_str=start_str,
            delay_sec=delay_sec,
        )

    elif current_mode == Mode.REALTIME:
        bot.run_realtime()


if __name__ == "__main__":
    main()
