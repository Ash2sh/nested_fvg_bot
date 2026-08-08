from dataclasses import dataclass, field


# 1. Модель FVG зоны
@dataclass
class FVGZone:
    top: float
    bottom: float
    direction: int  # 1 (Bullish) или -1 (Bearish)


# 2. Модель записи в логе сделок
@dataclass
class TradeLogEntry:
    number: int
    date: str
    timestamp: float
    time_str: str
    direction: str
    entry: float
    stop: float
    partial: float
    target: float
    ext_target: float
    result: str = "Open"
    pnl: float = 0.0


# 3. Модель активной позиции (если None — мы вне рынка)
@dataclass
class ActivePosition:
    direction: int  # 1 (Long) или -1 (Short)
    entry: float
    stop: float
    partial: float
    target: float
    ext_target: float
    hour: int
    log_index: int
    partial_hit: bool = False


# 4. Почасовая метрика
@dataclass
class HourlyMetric:
    trades: int = 0
    wins: int = 0
    losses: int = 0
    partials: int = 0
    pnl: float = 0.0


# 5. Дневная статистика
@dataclass
class DailyStats:
    pnl: float = 0.0
    trades: int = 0
    wins: int = 0
    losses: int = 0
    partials: int = 0

    def reset(self):
        self.pnl = 0.0
        self.trades = 0
        self.wins = 0
        self.losses = 0
        self.partials = 0


@dataclass
class IndicatorState:
    # 1. FVG ЗОНЫ (вместо 3 параллельных списков)
    fvg5_zones: list[FVGZone] = field(default_factory=list)

    # 2. ЛОГ СДЕЛОК (вместо 12 параллельных списков)
    trade_log: list[TradeLogEntry] = field(default_factory=list)

    # 3. АКТИВНАЯ ПОЗИЦИЯ (None = Вне рынка, замещает все ot_* поля)
    active_position: ActivePosition | None = None

    # 4. ПОЧАСОВАЯ СТАТИСТИКА (24 часа)
    hourly_stats: list[HourlyMetric] = field(
        default_factory=lambda: [HourlyMetric() for _ in range(24)]
    )

    # 5. ОБЩАЯ И ДНЕВНАЯ СТАТИСТИКА
    stat_total: int = 0
    stat_wins: int = 0
    stat_losses: int = 0
    stat_partials: int = 0
    stat_total_pnl: float = 0.0
    stat_streak: int = 0
    sig_count: int = 0
    daily: DailyStats = field(default_factory=DailyStats)

    # 6. ТАЙМАУТЫ И КУЛДАУНЫ
    last_bull_bar: int = -999
    last_bear_bar: int = -999
    last_signal_bar: int = -999

    # 7. 5-МИНУТНЫЕ ГРАНИЦЫ СВЕЧЕЙ
    running5_high: float | None = None
    running5_low: float | None = None
    h5_c0: float | None = None
    h5_c1: float | None = None
    h5_c2: float | None = None
    l5_c0: float | None = None
    l5_c1: float | None = None
    l5_c2: float | None = None

    def reset(self):
        """Вспомогательный метод для сброса при начале сессии."""
        self.fvg5_zones.clear()
        self.last_bull_bar = -999
        self.last_bear_bar = -999
        self.last_signal_bar = -999
        self.daily.reset()
        self.active_position = None
