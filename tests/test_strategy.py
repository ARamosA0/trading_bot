import pytest

from app.models import Candle, Profile
from app.strategy import ONE_HOUR_MS, StrategyState, detect_hvn_touch

FIFTEEN_MINUTES_MS = 15 * 60 * 1000
FIVE_MINUTES_MS = 5 * 60 * 1000
PROFILE = Profile(poc=100.0, vah=105.0, val=95.0, hvns=(100.0,), row_size=0.5)


def hourly(count: int = 8) -> list[Candle]:
    return [
        Candle(index * ONE_HOUR_MS, 100.0, 101.0, 99.0, 100.0 + index, 10.0)
        for index in range(count)
    ]


def test_hvn_touch_is_bullish_when_body_crosses_up():
    candles = [
        Candle(0, 100.5, 101.0, 99.5, 100.0, 10.0),
        Candle(ONE_HOUR_MS, 99.0, 101.0, 98.5, 100.5, 10.0),
    ]

    touch = detect_hvn_touch(candles, PROFILE)

    assert touch is not None
    assert touch[0] == "alcista"
    assert "abrió debajo" in touch[1]
    assert "siguiente movimiento esperado: bajista" in touch[1]


def test_hvn_touch_is_bearish_when_body_crosses_down():
    candles = [
        Candle(0, 99.5, 100.5, 99.0, 100.0, 10.0),
        Candle(ONE_HOUR_MS, 101.0, 101.5, 99.0, 99.5, 10.0),
    ]

    touch = detect_hvn_touch(candles, PROFILE)

    assert touch is not None
    assert touch[0] == "bajista"
    assert "abrió encima" in touch[1]
    assert "siguiente movimiento esperado: alcista" in touch[1]


def test_hvn_touch_accepts_close_at_the_hvn():
    bullish = [
        Candle(0, 100.5, 101.0, 99.5, 100.0, 10.0),
        Candle(ONE_HOUR_MS, 99.0, 100.0, 98.5, 100.0, 10.0),
    ]
    bearish = [
        Candle(0, 99.5, 100.5, 99.0, 100.0, 10.0),
        Candle(ONE_HOUR_MS, 101.0, 101.5, 100.0, 100.0, 10.0),
    ]

    bullish_touch = detect_hvn_touch(bullish, PROFILE)
    bearish_touch = detect_hvn_touch(bearish, PROFILE)

    assert bullish_touch is not None and bullish_touch[0] == "alcista"
    assert bearish_touch is not None and bearish_touch[0] == "bajista"


def after(candle: Candle) -> list[Candle]:
    return [Candle(0, 100.5, 101.0, 99.5, 100.0, 10.0), candle]


def test_bullish_candle_touches_hvn_with_its_high_even_if_it_closes_below():
    # Opens below 100, the upper wick reaches 101 and it closes at 99.5.
    touch = detect_hvn_touch(after(Candle(ONE_HOUR_MS, 99.0, 101.0, 98.5, 99.5, 10.0)), PROFILE)

    assert touch is not None and touch[0] == "alcista"
    assert "su máximo llegó" in touch[1]


def test_bearish_candle_touches_hvn_with_its_low_even_if_it_closes_above():
    # Opens above 100, the lower wick reaches 99.5 and it closes at 100.5.
    touch = detect_hvn_touch(after(Candle(ONE_HOUR_MS, 101.0, 101.5, 99.5, 100.5, 10.0)), PROFILE)

    assert touch is not None and touch[0] == "bajista"
    assert "su mínimo llegó" in touch[1]


def test_wick_that_just_reaches_the_hvn_counts():
    bullish = Candle(ONE_HOUR_MS, 99.0, 100.0, 98.5, 99.5, 10.0)
    bearish = Candle(ONE_HOUR_MS, 101.0, 101.5, 100.0, 100.5, 10.0)

    assert detect_hvn_touch(after(bullish), PROFILE)[0] == "alcista"
    assert detect_hvn_touch(after(bearish), PROFILE)[0] == "bajista"


