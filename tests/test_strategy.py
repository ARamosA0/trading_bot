import pytest

from app.models import Candle, Profile
from app.strategy import (
    ONE_HOUR_MS,
    ORDER_EXPIRY_BARS,
    Divergence,
    HvnTouch,
    StrategyState,
    detect_hvn_touch,
    pending_order,
    touch_divergence,
)

FIFTEEN_MINUTES_MS = 15 * 60 * 1000
FIVE_MINUTES_MS = 5 * 60 * 1000
PROFILE = Profile(poc=100.0, vah=105.0, val=95.0, hvns=(100.0,), row_size=0.5)


def pair(previous_close: float, candle: tuple[float, float, float, float]) -> list[Candle]:
    """A previous candle closing at `previous_close` and the candle (open, high, low, close) after it."""
    return [
        Candle(0, previous_close, previous_close + 0.1, previous_close - 0.1, previous_close, 10.0),
        Candle(ONE_HOUR_MS, *candle, 10.0),
    ]


def from_closes(closes: list[float], interval_ms: int = ONE_HOUR_MS) -> list[Candle]:
    """Candles opening at the previous close, with 0.1 wicks."""
    candles = []
    previous = closes[0]
    for index, close in enumerate(closes):
        candles.append(
            Candle(index * interval_ms, previous, max(previous, close) + 0.1, min(previous, close) - 0.1, close, 10.0)
        )
        previous = close
    return candles


# --- touch -------------------------------------------------------------------


@pytest.mark.parametrize(
    "candle",
    [
        (101.0, 101.2, 99.9, 100.8),  # bullish hammer: the colour does not matter
        (101.0, 101.2, 99.5, 99.6),  # bearish candle that breaks through
        (101.0, 101.2, 100.15, 100.9),  # low stops inside the 0.20 % zone, above the HVN
    ],
)
def test_arriving_from_above_is_a_long_touch(candle):
    [touch] = detect_hvn_touch(pair(101.0, candle), PROFILE)

    assert touch == HvnTouch("alcista", 100.0, touch.reason)
    assert "desde arriba" in touch.reason and "soporte" in touch.reason and "COMPRA" in touch.reason


@pytest.mark.parametrize(
    "candle",
    [
        (99.0, 100.1, 98.8, 98.9),  # bearish rejection wick
        (99.0, 100.5, 98.8, 100.4),  # bullish candle that breaks through
        (99.0, 99.85, 98.8, 99.2),  # high stops inside the zone, below the HVN
    ],
)
def test_arriving_from_below_is_a_short_touch(candle):
    [touch] = detect_hvn_touch(pair(99.0, candle), PROFILE)

    assert touch.direction == "bajista" and touch.hvn == 100.0
    assert "desde abajo" in touch.reason and "resistencia" in touch.reason and "VENTA" in touch.reason


def test_candle_that_stays_outside_the_zone_is_not_a_touch():
    assert detect_hvn_touch(pair(101.0, (101.0, 101.2, 100.25, 100.9)), PROFILE) == []
    assert detect_hvn_touch(pair(99.0, (99.0, 99.75, 98.8, 99.2)), PROFILE) == []


def test_previous_close_inside_the_zone_is_not_a_new_touch():
    assert detect_hvn_touch(pair(100.1, (100.1, 100.3, 99.7, 99.8)), PROFILE) == []


def test_zone_width_is_configurable():
    candle = (101.0, 101.2, 100.4, 100.9)  # 0.4 % above the HVN

    assert detect_hvn_touch(pair(101.0, candle), PROFILE) == []
    assert detect_hvn_touch(pair(101.0, candle), PROFILE, zone_pct=0.5)[0].direction == "alcista"


def test_every_touched_hvn_is_reported():
    profile = Profile(100.0, 105.0, 95.0, hvns=(100.0, 99.0))

    touches = detect_hvn_touch(pair(101.0, (101.0, 101.2, 98.5, 98.8)), profile)

    assert [(touch.direction, touch.hvn) for touch in touches] == [("alcista", 100.0), ("alcista", 99.0)]


