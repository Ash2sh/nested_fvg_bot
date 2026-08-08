import pytest

from core.detector import FVGDetector
from core.state import FVGZone, IndicatorState


# --- Фикстуры ---
@pytest.fixture
def detector():
    """Создает детектор с фиксированными коэффициентами для предсказуемых расчетов."""
    # При BP = 0.0001 (1 bps) порог в 10 BP означает 10 * 0.0001 = 0.001 (0.1%)
    return FVGDetector(fvg5_min_bp=10.0, fvg1_min_bp=5.0, proximity_bp=2.0)


# --- Тесты для detect_5m_fvg ---
class TestDetect5mFVG:
    def test_missing_data_does_nothing(self, detector: FVGDetector):
        state = IndicatorState(h5_c0=100.0, l5_c0=90.0, h5_c2=None, l5_c2=95.0)
        detector.detect_5m_fvg(state)
        assert len(state.fvg5_zones) == 0

    def test_detect_bullish_fvg_success(self, detector: FVGDetector):
        # h5_c2 = 100.0. Порог: 100.0 * 10 * 0.0001 = 0.1
        # gap = l5_c0 - h5_c2 = 101.0 - 100.0 = 1.0 >= 0.1 -> FVG должен сформироваться
        state = IndicatorState(h5_c0=102.0, l5_c0=101.0, h5_c2=100.0, l5_c2=99.0)
        detector.detect_5m_fvg(state)

        assert len(state.fvg5_zones) == 1
        zone = state.fvg5_zones[0]
        assert zone.top == 101.0
        assert zone.bottom == 100.0
        assert zone.direction == 1

    def test_detect_bullish_fvg_too_small(self, detector: FVGDetector):
        # h5_c2 = 100.0. Порог = 0.1. Gap = 100.05 - 100.0 = 0.05 (< 0.1)
        state = IndicatorState(h5_c0=102.0, l5_c0=100.05, h5_c2=100.0, l5_c2=99.0)
        detector.detect_5m_fvg(state)
        assert len(state.fvg5_zones) == 0

    def test_detect_bearish_fvg_success(self, detector: FVGDetector):
        # h5_c0 = 99.0. Порог: 99.0 * 10 * 0.0001 = 0.099
        # gap = l5_c2 - h5_c0 = 100.0 - 99.0 = 1.0 >= 0.099
        state = IndicatorState(h5_c0=99.0, l5_c0=98.0, h5_c2=101.0, l5_c2=100.0)
        detector.detect_5m_fvg(state)

        assert len(state.fvg5_zones) == 1
        zone = state.fvg5_zones[0]
        assert zone.top == 100.0
        assert zone.bottom == 99.0
        assert zone.direction == -1


# --- Тесты для mitigate_5m_fvgs ---
class TestMitigate5mFVGs:
    def test_mitigate_bullish_fvg(self, detector):
        # Бычья зона инвалидируется, если цена закрытия уходит НИЖЕ дна зоны (bottom)
        zone1 = FVGZone(
            top=105.0, bottom=100.0, direction=1
        )  # 99.0 < 100.0 -> закроется
        zone2 = FVGZone(top=98.0, bottom=95.0, direction=1)  # 99.0 > 95.0  -> останется
        state = IndicatorState(fvg5_zones=[zone1, zone2])

        # Закрытие 99.0 пробивает zone1 (99.0 < 100.0), но zone2 (bottom=95.0) выдерживает
        detector.mitigate_5m_fvgs(state, candle_close=99.0)

        assert len(state.fvg5_zones) == 1
        assert state.fvg5_zones[0] == zone2

    def test_mitigate_bearish_fvg(self, detector: FVGDetector):
        # Медвежья зона инвалидируется, если цена закрытия уходит ВЫШЕ вершины зоны (top)
        zone1 = FVGZone(top=100.0, bottom=95.0, direction=-1)
        state = IndicatorState(fvg5_zones=[zone1])

        # Закрытие 101.0 пробивает зону вверх (101.0 > 100.0)
        detector.mitigate_5m_fvgs(state, candle_close=101.0)

        assert len(state.fvg5_zones) == 0


# --- Тесты для find_nested_signal ---
class TestFindNestedSignal:
    def test_insufficient_history(self, detector: FVGDetector):
        state = IndicatorState()
        direction, level = detector.find_nested_signal(
            state,
            high_history=[100.0, 101.0],
            low_history=[99.0, 100.0],
            candle={"high": 102.0, "low": 101.0},
        )
        assert direction is None
        assert level is None

    def test_nested_bullish_signal_inside_5m_fvg(self, detector: FVGDetector):
        # Создаем 5m бычью зону [100.0, 105.0]
        state = IndicatorState(
            fvg5_zones=[FVGZone(top=105.0, bottom=100.0, direction=1)]
        )

        # high_history[-3] = 100.5 (bot1)
        # candle['low'] = 102.0 (top1) -> Gap = 1.5, внутри 5m зоны
        high_history = [100.5, 101.0, 101.5]
        low_history = [99.5, 100.0, 100.5]
        candle = {"high": 103.0, "low": 102.0}

        direction, level = detector.find_nested_signal(
            state, high_history, low_history, candle
        )

        assert direction == 1
        assert level == 100.5

    def test_nested_bullish_signal_outside_5m_fvg(self, detector: FVGDetector):
        # Зона [100.0, 105.0], но 1m FVG находится вне её пределов [110.0, 112.0]
        state = IndicatorState(
            fvg5_zones=[FVGZone(top=105.0, bottom=100.0, direction=1)]
        )

        high_history = [110.0, 111.0, 111.5]
        low_history = [109.0, 110.0, 110.5]
        candle = {"high": 113.0, "low": 112.0}

        direction, level = detector.find_nested_signal(
            state, high_history, low_history, candle
        )

        assert direction is None
        assert level is None

    def test_nested_bearish_signal_inside_5m_fvg(self, detector: FVGDetector):
        # Создаем 5m медвежью зону [100.0, 105.0] (direction=-1)
        state = IndicatorState(
            fvg5_zones=[FVGZone(top=105.0, bottom=100.0, direction=-1)]
        )

        # low_history[-3] = 104.0 (top1)
        # candle['high'] = 102.0 (bot1)
        high_history = [105.0, 104.0, 103.0]
        low_history = [104.0, 103.0, 102.0]
        candle = {"high": 102.0, "low": 100.0}

        direction, level = detector.find_nested_signal(
            state, high_history, low_history, candle
        )

        assert direction == -1
        assert level == 104.0