def test_wick_against_the_candle_colour_does_not_count():
    # Bearish candle opening below the HVN whose upper wick reaches it.
    red_from_below = Candle(ONE_HOUR_MS, 99.0, 101.0, 98.5, 98.8, 10.0)
    # Bullish candle opening above the HVN whose lower wick reaches it.
    green_from_above = Candle(ONE_HOUR_MS, 101.0, 101.8, 99.0, 101.5, 10.0)
    # Doji: neither bullish nor bearish.
    doji = Candle(ONE_HOUR_MS, 99.0, 101.0, 98.5, 99.0, 10.0)

    for candle in (red_from_below, green_from_above, doji):
        assert detect_hvn_touch(after(candle), PROFILE) is None


def test_wick_that_stops_short_of_the_hvn_does_not_count():
    assert detect_hvn_touch(after(Candle(ONE_HOUR_MS, 99.0, 99.9, 98.5, 99.5, 10.0)), PROFILE) is None
    assert detect_hvn_touch(after(Candle(ONE_HOUR_MS, 101.0, 101.5, 100.1, 100.5, 10.0)), PROFILE) is None


def test_strategy_passes_divergence_settings(monkeypatch):
    captured = {}

    def fake_divergence(candles, period=14, *, quality="strict", wait_confirmation=True):
        captured["period"] = period
        captured["quality"] = quality
        captured["wait_confirmation"] = wait_confirmation
        return None

    monkeypatch.setattr("app.strategy.detect_hvn_touch", lambda *args, **kwargs: None)
    monkeypatch.setattr("app.strategy.rsi_divergence", fake_divergence)
    monkeypatch.setattr("app.strategy.ema_cross", lambda *args, **kwargs: None)
    state = StrategyState(
        period=14,
        ema_period=15,
        context_window=16,
        divergence_quality="normal",
        divergence_wait_confirmation=False,
    )

    state.update(hourly(3), PROFILE)

    assert captured == {"period": 14, "quality": "normal", "wait_confirmation": False}


def test_strategy_sends_partial_events_and_one_final_signal(monkeypatch):
    series = hourly(7)
    hvn_bar = series[1].timestamp
    divergence_bar = series[3].timestamp
    cross_bar = series[5].timestamp
    touch_reason = (
        "toque de HVN 100.00: vela alcista que abrió debajo y su máximo llegó a/sobre el HVN "
        "(siguiente movimiento esperado: bajista)"
    )

    def fake_hvn_touch(candles, profile, **kwargs):
        if candles[-1].timestamp == hvn_bar:
            return "alcista", touch_reason
        return None

    def fake_divergence(candles, period=14, **kwargs):
        return "bajista" if candles[-1].timestamp == divergence_bar else None

    def fake_cross(candles, period):
        return ("bajista", 123.45) if candles[-1].timestamp == cross_bar else None

    monkeypatch.setattr("app.strategy.detect_hvn_touch", fake_hvn_touch)
    monkeypatch.setattr("app.strategy.rsi_divergence", fake_divergence)
    monkeypatch.setattr("app.strategy.ema_cross", fake_cross)

    state = StrategyState(period=14, ema_period=15, context_window=16)
    updates = [state.update(series[:end], PROFILE) for end in range(2, len(series) + 1)]
    events = [event for update in updates for event in update.events]
    signals = [update.signal for update in updates if update.signal is not None]

    assert [(event.kind, event.direction) for event in events] == [
        ("hvn_touch", "alcista"),
        ("rsi_divergence", "bajista"),
    ]
    assert len(signals) == 1
    signal = signals[0]
    assert signal.direction == "VENTA"
    assert signal.timeframe == "1h"
    assert signal.divergence == "bajista"
    assert "toque de HVN" in signal.reason
    assert "siguiente movimiento esperado: bajista" in signal.reason
    assert signal.ema == 123.45
    assert signal.timestamp == cross_bar + ONE_HOUR_MS