def test_touch_needs_the_previous_candle_without_a_gap():
    candles = pair(101.0, (101.0, 101.2, 99.9, 100.8))
    candles[0] = Candle(-ONE_HOUR_MS, 101.0, 101.1, 100.9, 101.0, 10.0)

    assert detect_hvn_touch(candles, PROFILE) == []


def test_touch_on_fifteen_minute_candles():
    candles = [
        Candle(0, 101.0, 101.1, 100.9, 101.0, 10.0),
        Candle(FIFTEEN_MINUTES_MS, 101.0, 101.2, 99.9, 100.8, 10.0),
    ]

    assert detect_hvn_touch(candles, PROFILE) == []
    assert detect_hvn_touch(candles, PROFILE, interval_ms=FIFTEEN_MINUTES_MS)[0].direction == "alcista"


# --- divergence --------------------------------------------------------------


def lows(values: list[float]) -> list[Candle]:
    return [Candle(index * ONE_HOUR_MS, value + 1, value + 2, value, value + 1, 10.0) for index, value in enumerate(values)]


def highs(values: list[float]) -> list[Candle]:
    return [Candle(index * ONE_HOUR_MS, value - 1, value, value - 2, value - 1, 10.0) for index, value in enumerate(values)]


# Swing low of 95 at index 3 (three higher lows on each side), then a lower low of 94 at index 10.
SWING_LOWS = [99, 98, 97, 95, 97, 98, 99, 98, 97, 96, 94, 95, 96]


def test_bullish_divergence_compares_the_low_since_the_touch_with_the_previous_swing():
    rsi = [None] * 3 + [20.0] + [30.0] * 6 + [25.0] + [30.0] * 2

    divergence = touch_divergence(lows(SWING_LOWS), rsi, touch_index=8, direction="alcista")

    assert divergence == Divergence(95.0, 94.0, 20.0, 25.0)


def test_bullish_divergence_needs_a_higher_rsi_at_the_lower_low():
    rsi = [None] * 3 + [20.0] + [30.0] * 6 + [20.5] + [30.0] * 2

    assert touch_divergence(lows(SWING_LOWS), rsi, touch_index=8, direction="alcista") is None


def test_only_the_most_recent_swing_is_compared():
    # Swing lows at index 3 (RSI 10, would diverge) and index 10 (RSI 30, doesn't); new low 94 at index 17.
    values = [99, 98, 97, 95, 97, 98, 99, 98, 97, 96, 95.5, 96, 97, 98, 97, 96, 95, 94, 95, 96]
    rsi = [None] * 3 + [10.0] + [30.0] * 13 + [25.0] + [30.0] * 2

    assert touch_divergence(lows(values), rsi, touch_index=15, direction="alcista") is None


def test_bearish_divergence_mirrors_with_highs():
    values = [101, 102, 103, 105, 103, 102, 101, 102, 103, 104, 106, 105, 104]
    rsi = [None] * 3 + [80.0] + [70.0] * 6 + [75.0] + [70.0] * 2

    divergence = touch_divergence(highs(values), rsi, touch_index=8, direction="bajista")

    assert divergence == Divergence(105.0, 106.0, 80.0, 75.0)


# --- pending order -------------------------------------------------------------


def test_long_pending_order_sits_at_the_ema_with_a_one_point_seven_r_target():
    order = pending_order("alcista", 100.0, Divergence(99.0, 98.0, 20.0, 25.0), 1.7)

    assert order.entry == 100.0 and order.stop_loss == 98.0
    assert order.take_profit == pytest.approx(103.4)
    assert order.risk_pct == pytest.approx(2.0)


