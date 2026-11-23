from dataclasses import dataclass

from ..models import Candle
from .atr import atr_series
from .rsi import rsi_series

PIVOTS_KEPT = 5


@dataclass(frozen=True)
class _QualitySettings:
    bull_zone: float
    bear_zone: float
    min_points: float
    min_atr: float
    cooldown_bars: int


# Defaults taken from the "Strict" and "Normal" presets of the TradingView
# RSI divergence indicator in docs/RSI_Indicator_code_from_tv.txt.
_QUALITY = {
    "strict": _QualitySettings(35.0, 65.0, 5.0, 0.5, 15),
    "normal": _QualitySettings(40.0, 60.0, 3.0, 0.25, 10),
}


@dataclass(frozen=True)
class _Pivot:
    rsi_bar: int
    rsi_value: float
    price_bar: int
    price_value: float
    atr_value: float | None


@dataclass(frozen=True)
class _Setup:
    first: _Pivot
    second: _Pivot
    level: float
    armed_bar: int


def _is_pivot(
    values: list[float | None],
    index: int,
    left_bars: int,
    right_bars: int,
    *,
    low: bool,
) -> bool:
    """Strict local extreme, equivalent to ta.pivotlow/ta.pivothigh."""
    if index - left_bars < 0 or index + right_bars >= len(values):
        return False
    center = values[index]
    if center is None:
        return False
    for offset in range(1, left_bars + 1):
        neighbor = values[index - offset]
        if neighbor is None:
            return False
        if (low and neighbor <= center) or (not low and neighbor >= center):
            return False
    for offset in range(1, right_bars + 1):
        neighbor = values[index + offset]
        if neighbor is None:
            return False
        if (low and neighbor <= center) or (not low and neighbor >= center):
            return False
    return True


def _price_extreme(
    candles: list[Candle],
    confirmation_index: int,
    right_bars: int,
    tolerance: int,
    *,
    low: bool,
) -> tuple[int, float]:
    """Search the price extreme around the RSI pivot, as priceExtreme() does."""
    tolerance = min(tolerance, right_bars)
    best_index = confirmation_index - right_bars
    best_value = candles[best_index].low if low else candles[best_index].high

    for offset in range(right_bars - tolerance, right_bars + tolerance + 1):
        index = confirmation_index - offset
        if index < 0 or index >= len(candles):
            continue
        value = candles[index].low if low else candles[index].high
        if (low and value < best_value) or (not low and value > best_value):
            best_index = index
            best_value = value
    return best_index, best_value


def _rsi_line_clear(
    first: _Pivot,
    second: _Pivot,
    rsi_values: list[float | None],
    *,
    low: bool,
) -> bool:
    span = second.rsi_bar - first.rsi_bar
    if span <= 1:
        return True
    slope = (second.rsi_value - first.rsi_value) / span
    for step in range(1, span):
        value = rsi_values[first.rsi_bar + step]
        if value is None:
            continue
        line_value = first.rsi_value + slope * step
        if (low and value < line_value) or (not low and value > line_value):
            return False
    return True


def _evaluate_divergence(
    first: _Pivot,
    second: _Pivot,
    candles: list[Candle],
    rsi_values: list[float | None],
    bar_index: int,
    *,
    low: bool,
    bull_zone: float,
    bear_zone: float,
    min_points: float,
    min_atr: float,
) -> _Setup | None:
    if low:
        shape_ok = second.price_value < first.price_value and second.rsi_value > first.rsi_value
        zone_ok = min(first.rsi_value, second.rsi_value) <= bull_zone
    else:
        shape_ok = second.price_value > first.price_value and second.rsi_value < first.rsi_value
        zone_ok = max(first.rsi_value, second.rsi_value) >= bear_zone
    if not shape_ok or not zone_ok:
        return None
    if abs(second.rsi_value - first.rsi_value) < min_points:
        return None
    if first.price_value == 0 or first.rsi_value == 0:
        return None
    if second.atr_value is None:
        return None
    if abs(second.price_value - first.price_value) < min_atr * second.atr_value:
        return None
    if not _rsi_line_clear(first, second, rsi_values, low=low):
        return None

    # Pine's highSince/lowSince are the extreme made since the second pivot,
    # including the confirmation bar. That close must break this level.
    window = candles[second.rsi_bar : bar_index + 1]
    if not window:
        return None
    level = max(candle.high for candle in window) if low else min(candle.low for candle in window)
    return _Setup(first, second, level, bar_index)


def _scan_divergence(
    pivots: list[_Pivot],
    second: _Pivot,
    candles: list[Candle],
    rsi_values: list[float | None],
    bar_index: int,
    *,
    low: bool,
    min_bars: int,
    max_bars: int,
    bull_zone: float,
    bear_zone: float,
    min_points: float,
    min_atr: float,
) -> _Setup | None:
    for first in reversed(pivots):
        distance = second.rsi_bar - first.rsi_bar
        if distance > max_bars:
            break
        if distance < min_bars:
            continue
        setup = _evaluate_divergence(
            first,
            second,
            candles,
            rsi_values,
            bar_index,
            low=low,
            bull_zone=bull_zone,
            bear_zone=bear_zone,
            min_points=min_points,
            min_atr=min_atr,
        )
        if setup is not None:
            return setup
    return None