def test_strategy_bearish_touch_requires_bullish_confirmation(monkeypatch):
    series = hourly(7)
    hvn_bar = series[1].timestamp
    divergence_bar = series[3].timestamp
    cross_bar = series[5].timestamp

    def fake_hvn_touch(candles, profile, **kwargs):
        if candles[-1].timestamp == hvn_bar:
            return (
                "bajista",
                "toque de HVN 100.00: vela bajista que abrió encima y su mínimo llegó a/bajo el HVN "
                "(siguiente movimiento esperado: alcista)",
            )
        return None

    def fake_divergence(candles, period=14, **kwargs):
        return "alcista" if candles[-1].timestamp == divergence_bar else None

    def fake_cross(candles, period):
        return ("alcista", 98.5) if candles[-1].timestamp == cross_bar else None

    monkeypatch.setattr("app.strategy.detect_hvn_touch", fake_hvn_touch)
    monkeypatch.setattr("app.strategy.rsi_divergence", fake_divergence)
    monkeypatch.setattr("app.strategy.ema_cross", fake_cross)

    state = StrategyState(period=14, ema_period=15, context_window=16)
    updates = [state.update(series[:end], PROFILE) for end in range(2, len(series) + 1)]
    signals = [update.signal for update in updates if update.signal is not None]

    assert len(signals) == 1
    assert signals[0].direction == "COMPRA"
    assert signals[0].divergence == "alcista"


def test_strategy_requires_hvn_context(monkeypatch):
    series = hourly(6)
    divergence_bar = series[1].timestamp
    cross_bar = series[3].timestamp

    monkeypatch.setattr("app.strategy.detect_hvn_touch", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        "app.strategy.rsi_divergence",
        lambda candles, period=14, **kwargs: "alcista" if candles[-1].timestamp == divergence_bar else None,
    )
    monkeypatch.setattr(
        "app.strategy.ema_cross",
        lambda candles, period: ("alcista", 123.45) if candles[-1].timestamp == cross_bar else None,
    )

    state = StrategyState(period=14, ema_period=15, context_window=16)
    updates = [state.update(series[:end], PROFILE) for end in range(2, len(series) + 1)]

    assert all(update.signal is None for update in updates)


def test_strategy_requires_ema_cross(monkeypatch):
    series = hourly(6)
    hvn_bar = series[1].timestamp
    divergence_bar = series[2].timestamp

    monkeypatch.setattr(
        "app.strategy.detect_hvn_touch",
        lambda candles, profile, **kwargs: (
            (
                "alcista",
                "toque de HVN 100.00: vela alcista que abrió debajo y su máximo llegó a/sobre el HVN "
                "(siguiente movimiento esperado: bajista)",
            )
            if candles[-1].timestamp == hvn_bar
            else None
        ),
    )
    monkeypatch.setattr(
        "app.strategy.rsi_divergence",
        lambda candles, period=14, **kwargs: "bajista" if candles[-1].timestamp == divergence_bar else None,
    )
    monkeypatch.setattr("app.strategy.ema_cross", lambda *args, **kwargs: None)

    state = StrategyState(period=14, ema_period=15, context_window=16)
    updates = [state.update(series[:end], PROFILE) for end in range(2, len(series) + 1)]

    assert all(update.signal is None for update in updates)


def test_strategy_requires_ema_cross_in_the_opposite_direction(monkeypatch):
    series = hourly(6)
    hvn_bar = series[1].timestamp
    divergence_bar = series[2].timestamp
    cross_bar = series[4].timestamp

    def fake_hvn_touch(candles, profile, **kwargs):
        if candles[-1].timestamp == hvn_bar:
            return (
                "alcista",
                "toque de HVN 100.00: vela alcista que abrió debajo y su máximo llegó a/sobre el HVN "
                "(siguiente movimiento esperado: bajista)",
            )
        return None

    def fake_divergence(candles, period=14, **kwargs):
        return "bajista" if candles[-1].timestamp == divergence_bar else None

    def fake_cross(candles, period):
        return ("alcista", 123.45) if candles[-1].timestamp == cross_bar else None

    monkeypatch.setattr("app.strategy.detect_hvn_touch", fake_hvn_touch)
    monkeypatch.setattr("app.strategy.rsi_divergence", fake_divergence)
    monkeypatch.setattr("app.strategy.ema_cross", fake_cross)

    state = StrategyState(period=14, ema_period=15, context_window=16)
    updates = [state.update(series[:end], PROFILE) for end in range(2, len(series) + 1)]

    assert all(update.signal is None for update in updates)


