import os
import time
from enum import Enum

from binance.client import Client

from config import (
    BINANCE_API_KEY,
    BINANCE_API_SECRET,
    CHECK_INTERVAL,
    SYMBOL,
    TIMEFRAME,
    usd_per_pt,
)
from core.indicator import Indicator
from services.dashboard import render_dashboard
from utils.helpers import format_timestamp, load_json, save_json


class Mode(Enum):
    REALTIME = "REALTIME"  # Торговля в реальном времени
    HISTORICAL = "HISTORICAL"  # Мгновенный бэктест из локального JSON файла
    SIMULATED = "SIMULATED"  # Симуляция реального времени из JSON файла (со sleep)


class TradingBot:

    def __init__(
        self, mode: Mode = Mode.REALTIME, usd_per_pt: float = usd_per_pt
    ) -> None:
        self.mode = mode
        self.client = Client(BINANCE_API_KEY, BINANCE_API_SECRET)
        self.symbol = SYMBOL
        self.timeframe = TIMEFRAME
        self.check_interval = CHECK_INTERVAL

        self.indicator = Indicator(usd_per_pt=usd_per_pt)
        self.indicator.set_alert_callback(self.handle_alert)
        self.last_candle_time: int | None = None

    def handle_alert(self, event_type: str, data: dict) -> None:
        """Обработчик алертов стратегии."""
        print(f"🚨 [ALERT: {event_type}] => {data}")

    def parse_kline(self, kline: list) -> dict:
        """Преобразует сырой массив свечи Binance в словарь."""
        return {
            "time": int(kline[0]),
            "open": float(kline[1]),
            "high": float(kline[2]),
            "low": float(kline[3]),
            "close": float(kline[4]),
        }

    # ==============================================================
    # РАБОТА С ДАННЫМИ С БИРЖИ И КЭШЕМ
    # ==============================================================

    def fetch_historical_klines(
        self, start_str: str, end_str: str | None = None
    ) -> list[dict]:
        """Скачивает и парсит исторические свечи с Binance."""
        print(
            f"📥 Загрузка свечей с Binance ({self.symbol}, {self.timeframe}) с '{start_str}'..."
        )
        raw_klines = self.client.get_historical_klines(
            symbol=self.symbol,
            interval=self.timeframe,
            start_str=start_str,
            end_str=end_str,
        )
        return [self.parse_kline(k) for k in raw_klines]

    def download_and_save_klines(
        self, filepath: str, start_str: str, end_str: str | None = None
    ) -> list[dict]:
        """Скачивает свечи с Binance и сохраняет их в JSON."""
        candles = self.fetch_historical_klines(start_str, end_str)
        save_json(filepath, candles)
        print(f"💾 Сохранено {len(candles)} свечей в файл: '{filepath}'")
        return candles

    def load_or_fetch_klines(
        self, filepath: str, start_str: str | None = None, end_str: str | None = None
    ) -> list[dict]:
        """Загружает свечи из файла. Если файла нет — скачивает с Binance."""
        if os.path.exists(filepath):
            print(f"📂 Загрузка свечей из локального файла: '{filepath}'...")
            candles = load_json(filepath)
            print(f"✅ Успешно загружено свечей из файла: {len(candles)}")
            return candles

        print(f"⚠️ Локальный файл '{filepath}' не найден.")
        if not start_str:
            raise ValueError("Укажите 'start_str', чтобы скачать свечи с Binance!")

        return self.download_and_save_klines(filepath, start_str, end_str)

    def _process_single_bar(self, candle: dict) -> None:
        """Передает свечу индикатору и обновляет отслеживаемое время."""
        self.last_candle_time = candle["time"]
        self.indicator.on_new_bar(candle)

    def print_dashboard(self) -> None:
        """Отрисовать актуальный дашборд."""
        render_dashboard(
            mode_str=self.mode.value,
            symbol=self.symbol,
            indicator=self.indicator,
            last_candle_time=self.last_candle_time or 0,
        )

    def run_backtest_from_file(
        self,
        filepath: str,
        start_str: str | None = None,
        end_str: str | None = None,
        delay_sec: float = 0.0,
    ):
        """Запуск бэктеста или симуляции из JSON-файла."""
        try:
            candles = self.load_or_fetch_klines(filepath, start_str, end_str)
        except (ValueError, FileNotFoundError) as e:
            print(f"❌ Ошибка загрузки данных: {e}")
            return

        if not candles:
            print("❌ Файл свечей пуст!")
            return

        print(f"\n🚀 Старт бэктеста в режиме {self.mode.value}...")
        start_time = time.time()

        for idx, candle in enumerate(candles):
            self._process_single_bar(candle)

            if delay_sec > 0.0:
                dt_str = format_timestamp(candle["time"])
                print(
                    f"\n[{idx + 1}/{len(candles)}] [{dt_str}] Свеча 1m: C={candle['close']}"
                )
                self.print_dashboard()
                time.sleep(delay_sec)

        self.indicator.force_close_at_end(candles[-1])

        elapsed = time.time() - start_time
        print(f"\n✅ Бэктест завершен за {elapsed:.2f} сек!")
        print("\n🏆 ФИНАЛЬНЫЙ РЕЗУЛЬТАТ БЭКТЕСТА:")
        self.print_dashboard()

    def warmup(self, limit: int = 300):
        """Прогрев индикатора историческими свечами."""
        print(f"⌛ Загрузка {limit} свечей для разогрева индикатора...")
        try:
            klines = self.client.get_klines(
                symbol=self.symbol, interval=self.timeframe, limit=limit
            )
            for k in klines[:-1]:
                self._process_single_bar(self.parse_kline(k))
            print("✅ Прогрев завершен!")
        except Exception as e:
            print(f"❌ Ошибка прогрева: {e}")

    def process_latest_candle(self):
        """Получает и обрабатывает закрывшуюся свечу в реальном времени."""
        try:
            klines = self.client.get_klines(
                symbol=self.symbol, interval=self.timeframe, limit=2
            )
            if not klines:
                return

            candle = self.parse_kline(klines[0])

            if self.last_candle_time is None or candle["time"] > self.last_candle_time:
                self._process_single_bar(candle)
                dt_str = format_timestamp(candle["time"], fmt="%H:%M:%S")
                print(f"\n[{dt_str}] Свеча 1m закрыта: C={candle['close']}")
                self.print_dashboard()

        except Exception as e:
            print(f"⚠️ Ошибка запроса к бирже: {e}")

    def run_realtime(self):
        """Запуск цикла Realtime торговли."""
        print("🚀 Запуск торгового бота в REALTIME...")
        self.warmup()
        while True:
            try:
                self.process_latest_candle()
                time.sleep(self.check_interval)
            except KeyboardInterrupt:
                print("\n🛑 Бот остановлен.")
                break