def test_short_pending_order_mirrors_the_long_one():
    order = pending_order("bajista", 100.0, Divergence(101.0, 102.0, 80.0, 75.0), 1.7)

    assert order.stop_loss == 102.0
    assert order.take_profit == pytest.approx(96.6)


def test_pending_order_is_discarded_when_the_stop_is_too_tight_or_on_the_wrong_side():
    assert pending_order("alcista", 100.0, Divergence(99.0, 99.99, 20.0, 25.0), 1.7) is None
    assert pending_order("alcista", 100.0, Divergence(101.0, 100.5, 20.0, 25.0), 1.7) is None


# --- state machine -------------------------------------------------------------


def flat(count: int = 30, interval_ms: int = ONE_HOUR_MS, price: float = 101.0) -> list[Candle]:
    """Within 2 % of the HVN at 100, so touches stay valid."""
    return [Candle(index * interval_ms, price, price + 0.5, price - 0.5, price, 10.0) for index in range(count)]


class Script:
    """Scripted touches, divergences and EMA crosses, keyed by the candle's open time."""

    def __init__(self, monkeypatch, touches=None, crosses=None, divergence=Divergence(101.0, 99.0, 20.0, 25.0)):
        self.touches = touches or {}
        self.crosses = crosses or {}
        self.divergence = divergence
        self.divergence_calls: list[int] = []
        monkeypatch.setattr("app.strategy.detect_hvn_touch", self.detect_hvn_touch)
        monkeypatch.setattr("app.strategy.ema_cross", self.ema_cross)
        monkeypatch.setattr("app.strategy.touch_divergence", self.touch_divergence)
        monkeypatch.setattr("app.strategy.rsi_divergence", lambda *args, **kwargs: None)

    def detect_hvn_touch(self, candles, profile, **kwargs):
        direction = self.touches.get(candles[-1].timestamp)
        return [HvnTouch(direction, 100.0, f"toque {direction}")] if direction else []

    def ema_cross(self, candles, period, **kwargs):
        direction = self.crosses.get(candles[-1].timestamp)
        return (direction, 102.0) if direction else None

    def touch_divergence(self, candles, rsi_values, touch_index, direction, **kwargs):
        self.divergence_calls.append(touch_index)
        return self.divergence


def run(state: StrategyState, candles: list[Candle], profile: Profile = PROFILE):
    updates = []
    for end in range(2, len(candles) + 1):
        updates.append(state.update(candles[:end], profile))
    return updates


def at(bar: int, interval_ms: int = ONE_HOUR_MS) -> int:
    return bar * interval_ms


def test_touch_then_divergence_then_ema_cross_gives_one_signal_with_its_pending_order(monkeypatch):
    Script(monkeypatch, touches={at(10): "alcista"}, crosses={at(14): "alcista"})
    updates = run(StrategyState(), flat())

    events = [(event.kind, event.direction) for update in updates for event in update.events]
    signals = [update.signal for update in updates if update.signal]
    assert events == [("hvn_touch", "alcista"), ("touch_divergence", "alcista")]
    [signal] = signals
    assert signal.direction == "COMPRA" and signal.timeframe == "1h"
    assert signal.timestamp == at(15)  # close of the crossing candle
    assert signal.hvn == 100.0
    assert (signal.entry, signal.stop_loss) == (102.0, 99.0)
    assert signal.take_profit == pytest.approx(102.0 + 1.7 * 3.0)
    assert signal.risk_reward == 1.7
    assert signal.valid_until == at(15 + ORDER_EXPIRY_BARS)
    assert "toque alcista" in signal.reason and "EMA(15)" in signal.reason


def test_short_setup_gives_a_sell_signal(monkeypatch):
    Script(
        monkeypatch,
        touches={at(10): "bajista"},
        crosses={at(14): "bajista"},
        divergence=Divergence(103.0, 104.0, 80.0, 75.0),
    )

    [signal] = [update.signal for update in run(StrategyState(), flat(price=99.0)) if update.signal]

    assert signal.direction == "VENTA"
    assert signal.stop_loss == 104.0
    assert signal.take_profit == pytest.approx(102.0 - 1.7 * 2.0)


