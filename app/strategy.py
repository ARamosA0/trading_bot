"""HVN touch -> RSI divergence -> EMA cross, as in the estrategia-hvn-rsi-ema skill.

1. A closed candle reaches the zone of an HVN (HVN +/- zone %) coming from a
   candle that closed outside it. From above the HVN is support (long setup);
   from below it is resistance (short setup).
2. On a later close that crosses the EMA in the setup's direction there must be
   an RSI divergence between the extreme made since the touch and the previous
   swing.
3. The signal suggests a pending limit order at the EMA, with the stop at the
   divergence's extreme and the target at `risk_reward` times the risk.
"""

from dataclasses import dataclass

from .indicators import ema, rsi_divergence, rsi_series
from .models import Candle, MarketEvent, Profile, Signal
from .timeframes import INTERVALS_MS

ONE_HOUR_MS = INTERVALS_MS["1h"]

# Fixed rules, with the defaults of the skill's Params.
BREAK_PCT = 2.0  # a close this far past the HVN, against the setup, cancels the touch
DUPLICATE_HVN_PCT = 0.75  # a new touch this close to an active one in the same direction is the same touch
PIVOT_BARS = 3  # closed bars on each side that confirm the divergence's previous swing
DIVERGENCE_MIN_GAP = 4  # minimum bars between the previous swing and the new extreme
DIVERGENCE_LOOKBACK = 40  # bars before the new extreme where the previous swing is searched
MIN_RSI_DIFF = 1.0  # minimum RSI difference between the two swings
MIN_RISK_PCT = 0.05  # setups with a tighter stop are discarded
ORDER_EXPIRY_BARS = 12  # the suggested pending is cancelled if not filled within these bars

ACTIONS = {"alcista": "COMPRA", "bajista": "VENTA"}


@dataclass(frozen=True)
class HvnTouch:
    direction: str  # expected move: "alcista" (support, COMPRA) or "bajista" (resistance, VENTA)
    hvn: float
    reason: str


@dataclass(frozen=True)
class Divergence:
    first_price: float
    second_price: float
    first_rsi: float
    second_rsi: float


@dataclass(frozen=True)
class PendingOrder:
    entry: float
    stop_loss: float
    take_profit: float
    risk_pct: float


def detect_hvn_touch(
    candles: list[Candle], profile: Profile, interval_ms: int = ONE_HOUR_MS, zone_pct: float = 0.20
) -> list[HvnTouch]:
    """HVNs whose zone the last closed candle reaches coming from outside it.

    Each HVN is a zone of HVN +/- `zone_pct` %. The candle touches it when its
    high-low range overlaps the zone and the previous candle closed outside the
    zone: above means the price arrives from above and the HVN is support; below,
    that it arrives from below and the HVN is resistance. The candle's colour
    doesn't matter, and a previous close inside the zone is not a new touch.
    """
    if len(candles) < 2 or candles[-1].timestamp - candles[-2].timestamp != interval_ms:
        return []
    previous, current = candles[-2:]
    touches = []
    for hvn in profile.hvns:
        top = hvn * (1 + zone_pct / 100)
        bottom = hvn * (1 - zone_pct / 100)
        if current.low > top or current.high < bottom:
            continue
        if previous.close > top:
            touches.append(
                HvnTouch("alcista", hvn, f"precio llegó desde arriba al HVN {hvn:,.2f} (soporte): se busca COMPRA")
            )
        elif previous.close < bottom:
            touches.append(
                HvnTouch("bajista", hvn, f"precio llegó desde abajo al HVN {hvn:,.2f} (resistencia): se busca VENTA")
            )
    return touches


def _is_swing(candles: list[Candle], index: int, low: bool) -> bool:
    """Lowest low (or highest high) of the PIVOT_BARS candles on each side, all already closed."""
    if index - PIVOT_BARS < 0 or index + PIVOT_BARS >= len(candles):
        return False
    window = candles[index - PIVOT_BARS : index + PIVOT_BARS + 1]
    if low:
        return candles[index].low == min(candle.low for candle in window)
    return candles[index].high == max(candle.high for candle in window)


def touch_divergence(
    candles: list[Candle], rsi_values: list[float | None], touch_index: int, direction: str
) -> Divergence | None:
    """RSI divergence of the move since an HVN touch, as of the last closed candle.

    Long ("alcista"): the second low is the lowest low since the touch; the first,
    the most recent confirmed swing low between DIVERGENCE_MIN_GAP and
    DIVERGENCE_LOOKBACK bars before it whose low is higher. It diverges when the
    RSI at the second low is at least MIN_RSI_DIFF higher. If that first swing
    doesn't diverge there is no divergence: older swings are not tried.
    Short ("bajista") mirrors it with highs.
    """
    low = direction == "alcista"
    last = len(candles) - 1
    if not 0 <= touch_index <= last:
        return None

    def price(index: int) -> float:
        return candles[index].low if low else candles[index].high

    since_touch = range(touch_index, last + 1)
    second = min(since_touch, key=price) if low else max(since_touch, key=price)
    start = max(second - DIVERGENCE_LOOKBACK, 0)
    for first in range(second - DIVERGENCE_MIN_GAP, start - 1, -1):
        if not _is_swing(candles, first, low):
            continue
        if (low and price(first) <= price(second)) or (not low and price(first) >= price(second)):
            continue
        first_rsi, second_rsi = rsi_values[first], rsi_values[second]
        if first_rsi is None or second_rsi is None:
            return None
        gap = second_rsi - first_rsi if low else first_rsi - second_rsi
        if gap >= MIN_RSI_DIFF:
            return Divergence(price(first), price(second), first_rsi, second_rsi)
        return None
    return None


