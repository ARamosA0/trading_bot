import pytest

from app.indicators import atr_series, rsi, rsi_divergence, rsi_series, volume_profile
from app.models import Candle
from app.profile import ProfileState

FOUR_HOURS_MS = 4 * 60 * 60 * 1000
ONE_HOUR_MS = 60 * 60 * 1000


def candles(count: int = 40) -> list[Candle]:
    return [
        Candle(index * FOUR_HOURS_MS, 100 + index, 101 + index, 99 + index, 100 + index, 10)
        for index in range(count)
    ]


# RSI pivots at bars 10 and 25. The second low is below the first one in
# price, but its RSI is higher: a regular bullish divergence.
BULL_RSI = [
    50.0, 50.0, 50.0, 50.0, 50.0,
    40.0, 41.0, 42.0, 43.0, 44.0,
    30.0, 44.0, 45.0, 46.0, 45.0,
    44.0, 43.0, 42.0, 44.0, 45.0,
    44.0, 46.0, 45.0, 44.0, 43.0,
    38.0, 44.0, 45.0, 46.0, 47.0,
]

# Bearish mirror: higher price high, lower RSI high.
BEAR_RSI = [
    50.0, 50.0, 50.0, 50.0, 50.0,
    60.0, 61.0, 62.0, 63.0, 64.0,
    70.0, 56.0, 55.0, 54.0, 55.0,
    56.0, 57.0, 58.0, 56.0, 55.0,
    56.0, 54.0, 55.0, 56.0, 55.0,
    62.0, 56.0, 55.0, 54.0, 53.0,
]


def bullish_candles() -> list[Candle]:
    highs = [102.0] * len(BULL_RSI)
    lows = [101.0] * len(BULL_RSI)
    closes = [101.5] * len(BULL_RSI)

    highs[10] = 101.5
    lows[10] = 100.0
    closes[10] = 100.5

    # The second pivot makes a lower low around bar 25, while the trigger is
    # the highest high since that pivot (96.0) at the confirmation bar.
    for index in range(23, 29):
        highs[index] = 96.0
        lows[index] = 95.5
        closes[index] = 95.8
    lows[25] = 95.0
    closes[25] = 95.5

    # Close above the trigger on the next closed candle.
    highs[29] = 98.0
    lows[29] = 96.5
    closes[29] = 97.0

    return [
        Candle(index * ONE_HOUR_MS, closes[index], highs[index], lows[index], closes[index], 1.0)
        for index in range(len(BULL_RSI))
    ]


def bearish_candles() -> list[Candle]:
    highs = [99.0] * len(BEAR_RSI)
    lows = [95.0] * len(BEAR_RSI)
    closes = [97.0] * len(BEAR_RSI)

    highs[10] = 100.0

    # The second pivot makes a higher high around bar 25, while the trigger is
    # the lowest low since that pivot (94.0).
    for index in range(23, 29):
        highs[index] = 104.0
        lows[index] = 94.0
    highs[25] = 105.0

    # Close below the trigger on the next closed candle.
    highs[29] = 94.0
    lows[29] = 92.0
    closes[29] = 93.0

    return [
        Candle(index * ONE_HOUR_MS, closes[index], highs[index], lows[index], closes[index], 1.0)
        for index in range(len(BEAR_RSI))
    ]


def patch_series(monkeypatch, rsi_values, atr_values=None) -> None:
    monkeypatch.setattr(
        "app.indicators.divergence.rsi_series",
        lambda closes, period: list(rsi_values[: len(closes)]),
    )
    if atr_values is None:
        atr_values = [1.0] * len(rsi_values)
    monkeypatch.setattr(
        "app.indicators.divergence.atr_series",
        lambda candles, period: list(atr_values[: len(candles)]),
    )


def test_rsi_uses_wilder_smoothing_and_warmup():
    assert rsi([10.0, 11.0], 2) is None
    assert rsi([10.0, 11.0, 10.0], 2) == 50.0
    assert rsi([10.0, 11.0, 10.0, 11.0], 2) == 75.0
    assert rsi_series([10.0, 11.0, 10.0, 11.0], 2) == [None, None, 50.0, 75.0]


