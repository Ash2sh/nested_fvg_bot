from collections.abc import Sequence

from config import BASIS_POINT as BP
from config import fvg1_min_bp, fvg5_min_bp, proximity_bp
from core.state import FVGZone, IndicatorState


class FVGDetector:
    """Модуль детекции Fair Value Gap (FVG) на 5m и 1m таймфреймах."""

    def __init__(
        self,
        fvg5_min_bp: float = fvg5_min_bp,
        fvg1_min_bp: float = fvg1_min_bp,
        proximity_bp: float = proximity_bp,
    ):
        self.fvg5_min_bp = fvg5_min_bp
        self.fvg1_min_bp = fvg1_min_bp
        self.proximity_bp = proximity_bp

    def detect_5m_fvg(self, state: IndicatorState) -> None:
        s = state
        if s.h5_c0 is None or s.l5_c0 is None or s.h5_c2 is None or s.l5_c2 is None:
            return

        # Бычий 5m FVG
        gap5_bull = s.l5_c0 - s.h5_c2
        min5_bull = s.h5_c2 * self.fvg5_min_bp * BP
        if s.l5_c0 > s.h5_c2 and gap5_bull >= min5_bull:
            s.fvg5_zones.append(FVGZone(top=s.l5_c0, bottom=s.h5_c2, direction=1))

        # Медвежий 5m FVG
        gap5_bear = s.l5_c2 - s.h5_c0
        min5_bear = s.h5_c0 * self.fvg5_min_bp * BP
        if s.h5_c0 < s.l5_c2 and gap5_bear >= min5_bear:
            s.fvg5_zones.append(FVGZone(top=s.l5_c2, bottom=s.h5_c0, direction=-1))

    def mitigate_5m_fvgs(self, state: IndicatorState, candle_close: float) -> None:
        state.fvg5_zones = [
            zone
            for zone in state.fvg5_zones
            if not (
                (zone.direction == 1 and candle_close < zone.bottom)
                or (zone.direction == -1 and candle_close > zone.top)
            )
        ]

    def find_nested_signal(
        self,
        state: IndicatorState,
        high_history: Sequence[float],
        low_history: Sequence[float],
        candle: dict,
    ) -> tuple[int | None, float | None]:
        if len(high_history) < 3:
            return None, None

        # 1-Min Bullish FVG
        gap1_bull = candle["low"] - high_history[-3]
        min1_bull = high_history[-3] * self.fvg1_min_bp * BP

        if candle["low"] > high_history[-3] and gap1_bull >= min1_bull:
            top1, bot1 = candle["low"], high_history[-3]
            if self._is_inside_5m_fvg(state, target_dir=1, top1=top1, bot1=bot1):
                return 1, bot1

        # 1-Min Bearish FVG
        gap1_bear = low_history[-3] - candle["high"]
        min1_bear = candle["high"] * self.fvg1_min_bp * BP

        if candle["high"] < low_history[-3] and gap1_bear >= min1_bear:
            top1, bot1 = low_history[-3], candle["high"]
            if self._is_inside_5m_fvg(state, target_dir=-1, top1=top1, bot1=bot1):
                return -1, top1

        return None, None

    def _is_inside_5m_fvg(
        self, state: IndicatorState, target_dir: int, top1: float, bot1: float
    ) -> bool:
        def overlaps(zone: FVGZone) -> bool:
            prox = zone.bottom * (self.proximity_bp * BP)
            return (
                zone.direction == target_dir
                and bot1 >= (zone.bottom - prox)
                and top1 <= (zone.top + prox)
            )

        return any(overlaps(zone) for zone in state.fvg5_zones)