def test_divergence_is_measured_from_the_touch_candle(monkeypatch):
    script = Script(monkeypatch, touches={at(10): "alcista"}, crosses={at(14): "alcista"})

    run(StrategyState(), flat())

    # Every history holds the whole series, so the touch candle's index is its bar.
    assert set(script.divergence_calls) == {10}


def test_cross_against_the_touch_gives_no_signal_and_says_why(monkeypatch):
    Script(monkeypatch, touches={at(10): "alcista"}, crosses={at(14): "bajista"})

    updates = run(StrategyState(), flat())

    assert not any(update.signal for update in updates)
    assert "ningún toque de HVN activo busca VENTA" in updates[13].note


def test_cross_without_divergence_keeps_the_touch_for_a_later_cross(monkeypatch):
    script = Script(monkeypatch, touches={at(10): "alcista"}, crosses={at(12): "alcista", at(16): "alcista"})
    state = StrategyState()
    candles = flat()

    script.divergence = None
    updates = run(state, candles[:13])
    assert "sin divergencia RSI" in updates[-1].note
    script.divergence = Divergence(101.0, 99.0, 20.0, 25.0)
    later = [state.update(candles[:end], PROFILE) for end in range(14, 18)]

    assert [update.signal.timestamp for update in later if update.signal] == [at(17)]


def test_cross_on_the_touch_candle_does_not_count(monkeypatch):
    Script(monkeypatch, touches={at(10): "alcista"}, crosses={at(10): "alcista"})

    assert not any(update.signal for update in run(StrategyState(), flat()))


def test_touch_gives_at_most_one_signal(monkeypatch):
    Script(monkeypatch, touches={at(10): "alcista"}, crosses={at(12): "alcista", at(14): "alcista"})

    signals = [update.signal for update in run(StrategyState(), flat()) if update.signal]

    assert [signal.timestamp for signal in signals] == [at(13)]


@pytest.mark.parametrize(("cross_bar", "fires"), [(13, True), (14, False)])
def test_touch_expires_after_the_configured_candles(monkeypatch, cross_bar, fires):
    Script(monkeypatch, touches={at(10): "alcista"}, crosses={at(cross_bar): "alcista"})

    signals = [update.signal for update in run(StrategyState(touch_expiry=3), flat()) if update.signal]

    assert bool(signals) is fires


def test_close_two_percent_past_the_hvn_cancels_the_touch(monkeypatch):
    Script(monkeypatch, touches={at(10): "alcista"}, crosses={at(14): "alcista"})
    candles = flat()
    candles[12] = Candle(at(12), 101.0, 101.0, 97.0, 97.9, 10.0)  # below 100 - 2 %

    assert not any(update.signal for update in run(StrategyState(), candles))


def test_nearby_touch_in_the_same_direction_is_the_same_touch(monkeypatch):
    Script(monkeypatch, touches={at(10): "alcista", at(11): "alcista", at(12): "bajista"})

    updates = run(StrategyState(), flat())

    touches = [(event.timestamp, event.direction) for update in updates for event in update.events if event.kind == "hvn_touch"]
    assert touches == [(at(11), "alcista"), (at(13), "bajista")]


def test_divergence_after_the_touch_is_announced_once(monkeypatch):
    Script(monkeypatch, touches={at(10): "alcista"})

    updates = run(StrategyState(), flat())

    [announcement] = [event for update in updates for event in update.events if event.kind == "touch_divergence"]
    assert announcement.timestamp == at(12)  # first candle after the touch
    assert "Falta: cierre de vela 1h por ENCIMA de la EMA(15)" in announcement.reason


