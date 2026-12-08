from dataclasses import dataclass

from .indicators import ema, rsi, rsi_divergence
from .models import Candle, MarketEvent, Profile, Signal
from .timeframes import INTERVALS_MS

ONE_HOUR_MS = INTERVALS_MS["1h"]


def detect_hvn_touch(
    candles: list[Candle], profile: Profile, interval_ms: int = ONE_HOUR_MS
) -> tuple[str, str] | None:
    """Detect a closed candle whose wick reaches an HVN in the direction of its colour.

    A bullish candle (close > open) touches an HVN when it opens below it and
    its high reaches it; a bearish candle (close < open) when it opens above it
    and its low reaches it. The close may end on either side, and a wick
    against the candle's colour does not count. The strategy then waits for
    the opposite move to confirm.
    """
    if len(candles) < 2 or candles[-1].timestamp - candles[-2].timestamp != interval_ms:
        return None
    current = candles[-1]
    for hvn in profile.hvns:
        if current.close > current.open and current.open < hvn <= current.high:
            return (
                "alcista",
                f"toque de HVN {hvn:,.2f}: vela alcista que abrió debajo y su máximo llegó a/sobre el HVN "
                "(siguiente movimiento esperado: bajista)",
            )
        if current.close < current.open and current.open > hvn >= current.low:
            return (
                "bajista",
                f"toque de HVN {hvn:,.2f}: vela bajista que abrió encima y su mínimo llegó a/bajo el HVN "
                "(siguiente movimiento esperado: alcista)",
            )
    return None


def _next_direction(touch_direction: str) -> str:
    """The confirming move after an HVN touch must go the other way."""
    return "bajista" if touch_direction == "alcista" else "alcista"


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


@dataclass(frozen=True)
class StrategyUpdate:
    events: tuple[MarketEvent, ...] = ()
    signal: Signal | None = None


@dataclass(frozen=True)
class _PendingEvent:
    direction: str
    reason: str
    bar_index: int


class StrategyState:
    """Track HVN/divergence events on one timeframe and confirm the move opposite the HVN touch."""

    def __init__(
        self,
        period: int = 14,
        ema_period: int = 15,
        context_window: int = 16,
        divergence_quality: str = "strict",
        divergence_wait_confirmation: bool = True,
        timeframe: str = "1h",
    ):
        self.period = period
        self.ema_period = ema_period
        self.context_window = context_window
        self.divergence_quality = divergence_quality
        self.divergence_wait_confirmation = divergence_wait_confirmation
        self.timeframe = timeframe
        self.interval_ms = INTERVALS_MS[timeframe]
        self._last_bar_timestamp: int | None = None
        self._bar_index = -1
        self._pending_hvn: list[_PendingEvent] = []
        self._pending_divergences: list[_PendingEvent] = []

    @property
    def pending_hvn(self) -> tuple[str, ...]:
        """Directions of the HVN touches still waiting for divergence and EMA cross."""
        return tuple(event.direction for event in self._pending_hvn)

    @property
    def pending_divergences(self) -> tuple[str, ...]:
        """Directions of the divergences still waiting for an EMA cross."""
        return tuple(event.direction for event in self._pending_divergences)

    def reset(self) -> None:
        """Discard pending contexts after the profile is replaced."""
        self._last_bar_timestamp = None
        self._bar_index = -1
        self._pending_hvn.clear()
        self._pending_divergences.clear()

    def update(self, candles: list[Candle], profile: Profile) -> StrategyUpdate:
        if len(candles) < 2:
            return StrategyUpdate()
        current = candles[-1]
        if self._last_bar_timestamp is not None and current.timestamp <= self._last_bar_timestamp:
            return StrategyUpdate()

        if (
            self._last_bar_timestamp is not None
            and current.timestamp - self._last_bar_timestamp != self.interval_ms
        ):
            self._pending_hvn.clear()
            self._pending_divergences.clear()
        self._last_bar_timestamp = current.timestamp
        self._bar_index += 1

        self._pending_hvn = [
            event for event in self._pending_hvn
            if self._bar_index - event.bar_index <= self.context_window
        ]
        self._pending_divergences = [
            event for event in self._pending_divergences
            if self._bar_index - event.bar_index <= self.context_window
        ]

        # Use only the continuous tail so gaps never become implicit signal data.
        continuous = continuous_tail(candles, self.interval_ms)

        current_rsi = rsi([candle.close for candle in continuous], self.period)
        events: list[MarketEvent] = []
        close_timestamp = current.timestamp + self.interval_ms

        hvn_touch = detect_hvn_touch(continuous, profile, interval_ms=self.interval_ms)
        if hvn_touch:
            direction, reason = hvn_touch
            self._pending_hvn.append(_PendingEvent(direction, reason, self._bar_index))
            events.append(MarketEvent("hvn_touch", direction, self.timeframe, current.close, current_rsi, profile, reason, close_timestamp))

        divergence = rsi_divergence(
            continuous,
            self.period,
            quality=self.divergence_quality,
            wait_confirmation=self.divergence_wait_confirmation,
        )
        if divergence:
            reason = f"Divergencia RSI {divergence} confirmada en {self.timeframe}"
            self._pending_divergences.append(_PendingEvent(divergence, reason, self._bar_index))
            events.append(MarketEvent("rsi_divergence", divergence, self.timeframe, current.close, current_rsi, profile, reason, close_timestamp))

        signal = None
        cross = ema_cross(continuous, self.ema_period)
        if cross:
            cross_direction, current_ema = cross
            matching_pairs = [
                (hvn, divergence_event)
                for hvn in self._pending_hvn
                for divergence_event in self._pending_divergences
                if cross_direction == _next_direction(hvn.direction)
                and divergence_event.direction == cross_direction
                and divergence_event.bar_index > hvn.bar_index
                and divergence_event.bar_index - hvn.bar_index <= self.context_window
            ]
            if matching_pairs:
                hvn, divergence_event = max(
                    matching_pairs,
                    key=lambda pair: max(pair[0].bar_index, pair[1].bar_index),
                )
                direction_text = "COMPRA" if cross_direction == "alcista" else "VENTA"
                reason = f"{hvn.reason}; {divergence_event.reason}; cruce EMA({self.ema_period}) {self.timeframe}"
                signal = Signal(
                    direction=direction_text,
                    timeframe=self.timeframe,
                    price=current.close,
                    rsi=current_rsi or 0.0,
                    profile=profile,
                    reason=reason,
                    timestamp=close_timestamp,
                    ema=current_ema,
                    divergence=divergence_event.direction,
                    context=hvn.reason,
                )
                # Consume the touch and the confirming move so neither can confirm twice.
                self._pending_hvn = [
                    event for event in self._pending_hvn if event.direction != hvn.direction
                ]
                self._pending_divergences = [
                    event for event in self._pending_divergences
                    if event.direction != cross_direction
                ]

        return StrategyUpdate(tuple(events), signal)