def rsi_divergence(
    candles: list[Candle],
    period: int = 14,
    *,
    quality: str = "strict",
    left_bars: int = 5,
    right_bars: int = 3,
    min_bars: int = 5,
    max_bars: int = 60,
    pivot_tolerance: int = 2,
    atr_period: int = 14,
    wait_confirmation: bool = True,
    confirm_bars: int = 10,
    cooldown_bars: int | None = None,
) -> str | None:
    """Replay the TradingView RSI divergence engine on closed candles.

    Returns ``"alcista"`` or ``"bajista"`` only when a signal fires on the last
    candle. With ``wait_confirmation`` (the indicator default), the second
    pivot only arms the setup; a later close must break the high/low made
    since that pivot within ``confirm_bars``. Without it, the signal fires when
    the second pivot is confirmed.
    """
    settings = _QUALITY.get(quality.strip().lower())
    if settings is None:
        raise ValueError("quality debe ser 'strict' o 'normal'")
    if left_bars < 1 or right_bars < 1 or min_bars < 0 or max_bars < min_bars:
        raise ValueError("parámetros de pivotes inválidos")
    cooldown = settings.cooldown_bars if cooldown_bars is None else cooldown_bars
    if confirm_bars < 0 or cooldown < 0:
        raise ValueError("confirm_bars y cooldown_bars deben ser >= 0")
    if len(candles) <= period or len(candles) < left_bars + right_bars + 1:
        return None

    rsi_values = rsi_series([candle.close for candle in candles], period)
    atr_values = atr_series(candles, atr_period)

    low_pivots: list[_Pivot] = []
    high_pivots: list[_Pivot] = []
    armed_bull: _Setup | None = None
    armed_bear: _Setup | None = None
    last_bull_bar: int | None = None
    last_bear_bar: int | None = None
    signal: str | None = None

    for index, candle in enumerate(candles):
        fired_bull: _Setup | None = None
        fired_bear: _Setup | None = None

        # Check armed setups before looking for new pivots, like the indicator.
        if armed_bull is not None:
            if candle.close < armed_bull.second.price_value or index - armed_bull.armed_bar > confirm_bars:
                armed_bull = None
            elif candle.close > armed_bull.level:
                fired_bull = armed_bull
                armed_bull = None
        if armed_bear is not None:
            if candle.close > armed_bear.second.price_value or index - armed_bear.armed_bar > confirm_bars:
                armed_bear = None
            elif candle.close < armed_bear.level:
                fired_bear = armed_bear
                armed_bear = None

        pivot_index = index - right_bars
        if index >= left_bars + right_bars:
            pivot_rsi = rsi_values[pivot_index]
            if pivot_rsi is not None and _is_pivot(
                rsi_values, pivot_index, left_bars, right_bars, low=True
            ):
                price_bar, price_value = _price_extreme(
                    candles, index, right_bars, pivot_tolerance, low=True
                )
                pivot = _Pivot(
                    pivot_index,
                    pivot_rsi,
                    price_bar,
                    price_value,
                    atr_values[price_bar],
                )
                setup = _scan_divergence(
                    low_pivots,
                    pivot,
                    candles,
                    rsi_values,
                    index,
                    low=True,
                    min_bars=min_bars,
                    max_bars=max_bars,
                    bull_zone=settings.bull_zone,
                    bear_zone=settings.bear_zone,
                    min_points=settings.min_points,
                    min_atr=settings.min_atr,
                )
                if setup is not None:
                    if wait_confirmation:
                        armed_bull = setup
                    else:
                        fired_bull = setup
                low_pivots.append(pivot)
                if len(low_pivots) > PIVOTS_KEPT:
                    low_pivots.pop(0)

            if pivot_rsi is not None and _is_pivot(
                rsi_values, pivot_index, left_bars, right_bars, low=False
            ):
                price_bar, price_value = _price_extreme(
                    candles, index, right_bars, pivot_tolerance, low=False
                )
                pivot = _Pivot(
                    pivot_index,
                    pivot_rsi,
                    price_bar,
                    price_value,
                    atr_values[price_bar],
                )
                setup = _scan_divergence(
                    high_pivots,
                    pivot,
                    candles,
                    rsi_values,
                    index,
                    low=False,
                    min_bars=min_bars,
                    max_bars=max_bars,
                    bull_zone=settings.bull_zone,
                    bear_zone=settings.bear_zone,
                    min_points=settings.min_points,
                    min_atr=settings.min_atr,
                )
                if setup is not None:
                    if wait_confirmation:
                        armed_bear = setup
                    else:
                        fired_bear = setup
                high_pivots.append(pivot)
                if len(high_pivots) > PIVOTS_KEPT:
                    high_pivots.pop(0)

        bull_signal = fired_bull is not None and (
            last_bull_bar is None or index - last_bull_bar >= cooldown
        )
        if bull_signal:
            last_bull_bar = index
        bear_signal = fired_bear is not None and (
            last_bear_bar is None or index - last_bear_bar >= cooldown
        )
        if bear_signal:
            last_bear_bar = index

        if index == len(candles) - 1:
            # Opposite signals on the same closed candle are contradictory;
            # stay silent instead of guessing which one to publish.
            if bull_signal and not bear_signal:
                signal = "alcista"
            elif bear_signal and not bull_signal:
                signal = "bajista"

    return signal