def pending_order(direction: str, entry: float, divergence: Divergence, risk_reward: float) -> PendingOrder | None:
    """Limit order at the EMA, stop at the divergence's extreme and target at risk_reward x risk."""
    stop_loss = divergence.second_price
    risk = entry - stop_loss if direction == "alcista" else stop_loss - entry
    if risk <= 0 or risk / entry * 100 < MIN_RISK_PCT:
        return None
    take_profit = entry + risk_reward * risk if direction == "alcista" else entry - risk_reward * risk
    return PendingOrder(entry, stop_loss, take_profit, risk / entry * 100)


def continuous_tail(candles: list[Candle], interval_ms: int = ONE_HOUR_MS) -> list[Candle]:
    """The latest candle plus the candles that precede it without gaps."""
    continuous = [candles[-1]]
    for candle in reversed(candles[:-1]):
        if continuous[0].timestamp - candle.timestamp != interval_ms:
            break
        continuous.insert(0, candle)
    return continuous


def ema_cross(candles: list[Candle], period: int) -> tuple[str, float] | None:
    """Direction and EMA value when the last close crosses the EMA."""
    if len(candles) < period + 2:
        return None
    closes = [candle.close for candle in candles]
    values = ema(closes, period)
    previous_close, current_close = closes[-2:]
    previous_ema, current_ema = values[-2:]
    if previous_close <= previous_ema and current_close > current_ema:
        return "alcista", current_ema
    if previous_close >= previous_ema and current_close < current_ema:
        return "bajista", current_ema
    return None


@dataclass
class ActiveTouch:
    direction: str
    hvn: float
    timestamp: int  # open time of the touching candle
    reason: str
    divergence_announced: bool = False


@dataclass(frozen=True)
class StrategyUpdate:
    events: tuple[MarketEvent, ...] = ()
    signal: Signal | None = None
    note: str = ""  # why an EMA cross produced no signal


def _number(value: float) -> str:
    return f"{value:,.2f}"