def test_strategy_requires_divergence_in_the_opposite_direction(monkeypatch):
    series = hourly(6)
    hvn_bar = series[1].timestamp
    divergence_bar = series[2].timestamp
    cross_bar = series[4].timestamp

    def fake_hvn_touch(candles, profile, **kwargs):
        if candles[-1].timestamp == hvn_bar:
            return (
                "alcista",
                "toque de HVN 100.00: vela alcista que abrió debajo y su máximo llegó a/sobre el HVN "
                "(siguiente movimiento esperado: bajista)",
            )
        return None

    def fake_divergence(candles, period=14, **kwargs):
        return "alcista" if candles[-1].timestamp == divergence_bar else None

    def fake_cross(candles, period):
        return ("bajista", 123.45) if candles[-1].timestamp == cross_bar else None

    monkeypatch.setattr("app.strategy.detect_hvn_touch", fake_hvn_touch)
    monkeypatch.setattr("app.strategy.rsi_divergence", fake_divergence)
    monkeypatch.setattr("app.strategy.ema_cross", fake_cross)

    state = StrategyState(period=14, ema_period=15, context_window=16)
    updates = [state.update(series[:end], PROFILE) for end in range(2, len(series) + 1)]

    assert all(update.signal is None for update in updates)


def test_strategy_does_not_pair_divergence_before_hvn_touch(monkeypatch):
    series = hourly(6)
    divergence_bar = series[1].timestamp
    hvn_bar = series[3].timestamp
    cross_bar = series[4].timestamp

    def fake_hvn_touch(candles, profile, **kwargs):
        if candles[-1].timestamp == hvn_bar:
            return (
                "alcista",
                "toque de HVN 100.00: vela alcista que abrió debajo y su máximo llegó a/sobre el HVN "
                "(siguiente movimiento esperado: bajista)",
            )
        return None

    def fake_divergence(candles, period=14, **kwargs):
        return "bajista" if candles[-1].timestamp == divergence_bar else None

    def fake_cross(candles, period):
        return ("bajista", 123.45) if candles[-1].timestamp == cross_bar else None

    monkeypatch.setattr("app.strategy.detect_hvn_touch", fake_hvn_touch)
    monkeypatch.setattr("app.strategy.rsi_divergence", fake_divergence)
    monkeypatch.setattr("app.strategy.ema_cross", fake_cross)

    state = StrategyState(period=14, ema_period=15, context_window=16)
    updates = [state.update(series[:end], PROFILE) for end in range(2, len(series) + 1)]

    assert all(update.signal is None for update in updates)


def test_strategy_expires_context_after_configured_window(monkeypatch):
    series = hourly(7)
    hvn_bar = series[1].timestamp
    divergence_bar = series[4].timestamp
    cross_bar = series[5].timestamp

    def fake_hvn_touch(candles, profile, **kwargs):
        if candles[-1].timestamp == hvn_bar:
            return (
                "alcista",
                "toque de HVN 100.00: vela alcista que abrió debajo y su máximo llegó a/sobre el HVN "
                "(siguiente movimiento esperado: bajista)",
            )
        return None

    def fake_divergence(candles, period=14, **kwargs):
        return "bajista" if candles[-1].timestamp == divergence_bar else None

    def fake_cross(candles, period):
        return ("bajista", 123.45) if candles[-1].timestamp == cross_bar else None

    monkeypatch.setattr("app.strategy.detect_hvn_touch", fake_hvn_touch)
    monkeypatch.setattr("app.strategy.rsi_divergence", fake_divergence)
    monkeypatch.setattr("app.strategy.ema_cross", fake_cross)

    state = StrategyState(period=14, ema_period=15, context_window=2)
    updates = [state.update(series[:end], PROFILE) for end in range(2, len(series) + 1)]

    assert all(update.signal is None for update in updates)


def test_strategy_does_not_reuse_the_same_context(monkeypatch):
    series = hourly(8)
    hvn_bar = series[1].timestamp
    divergence_bar = series[3].timestamp
    first_cross = series[5].timestamp

    def fake_hvn_touch(candles, profile, **kwargs):
        if candles[-1].timestamp == hvn_bar:
            return (
                "alcista",
                "toque de HVN 100.00: vela alcista que abrió debajo y su máximo llegó a/sobre el HVN "
                "(siguiente movimiento esperado: bajista)",
            )
        return None

    def fake_divergence(candles, period=14, **kwargs):
        return "bajista" if candles[-1].timestamp == divergence_bar else None

    def fake_cross(candles, period):
        if candles[-1].timestamp in {first_cross, series[6].timestamp}:
            return "bajista", 123.45
        return None

    monkeypatch.setattr("app.strategy.detect_hvn_touch", fake_hvn_touch)
    monkeypatch.setattr("app.strategy.rsi_divergence", fake_divergence)
    monkeypatch.setattr("app.strategy.ema_cross", fake_cross)

    state = StrategyState(period=14, ema_period=15, context_window=16)
    updates = [state.update(series[:end], PROFILE) for end in range(2, len(series) + 1)]

    assert updates[-3].signal is not None
    assert updates[-3].signal.direction == "VENTA"
    assert updates[-2].signal is None
    assert updates[-1].signal is None