def test_rsi_is_high_for_continuous_rise():
    assert rsi([float(index) for index in range(40)], 14) == 100.0


def test_rsi_is_zero_for_continuous_fall():
    assert rsi([float(40 - index) for index in range(40)], 14) == 0.0


def test_rsi_is_none_for_flat_series():
    assert rsi([100.0] * 20, 14) is None
    assert rsi_series([100.0] * 20, 14)[-1] is None


def test_atr_series_uses_true_range_and_wilder_warmup():
    series = [Candle(index * ONE_HOUR_MS, 100.0, 102.0, 98.0, 100.0, 1.0) for index in range(20)]
    values = atr_series(series, 14)

    assert values[:13] == [None] * 13
    assert values[13] == 4.0
    assert values[19] == 4.0


def test_rsi_divergence_detects_confirmed_bullish_setup(monkeypatch):
    patch_series(monkeypatch, BULL_RSI)
    series = bullish_candles()

    assert rsi_divergence(series[:-1]) is None
    assert rsi_divergence(series) == "alcista"


def test_rsi_divergence_detects_confirmed_bearish_setup(monkeypatch):
    patch_series(monkeypatch, BEAR_RSI)
    series = bearish_candles()

    assert rsi_divergence(series[:-1]) is None
    assert rsi_divergence(series) == "bajista"


def test_rsi_divergence_waits_for_price_confirmation(monkeypatch):
    patch_series(monkeypatch, BULL_RSI)
    series = bullish_candles()
    series[-1] = Candle(series[-1].timestamp, 96.0, 96.2, 95.8, 96.0, 1.0)

    assert rsi_divergence(series) is None


def test_rsi_divergence_cancels_when_price_closes_below_second_pivot(monkeypatch):
    patch_series(monkeypatch, BULL_RSI)
    series = bullish_candles()
    series[-1] = Candle(series[-1].timestamp, 94.0, 94.5, 93.5, 94.0, 1.0)

    assert rsi_divergence(series) is None


def test_rsi_divergence_requires_minimum_atr_distance(monkeypatch):
    patch_series(monkeypatch, BULL_RSI)
    series = bullish_candles()
    for index in range(23, 29):
        series[index] = Candle(series[index].timestamp, 100.0, 100.0, 99.9, 99.9, 1.0)
    series[25] = Candle(series[25].timestamp, 99.8, 100.0, 99.7, 99.8, 1.0)
    series[29] = Candle(series[29].timestamp, 101.0, 102.0, 100.5, 101.0, 1.0)

    assert rsi_divergence(series) is None


def test_rsi_divergence_requires_stretched_rsi(monkeypatch):
    values = list(BULL_RSI)
    values[10] = 36.0
    values[20:29] = [50.0] * 9
    values[25] = 42.0
    patch_series(monkeypatch, values)

    assert rsi_divergence(bullish_candles()) is None


def test_rsi_divergence_rejects_rsi_line_violation(monkeypatch):
    values = list(BULL_RSI)
    values[18] = 31.0
    patch_series(monkeypatch, values)
    series = bullish_candles()
    series[18] = Candle(series[18].timestamp, 95.0, 96.0, 90.0, 95.0, 1.0)

    assert rsi_divergence(series) is None


def test_rsi_divergence_normal_quality_accepts_smaller_three_point_gap(monkeypatch):
    values = list(BULL_RSI)
    values[10] = 39.0
    values[20:29] = [50.0] * 9
    values[25] = 43.0
    patch_series(monkeypatch, values)
    series = bullish_candles()

    assert rsi_divergence(series, quality="strict") is None
    assert rsi_divergence(series, quality="normal") == "alcista"


def test_rsi_divergence_only_confirms_pivots_after_right_bars(monkeypatch):
    patch_series(monkeypatch, BULL_RSI)
    series = bullish_candles()

    assert rsi_divergence(series[:28], wait_confirmation=False) is None
    assert rsi_divergence(series[:29], wait_confirmation=False) == "alcista"