class StrategyState:
    """Track HVN touches on one timeframe and turn them into a signal at the EMA cross."""

    def __init__(
        self,
        period: int = 14,
        ema_period: int = 15,
        touch_expiry: int = 48,
        zone_pct: float = 0.20,
        risk_reward: float = 1.7,
        divergence_quality: str = "strict",
        divergence_wait_confirmation: bool = True,
        timeframe: str = "1h",
    ):
        self.period = period
        self.ema_period = ema_period
        self.touch_expiry = touch_expiry
        self.zone_pct = zone_pct
        self.risk_reward = risk_reward
        self.divergence_quality = divergence_quality
        self.divergence_wait_confirmation = divergence_wait_confirmation
        self.timeframe = timeframe
        self.interval_ms = INTERVALS_MS[timeframe]
        self.last_bar_timestamp: int | None = None
        self._touches: list[ActiveTouch] = []

    @property
    def active_touches(self) -> tuple[ActiveTouch, ...]:
        """HVN touches still waiting for a divergence and an EMA cross."""
        return tuple(self._touches)

    def reset(self) -> None:
        """Discard active touches after the profile is replaced."""
        self.last_bar_timestamp = None
        self._touches.clear()

    def update(self, candles: list[Candle], profile: Profile) -> StrategyUpdate:
        if len(candles) < 2:
            return StrategyUpdate()
        current = candles[-1]
        if self.last_bar_timestamp is not None:
            if current.timestamp <= self.last_bar_timestamp:
                return StrategyUpdate()
            if current.timestamp - self.last_bar_timestamp != self.interval_ms:
                self._touches.clear()
        self.last_bar_timestamp = current.timestamp

        # Use only the continuous tail so gaps never become implicit signal data.
        continuous = continuous_tail(candles, self.interval_ms)
        rsi_values = rsi_series([candle.close for candle in continuous], self.period)
        current_rsi = rsi_values[-1]
        close_timestamp = current.timestamp + self.interval_ms
        events: list[MarketEvent] = []

        def event(kind: str, direction: str, reason: str) -> MarketEvent:
            return MarketEvent(kind, direction, self.timeframe, current.close, current_rsi, profile, reason, close_timestamp)

        self._touches = [touch for touch in self._touches if self._alive(touch, current, continuous)]

        for touch in detect_hvn_touch(continuous, profile, interval_ms=self.interval_ms, zone_pct=self.zone_pct):
            if any(
                active.direction == touch.direction
                and abs(active.hvn - touch.hvn) / touch.hvn * 100 < DUPLICATE_HVN_PCT
                for active in self._touches
            ):
                continue
            self._touches.append(ActiveTouch(touch.direction, touch.hvn, current.timestamp, touch.reason))
            events.append(event("hvn_touch", touch.direction, touch.reason))

        # The TradingView indicator's divergences are informative only; the signal uses touch_divergence.
        tv_divergence = rsi_divergence(
            continuous,
            self.period,
            quality=self.divergence_quality,
            wait_confirmation=self.divergence_wait_confirmation,
        )
        if tv_divergence:
            events.append(
                event(
                    "rsi_divergence",
                    tv_divergence,
                    f"Divergencia RSI {tv_divergence} del indicador de TradingView en {self.timeframe} (solo informativa)",
                )
            )

        signal, note = None, ""
        cross = ema_cross(continuous, self.ema_period)
        if cross:
            signal, note = self._confirm(cross, continuous, rsi_values, profile, current_rsi or 0.0, close_timestamp)

        current_ema = ema([candle.close for candle in continuous], self.ema_period)[-1]
        for touch in self._touches:
            if touch.divergence_announced or touch.timestamp >= current.timestamp:
                continue
            divergence = touch_divergence(continuous, rsi_values, self._index(touch, continuous), touch.direction)
            if divergence:
                touch.divergence_announced = True
                side = "ENCIMA" if touch.direction == "alcista" else "DEBAJO"
                events.append(
                    event(
                        "touch_divergence",
                        touch.direction,
                        f"{self._divergence_text(touch, divergence)}. Falta: cierre de vela {self.timeframe} por {side} "
                        f"de la EMA({self.ema_period}), ahora en {_number(current_ema)}",
                    )
                )

        return StrategyUpdate(tuple(events), signal, note)

    def _alive(self, touch: ActiveTouch, current: Candle, continuous: list[Candle]) -> bool:
        if (current.timestamp - touch.timestamp) // self.interval_ms > self.touch_expiry:
            return False
        if self._index(touch, continuous) < 0:
            return False
        if touch.direction == "alcista":
            return current.close >= touch.hvn * (1 - BREAK_PCT / 100)
        return current.close <= touch.hvn * (1 + BREAK_PCT / 100)

    def _index(self, touch: ActiveTouch, continuous: list[Candle]) -> int:
        return len(continuous) - 1 - (continuous[-1].timestamp - touch.timestamp) // self.interval_ms

    def _divergence_text(self, touch: ActiveTouch, divergence: Divergence) -> str:
        extreme = "mínimos" if touch.direction == "alcista" else "máximos"
        return (
            f"divergencia RSI {touch.direction} tras el toque del HVN {_number(touch.hvn)}: {extreme} "
            f"{_number(divergence.first_price)} -> {_number(divergence.second_price)}, "
            f"RSI {divergence.first_rsi:.1f} -> {divergence.second_rsi:.1f}"
        )

    def _confirm(
        self,
        cross: tuple[str, float],
        continuous: list[Candle],
        rsi_values: list[float | None],
        profile: Profile,
        current_rsi: float,
        close_timestamp: int,
    ) -> tuple[Signal | None, str]:
        direction, current_ema = cross
        current = continuous[-1]
        touches = [
            touch for touch in self._touches
            if touch.direction == direction and touch.timestamp < current.timestamp
        ]
        if not touches:
            return None, f"ningún toque de HVN activo busca {ACTIONS[direction]}"
        setups = []
        reasons = []
        for touch in touches:
            divergence = touch_divergence(continuous, rsi_values, self._index(touch, continuous), direction)
            if divergence is None:
                reasons.append(f"HVN {_number(touch.hvn)} sin divergencia RSI tras el toque")
                continue
            order = pending_order(direction, current_ema, divergence, self.risk_reward)
            if order is None:
                reasons.append(f"HVN {_number(touch.hvn)} con riesgo menor a {MIN_RISK_PCT}% o stop del lado equivocado")
                continue
            setups.append((touch, divergence, order))
        if not setups:
            return None, "; ".join(reasons)

        # Each touch gives at most one setup; the latest touch names the alert.
        touch, divergence, order = max(setups, key=lambda setup: setup[0].timestamp)
        used = {id(setup[0]) for setup in setups}
        self._touches = [active for active in self._touches if id(active) not in used]
        reason = (
            f"{touch.reason}; {self._divergence_text(touch, divergence)}; "
            f"cierre {self.timeframe} cruzó la EMA({self.ema_period})"
        )
        signal = Signal(
            direction=ACTIONS[direction],
            timeframe=self.timeframe,
            price=current.close,
            rsi=current_rsi,
            profile=profile,
            reason=reason,
            timestamp=close_timestamp,
            hvn=touch.hvn,
            entry=order.entry,
            stop_loss=order.stop_loss,
            take_profit=order.take_profit,
            risk_pct=order.risk_pct,
            risk_reward=self.risk_reward,
            valid_until=close_timestamp + ORDER_EXPIRY_BARS * self.interval_ms,
        )
        return signal, ""