def test_tradingview_divergence_is_only_informative(monkeypatch):
    captured = {}

    def fake_divergence(candles, period=14, *, quality="strict", wait_confirmation=True, **kwargs):
        captured.update(period=period, quality=quality, wait_confirmation=wait_confirmation)
        return "alcista"

    Script(monkeypatch, crosses={at(14): "alcista"})
    monkeypatch.setattr("app.strategy.rsi_divergence", fake_divergence)
    state = StrategyState(period=10, divergence_quality="normal", divergence_wait_confirmation=False)

    updates = run(state, flat())

    assert captured == {"period": 10, "quality": "normal", "wait_confirmation": False}
    assert any(event.kind == "rsi_divergence" for update in updates for event in update.events)
    assert not any(update.signal for update in updates)


def test_gap_discards_active_touches(monkeypatch):
    Script(monkeypatch, touches={at(10): "alcista"}, crosses={at(15): "alcista"})
    candles = flat()
    del candles[12]
    state = StrategyState()

    updates = run(state, candles)

    assert not any(update.signal for update in updates)


def test_reset_discards_active_touches(monkeypatch):
    Script(monkeypatch, touches={at(10): "alcista"}, crosses={at(14): "alcista"})
    state = StrategyState()
    candles = flat()
    run(state, candles[:12])

    state.reset()

    assert state.active_touches == ()
    assert not any(state.update(candles[:end], PROFILE).signal for end in range(13, 16))


def test_repeated_or_older_candles_are_ignored(monkeypatch):
    Script(monkeypatch, touches={at(10): "alcista"})
    state = StrategyState()
    candles = flat()
    run(state, candles[:12])

    assert state.update(candles[:12], PROFILE).events == ()
    assert state.update(candles[:11], PROFILE).events == ()


@pytest.mark.parametrize(("timeframe", "interval_ms"), [("15m", FIFTEEN_MINUTES_MS), ("5m", FIVE_MINUTES_MS)])
def test_short_timeframes_work_on_their_own_candles(monkeypatch, timeframe, interval_ms):
    Script(monkeypatch, touches={at(10, interval_ms): "alcista"}, crosses={at(14, interval_ms): "alcista"})

    [signal] = [update.signal for update in run(StrategyState(timeframe=timeframe), flat(interval_ms=interval_ms)) if update.signal]

    assert signal.timeframe == timeframe
    assert signal.timestamp == at(15, interval_ms)
    assert signal.valid_until == at(15 + ORDER_EXPIRY_BARS, interval_ms)


# --- end to end with the real indicators -------------------------------------


def bullish_setup_closes() -> list[float]:
    closes = [115 - 0.3 * index for index in range(30)]  # slow decline
    closes += [105, 103.5, 102, 101.2]  # sharp drop: first swing low (RSI ~10)
    closes += [102, 103, 104, 104.5]  # bounce
    closes += [104, 103.4, 102.8, 102.2, 101.6, 101.0, 100.6, 100.3, 100.1]  # slow drift into the HVN zone
    closes += [100.4, 101.0, 101.6, 102.3, 103.0, 103.8]  # rally across the EMA
    return closes


def test_real_indicators_give_a_buy_signal_after_a_support_touch():
    candles = from_closes(bullish_setup_closes())

    updates = run(StrategyState(), candles)

    events = [(event.timestamp // ONE_HOUR_MS - 1, event.kind) for update in updates for event in update.events]
    assert (45, "hvn_touch") in events  # first candle whose low reaches 100.2
    assert (46, "touch_divergence") in events  # new low 100.0 with RSI above the swing low of 101.1
    [signal] = [update.signal for update in updates if update.signal]
    assert signal.timestamp // ONE_HOUR_MS - 1 == 50  # first close above the EMA
    assert signal.direction == "COMPRA"
    assert signal.stop_loss == pytest.approx(100.0)
    assert signal.entry < signal.price  # buy limit below the close, at the EMA
    assert signal.take_profit == pytest.approx(signal.entry + 1.7 * (signal.entry - 100.0))