def test_rsi_divergence_rejects_unknown_quality():
    with pytest.raises(ValueError):
        rsi_divergence([], quality="loose")


def test_volume_profile_has_ordered_value_area():
    candle_data = candles()
    profile = volume_profile(candle_data, rows=10, value_area_percent=70, hvn_count=5)
    assert profile is not None
    assert profile.val <= profile.poc <= profile.vah
    assert 1 <= len(profile.hvns) <= 5


def profile_from_rows(volumes: list[float], hvn_count: int = 10):
    """A 0-10 range split into 10 rows of size 1, with each volume placed in its own row."""
    candle_data = [Candle(0, 5.0, 10.0, 0.0, 5.0, 0.0)] + [
        Candle(row + 1, row + 0.2, row + 0.5, row + 0.0, row + 0.3, volume)
        for row, volume in enumerate(volumes)
        if volume
    ]
    return volume_profile(candle_data, rows=10, value_area_percent=70, hvn_count=hvn_count)


def test_hvns_are_volume_peaks_above_the_peak_average():
    # Peaks at rows 1 and 4 (9 each) and row 7 (2); the average peak is 6.67.
    profile = profile_from_rows([0, 9, 8, 0, 9, 8, 0, 2, 0, 0])

    # Neither the shoulders (rows 2 and 5) nor the small peak (row 7) count.
    assert sorted(profile.hvns) == pytest.approx([1.5, 4.5])


def test_hvns_keep_only_the_largest_peaks():
    # Peaks 10, 9, 8 and 2 (average 7.25); row 2 is a shoulder of the first one.
    profile = profile_from_rows([0, 10, 9.5, 0, 9, 0, 8, 0, 2, 0], hvn_count=2)

    assert profile.hvns == pytest.approx((1.5, 4.5))


def test_flat_hvn_top_counts_once_at_its_centre():
    profile = profile_from_rows([0, 5, 5, 5, 0, 2, 0, 0, 0, 0])

    assert profile.hvns == pytest.approx((2.5,))


def test_profile_without_volume_uses_the_poc_as_hvn():
    profile = volume_profile([Candle(0, 5.0, 10.0, 0.0, 5.0, 0.0)], rows=10, hvn_count=5)

    assert profile.hvns == (profile.poc,)


def test_volume_profile_spreads_candle_volume_over_its_range():
    full_range = [Candle(0, 5.0, 10.0, 0.0, 5.0, 100.0)]
    profile = volume_profile(full_range, rows=10, value_area_percent=70, hvn_count=1)

    assert profile is not None
    # Every row receives 10, so the value area needs 7 contiguous rows from the POC.
    assert profile.val == pytest.approx(0.0)
    assert profile.vah == pytest.approx(7.0)


def test_volume_profile_value_area_grows_contiguously_from_poc():
    candle_data = [
        Candle(0, 5.0, 10.0, 0.0, 5.0, 0.0),  # fixes the 0-10 range without volume
        Candle(1, 0.2, 0.5, 0.0, 0.3, 30.0),   # row 0
        Candle(2, 5.2, 5.5, 5.0, 5.3, 100.0),  # row 5, the POC
        Candle(3, 9.2, 9.5, 9.0, 9.3, 30.0),   # row 9
    ]
    profile = volume_profile(candle_data, rows=10, value_area_percent=70, hvn_count=1)

    assert profile is not None
    # 70% of 160 is 112: from the POC the area must include rows 6-9, not row 0.
    assert profile.val == pytest.approx(5.0)
    assert profile.vah == pytest.approx(10.0)


def test_profile_description_reports_four_hour_candles():
    state = ProfileState(rows=10, value_area=70, hvn_count=5, refresh_hours=4)
    state.replace(0, candles(2))

    assert "velas 4h: 2" in state.description("UTC")
    assert "HVN: hasta 5" in state.description("UTC")