def test_strategy_ignores_repeated_or_older_closed_candles(monkeypatch):
    series = hourly(4)
    calls = {"count": 0}

    def fake_cross(candles, period):
        calls["count"] += 1
        return None

    monkeypatch.setattr("app.strategy.ema_cross", fake_cross)
    state = StrategyState(period=14, ema_period=15, context_window=16)

    state.update(series[:2], PROFILE)
    state.update(series[:2], PROFILE)

    assert calls["count"] == 1


def test_strategy_reset_discards_pending_context(monkeypatch):
    series = hourly(6)

    def fake_hvn_touch(candles, profile, **kwargs):
        return (
            "alcista",
            "toque de HVN 100.00: vela alcista que abrió debajo y su máximo llegó a/sobre el HVN "
            "(siguiente movimiento esperado: bajista)",
        )

    monkeypatch.setattr("app.strategy.detect_hvn_touch", fake_hvn_touch)
    monkeypatch.setattr("app.strategy.rsi_divergence", lambda *args, **kwargs: None)
    monkeypatch.setattr("app.strategy.ema_cross", lambda *args, **kwargs: None)

    state = StrategyState(period=14, ema_period=15, context_window=16)
    state.update(series[:2], PROFILE)
    state.reset()

    assert state._pending_hvn == []
    assert state._pending_divergences == []


def test_hvn_touch_on_fifteen_minute_candles():
    candles = [
        Candle(0, 100.5, 101.0, 99.5, 100.0, 10.0),
        Candle(FIFTEEN_MINUTES_MS, 99.0, 101.0, 98.5, 100.5, 10.0),
    ]

    touch = detect_hvn_touch(candles, PROFILE, interval_ms=FIFTEEN_MINUTES_MS)

    assert touch is not None and touch[0] == "alcista"


@pytest.mark.parametrize(("timeframe", "interval_ms"), [("15m", FIFTEEN_MINUTES_MS), ("5m", FIVE_MINUTES_MS)])
def test_short_timeframe_strategy_works_like_one_hour_on_its_own_candles(monkeypatch, timeframe, interval_ms):
    # Candle 1 crosses the HVN at 100 upwards; the others stay away from it.
    series = [Candle(0, 98.0, 99.0, 97.0, 98.5, 10.0)]
    series.append(Candle(interval_ms, 99.0, 101.0, 98.5, 100.5, 10.0))
    series += [Candle(index * interval_ms, 101.0, 102.0, 100.5, 101.5, 10.0) for index in range(2, 7)]
    divergence_bar = series[3].timestamp
    cross_bar = series[5].timestamp

    def fake_divergence(candles, period=14, **kwargs):
        return "bajista" if candles[-1].timestamp == divergence_bar else None

    def fake_cross(candles, period):
        return ("bajista", 123.45) if candles[-1].timestamp == cross_bar else None

    monkeypatch.setattr("app.strategy.rsi_divergence", fake_divergence)
    monkeypatch.setattr("app.strategy.ema_cross", fake_cross)

    state = StrategyState(period=14, ema_period=15, context_window=16, timeframe=timeframe)
    updates = [state.update(series[:end], PROFILE) for end in range(2, len(series) + 1)]
    events = [event for update in updates for event in update.events]
    signals = [update.signal for update in updates if update.signal is not None]

    assert [(event.kind, event.direction, event.timeframe) for event in events] == [
        ("hvn_touch", "alcista", timeframe),
        ("rsi_divergence", "bajista", timeframe),
    ]
    assert [(signal.direction, signal.timeframe) for signal in signals] == [("VENTA", timeframe)]
    assert signals[0].timestamp == cross_bar + interval_ms
    assert timeframe in signals[0].reason and "1h" not in signals[0].reason
